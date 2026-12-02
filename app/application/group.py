from app.data import group as mgroup, klas as mklas, student as mstudent, staff as mstaff
from app.application.formio import iterate_components, iterate_components_cb
from app.data.entra import entra
from requests import RequestException
import datetime, json

#logging on file level
import logging, sys
from app import MyLogFilter, top_log_handle, flask_app
log = logging.getLogger(f"{top_log_handle}.{__name__}")
log.addFilter(MyLogFilter())


def get_types():
    try:
        types = [v for k, v in dict(mgroup.Group.Types.__dict__).items() if not k.startswith("__")]
        return types
    except Exception as e:
        log.error(f'{sys._getframe().f_code.co_name}: {e}')
    return []


############## formio #########################
def form_update_cb(component, opaque):
    try:
        if component and "key" in component:
            if "update-properties" in opaque and component["key"] in opaque["update-properties"]:
                for property in opaque["update-properties"][component["key"]]:
                    component[property["name"]] = property["value"]
    except Exception as e:
        log.error(f'{sys._getframe().f_code.co_name}: {e}')
        raise e


def form_prepare_new_team(form):
    try:
        db_klassen = mklas.klas_get_m()
        db_staff = mstaff.staff_get_m()
        db_studenten = mstudent.student_get_m()
        klassen = sorted(list({k.klascode for k in db_klassen}))
        klas_choices = {"values": [{"value": k, "label": k} for k in klassen]}
        klasgroepen = sorted(list({k.klasgroepcode for k in db_klassen}))
        klasgroep_choices = {"values": [{"value": k, "label": k} for k in klasgroepen]}
        form_update = {"update-properties": {"klassen": [{"name": "data", "value": klas_choices}], "klasgroepen": [{"name": "data", "value": klasgroep_choices}]}}
        iterate_components_cb(form, form_update_cb, form_update)
        for component in iterate_components(form):
            if component.get("key") == "groepsnaam":
                component["key"] = "team_name"
                component["label"] = "Team name"
        components = form.setdefault("components", [])
        new_components = {
            "team_name": {
                "label": "Team name",
                "key": "team_name",
                "type": "textfield",
                "input": True,
                "tableView": True,
                "validate": {"required": True}
            },
            "description": {
                "label": "Description",
                "key": "description",
                "type": "textarea",
                "input": True,
                "tableView": True
            },
            "type": {
                "label": "Team type",
                "key": "type",
                "type": "select",
                "input": True,
                "tableView": True,
                "dataSrc": "values",
                "data": {"values": [{"label": team_type, "value": team_type} for team_type in flask_app.config["TEAM_TYPES"]]},
                "validate": {"required": True}
            },
            "owners": {
                "label": "Owners (staff codes)",
                "key": "owners",
                "type": "select",
                "input": True,
                "tableView": True,
                "multiple": True,
                "dataSrc": "values",
                "data": {"values": [{"label": f"{staff.naam}, {staff.voornaam} ({staff.code})", "value": staff.code} for staff in db_staff]}
            },
            "members": {
                "label": "Members (leerlingnummers; empty = use class selection)",
                "key": "members",
                "type": "select",
                "input": True,
                "tableView": True,
                "multiple": True,
                "dataSrc": "values",
                "data": {"values": [{"label": f"{student.naam}, {student.voornaam} ({student.leerlingnummer})", "value": student.leerlingnummer} for student in db_studenten]}
            }
        }
        existing_keys = {component.get("key") for component in iterate_components(form)}
        submit_index = next((i for i, component in enumerate(components) if component.get("key") == "submit"), len(components))
        for key, component in new_components.items():
            if key not in existing_keys:
                components.insert(submit_index, component)
                submit_index += 1
                existing_keys.add(key)
        return form
    except Exception as e:
        log.error(f'{sys._getframe().f_code.co_name}: {e}')
        raise e


