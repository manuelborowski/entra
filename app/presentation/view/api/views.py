from flask import jsonify, request, render_template
from app.application import  user as muser, settings as msettings, group as mgroup, device as mdevice, student as mstudent, staff as mstaff
from app.application.email import api_email_send
from app.application.entra import api_user_change_password
from app import log
import json, sys, html, itertools
from functools import wraps
from . import api
from app.application.warning import warning_get_message


def api_core(api_level, func, *args, **kwargs):
    try:
        all_keys = msettings.get_configuration_setting('api-keys')
        header_key = request.headers.get('x-api-key')
        if request.headers.get("X-Forwarded-For"):
            remote_ip = request.headers.get("X-Forwarded-For")
        else:
            remote_ip = request.remote_addr
        for i, keys_per_level in  enumerate(all_keys[(api_level - 1)::]):
            if header_key in keys_per_level:
                key_level = api_level + i
                log.info(f"API access by '{keys_per_level[header_key]}', keylevel {key_level}, from {remote_ip}, URI {request.url[:150]}")
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    log.error(f'{func.__name__}: {e}')
                    return json.dumps({"status": False, "data": f'API-EXCEPTION {func.__name__}: {html.escape(str(e))}'})
    except Exception as e:
        log.error(f'{sys._getframe().f_code.co_name}: {e}')
        return json.dumps({"status": False, "data": html.escape(str(e))})
    log.error(f"API, API key not valid, {header_key}, from {remote_ip} , URI {request.url}")
    return json.dumps({"status": False, "data": f'API key not valid'})


def user_key_required(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            return api_core(muser.UserLevel.USER, func, *args, **kwargs)
        return wrapper


def supervisor_key_required(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            return api_core(muser.UserLevel.SUPERVISOR, func, *args, **kwargs)
        return wrapper


def admin_key_required(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            return api_core(muser.UserLevel.ADMIN, func, *args, **kwargs)
        return wrapper


@api.route('/api/user/add', methods=['POST'])
@admin_key_required
def user_add():
    data = json.loads(request.data)
    ret = muser.api_user_add(data)
    return(json.dumps(ret))


@api.route('/api/user/update', methods=['POST'])
@admin_key_required
def user_update():
    data = json.loads(request.data)
    ret = muser.api_user_update(data)
    return(json.dumps(ret))


@api.route('/api/user/delete', methods=['POST'])
@admin_key_required
def user_delete():
    data = json.loads(request.data)
    ret = muser.api_user_delete(data)
    return(json.dumps(ret))


@api.route('/api/user/change_password', methods=['POST'])
@admin_key_required
def user_change_password():
    data = request.get_json(force=True, silent=True)
    return json.dumps(api_user_change_password(data))


@api.route('/api/user/get', methods=['GET'])
@admin_key_required
def user_get():
    options = request.args
    ret = muser.api_user_get(options)
    return(json.dumps(ret))

@api.route('/api/student', methods=['GET'])
@supervisor_key_required
def student():
    options = request.args
    ret = mstudent.api_student_get(options)
    return(json.dumps(ret))


@api.route('/api/staff', methods=['GET'])
@supervisor_key_required
def staff():
    options = request.args
    ret = mstaff.api_staff_get(options)
    return(json.dumps(ret))


@api.route('/api/team/add', methods=['POST'])
@supervisor_key_required
def team_add():
    data = json.loads(request.data)
    ret = mgroup.api_team_add(data)
    return(json.dumps(ret))


@api.route('/api/team/delete', methods=['POST'])
@supervisor_key_required
def team_delete():
    data = json.loads(request.data)
    ret = mgroup.api_team_delete(data)
    return json.dumps(ret)


@api.route('/api/team/members', methods=['POST'])
@api.route('/api/team/populate', methods=['POST'])
@supervisor_key_required
def team_populate():
    data = json.loads(request.data)
    ret = mgroup.api_team_populate(data)
    return json.dumps(ret)


@api.route('/api/team/owners', methods=['POST'])
@supervisor_key_required
def team_owners():
    data = json.loads(request.data)
    return json.dumps(mgroup.api_team_owners(data))


@api.route('/api/warning/get', methods=['GET'])
def get_warning():
    warning = warning_get_message()
    return json.dumps({"message": warning})


@api.route('/api/device/get', methods=['GET'])
@user_key_required
def device_get():
    options = request.args
    ret = mdevice.api_device_get(options)
    return json.dumps(ret, ensure_ascii=False)


@api.route('/api/device/autopilot/add', methods=['POST'])
@admin_key_required
def device_autopilot_add():
    return jsonify(mdevice.api_device_autopilot_add(request.get_json(silent=True)))


@api.route('/api/m4s/upload', methods=['POST'])
@supervisor_key_required
def m4s_upload():
    files = [f for f in request.files.getlist("m4s_file")]
    ret = mdevice.api_upload_m4s(files)
    return json.dumps(ret, ensure_ascii=False)


@api.route('/api/email/send', methods=['POST'])
@admin_key_required
def email_send():
    return jsonify(api_email_send(request.get_json(silent=True)))