############ API #########
def api_team_add(data):
    """Create a team from a request-data mapping.

    Parameters:
        data (dict): Request fields: ``team_name`` (required string), ``description`` (optional string),
            ``type`` (required value from ``TEAM_TYPES``), ``owners`` (required list of staff codes),
            ``members`` (optional list of leerlingnummers), ``klassen`` (optional list of class codes),
            and ``klasgroepen`` (optional list of class-group codes). The final student membership is
            the unique union of explicit ``members`` and active students selected by ``klassen`` or
            ``klasgroepen``. Empty member and class lists are allowed.

    Returns:
        dict: Result containing ``status`` and a user-facing ``data`` message. If the team was
            created or already exists, ``team_id`` contains its Entra ID.
    """
    try:
        team_type = data.get("type")
        if team_type not in flask_app.config["TEAM_TYPES"]:
            log.warning(f'{sys._getframe().f_code.co_name}: invalid team type {team_type!r}')
            return {"status": False, "data": "Ongeldig teamtype"}
        name = data.get("team_name")
        description = data.get("description", "")
        if not isinstance(name, str) or not name.strip():
            log.warning(f'{sys._getframe().f_code.co_name}: missing or invalid team_name')
            return {"status": False, "data": "Team name is required"}
        if not isinstance(description, str):
            log.warning(f'{sys._getframe().f_code.co_name}: invalid description for {name!r}')
            return {"status": False, "data": "Description must be a string"}
        name = name.strip()
        description = description.strip()
        db_cc_team = mgroup.group_get(("display_name", "=", name))
        if not db_cc_team:
            db_klassen = mklas.klas_get_m()
            klassen_cache = {k.klascode: k.klasgroepcode for k in db_klassen}
            klassen = data.get("klassen", [])
            klasgroepen = data.get("klasgroepen", [])
            klassen = [k for k in klassen if klassen_cache[k] not in klasgroepen]
            db_studenten = mstudent.student_get_m(active=None)
            if not isinstance(data.get("owners", []), list) or not isinstance(data.get("members", []), list):
                log.warning(f'{sys._getframe().f_code.co_name}: owners and members must be lists for {name!r}')
                return {"status": False, "data": "Owners and members must be lists"}
            requested_owner_codes = list(dict.fromkeys(str(code).strip() for code in data.get("owners", []) if str(code).strip()))
            if not requested_owner_codes:
                log.warning(f'{sys._getframe().f_code.co_name}: no owner codes supplied for {name!r}')
                return {"status": False, "data": "At least one owner is required"}
            log.info(f'{sys._getframe().f_code.co_name}: resolving {len(requested_owner_codes)} owner codes for {name!r}')
            owner_records = [mstaff.staff_get(("code", "=", code)) for code in requested_owner_codes]
            missing_owners = [code for code, staff in zip(requested_owner_codes, owner_records) if not staff]
            if missing_owners:
                log.warning(f'{sys._getframe().f_code.co_name}: {len(missing_owners)} owner codes not found for {name!r}')
                return {"status": False, "data": f'Staff codes not found: {", ".join(missing_owners)}'}
            if any(not staff.entra_id for staff in owner_records):
                log.warning(f'{sys._getframe().f_code.co_name}: selected owners missing Entra IDs for {name!r}')
                return {"status": False, "data": "At least on owner does not have an Entra ID"}
            student_by_number = {str(student.leerlingnummer).strip(): student for student in db_studenten}
            explicit_member_numbers = [str(number).strip() for number in data.get("members", []) if str(number).strip()]
            class_member_numbers = [
                str(student.leerlingnummer).strip()
                for student in db_studenten
                if student.active and (student.klascode in klassen or klasgroepen and klassen_cache.get(student.klascode) in klasgroepen)
            ]
            requested_member_numbers = list(dict.fromkeys(explicit_member_numbers + class_member_numbers))
            log.info(f'{sys._getframe().f_code.co_name}: resolved {len(requested_member_numbers)} members from {len(explicit_member_numbers)} explicit numbers and class selections for {name!r}')
            if not requested_member_numbers:
                log.info(f'{sys._getframe().f_code.co_name}: team {name!r} has no student members')
            missing_members = [number for number in requested_member_numbers if number not in student_by_number]
            if missing_members:
                log.warning(f'{sys._getframe().f_code.co_name}: {len(missing_members)} member numbers not found for {name!r}')
                return {"status": False, "data": f'Students not found: {", ".join(missing_members)}'}
            member_records = [student_by_number[number] for number in requested_member_numbers]
            if any(not student.entra_id for student in member_records):
                log.warning(f'{sys._getframe().f_code.co_name}: selected students missing Entra IDs for {name!r}')
                return {"status": False, "data": "Selected students have no Entra ID"}
            owners = [staff.entra_id for staff in owner_records]
            members = [student.entra_id for student in member_records]
            data = {
                "name": name,
                "description": description,
                "owners": owners,
                "members": members,
                "type": team_type
            }
            log.info(f'{sys._getframe().f_code.co_name}: creating team {name!r} (type={team_type}, members={len(members)}, owners={len(owners)})')
            team_id = entra.create_team_with_members(data)
            if team_id:
                new_cc_team = {
                    "entra_id": team_id,
                    "display_name": data["name"],
                    "description": data["description"],
                    "members": json.dumps(requested_member_numbers),
                    "created": datetime.datetime.now(),
                    "type": team_type,
                    "owners": json.dumps(requested_owner_codes),
                    "klassen": json.dumps({"klassen": klassen, "klasgroepen": klasgroepen})
                }
                mgroup.group_add(new_cc_team)
                log.info(f'{sys._getframe().f_code.co_name}: saved team {name!r} (id={team_id}, type={team_type})')
                return {"status": True, "data": f'Nieuw team, {data["name"]}, {klassen + klasgroepen}', "team_id": team_id}
            log.error(f'{sys._getframe().f_code.co_name}: Entra team creation failed for {name!r} (type={team_type})')
            return {"status": False, "data": f'Onbekende fout, waarschuw administrator'}
        log.warning(f'{sys._getframe().f_code.co_name}: team {name!r} already exists')
        return {"status": False, "data": f'Team {name} bestaat al', "team_id": db_cc_team.entra_id}
    except Exception as e:
        log.error(f'{sys._getframe().f_code.co_name}: {e}')
        return {"status": False, "data": f'fout, {e}'}


def api_team_delete(data):
    """Delete a team and its local record using ``data["team_id"]``."""
    try:
        team_id = data.get("team_id")
        if not isinstance(team_id, str) or not team_id.strip():
            log.warning(f'{sys._getframe().f_code.co_name}: missing or invalid team_id')
            return {"status": False, "data": "team_id is required"}
        team_id = team_id.strip()
        team = mgroup.group_get_m(filters=("entra_id", "=", team_id), first=True, active=None)
        if not team:
            log.info(f'{sys._getframe().f_code.co_name}: no local record for Entra ID {team_id}; attempting Entra deletion')
        deleted_id = entra.delete_group(team_id)
        if not deleted_id:
            log.error(f'{sys._getframe().f_code.co_name}: Entra deletion failed for team {team_id}')
            return {"status": False, "data": f'Could not delete team {team_id} from Entra'}
        if team:
            mgroup.group_delete_m(groups=[team])
            log.info(f'{sys._getframe().f_code.co_name}: deleted team {team_id} from Entra and local database')
        else:
            log.info(f'{sys._getframe().f_code.co_name}: deleted Entra team {team_id}; no local record to remove')
        return {"status": True, "data": f'Team {team_id} deleted', "team_id": team_id}
    except Exception as e:
        log.error(f'{sys._getframe().f_code.co_name}: {e}')
        return {"status": False, "data": f'Could not delete team: {e}'}


def _find_team(team_id, team_name):
    if team_id:
        if not isinstance(team_id, str) or not team_id.strip():
            raise ValueError("team_id must be a string")
        team_id = team_id.strip()
        team = mgroup.group_get_m(filters=("entra_id", "=", team_id), first=True, active=None)
        return team, team_id
    if isinstance(team_name, str) and team_name.strip():
        team_name = team_name.strip()
        return mgroup.group_get(("display_name", "=", team_name)), team_name
    raise ValueError("team_name or team_id is required")


def api_team_populate(data):
    """Set team membership using a local ``team_name`` or Entra ``team_id`` and leerlingnummers."""
    try:
        leerlingnummers = data["members"]
        try:
            team, team_label = _find_team(data.get("team_id"), data.get("team_name"))
        except ValueError as e:
            return {"status": 400, "data": str(e)}
        if not isinstance(leerlingnummers, list):
            return {"status": 400, "data": "members must be a list of leerlingnummers"}

        if not team or not team.entra_id:
            return {"status": 404, "data": f'Team {team_label} not found'}

        requested_numbers = list(dict.fromkeys(str(n).strip() for n in leerlingnummers if str(n).strip()))
        students = mstudent.student_get_m()
        students_by_number = {s.leerlingnummer: s for s in students}
        missing = [number for number in requested_numbers if number not in students_by_number]
        if missing:
            return {"status": 404, "data": f'Students not found: {", ".join(missing)}'}

        requested_students = [students_by_number[number] for number in requested_numbers]
        if any(not student.entra_id for student in requested_students):
            missing_entra = [s.leerlingnummer for s in requested_students if not s.entra_id]
            return {"status": 422, "data": f'Students have no Entra ID: {", ".join(missing_entra)}'}

        current_members = entra.get_group_members(team.entra_id, allow_partial=False)
        current_owners = entra.get_group_owners(team.entra_id)
        if current_members is None or current_owners is None:
            return {"status": 502, "data": "Could not read Entra team membership"}
        current_ids = {member["id"] for member in current_members if "id" in member}
        owner_ids = {owner["id"] for owner in current_owners}
        desired_by_id = {student.entra_id: student for student in requested_students}
        existing_ids = current_ids | owner_ids
        to_add = [student for entra_id, student in desired_by_id.items() if entra_id not in existing_ids]
        to_remove_ids = current_ids - set(desired_by_id) - owner_ids

        add_ok = True
        if to_add:
            add_ok = bool(entra.add_persons({
                "id": team.entra_id,
                "members": [student.entra_id for student in to_add],
            }))

        remove_ok = True
        if to_remove_ids:
            remove_ok = bool(entra.delete_persons({
                "id": team.entra_id,
                "members": list(to_remove_ids),
                "owners": [],
            }))

        if not add_ok or not remove_ok:
            return {"status": 502, "data": "Entra membership update failed"}

        team.members = json.dumps(requested_numbers)
        mgroup.commit()
        return {"status": 200, "data": f'Team {team_label} populated with {len(requested_numbers)} students'}
    except Exception as e:
        log.error(f'{sys._getframe().f_code.co_name}: {e}')
        log.error(data)
        return {"status": 500, "data": f'Error populating team: {e}'}


def api_team_owners(data):
    """Set team owners by staff code and remove omitted owners from the team."""
    if not isinstance(data, dict):
        return {"status": 400, "data": "Request body must be a JSON object"}
    owners = data.get("owners")
    if not isinstance(owners, list) or any(not isinstance(code, str) or not code.strip() for code in owners):
        return {"status": 400, "data": "owners must be a list of staff codes"}
    if not owners:
        return {"status": 400, "data": "At least one owner is required"}

    try:
        try:
            team, team_label = _find_team(data.get("team_id"), data.get("team_name"))
        except ValueError as e:
            return {"status": 400, "data": str(e)}
        if not team or not team.entra_id:
            return {"status": 404, "data": f'Team {team_label} not found'}

        requested_codes = list(dict.fromkeys(code.strip() for code in owners))
        staff = [mstaff.staff_get(("code", "=", code)) for code in requested_codes]
        missing = [code for code, person in zip(requested_codes, staff) if not person]
        if missing:
            return {"status": 404, "data": f'Staff codes not found: {", ".join(missing)}'}
        missing_entra = [person.code for person in staff if not person.entra_id]
        if missing_entra:
            return {"status": 422, "data": f'Staff have no Entra ID: {", ".join(missing_entra)}'}

        owner_codes = list(dict.fromkeys(person.code for person in staff))
        desired_ids = dict.fromkeys(person.entra_id for person in staff)
        with mgroup.group_lock(team):
            current_owners = entra.get_group_owners(team.entra_id)
            if current_owners is None:
                return {"status": 502, "data": "Entra ownership update failed"}
            current_ids = {owner["id"] for owner in current_owners}
            to_add = [user_id for user_id in desired_ids if user_id not in current_ids]
            to_remove = current_ids - set(desired_ids)

            if to_add and not entra.add_persons({"id": team.entra_id, "owners": to_add}):
                return {"status": 502, "data": "Entra ownership update failed"}
            if to_remove and not entra.delete_persons({"id": team.entra_id, "members": [], "owners": sorted(to_remove)}):
                return {"status": 502, "data": "Entra ownership update failed"}
            if not mgroup.group_update(team, {"owners": json.dumps(owner_codes)}):
                return {"status": 500, "data": "Could not save team owners locally"}

        return {"status": 200, "data": f'Team {team_label} now has {len(owner_codes)} owners'}
    except RequestException as e:
        log.error(f'api_team_owners: {e}')
        return {"status": 502, "data": "Entra ownership update failed"}
    except Exception as e:
        log.error(f'{sys._getframe().f_code.co_name}: {e}')
        return {"status": 500, "data": f'Error updating team owners: {e}'}


############ datatables: group overview list #########
def format_data(db_list, total_count=None, filtered_count=None):
    out = []
    for obj in db_list:
        em = obj.to_dict()
        em.update({
            'row_action': obj.id,
            'DT_RowId': obj.id,
            "display_name": f'<a href="https://entra.microsoft.com/#view/Microsoft_AAD_IAM/GroupDetailsMenuBlade/~/Overview/groupId/{em["entra_id"]}/menuId/" target="_blank">{em["display_name"]}</a>'
        })
        out.append(em)
    return total_count, filtered_count, out


def post_sql_order(l, on, direction):
    return sorted(l, key=lambda x: x[on], reverse=direction=="desc")
