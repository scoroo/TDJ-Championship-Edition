# -*- coding: utf-8 -*-
"""TDJ Race Control 2.3.1 HOTFIX - faster drift camera; original controls unchanged.
Python 3.3 syntax. Keeps the verified TwinDrift replay cutter and marshal chat.
CSP Lua camera/replay helper is optional and reports when it is not online.
"""
import os
import time
import math
import json
import ac
try:
    import acsys
except ImportError:
    acsys = None

VERSION = '2.5.18-LIGHTS'
_DEFAULT_MESSAGES = [
    'GET READY AT THE START LINE',
    'WAIT FOR MARSHAL SIGNAL',
    'START YOUR RUN NOW',
    'RETURN TO THE START LINE',
    'STOP DRIFTING AND HOLD POSITION',
    'SESSION COMPLETE - THANK YOU',
    'LEAD AND CHASE - GET READY',
    'LEAD DRIVER - MOVE TO START LINE',
    'CHASE DRIVER - MOVE TO START LINE',
    'NEXT PAIR - PROCEED TO START LINE'
]
_MESSAGE_COUNT = len(_DEFAULT_MESSAGES)
_DARK = (.055, .08, .105)
_PANEL = (.16, .21, .26)
_BLUE = (.14, .19, .24)
_GREEN = (.13, .39, .26)
_RED = (.55, .15, .19)
_YELLOW = (0.96, 0.70, 0.28)
_TEXT = (.94, .95, .97)
_MUTED = (.70, .80, .86)
# Selected decision is gold on BOTH organizer result screens. Results remain private
# until PUBLISH; color merely previews the local marshal's choice.
_SELECTED_GOLD = (.56, .30, .025)  # deep amber: selected state
_SELECTED_INK = (1.0, 1.0, 1.0)  # bright white: legible selected button captions

_APP = 0
_B = {}          # named buttons
_L = {}          # named labels
_T = {}          # editable inputs
_CBS = []        # keep native callbacks alive
_PAGES = {'main': [], 'settings': [], 'camera_settings': [], 'messages': [], 'championship': [], 'dashboard': []}
_MODE = 'dashboard'  # dashboard, classic, mini, settings, championship
_SHOW_MESSAGES = False
_REC = None
_REC_ERROR = ''
_CONFIG = {}
_DRIVERS = []
_SELECTED = None
_CHAT_MODE = 'PUBLIC'  # PUBLIC: plain chat; DRIVER: named driver; ALL: old @ALL label
_SETTINGS_MSG_PAGE = 0
_MSG_DRAFT = []
_LAST_SEND = 0.0
_LAST_REFRESH = 0.0
_LAST_UI = 0.0
_CAM = 'CHASE'
_STATUS_TEXT = 'Ready'
_STATUS_COLOR = _MUTED
_BRIDGE_SEQ = 0
_CAM_PENDING = None
_ORBIT_KEY_HELD = False
_ORBIT_RELEASE_AT = 0.0
_MOUSE_LAST = None
_MOUSE_SEQ = 0
_MOUSE_PROC = None
_MOUSE_SOURCE = "Checking input"
_MOUSE_POLL_TS = 0.0
_MOUSE_POINT_TYPE = None
_QUICK_PROC = None
_CHAT_VISIBLE = True
_CHAT_TOGGLE_SEQ = 0

# Tournament-specific UI state; camera and recording internals remain untouched.
_CH = {'mode': 'T', 'lead': -1, 'chase': -1, 'light': 0, 'score': 0,
       'max': 100, 'winner': -1, 'result': '', 'show_result': False,
       'leadName': '', 'chaseName': ''}
_CH_AUTO = {'active': False, 'started': 0.0}
_CH_SEQ = 0
_CH_LAST_ACK = ''
_CH_RESULT_LOG = None

# Chat-fallback transport for original AC servers on which CSP OnlineEvent is
# missing, filtered or unavailable. This is normal game chat (not a private DM).
# Compatible TDJDriver v1.2 hides protocol lines using ac.onChatMessage().
_CH_CHAT_QUEUE = []
_CH_CHAT_NEXT = 0.0
_CH_CHAT_ROSTER = None
_CH_CHAT_ERRORS = 0


def _folder():
    root = os.environ.get('LOCALAPPDATA', os.path.expanduser('~'))
    dest = os.path.join(root, 'TDJRaceControl')
    if not os.path.isdir(dest):
        try:
            os.makedirs(dest)
        except OSError:
            pass
    return dest


def _log(message):
    try:
        ac.log('TDJRaceControl: ' + str(message))
    except Exception:
        pass


def _safe_string(value, limit=120):
    if isinstance(value, bytes):
        value = value.decode('utf-8', 'replace')
    if not isinstance(value, str):
        return ''
    out = []
    for char in value:
        if ord(char) < 32 or char in '\\/:*?"<>|':
            out.append(' ')
        else:
            out.append(char)
    return ' '.join(''.join(out).split()).strip(' .')[:limit]


def _message_string(value):
    if isinstance(value, bytes):
        value = value.decode('utf-8', 'replace')
    if not isinstance(value, str):
        value = ''
    return ' '.join(''.join(' ' if ord(c) < 32 else c for c in value).split())[:170]


def _normalize_messages(items):
    # Upgrade 6-message installations and retain user edits even if some are blank.
    result = list(_DEFAULT_MESSAGES)
    for i, item in enumerate(items[:_MESSAGE_COUNT]):
        result[i] = _message_string(item)
    return result


def _settings_file():
    return os.path.join(_folder(), 'settings.json')


def _load_settings():
    cfg = {'title': '', 'round': '', 'include_driver': False,
           'messages': list(_DEFAULT_MESSAGES), 'drift_distance': 5.5,
           'drift_pitch': 12, 'drift_roll': 0, 'drift_yaw': 0,
           'drift_smoothness': 65, 'drift_sensitivity': 50,
           'drift_zoom_step': 50, 'drift_mouse': True, 'drift_lock': False}
    legacy = os.path.join(os.environ.get('LOCALAPPDATA', os.path.expanduser('~')),
                          'TDJMarshal', 'messages.json')
    try:
        with open(legacy, 'r', encoding='utf-8') as stream:
            old = json.load(stream)
        if isinstance(old.get('messages'), list):
            cfg['messages'] = _normalize_messages(old['messages'])
    except Exception:
        pass
    try:
        with open(_settings_file(), 'r', encoding='utf-8') as stream:
            saved = json.load(stream)
        if isinstance(saved, dict):
            cfg['title'] = _safe_string(saved.get('title', ''), 55)
            cfg['round'] = _safe_string(saved.get('round', ''), 55)
            cfg['include_driver'] = bool(saved.get('include_driver', False))
            for k, lo, hi, default in (('drift_distance', 2.0, 15.0, 5.5),
                                       ('drift_pitch', -15, 35, 12),
                                       ('drift_roll', -25, 25, 0),
                                       ('drift_yaw', -180, 180, 0),
                                       ('drift_smoothness', 0, 100, 65),
                                       ('drift_sensitivity', 10, 100, 50),
                                       ('drift_zoom_step', 10, 100, 50)):
                try:
                    v = float(saved.get(k, default))
                    if not math.isfinite(v):
                        v = default
                    cfg[k] = max(lo, min(hi, v))
                except (TypeError, ValueError, OverflowError):
                    cfg[k] = default
            cfg['drift_mouse'] = bool(saved.get('drift_mouse', True))
            cfg['drift_lock'] = bool(saved.get('drift_lock', False))
            if isinstance(saved.get('messages'), list):
                cfg['messages'] = _normalize_messages(saved['messages'])
    except Exception:
        pass
    return cfg


def _atomic_json(path, value):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=True, indent=2)
    try:
        os.replace(tmp, path)
    except AttributeError:
        if os.path.exists(path):
            os.remove(path)
        os.rename(tmp, path)


def _set_text(handle, value):
    if handle:
        try:
            ac.setText(handle, value)
        except Exception:
            pass


def _label(name, text, x, y, w, h=20, size=12, color=_TEXT, group='main'):
    ctrl = ac.addLabel(_APP, text)
    _pos(ctrl, x, y)
    _size(ctrl, w, h)
    ac.setFontSize(ctrl, size)
    ac.setFontColor(ctrl, color[0], color[1], color[2], 1)
    _L[name] = ctrl
    if group:
        _PAGES[group].append(ctrl)
    return ctrl


def _button(name, text, x, y, w, h, callback, color=_PANEL, group='main', size=11):
    ctrl = ac.addButton(_APP, text)
    _pos(ctrl, x, y)
    _size(ctrl, w, h)
    ac.setFontSize(ctrl, size)
    ac.setBackgroundColor(ctrl, color[0], color[1], color[2])
    try:
        ac.setBackgroundOpacity(ctrl, .96)
    except Exception:
        pass
    if not name.startswith('listrow') and not getattr(callback,'picker',False):
        original=callback
        def callback(*args):
            if _pick_open: _pick_close()
            return original(*args)
    _CBS.append(callback)
    ac.addOnClickedListener(ctrl, callback)
    _B[name] = ctrl
    if group:
        _PAGES[group].append(ctrl)
    return ctrl


def _input(name, value, x, y, w, h=31):
    ctrl = ac.addTextInput(_APP, '')
    _pos(ctrl, x, y)
    _size(ctrl, w, h)
    ac.setFontSize(ctrl, 12)
    _set_text(ctrl, value)
    _T[name] = ctrl
    _PAGES['settings'].append(ctrl)
    return ctrl


def _chat_input():
    ctrl = ac.addTextInput(_APP, '')
    _pos(ctrl, 460, 324)
    _size(ctrl, 241, 31)
    ac.setFontSize(ctrl, 12)
    _T['chat_custom'] = ctrl
    _PAGES['messages'].append(ctrl)
    return ctrl


def _visible(controls, flag):
    for control in controls:
        try:
            _vis(control, int(bool(flag)))
        except Exception:
            pass


def _status(message, color=_MUTED):
    global _STATUS_TEXT, _STATUS_COLOR
    _STATUS_TEXT, _STATUS_COLOR = message, color
    _set_text(_L.get('status'), message[:87])
    _set_text(_L.get('dash_status'), message[:83])
    try:
        ac.setFontColor(_L['status'], color[0], color[1], color[2], 1)
    except Exception:
        pass


def _replay_active():
    """Read the CSP Lua replay flag, allowing cars stored in an offline replay."""
    try:
        path = os.path.join(_folder(), 'replay_state.txt')
        if time.time() - os.path.getmtime(path) > 3.0:
            return False
        with open(path, 'r') as stream:
            return stream.read(1) == '1'
    except (IOError, OSError, ValueError):
        return False


def _drivers():
    found = []
    replay = _replay_active()
    try:
        count = min(128, int(ac.getCarsCount()))
    except Exception:
        return found
    for i in range(max(0, count)):
        try:
            if ac.isConnected(i) or replay:
                name = _message_string(ac.getDriverName(i))[:48]
                if name:
                    found.append((i, name))
        except Exception:
            pass
    return found


def _refresh_drivers(*args):
    global _DRIVERS, _LAST_REFRESH, _SELECTED
    _DRIVERS = _drivers()
    _LAST_REFRESH = time.time()
    if _SELECTED not in _DRIVERS:
        _SELECTED = _DRIVERS[0] if _DRIVERS else None
    _update_driver()


def _update_driver():
    _share_chat_driver()
    name = _SELECTED[1] if _SELECTED else '(NO CONNECTED DRIVER)'
    _set_text(_L.get('driver'), 'LIST ▼  ' + name[:16])
    _set_text(_L.get('dash_selected'), 'LIST ▼  ' + name[:33])
    if _CHAT_MODE == 'PUBLIC':
        recipient = 'GENERAL CHAT (NO @)'
    elif _CHAT_MODE == 'ALL':
        recipient = '@ALL DRIVERS'
    else:
        recipient = '@' + name[:23] if _SELECTED else '(NO DRIVER)'
    _set_text(_L.get('recipient'), recipient)
    for mode in ('PUBLIC', 'DRIVER', 'ALL'):
        button = _B.get('target_' + mode.lower())
        _set_text(button, ('> ' if _CHAT_MODE == mode else '') + mode)
        if button:
            color = _GREEN if mode == _CHAT_MODE else _BLUE
            try:
                ac.setBackgroundColor(button, color[0], color[1], color[2])
            except Exception:
                pass


def _move_driver(step):
    global _SELECTED
    _refresh_drivers()
    if not _DRIVERS:
        _status('No drivers connected', _YELLOW)
        return
    i = _DRIVERS.index(_SELECTED) if _SELECTED in _DRIVERS else 0
    _SELECTED = _DRIVERS[(i + step) % len(_DRIVERS)]
    _update_driver()
    if _CAM == 'DRIFT' and _bridge_alive():
        _camera('DRIFT')  # Re-target grabbed camera to the selected car.
    _status('Selected ' + _SELECTED[1][:30])


def _prev(*args):
    _move_driver(-1)


def _next(*args):
    _move_driver(1)


def _set_target(mode):
    def handler(*args):
        global _CHAT_MODE
        _CHAT_MODE = mode
        _update_driver()
        _status(('General chat selected (no @)' if mode == 'PUBLIC' else
                 ('Selected driver selected' if mode == 'DRIVER' else
                  '@ALL DRIVERS chat prefix selected')), _MUTED)
    return handler


def _send_message(text, empty_reason):
    global _LAST_SEND
    _refresh_drivers()
    if time.time() - _LAST_SEND < 1.5:
        _status('Wait 1.5 seconds between chat messages', _YELLOW)
        return False
    if _CHAT_MODE == 'PUBLIC':
        to = ''
    elif _CHAT_MODE == 'ALL':
        to = '@ALL DRIVERS'
    elif _SELECTED in _DRIVERS:
        to = '@' + _SELECTED[1]
    else:
        _status('Driver disconnected - message not sent', _YELLOW)
        return False
    text = _message_string(text)
    if not text:
        _status(empty_reason, _YELLOW)
        return False
    try:
        result = ac.sendChatMessage((to + ' | ' if to else '') + text)
        if result == -1:
            raise RuntimeError('chat returned -1')
        _LAST_SEND = time.time()
        _status('Chat sent: ' + (to or 'PUBLIC (no @)'), (.42, .92, .62))
        return True
    except Exception as exc:
        _log('chat failed: ' + str(exc))
        _status('Chat failed: multiplayer/chat unavailable', _YELLOW)
        return False


def _send(i):
    if 0 <= i < _MESSAGE_COUNT:
        _send_message(_CONFIG['messages'][i], 'Message %d is empty' % (i + 1))


def _send_custom(*args):
    try:
        text = ac.getText(_T['chat_custom'])
        if _send_message(text, 'Type a chat message first'):
            _set_text(_T['chat_custom'], '')
    except Exception as exc:
        _log('custom chat failed: ' + str(exc))
        _status('Custom chat error', _YELLOW)


def _send_cb(i):
    def handler(*args):
        _send(i)
    return handler


def _short(text, n):
    return text[:n-3] + '...' if len(text) > n else text


def _update_msg_buttons():
    for i in range(_MESSAGE_COUNT):
        _set_text(_B.get('msg%d' % i), '%d  %s' % (i+1, _short(_CONFIG['messages'][i], 21)))


def _chat_toggle(*args):
    """Show/hide independent TDJ Messages app without changing Race Control."""
    global _CHAT_VISIBLE, _CHAT_TOGGLE_SEQ
    _CHAT_VISIBLE = not _CHAT_VISIBLE
    _CHAT_TOGGLE_SEQ = max(_CHAT_TOGGLE_SEQ + 1, int(time.time() * 1000))
    try:
        path = os.path.join(_folder(), 'chat_visibility.txt')
        temp = path + '.tmp'
        with open(temp, 'w') as f:
            f.write('%d|%d\n' % (_CHAT_TOGGLE_SEQ, int(_CHAT_VISIBLE)))
        try: os.replace(temp, path)
        except AttributeError:
            if os.path.exists(path): os.remove(path)
            os.rename(temp, path)
        _status('Messages window ' + ('requested OPEN' if _CHAT_VISIBLE else 'requested HIDE'))
    except Exception as exc:
        _status('Cannot toggle messages: ' + str(exc)[:35], _YELLOW)
    _set_text(_B.get('dash_chat'), 'HIDE CHAT' if _CHAT_VISIBLE else 'OPEN CHAT')
    _set_text(_B.get('messages_toggle'), 'CHAT')


def _share_chat_driver():
    """Selection shared with TDJ Messages; a manual display name is not an online target."""
    try:
        path = os.path.join(_folder(), 'chat_selected.json')
        data = {'index': _SELECTED[0] if _SELECTED else -1,
                'name': _SELECTED[1] if _SELECTED else ''}
        _atomic_json(path, data)
    except Exception as exc:
        _log('chat selected driver sync: ' + str(exc))


def _command(action, value=''):
    """Optional local-only CSP companion bridge; file has one latest command."""
    global _BRIDGE_SEQ
    _BRIDGE_SEQ = max(_BRIDGE_SEQ + 1, int(time.time() * 1000))
    try:
        path = os.path.join(_folder(), 'bridge_command.txt')
        temp = path + '.tmp'
        text = '%d|%s|%s\n' % (_BRIDGE_SEQ, action, str(value))
        with open(temp, 'w') as stream:
            stream.write(text)
        try:
            os.replace(temp, path)
        except AttributeError:
            if os.path.exists(path):
                os.remove(path)
            os.rename(temp, path)
        return True
    except Exception as exc:
        _log('bridge command error: ' + str(exc))
        return False


def _bridge_alive():
    try:
        path = os.path.join(_folder(), 'bridge_heartbeat.txt')
        return time.time() - os.path.getmtime(path) < 6
    except Exception:
        return False


def _focus_car():
    if _SELECTED not in _DRIVERS:
        _status('No connected driver to focus', _YELLOW)
        return False
    try:
        result = ac.focusCar(_SELECTED[0])
        if result == -1:
            raise RuntimeError('AC rejected selected car')
        return True
    except Exception as exc:
        _log('focusCar failed: ' + str(exc))
        _status('Focus failed: select a connected driver', _YELLOW)
        return False



def _request_f5_orbit():
    """Send the same F5 key the judge currently presses manually.

    Python's setCameraMode(Car) can select a camera enum without activating
    the F5 view. The key is held across game update frames so AC can sample it.
    Assetto Corsa's embedded Python can lack ctypes: in that case re-use the
    existing Windows hotkey helper process, never shell out on every click.
    This is a *request* (can't prove the game's camera changed).
    """
    global _ORBIT_KEY_HELD, _ORBIT_RELEASE_AT
    if _ORBIT_KEY_HELD:
        _release_orbit_hotkey(force=True)
    if _REC is None:
        return False
    user32 = getattr(_REC, '_user32', None)
    if user32 is not None:
        try:
            if not _REC._focus_is_game():
                _log('F5 blocked: game is not foreground')
                return False
            # VK_F5 = 0x74. Release from acUpdate(), NOT within this callback.
            user32.keybd_event(0x74, 0, 0, 0)
            _ORBIT_KEY_HELD = True
            _ORBIT_RELEASE_AT = time.time() + 0.12
            return True
        except Exception as exc:
            _log('F5 Win32 injection failed: ' + str(exc))
            _release_orbit_hotkey(force=True)
    # PowerShell helper is already running for replay saving on Python 3.3
    # builds without _ctypes. Accept an 'orbit' request in the same pipe.
    helper = getattr(_REC, '_bridge', None)
    path = getattr(_REC, '_bridge_command_path', '')
    try:
        if helper is not None and helper.poll() is None and path:
            with open(path, 'a') as stream:
                stream.write(json.dumps({'cmd':'orbit', 'ts':time.time()}) + '\n')
            return True
    except Exception as exc:
        _log('F5 hotkey helper failed: ' + str(exc))
    return False


def _release_orbit_hotkey(force=False):
    global _ORBIT_KEY_HELD, _ORBIT_RELEASE_AT
    if not _ORBIT_KEY_HELD:
        return
    if force or time.time() >= _ORBIT_RELEASE_AT:
        try:
            if _REC and _REC._user32:
                _REC._user32.keybd_event(0x74, 0, 2, 0)
        except Exception as exc:
            _log('F5 key release failed: ' + str(exc))
        _ORBIT_KEY_HELD = False
        _ORBIT_RELEASE_AT = 0.0


def _camera(mode):
    """Focus selected driver then request a real CSP native camera switch.

    DRIFT is a chase camera, with custom motion coming from the CSP
    Chaser Camera implementation selected once in Content Manager.
    Camera ACK means API request accepted, NOT that the view is visible.
    """
    global _CAM, _CAM_PENDING, _MOUSE_LAST
    _MOUSE_LAST = None
    if mode not in ('DRIFT', 'CHASE', 'ORBIT', 'FREE', 'COCKPIT'):
        return
    _refresh_drivers()
    if _SELECTED not in _DRIVERS:
        _status('Select a connected driver first', _YELLOW)
        return
    index = _SELECTED[0]
    focused = _focus_car()
    if mode == 'ORBIT':
        # Release a grabbed DRIFT camera before switching to F5.
        if _bridge_alive():
            _command('release', '')
        # Native F5 is the only action confirmed by the judge to activate it.
        # Select the vehicle and request F5; never use a free-running orbit.
        try:
            if acsys is not None and hasattr(acsys, 'CM'):
                ac.setCameraMode(getattr(acsys.CM, 'Car'))
        except Exception as exc:
            _log('ORBIT camera-preselect: ' + str(exc))
        if _request_f5_orbit():
            _CAM = mode
            _CAM_PENDING = None
            _update_cam_buttons()
            _status('ORBIT requested: mouse rotate / wheel zoom', _YELLOW)
        else:
            _status('ORBIT needs F5: hotkey helper not running', _YELLOW)
        return
    # DRIFT is a grabbed, custom camera. Never pretend native CHASE is DRIFT.
    if mode == 'DRIFT' and not _bridge_alive():
        _status('DRIFT unavailable: enable TDJRaceBridge (CSP Lua)', _YELLOW)
        return
    if mode == 'DRIFT':
        _write_drift_params()
        _ensure_camera_mouse_helper()
    # Use CSP when it is active, rather than unreliable Python setCameraMode.
    if _bridge_alive() and _command('camera', '%s:%d' % (mode,index)):
        _CAM_PENDING = (_BRIDGE_SEQ, mode, time.time())
        _status('CSP requesting ' + mode + ' for ' + _SELECTED[1][:17], _YELLOW)
        return
    if mode == 'DRIFT':
        _status('DRIFT camera bridge request failed', _YELLOW)
        return
    # Fallback for installations without the CSP Lua helper.
    failure = ''
    try:
        if not focused:
            raise RuntimeError('Selected driver focus unavailable')
        if acsys is None or not hasattr(acsys, 'CM'):
            raise RuntimeError('acsys.CM unavailable')
        enum_name = {'CHASE':'Drivable',
                     'FREE':'Free','COCKPIT':'Cockpit'}[mode]
        result = ac.setCameraMode(getattr(acsys.CM,enum_name))
        if result == -1 or result is False:
            raise RuntimeError('AC rejected native camera request')
        _CAM = mode
        _CAM_PENDING = None
        _update_cam_buttons()
        _status(mode + ' requested | enable TDJRaceBridge for best control', _YELLOW)
        return
    except Exception as exc:
        failure = str(exc)
    _status('Camera unavailable: ' + failure[:39], _YELLOW)
    _log('camera request failed: ' + mode + ': ' + failure)


def _poll_camera_ack():
    global _CAM_PENDING, _CAM
    if not _CAM_PENDING:
        return
    seq, mode, requested = _CAM_PENDING
    try:
        path = os.path.join(_folder(), 'camera_ack.txt')
        with open(path, 'r') as stream:
            parts = stream.read().strip().split('|', 3)
        if len(parts) >= 3 and int(parts[0]) == seq:
            _CAM_PENDING = None
            if parts[1] == 'OK':
                _CAM = mode
                _update_cam_buttons()
                _status('CSP ' + mode + ' | ' + (parts[3] if len(parts)>3 else '')[:37], _YELLOW)
            else:
                _status('CSP CAMERA ERROR: ' + (parts[3] if len(parts)>3 else mode)[:37], _YELLOW)
    except (IOError, OSError, ValueError):
        pass
    if _CAM_PENDING and time.time() - requested > 4.0:
        _CAM_PENDING = None
        _status('CSP camera timed out | enable TDJRaceBridge', _YELLOW)


def _cam_cb(mode):
    def handler(*args):
        _camera(mode)
    return handler


def _update_cam_buttons():
    for name in ('DRIFT','CHASE','ORBIT','FREE','COCKPIT'):
        for b in (_B.get('cam_' + name), _B.get('dash_cam_' + name)):
            if b:
                rgb = (.36,.31,.13) if _CAM == name else _PANEL
                try: ac.setBackgroundColor(b, *rgb)
                except Exception: pass


def _drift_params_path():
    return os.path.join(_folder(), 'drift_camera_params.txt')


def _write_drift_params():
    """File watched by Lua bridge. No command queue race with camera switching."""
    try:
        d = float(_CONFIG.get('drift_distance', 5.5))
        p = float(_CONFIG.get('drift_pitch', 12))
        r = float(_CONFIG.get('drift_roll', 0))
        smooth = float(_CONFIG.get('drift_smoothness', 65))
        sens = float(_CONFIG.get('drift_sensitivity', 50))
        step = float(_CONFIG.get('drift_zoom_step', 50))
        yaw = float(_CONFIG.get('drift_yaw', 0))
        locked = 1 if _CONFIG.get('drift_lock') else 0
        mouse = 1 if _CONFIG.get('drift_mouse', True) else 0
        path = _drift_params_path()
        tmp = path + '.tmp'
        with open(tmp, 'w') as stream:
            stream.write('%.2f|%.1f|%.1f|%.0f|%.0f|%d|%d|%.0f|%.1f\n' % (d, p, r, smooth, sens, locked, mouse, step, yaw))
        try:
            os.replace(tmp, path)
        except AttributeError:
            if os.path.exists(path):
                os.remove(path)
            os.rename(tmp, path)
    except Exception as exc:
        _log('drift parameter write: ' + str(exc))


def _refresh_drift_labels():
    labels = (
        ('drift_distance', 'DISTANCE', 'm', 1),
        ('drift_pitch', 'HEIGHT / PITCH', u'°', 0),
        ('drift_roll', 'CAMERA ROLL', u'°', 0),
        ('drift_smoothness', 'FOLLOW SMOOTH', '%', 0),
        ('drift_sensitivity', 'MOUSE SENS', '%', 0),
        ('drift_zoom_step', 'WHEEL ZOOM', '%', 0))
    for name, title, unit, dp in labels:
        value = float(_CONFIG.get(name, 0))
        spec = ('%%.%df' % dp)
        _set_text(_L.get('param_' + name), '%s  |  %s%s' % (title, spec % value, unit))
    _set_text(_B.get('toggle_mouse'), 'MOUSE CONTROL: ' + ('ON' if _CONFIG.get('drift_mouse', True) else 'OFF'))
    _set_text(_B.get('toggle_lock'), 'ANGLE LOCK: ' + ('ON' if _CONFIG.get('drift_lock') else 'OFF'))


def _save_camera_config():
    try:
        _atomic_json(_settings_file(), _CONFIG)
        _write_drift_params()
        return True
    except Exception as exc:
        _log('camera settings persist failed: ' + str(exc))
        _status('Camera settings not saved: ' + str(exc)[:25], _YELLOW)
        return False


def _drift_adjust(key, change):
    def callback(*args):
        limits = {'drift_distance': (2.0, 15.0, 0.5),
                  'drift_pitch': (-15, 35, 2),
                  'drift_roll': (-25, 25, 2),
                  'drift_smoothness': (0, 100, 5),
                  'drift_sensitivity': (10, 100, 5),
                  'drift_zoom_step': (10, 100, 5)}
        lo, hi, step = limits[key]
        previous = float(_CONFIG.get(key, 0))
        _CONFIG[key] = max(lo, min(hi, round(previous + change * step, 2)))
        _refresh_drift_labels()
        _save_camera_config()
    return callback


def _camera_toggle(key):
    def callback(*args):
        _CONFIG[key] = not bool(_CONFIG.get(key, False))
        _refresh_drift_labels()
        _save_camera_config()
    return callback


def _camera_reset(*args):
    for key, val in (('drift_distance', 6.0), ('drift_pitch', 12.0),
                     ('drift_roll', 0.0), ('drift_yaw', 0.0),
                     ('drift_smoothness', 65.0),
                     ('drift_sensitivity', 50.0), ('drift_zoom_step', 50.0),
                     ('drift_mouse', True), ('drift_lock', False)):
        _CONFIG[key] = val
    _refresh_drift_labels()
    _save_camera_config()
    if _bridge_alive():
        _command('reset_drift', '')
    _status('Drift camera defaults restored', (.42, .92, .62))


def _camera_default(*args):
    # Store the current orbit position as a new starting angle, when the CSP
    # bridge has reported it. Never trust stale values from an old session.
    live = os.path.join(_folder(), 'drift_live_values.txt')
    try:
        if _bridge_alive() and time.time() - os.path.getmtime(live) <= 3.0:
            with open(live, 'r') as stream:
                fields = [float(x) for x in stream.read().strip().split('|')]
            if len(fields) == 3 and all(math.isfinite(v) for v in fields):
                _CONFIG['drift_distance'] = max(2., min(15., fields[0]))
                _CONFIG['drift_yaw'] = max(-180., min(180., fields[1]))
                _CONFIG['drift_pitch'] = max(-15., min(35., float(_CONFIG['drift_pitch']) + fields[2]))
    except Exception as exc:
        _log('live camera defaults ignored: ' + str(exc))
    if _save_camera_config():
        _status('DRIFT camera settings saved as default', (.42, .92, .62))
    _layout('dashboard')


def _mouse_source_label():
    # A fresh CSP/Lua status is more useful than assuming a key-bridge is up.
    try:
        path = os.path.join(_folder(), 'drift_mouse_status.txt')
        if time.time() - os.path.getmtime(path) < 4.0:
            with open(path, 'r') as stream:
                return stream.read().strip()[:45] or _MOUSE_SOURCE
    except Exception:
        pass
    return _MOUSE_SOURCE


def _camera_settings(*args):
    # Explicit direct settings page. The previous page placed this button
    # underneath a label hitbox on some AC builds and clicks were swallowed.
    _layout('camera_settings')
    _refresh_drift_labels()
    _set_text(_L.get('camera_page_help'), 'Adjust DRIFT / right-click drag in game. Settings work even without mouse.')
    _set_text(_L.get('camera_source'), 'Mouse input: ' + _mouse_source_label())


def _latest_verified_clip():
    """Prefer the recorder's last published clip; never open an unverified temp."""
    if not _REC:
        return ''
    try:
        marker_file = os.path.join(_REC._folder(), 'clip_markers.jsonl')
        with open(marker_file, 'r') as stream:
            tail = stream.readlines()[-64:]
        for line in reversed(tail):
            try:
                mark = json.loads(line)
                candidate = mark.get('clip', '')
                if (not candidate or not candidate.lower().endswith('.acreplay') or
                        not os.path.isfile(candidate) or os.path.getsize(candidate) < 1024):
                    continue
                if os.path.basename(os.path.dirname(candidate)).lower() == '_tdj_rawbackup':
                    continue
                return os.path.abspath(candidate)
            except (ValueError, TypeError, OSError, IOError):
                continue
    except (OSError, IOError):
        pass
    # For older installations with no markers, allow a stable CSP clip.
    # The cutter itself is the authoritative source when it has markers.
    try:
        matches = list(_REC._scan().values())
        matches = [entry for entry in matches if entry[1] > 1024 and
                   time.time() - entry[2] > 1.5 and
                   os.path.basename(os.path.dirname(entry[0])).lower() != '_tdj_rawbackup']
        if matches:
            return os.path.abspath(max(matches, key=lambda item: item[2])[0])
    except Exception as exc:
        _log('Quick replay clip lookup: ' + str(exc))
    return ''


def _open_quick_replay(*args):
    """Open an independent single-view renderer without touching live AC replay."""
    global _QUICK_PROC
    if _REC and _REC._state in ('RECORDING', 'SAVING'):
        _status('Finish SAVE before opening the clip', _YELLOW)
        return
    latest = _latest_verified_clip()
    if not latest:
        _status('No saved .acreplay found: use REC + STOP first', _YELLOW)
        return
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          'quick_viewer', 'TDJ_QuickReplay.ps1')
    if not os.path.isfile(script):
        _status('Quick viewer files missing: reinstall TDJ v2.3.2', _YELLOW)
        return
    driver = _SELECTED[1] if _SELECTED else ''
    index = int(_SELECTED[0]) if _SELECTED else -1
    data = {'token': str(time.time()), 'path': latest,
            'driver': driver, 'index': index}
    req = os.path.join(_folder(), 'quick_replay_request.json')
    try:
        _atomic_json(req, data)
        if _QUICK_PROC is None or _QUICK_PROC.poll() is not None:
            import subprocess
            args = ['powershell.exe', '-NoProfile', '-NonInteractive', '-STA',
                    '-ExecutionPolicy', 'Bypass', '-File', script,
                    '-RequestFile', req]
            _QUICK_PROC = subprocess.Popen(args, creationflags=0x08000000,
                                           close_fds=True)
        _status('OPEN CLIP requested: ' + os.path.basename(latest)[:40], _YELLOW)
    except Exception as exc:
        _log('Quick Replay launch: ' + repr(exc))
        _status('Quick Replay failed to start: see py_log.txt', _YELLOW)


def _game_replay(*args):
    global _CAM, _CAM_PENDING, _MOUSE_LAST
    if not _bridge_alive():
        _status('Game replay needs CSP Lua helper', _YELLOW)
        return
    # Releasing camera 0.35s BEFORE toggling replay prevents the held camera
    # from being drawn while AC is tearing down its current replay state.
    _release_orbit_hotkey(force=True)
    _MOUSE_LAST = None
    if _command('replay', ''):
        _CAM = 'CHASE'
        _CAM_PENDING = None
        _update_cam_buttons()
        _status('Releasing camera, then switching Replay. Reselect DRIFT/ORBIT after load.', _YELLOW)


def _update_prefix():
    if not _REC:
        return ''
    pieces = [_safe_string(_CONFIG.get('title', ''), 55),
              _safe_string(_CONFIG.get('round', ''), 55)]
    if _CONFIG.get('include_driver') and _SELECTED in _DRIVERS:
        pieces.append(_safe_string(_SELECTED[1], 35))
    name = ' - '.join(x for x in pieces if x)
    if not name:
        name = 'TDJ Replay'
    _REC._clip_prefix = _REC._clean_prefix(name)
    _REC._save_naming()
    return _REC._clip_prefix


def _start(*args):
    if not _REC:
        _status('Replay backend unavailable: ' + _REC_ERROR[:24], _YELLOW)
        return
    if _REC._state != 'READY':
        _status('Recording is busy', _YELLOW)
        return
    _update_prefix()
    if not _REC._begin():
        _status('CSP clip shortcut unavailable - recording NOT armed',_YELLOW)
        return
    _status('ROUND MARKED (CSP buffer) / ' + _REC._clip_prefix[:20], (1.0,.50,.50))


def _stop(*args, **kwargs):
    if not _REC:
        _status('Replay backend unavailable', _YELLOW)
        return
    if _REC._state != 'RECORDING':
        _status('Start recording before saving', _YELLOW)
        return
    triggered = _REC._end(from_hotkey=bool(kwargs.get('from_hotkey', False)))
    if triggered:
        _status('SAVING: checking for a new CSP replay file...', _YELLOW)
    else:
        _status('SAVE KEY FAILED: press Ctrl+Shift+S manually', _YELLOW)


def _load_backend():
    global _REC, _REC_ERROR
    try:
        import TDJReplayBackend as backend
        _REC = backend
        backend._load_naming()
        backend._preferences(force=True)
        backend._status_label = _L.get('record_status', 0)
        backend._timer_label = _L.get('timer', 0)
        backend._count_label = _L.get('count', 0)
        backend._init_keyboard()
        # This combined English-only UI must never inherit the older recorder's Arabic status.
        backend._race_control_english = True
        # Preserve single click/NumPad workflow; backend bridge invokes frontend actions.
        backend._handle_key = lambda act: _start() if act == 'Start1' else _stop(from_hotkey=True)
        backend._start_bridge()
        _log('recording backend loaded')
    except Exception as exc:
        _REC_ERROR = str(exc)
        _log('recording backend failed: ' + repr(exc))
        _status('Recorder offline; chat and cameras available', _YELLOW)


def _update_rec_state():
    if not _REC:
        return
    state = _REC._state
    elapsed = int(max(0, time.time() - _REC._start_time)) if state == 'RECORDING' else 0
    _set_text(_L.get('timer'), '%02d:%02d' % (elapsed // 60, elapsed % 60) if state == 'RECORDING' else '')
    _set_text(_L.get('count'), 'Saved: %d' % _REC._count)
    if state == 'RECORDING' and elapsed >= 50:
        _set_text(_L.get('record_status'), 'WARNING: CSP buffer is <= 60 s; round may be incomplete')
    if state == 'RECORDING':
        _set_text(_B.get('start'), '● MARKED')
        _set_text(_B.get('dash_rec'), 'RECORDING')
    else:
        _set_text(_B.get('start'), 'START REC')
        _set_text(_B.get('dash_rec'), 'REC')


def _telemetry():
    try:
        if _SELECTED not in _DRIVERS:
            raise ValueError('driver offline')
        index = _SELECTED[0]
        speed_key = acsys.CS.SpeedKMH if acsys else 'SpeedKMH'
        local_key = acsys.CS.LocalVelocity if acsys else 'LocalVelocity'
        speed = ac.getCarState(index, speed_key)
        if isinstance(speed, (list, tuple)):
            speed = speed[0]
        speed = float(speed)
        if not 0 <= speed < 900:
            raise ValueError('invalid speed')
        _set_text(_L.get('speed'), '%.0f km/h' % speed)
        _set_text(_L.get('dash_speed'), '%.0f km/h' % speed)
        try:
            lv = ac.getCarState(index, local_key)
            vx = float(lv[0])
            vz = float(lv[2])
            if not (-1e5 < vx < 1e5 and -1e5 < vz < 1e5):
                raise ValueError('invalid velocity')
            angle = math.degrees(math.atan2(vx, abs(vz))) if math.hypot(vx,vz) > 0.7 else 0.0
            _set_text(_L.get('angle'), '%+.0f°' % angle)
            _set_text(_L.get('dash_angle'), '%+.0f°' % angle)
        except Exception:
            _set_text(_L.get('angle'), '--°')
    except Exception:
        _set_text(_L.get('speed'), '-- km/h')
        _set_text(_L.get('angle'), '--°')


def _capture_msg_draft():
    # Keep edits on BOTH pages before saving; never discard edits on page change.
    if not _MSG_DRAFT:
        return
    for slot in range(5):
        index = _SETTINGS_MSG_PAGE * 5 + slot
        _MSG_DRAFT[index] = _message_string(ac.getText(_T['m%d' % slot]))


def _show_msg_edit_page():
    offset = _SETTINGS_MSG_PAGE * 5
    for slot in range(5):
        _set_text(_L.get('number%d' % slot), '%02d' % (offset + slot + 1))
        _set_text(_T.get('m%d' % slot), _MSG_DRAFT[offset + slot])
    _set_text(_B.get('msg_page_first'), ('> ' if not _SETTINGS_MSG_PAGE else '') + '01 - 05')
    _set_text(_B.get('msg_page_second'), ('> ' if _SETTINGS_MSG_PAGE else '') + '06 - 10')


def _set_msg_edit_page(page):
    def handler(*args):
        global _SETTINGS_MSG_PAGE
        if _MODE != 'settings' or _SETTINGS_MSG_PAGE == page:
            return
        _capture_msg_draft()
        _SETTINGS_MSG_PAGE = page
        _show_msg_edit_page()
    return handler


def _settings(*args):
    global _SETTINGS_MSG_PAGE, _MSG_DRAFT
    if _MODE in ('settings', 'camera_settings'):
        # Back to dashboard; no unsaved presets are applied.
        _layout('dashboard')
        return
    try:
        _MSG_DRAFT = list(_CONFIG['messages'])
        _SETTINGS_MSG_PAGE = 0
        _set_text(_T.get('title'), _CONFIG['title'])
        _set_text(_T.get('round'), _CONFIG['round'])
        _show_msg_edit_page()
    except Exception as exc:
        _log('open settings: ' + str(exc))
    _layout('settings')


def _save_settings(*args):
    fresh = dict(_CONFIG)
    try:
        _capture_msg_draft()
        fresh['title'] = _safe_string(ac.getText(_T['title']), 55)
        fresh['round'] = _safe_string(ac.getText(_T['round']), 55)
        fresh['messages'] = list(_MSG_DRAFT)
        _atomic_json(_settings_file(), fresh)
        _CONFIG.clear()
        _CONFIG.update(fresh)
        _update_msg_buttons()
        _update_prefix()
        _layout('dashboard')
        _status('10 chat presets saved', (.43,.92,.62))
    except Exception as exc:
        _log('save settings: ' + str(exc))
        _status('Settings save failed', _YELLOW)


def _driver_filename(*args):
    _CONFIG['include_driver'] = not _CONFIG['include_driver']
    _set_text(_B.get('include'), 'DRIVER IN NAME: ' + ('ON' if _CONFIG['include_driver'] else 'OFF'))


def _mini(*args):
    _layout('dashboard' if _MODE == 'mini' else 'mini')


def _preview_name():
    parts = [_safe_string(_CONFIG['title'], 55), _safe_string(_CONFIG['round'], 55)]
    if _CONFIG['include_driver'] and _SELECTED in _DRIVERS:
        parts.append(_SELECTED[1])
    base = ' - '.join(p for p in parts if p) or 'TDJ Replay'
    return _short(base, 39) + ' 1.acreplay'


# --- TDJ Championship Edition: lightweight organiser panel (CSP Lua network bridge) ---
def _ch_name(idx):
    for num, name in _DRIVERS:
        if num == idx:
            return name
    return 'NOT SET'


def _ch_display_name(which):
    # Manual name survives a driver disconnect; car/session IDs may not.
    name = _CH.get(which + 'Name', '').strip()
    return name or _ch_name(_CH[which])


def _ch_hex(value, byte_limit):
    import binascii
    raw = _message_string(value).encode('utf-8')[:byte_limit]
    raw = raw.decode('utf-8', 'ignore').encode('utf-8')
    return binascii.hexlify(raw).decode('ascii')


_CH_RESULT_CODES = {'': 0, 'LEAD': 1, 'CHASE': 2, 'OMT': 3,
                    'PASS': 4, 'FAIL': 5, 'SCORE': 6, 'ZERO': 7}


def _ch_load_names():
    # Persist display names only: never restore a stale car index or start light.
    try:
        with open(os.path.join(_folder(), 'championship_names.json'), 'r', encoding='utf-8') as f:
            payload = json.load(f)
        for which in ('lead', 'chase'):
            _CH[which + 'Name'] = _message_string(payload.get(which, ''))[:60]
    except Exception:
        pass


def _ch_save_names():
    try:
        _atomic_json(os.path.join(_folder(), 'championship_names.json'),
                     {'lead': _CH['leadName'], 'chase': _CH['chaseName']})
    except Exception as exc:
        _log('save championship roster: ' + repr(exc))


def _ch_chat_prepare(kind, message):
    """Queue a short server-chat backup for core championship state.

    Main CSP bridge is kept in place; drivers deduplicate via sequence IDs.
    Keeping each packet short avoids message truncation and does not require
    installing any extra server component.
    """
    global _CH_CHAT_ROSTER
    seq = _CH_SEQ % 1000000000
    op = {'S':1,'L':2,'M':3,'R':4,'C':5,'N':6}.get(kind, 1)
    mode = {'T':1,'S':2,'Q':3,'P':2}.get(_CH['mode'], 1)
    state = 'TDJC1|S|%d|%d|%d|%d|%d|%d|%d|%d' % (
        seq, op, mode, _CH['light'], _CH['score'], _CH['max'],
        1 if _CH['show_result'] else 0,
        _CH_RESULT_CODES.get(_CH['result'], 0))
    # Remove obsolete unsent lamp updates, including GO after cancellation.
    _CH_CHAT_QUEUE[:] = [p for p in _CH_CHAT_QUEUE if not
        (p.startswith('TDJC1|S|') and p.split('|')[3]=='2'
         and p.split('|')[5]!=str(_CH['light']))]
    _CH_CHAT_QUEUE.append(state)
    lead = _wire_lead()
    chase = _ch_display_name('chase') if _CH['mode']!='P' and (_CH['chaseName'] or _CH['chase'] >= 0) else ''
    names = (_ch_hex(lead, 40), _ch_hex(chase, 40))
    if names != _CH_CHAT_ROSTER or kind in ('S', 'N'):
        _CH_CHAT_ROSTER = names
        # At most 190 ASCII characters: under AC chat text length limits.
        _CH_CHAT_QUEUE.append('TDJC1|N|%d|%s|%s' % (seq, names[0], names[1]))
    if kind == 'M' and message:
        _CH_CHAT_QUEUE.append('TDJC1|A|%d|%s' % (seq, _ch_hex(message, 90)))
    # Never replay a large backlog if an offline client joins later.
    del _CH_CHAT_QUEUE[:-15]


def _ch_chat_pump():
    """Send no faster than every 350 ms, to match vanilla server limits."""
    global _CH_CHAT_NEXT, _CH_CHAT_ERRORS
    if not _CH_CHAT_QUEUE or time.monotonic() < _CH_CHAT_NEXT:
        return
    packet = _CH_CHAT_QUEUE.pop(0)
    _CH_CHAT_NEXT = time.monotonic() + 0.36
    try:
        result = ac.sendChatMessage(packet)
        if result == -1 or result is False:
            _CH_CHAT_ERRORS += 1
            if _CH_CHAT_ERRORS <= 3:
                _log('TDJ chat fallback unavailable; open an online session')
        else:
            _CH_CHAT_ERRORS = 0
    except Exception as exc:
        _CH_CHAT_ERRORS += 1
        if _CH_CHAT_ERRORS <= 3:
            _log('TDJ chat fallback error: ' + repr(exc))


def _ch_write(kind, message=''):
    """Atomic local command. Names are sent separately from the car slot IDs."""
    global _CH_SEQ
    _CH_SEQ = max(_CH_SEQ + 1, int(time.time() * 1000))
    if kind == 'R' and _CH['show_result']:
        message = _CH['result']
    training = _CH['mode']=='P'
    if training and kind=='N':
        kind, message='M','PRACTICE RUN  |  جولة تجريبية'
    data = _ch_hex(message, 96)
    lead_name = _ch_hex(_wire_lead(), 40)
    chase_name = _ch_hex(_ch_display_name('chase') if _CH['mode']!='P' and (_CH['chaseName'] or _CH['chase'] >= 0) else '', 40)
    values = (_CH_SEQ, kind, 'S' if training else _CH['mode'], _CH['lead'], -1 if training else _CH['chase'],
              _CH['light'], _CH['winner'], _CH['score'], _CH['max'],
              1 if _CH['show_result'] else 0, data, lead_name, chase_name,
              _CH_RESULT_CODES.get(_CH['result'], 0))
    if training: values += ('P',)
    raw = '|'.join(str(x) for x in values) + '\n'
    path = os.path.join(_folder(), 'champ_command.txt')
    try:
        temp = path + '.tmp'
        with open(temp, 'w', encoding='ascii') as f:
            f.write(raw)
        try:
            os.replace(temp, path)
        except AttributeError:
            if os.path.isfile(path):
                os.remove(path)
            os.rename(temp, path)
        _ch_refresh()
        _ch_chat_prepare(kind, message)
        return True
    except Exception as exc:
        _log('champ write: ' + repr(exc))
        _status('Championship event write FAILED', _RED)
        return False


def _ch_log(outcome):
    try:
        import datetime
        path = os.path.join(_folder(), 'championship_results.csv')
        create = not os.path.exists(path)
        with open(path, 'a', encoding='utf-8') as f:
            if create:
                f.write('timestamp,mode,lead,chase,result,score,max_score,published\n')
            # Double quotes are CSV escaped; names may include punctuation.
            def cell(v):
                return '"' + str(v).replace('"','""').replace('\r', ' ').replace('\n', ' ') + '"'
            row = [datetime.datetime.now().isoformat(), _CH['mode'], _ch_display_name('lead'),
                   _ch_display_name('chase'), outcome, _CH['score'], _CH['max'],
                   'YES' if _CH['show_result'] else 'NO']
            f.write(','.join(cell(v) for v in row) + '\n')
    except Exception as exc:
        _log('champ result log: ' + repr(exc))


def _ch_open(*args):
    _ch_refresh()
    _set_text(_T.get('ch_lead_manual'), _CH.get('leadName', ''))
    _set_text(_T.get('ch_chase_manual'), _CH.get('chaseName', ''))
    _layout('championship')


def _ch_back(*args):
    _layout('dashboard')


def _ch_select(step):
    def handler(*args):
        _move_driver(step)
        _ch_refresh()
    return handler


def _ch_clear_result():
    _CH['winner'] = -1
    _CH['result'] = ''
    _CH['show_result'] = False


def _ch_assign(which, expected=None):
    def handler(*args):
        _refresh_drivers()
        if not _SELECTED:
            _status('No connected driver. Type the name and press APPLY.', _YELLOW)
            return
        if expected is not None and expected != _SELECTED: return
        _CH[which] = _SELECTED[0]
        _CH[which + 'Name'] = _SELECTED[1]
        other = 'chase' if which == 'lead' else 'lead'
        if _CH[other] == _CH[which]:
            _CH[other] = -1
            _CH[other + 'Name'] = ''
            _set_text(_T.get('ch_' + other + '_manual'), '')
        _set_text(_T.get('ch_' + which + '_manual'), _CH[which + 'Name'])
        _ch_save_names()
        _dash_roster_sync()
        _ch_clear_result()
        _ch_write('N')
    return handler


def _ch_apply_name(which):
    def handler(*args):
        try:
            name = _message_string(ac.getText(_T['ch_' + which + '_manual'])).strip()
        except Exception:
            name = ''
        if not name:
            _status('Enter a driver name first', _YELLOW)
            return
        # Name can be an alias for a connected driver OR an offline driver.
        _CH[which + 'Name'] = name
        _set_text(_T.get('ch_' + which + '_manual'), name)
        _ch_save_names()
        _ch_clear_result()
        _ch_write('N')
        _status(which.upper() + ' name saved: ' + name[:25], _GREEN)
    return handler


def _ch_swap(*args):
    _CH['lead'], _CH['chase'] = _CH['chase'], _CH['lead']
    _CH['leadName'], _CH['chaseName'] = _CH['chaseName'], _CH['leadName']
    _set_text(_T.get('ch_lead_manual'), _CH['leadName'])
    _set_text(_T.get('ch_chase_manual'), _CH['chaseName'])
    _ch_save_names()
    _dash_roster_sync()
    _ch_clear_result()
    _ch_write('N')


def _ch_mode(mode):
    def handler(*args):
        _CH['mode'] = mode
        _ch_clear_result()
        _CH_AUTO['active'] = False
        _CH['light'] = 0
        _ch_write('N')
    return handler


def _ch_auto_tick(now):
    if not _CH_AUTO['active'] or now < _CH_AUTO['due']:
        return
    stage = _CH['light']
    if stage == 1 and now < _CH_AUTO['started'] + 1.0:
        _CH_AUTO['due'] = _CH_AUTO['started'] + 1.0
    elif stage in (1,2,3):
        stage += 1
        if stage == 4:
            _CH_AUTO['green_at'] = now
            _CH_AUTO['repeats'] = 0
        _CH_AUTO['due'] = now + (0.65 if stage==4 else 1.0)
    elif stage == 4:
        end = _CH_AUTO['green_at'] + 3.0
        if now >= end:
            stage = 0
            _CH_AUTO['active'] = False
        else:
            _CH_AUTO['repeats'] += 1
            _CH_AUTO['due'] = min(end,now+0.65) if _CH_AUTO['repeats'] < 2 else end
    else:
        _CH_AUTO['active'] = False
        return
    _CH['light'] = stage
    if not _ch_write('L'):
        _CH_AUTO['active'] = False
        _status('LIGHT WRITE FAILED - check drivers before restarting', _RED)


def _ch_start_sequence(*args):
    if _CH_AUTO['active']:
        return
    _CH_AUTO['started'] = time.monotonic()
    _CH_AUTO['due'] = _CH_AUTO['started'] + 0.45
    _CH['light'] = 1
    _CH_AUTO['active'] = bool(_ch_write('L'))
    if _CH_AUTO['active']:
        _status('START: RED 1 > RED 2 > RED 3 > GREEN (3s) > OFF', _GREEN)


def _ch_light(stage):
    def handler(*args):
        _CH_AUTO['active'] = False
        _CH['light'] = stage
        if _ch_write('L') and stage == 7:
            _status('RECALL: FALSE START / TECHNICAL ISSUE - RETURN TO START LINE', _RED)
    return handler


def _ch_score(key, delta):
    def handler(*args):
        if key == 'max':
            _CH['max'] = max(1, min(9999, _CH['max'] + delta))
            _CH['score'] = min(_CH['score'], _CH['max'])
        else:
            _CH['score'] = max(0, min(_CH['max'], _CH['score'] + delta))
        _set_text(_T.get('ch_'+key+'_input'), str(_CH[key]))
        if key == 'max':
            _set_text(_T.get('ch_score_input'), str(_CH['score']))
        _ch_refresh()
    return handler


def _ch_set_numeric(which):
    def handler(*args):
        try:
            value = int(ac.getText(_T['ch_' + which + '_input']).strip())
            if which == 'max':
                if not (1 <= value <= 9999):
                    raise ValueError('maximum must be 1..9999')
                _CH['max'] = value
                _CH['score'] = min(_CH['score'], value)
            else:
                if not (0 <= value <= _CH['max']):
                    raise ValueError('score is outside 0..MAX')
                _CH['score'] = value
            _set_text(_T['ch_'+which+'_input'], str(_CH[which]))
            _ch_refresh()
        except Exception:
            _status('Enter a valid %s value' % which.upper(), _YELLOW)
    return handler


def _ch_commit_score_fields():
    """Use the values visible in text fields, not stale values from SET SCORE.

    Marshals often enter a number and immediately click SCORE/PUBLISH. Ensure
    the shown and transmitted score match what they typed, even without pressing
    SET SCORE first. Invalid input never results in publishing stale zero.
    """
    try:
        maxvalue = int(ac.getText(_T['dash_max' if _MODE=='dashboard' else 'ch_max_input']).strip())
        scorevalue = int(ac.getText(_T['dash_score' if _MODE=='dashboard' else 'ch_score_input']).strip())
        if not 1 <= maxvalue <= 9999:
            raise ValueError('Max score must be 1..9999')
        if not 0 <= scorevalue <= maxvalue:
            raise ValueError('Score must be between 0 and max')
    except (ValueError, TypeError, KeyError) as exc:
        _status('Check QUALIFYING SCORE / MAX: ' + str(exc), _YELLOW)
        return False
    _CH['max'] = maxvalue
    _CH['score'] = scorevalue
    for key in ('max','score'):
        other = 'ch_'+key+'_input' if _MODE=='dashboard' else 'dash_'+key
        _set_text(_T.get(other),str(_CH[key]))
    _ch_refresh()
    return True


def _ch_set_result(outcome):
    def handler(*args):
        if _CH['mode']=='P':
            _status('PRACTICE - Results disabled', _YELLOW)
            return
        if outcome == 'SCORE' and not _ch_commit_score_fields():
            return
        _CH['result'] = outcome
        _CH['show_result'] = False
        if outcome == 'LEAD':
            _CH['winner'] = _CH['lead']
        elif outcome == 'CHASE':
            _CH['winner'] = _CH['chase']
        else:
            _CH['winner'] = -1
        _ch_log(outcome)  # local decision only; nothing transmitted
        _ch_refresh()
    return handler


def _ch_publish(*args):
    if _CH['mode']=='P':
        _status('PRACTICE - Results disabled', _YELLOW)
        return
    if _CH['mode'] == 'Q' and _CH['result'] in ('', 'SCORE'):
        if not _ch_commit_score_fields():
            return
        _CH['result'] = 'SCORE'
    if not _CH['result']:
        _status('Choose a result first', _YELLOW)
        return
    if _CH['result'] in ('LEAD','CHASE'):
        winner_role = 'lead' if _CH['result'] == 'LEAD' else 'chase'
        if not _CH.get(winner_role + 'Name') and _CH[winner_role] < 0:
            _status('Set the winner name first', _YELLOW)
            return
    _CH['show_result'] = True
    if _ch_write('R'):
        _ch_log(_CH['result'] + ' PUBLISHED')
        if _CH['result']=='SCORE':
            detail='SCORE QUEUED: %d / %d' % (_CH['score'],_CH['max'])
            if _CH['light'] in (5,7):
                _status(detail+' | RED/RECALL hides score until RESET', _YELLOW)
            else:
                _status(detail,_GREEN)
        else:
            _status('RESULT QUEUED: '+_CH['result'],_GREEN)
        _ch_refresh()
    else:
        _CH['show_result']=False
        _ch_refresh()
        _status('Publish failed. Check command file and retry.',_RED)


def _ch_hide_result(*args):
    _CH['show_result'] = False
    _ch_write('R')
    _ch_refresh()


def _ch_clear_message(*args):
    _set_text(_T.get('champ_message'), '')
    if _ch_write('C'):
        _status('Driver HUD announcement cleared', _GREEN)


def _ch_announce(*args):
    try:
        message = ac.getText(_T['champ_message']).strip()
    except Exception:
        message = ''
    if not message:
        _status('Enter a short announcement', _YELLOW)
        return
    if _ch_write('M', message):
        _status('Announcement sent to TDJ Driver', _GREEN)


def _ch_quick(text):
    def handler(*args):
        if _ch_write('M', text):
            _status('Announcement sent to TDJ Driver', _GREEN)
    return handler


def _ch_sync(*args):
    if _ch_write('S'):
        _status('Resent championship state', _GREEN)


def _ch_highlight_selected_result():
    """Mark only the selected result; this NEVER sends or publishes a decision.

    The regular dashboard and the advanced championship panel share _CH state.
    Reset happens naturally on a new run/driver because _ch_clear_result() empties
    _CH['result']. Hide/PUBLISH do not erase the selected choice.
    """
    selected = _CH['result']
    result_buttons = (
        ('ch_result_LEAD', 'LEAD', _BLUE),
        ('ch_result_CHASE', 'CHASE', _BLUE),
        ('ch_result_OMT', 'OMT', _BLUE),
        ('ch_result_PASS', 'PASS', _BLUE),
        ('ch_result_FAIL', 'FAIL', _BLUE),
        ('ch_result_SCORE', 'SCORE', _BLUE),
        ('ch_zero', 'ZERO', _RED),
        ('dash_res_lead', 'LEAD', _BLUE),
        ('dash_res_chase', 'CHASE', _BLUE),
        ('dash_omt', 'OMT', _BLUE),
        ('dash_pass', 'PASS', _GREEN),
        ('dash_fail', 'FAIL', _RED),
        ('dash_score_result', 'SCORE', _BLUE),
        ('dash_zero', 'ZERO', _RED),
    )
    for button_name, code, default_color in result_buttons:
        b = _B.get(button_name)
        if not b:
            continue
        active = selected == code
        color = _SELECTED_GOLD if active else default_color
        ink = _SELECTED_INK if active else _TEXT
        try:
            ac.setBackgroundColor(b, color[0], color[1], color[2])
            ac.setFontColor(b, ink[0], ink[1], ink[2], 1)
        except Exception:
            pass


def _ch_refresh():
    label='PUBLISH'
    if _CH['mode']=='P': label='PRACTICE - NO SCORE'
    elif _CH['mode']=='Q' and _CH['result'] in ('','SCORE'):
        label='PUBLISH SCORE'
        if _CH['show_result'] and _CH['light'] in (5,7): label='RED / RECALL ACTIVE'
    _set_text(_B.get('dash_publish'),label)
    _set_text(_L.get('ch_pick'), 'LIST ▼  ' + (_SELECTED[1][:18] if _SELECTED else 'NONE'))
    _set_text(_B.get('ch_result_LEAD'), (_ch_display_name('lead') if _ch_display_name('lead') != 'NOT SET' else 'LEAD')[:12])
    _set_text(_B.get('ch_result_CHASE'), (_ch_display_name('chase') if _ch_display_name('chase') != 'NOT SET' else 'CHASE')[:12])
    _set_text(_L.get('ch_mode'), 'MODE: ' + {'T':'TANDEM','S':'SOLO','Q':'QUALIFYING','P':'PRACTICE'}[_CH['mode']])
    _set_text(_L.get('ch_score'), '%d / %d' % (_CH['score'], _CH['max']))
    _set_text(_L.get('dash_score_view'), '%d / %d' % (_CH['score'], _CH['max']))
    _set_text(_B.get('dash_res_lead'), 'WIN: ' + _ch_display_name('lead')[:13])
    _set_text(_B.get('dash_res_chase'), 'WIN: ' + _ch_display_name('chase')[:13])
    _set_text(_L.get('ch_status'), ('SECRET RESULT: ' + (_CH['result'] or 'NOT SET') +
              ('  [PUBLISHED]' if _CH['show_result'] else '  [HIDDEN]')))
    _ch_highlight_selected_result()
    for mode, name in (('T','TANDEM'),('S','SOLO'),('Q','QUALIFY'),('P','PRACTICE')):
        _set_text(_B.get('ch_mode_'+mode), ('> ' if _CH['mode']==mode else '') + name)
        b = _B.get('dash_mode_'+mode)
        if b:
            col = _GREEN if _CH['mode'] == mode else _BLUE
            try: ac.setBackgroundColor(b, col[0], col[1], col[2])
            except Exception: pass
    try:
        path = os.path.join(_folder(), 'champ_ack.txt')
        if os.path.isfile(path):
            with open(path, 'r', encoding='utf-8') as f:
                ack = f.read().strip()
            if ack:
                _set_text(_L.get('ch_network'), 'NETWORK: ' + ack[-72:])
    except Exception:
        pass


def _ch_ui():
    _label('ch_heading', 'TDJ CHAMPIONSHIP CONTROL', 16, 12, 470, 28, 17, _TEXT, group='championship')
    _button('ch_back', 'BACK', 525, 12, 78, 30, _ch_back, _BLUE, group='championship')
    _label('ch_mode', 'MODE: TANDEM', 18, 57, 285, 20, 13, _YELLOW, group='championship')
    _button('ch_prev', '<', 313, 51, 30, 30, _ch_select(-1), _BLUE, group='championship')
    _L['ch_pick'] = _button('ch_pick','LIST ▼',349,52,210,25,_pick('',78,10),_BLUE,group='championship',size=10)
    _button('ch_next', '>', 565, 51, 30, 30, _ch_select(1), _BLUE, group='championship')
    for i, (mode,name) in enumerate((('T','TANDEM'),('S','SOLO'),('Q','QUALIFY'),('P','PRACTICE'))):
        _button('ch_mode_'+mode, name, 18+i*146, 83, 139, 34, _ch_mode(mode), _BLUE, group='championship')
    _label('ch_lead_caption', 'LEAD / SOLO DRIVER — SELECT OR TYPE NAME', 18, 132, 370, 18, 10, _MUTED, group='championship')
    nm = ac.addTextInput(_APP, '')
    _pos(nm, 18, 150); _size(nm, 205, 31); ac.setFontSize(nm, 13)
    _T['ch_lead_manual'] = nm; _PAGES['championship'].append(nm)
    _button('ch_lead_manual_save', 'APPLY', 229, 150, 69, 31, _ch_apply_name('lead'), _GREEN, group='championship', size=10)
    _button('ch_assign_lead', 'LIST ▼', 303, 150, 106, 31, _pick('lead',182), _BLUE, group='championship', size=10)
    _button('ch_swap', 'SWAP LEAD / CHASE', 418, 150, 176, 31, _ch_swap, _BLUE, group='championship', size=10)
    _label('ch_chase_caption', 'CHASE DRIVER — SELECT OR TYPE NAME', 18, 193, 370, 18, 10, _MUTED, group='championship')
    nm2 = ac.addTextInput(_APP, '')
    _pos(nm2, 18, 211); _size(nm2, 205, 31); ac.setFontSize(nm2, 13)
    _T['ch_chase_manual'] = nm2; _PAGES['championship'].append(nm2)
    _button('ch_chase_manual_save', 'APPLY', 229, 211, 69, 31, _ch_apply_name('chase'), _GREEN, group='championship', size=10)
    _button('ch_assign_chase', 'LIST ▼', 303, 211, 106, 31, _pick('chase',243), _BLUE, group='championship', size=10)
    _button('ch_sync', 'SYNC TO DRIVERS', 418, 211, 176, 31, _ch_sync, _BLUE, group='championship', size=10)
    _label('ch_light_h', 'START SIGNAL', 18, 258, 200, 18, 11, _YELLOW, group='championship')
    _button('ch_start_auto', 'START', 18, 281, 92, 34,
            _ch_start_sequence, _GREEN, group='championship', size=11)
    for i,(name,stage,col) in enumerate((('RED',5,_RED),('YELLOW',6,_YELLOW),('GREEN',4,_GREEN),('RECALL',7,_RED),('RESET',0,_BLUE))):
        _button('ch_light_'+name, name, 115+i*97, 281, 92, 34,
                _ch_light(stage), col, group='championship', size=10)
    _label('ch_message_title', 'ANNOUNCE (Arabic / English - 96 UTF-8 bytes max)', 18, 323, 440, 18, 10, _MUTED, group='championship')
    msg=ac.addTextInput(_APP, '')
    _pos(msg, 18, 345); _size(msg, 456, 31); ac.setFontSize(msg, 12)
    _T['champ_message']=msg; _PAGES['championship'].append(msg)
    _button('ch_send_message', 'SEND', 484, 345, 108, 31, _ch_announce, _GREEN, group='championship')
    _button('ch_quick_wait', 'WAIT FOR GREEN', 18, 380, 140, 30, _ch_quick('WAIT FOR GREEN'), _BLUE, group='championship', size=10)
    _button('ch_quick_start', 'START LINE', 165, 380, 140, 30, _ch_quick('DRIVERS TO START LINE'), _BLUE, group='championship', size=10)
    _button('ch_quick_review', 'UNDER REVIEW', 312, 380, 140, 30, _ch_quick('UNDER REVIEW'), _BLUE, group='championship', size=10)
    _button('ch_clear_message', 'CLEAR MSG', 459, 380, 135, 30, _ch_clear_message, _RED, group='championship', size=10)
    _label('ch_score_caption', 'QUALIFYING - PRIVATE UNTIL PUBLISHED', 18, 420, 370, 18, 10, _MUTED, group='championship')
    _label('ch_score', '0 / 100', 395, 417, 193, 22, 15, _YELLOW, group='championship')
    sc=ac.addTextInput(_APP, ''); _pos(sc, 18, 442); _size(sc, 74, 31)
    _set_text(sc, str(_CH['score'])); _T['ch_score_input']=sc; _PAGES['championship'].append(sc)
    _button('ch_setscore', 'SET SCORE', 99, 442, 90, 31, _ch_set_numeric('score'), _BLUE, group='championship', size=9)
    mx=ac.addTextInput(_APP, ''); _pos(mx, 200, 442); _size(mx, 74, 31)
    _set_text(mx, str(_CH['max'])); _T['ch_max_input']=mx; _PAGES['championship'].append(mx)
    _button('ch_setmax', 'SET MAX', 281, 442, 87, 31, _ch_set_numeric('max'), _BLUE, group='championship', size=9)
    _button('ch_score_dec', '-5', 377, 442, 46, 31, _ch_score('score',-5), _BLUE, group='championship')
    _button('ch_score_inc', '+5', 431, 442, 46, 31, _ch_score('score',5), _BLUE, group='championship')
    _button('ch_zero', 'ZERO', 486, 442, 108, 31, _ch_set_result('ZERO'), _RED, group='championship')
    for i,(label,code) in enumerate((('LEAD','LEAD'),('CHASE','CHASE'),('ONE MORE','OMT'),('PASS','PASS'),('FAIL','FAIL'),('SCORE','SCORE'))):
        _button('ch_result_'+code,label,18+i*97,487,92,29,_ch_set_result(code),_BLUE,group='championship',size=9)
    _label('ch_status', 'SECRET RESULT: NOT SET [HIDDEN]', 18, 522, 399, 18, 10, _MUTED, group='championship')
    _button('ch_publish', 'PUBLISH', 420, 522, 88, 33, _ch_publish, _GREEN, group='championship',size=10)
    _button('ch_hide', 'HIDE', 511, 522, 81, 33, _ch_hide_result, _RED, group='championship',size=10)
    _label('ch_network', 'NETWORK: check TDJ Champ Bridge', 18, 560, 576, 20, 10, _MUTED, group='championship')
    _ch_refresh()


# --- v2.5.2 organizer dashboard. Legacy CHAMP and camera pages remain usable. ---
def _dash_input(name, text, x, y, w):
    ctrl = ac.addTextInput(_APP, '')
    _pos(ctrl, x, y); _size(ctrl, w, 28); ac.setFontSize(ctrl, 12)
    _set_text(ctrl, text)
    _T[name] = ctrl
    _PAGES['dashboard'].append(ctrl)
    return ctrl


def _dash_section(text, y):
    _label('dash_section_' + str(y), text, 13, y, 425, 19, 11, _YELLOW, group='dashboard')


def _dash_roster_sync():
    for k in ('lead','chase'):
        _set_text(_T.get('dash_' + k), _CH.get(k+'Name', ''))
    _set_text(_L.get('dash_winner_lead'), 'WIN: ' + (_ch_display_name('lead') or 'LEAD')[:14])
    _set_text(_L.get('dash_winner_chase'), 'WIN: ' + (_ch_display_name('chase') or 'CHASE')[:14])


def _dash_apply(which):
    def cb(*a):
        _set_text(_T.get('ch_' + which + '_manual'), ac.getText(_T['dash_' + which]))
        _ch_apply_name(which)()
        _dash_roster_sync()
    return cb


def _dash_assign(which):
    def cb(*a):
        _ch_assign(which)()
        _dash_roster_sync()
    return cb


def _dash_mode(mode):
    def cb(*a):
        _ch_mode(mode)()
        _ch_refresh()
    return cb


def _dash_sync_score_fields():
    for name in ('score', 'max'):
        _set_text(_T.get('ch_'+name+'_input'), ac.getText(_T['dash_'+name]))


def _dash_publish(*args):
    _ch_publish()


def _dash_result(code):
    def cb(*a):
        _ch_set_result(code)()
    return cb


def _dash_classic(*args):
    _layout('main')


def _dash_ui():
    """Single narrow race-control strip, matching the user-approved mockup."""
    _label('dash_title', 'TDJ  ORGANIZER', 49, 9, 247, 24, 18, _TEXT, group='dashboard')
    _button('dash_chat', 'HIDE CHAT', 303, 8, 137, 30, _chat_toggle, _GREEN, group='dashboard', size=10)
    _label('dash_sub', 'RACE CONTROL  |  CHAMPIONSHIP R01', 16, 39, 417, 19, 10, _MUTED, group='dashboard')
    _dash_section('ROUND MODE', 62)
    for i, (code, text) in enumerate((('T','TANDEM'),('S','SOLO'),('Q','QUALIFYING'),('P','PRACTICE'))):
        _button('dash_mode_'+code, text, 13+i*109, 83, 103, 30,
                _dash_mode(code), _BLUE, group='dashboard', size=11)
    _dash_section('DRIVERS  (CONNECTED OR MANUAL NAME)', 119)
    _button('dash_prev', '<', 13, 140, 34, 25, _prev, _PANEL, group='dashboard', size=13)
    _L['dash_selected'] = _button('dash_selected','LIST ▼',52,140,347,25,_pick('',166,10),_BLUE,group='dashboard',size=10)
    _button('dash_next', '>', 405, 140, 35, 25, _next, _PANEL, group='dashboard', size=13)
    _label('dash_lead_lbl', 'LEAD', 14, 173, 65, 20, 11, _YELLOW, group='dashboard')
    _dash_input('dash_lead', _CH['leadName'], 81, 170, 231)
    _button('dash_apply_lead', 'APPLY', 315, 170, 61, 29, _dash_apply('lead'), _GREEN, group='dashboard', size=10)
    _button('dash_assign_lead', 'LIST ▼', 382, 170, 57, 29, _pick('lead',200), _BLUE, group='dashboard', size=10)
    _label('dash_chase_lbl', 'CHASE', 14, 207, 65, 20, 11, _YELLOW, group='dashboard')
    _dash_input('dash_chase', _CH['chaseName'], 81, 204, 231)
    _button('dash_apply_chase', 'APPLY', 315, 204, 61, 29, _dash_apply('chase'), _GREEN, group='dashboard', size=10)
    _button('dash_assign_chase', 'LIST ▼', 382, 204, 57, 29, _pick('chase',234), _BLUE, group='dashboard', size=10)
    _dash_section('START CONTROL', 240)
    for i, (name, label, cb, color) in enumerate((
        ('start','START',_ch_start_sequence,_GREEN),
        ('recall','RECALL',_ch_light(7),_RED),
        ('reset','RESET',_ch_light(0),_BLUE))):
        _button('dash_'+name,label,13+i*145,262,140,31,cb,color,group='dashboard',size=12)
    for i, (name, stage, color) in enumerate((('RED',5,_RED),('YELLOW',6,_YELLOW),('GREEN',4,_GREEN))):
        _button('dash_light_'+name,name,13+i*145,297,140,28,_ch_light(stage),color,group='dashboard',size=11)
    _dash_section('RESULTS  (PRIVATE UNTIL PUBLISH)', 333)
    _button('dash_res_lead', 'LEAD WIN', 13, 355, 139, 29, _dash_result('LEAD'), _BLUE, group='dashboard', size=10)
    _button('dash_res_chase', 'CHASE WIN', 158, 355, 139, 29, _dash_result('CHASE'), _BLUE, group='dashboard', size=10)
    _button('dash_omt', 'ONE MORE', 302, 355, 138, 29, _dash_result('OMT'), _BLUE, group='dashboard', size=10)
    _button('dash_pass', 'SOLO PASS', 13, 389, 210, 28, _dash_result('PASS'), _GREEN, group='dashboard', size=10)
    _button('dash_fail', 'SOLO FAIL', 230, 389, 210, 28, _dash_result('FAIL'), _RED, group='dashboard', size=10)
    _label('dash_score_lbl', 'SCORE', 15, 425, 53, 19, 10, _MUTED, group='dashboard')
    _dash_input('dash_score', str(_CH['score']), 67, 420, 62)
    _label('dash_max_lbl', 'MAX', 136, 425, 44, 19, 10, _MUTED, group='dashboard')
    _dash_input('dash_max', str(_CH['max']), 179, 420, 66)
    _button('dash_score_result', 'SET SCORE', 252, 420, 98, 28, _dash_result('SCORE'), _BLUE, group='dashboard', size=10)
    _button('dash_zero', 'ZERO', 357, 420, 83, 28, _dash_result('ZERO'), _RED, group='dashboard', size=10)
    _label('dash_score_view', '0 / 100', 14, 451, 113, 21, 13, _YELLOW, group='dashboard')
    _button('dash_publish', 'PUBLISH', 133, 453, 152, 30, _dash_publish, _GREEN, group='dashboard', size=11)
    _button('dash_hide', 'HIDE', 292, 453, 148, 30, _ch_hide_result, _RED, group='dashboard', size=11)
    _dash_section('CAMERAS', 490)
    for i, mode in enumerate(('DRIFT','CHASE','ORBIT','FREE','COCKPIT')):
        _button('dash_cam_'+mode,mode,13+i*86,513,82,29,_cam_cb(mode),_PANEL,group='dashboard',size=10)
    _label('dash_camera_label', 'Selected driver:', 14, 551, 104, 19, 10, _MUTED, group='dashboard')
    _label('dash_angle', '+0°', 122, 551, 65, 21, 14, _GREEN, group='dashboard')
    _label('dash_speed', '0 km/h', 194, 551, 100, 20, 13, _TEXT, group='dashboard')
    _button('dash_cam_cfg', 'CAMERA SETTINGS', 295, 548, 145, 29, _camera_settings, _BLUE, group='dashboard', size=10)
    _dash_section('REPLAY & RECORDING', 584)
    _button('dash_rec','REC',13,607,102,32,_start,_RED,group='dashboard',size=11)
    _button('dash_stop','STOP',121,607,102,32,_stop,_PANEL,group='dashboard',size=11)
    _button('dash_game_replay','GAME REPLAY',229,607,99,32,_game_replay,_BLUE,group='dashboard',size=9)
    _button('dash_quick','QUICK VIEW',335,607,105,32,_open_quick_replay,_GREEN,group='dashboard',size=9)
    _label('dash_replay_tip', 'REC / STOP = save clip   |   QUICK VIEW = external replay', 15,646,424,18,9,_MUTED,group='dashboard')
    _dash_section('UTILITIES', 670)
    _button('dash_sync', 'SYNC TO DRIVERS',13,693,165,32,_ch_sync,_BLUE,group='dashboard',size=10)
    _button('dash_swap', 'SWAP LEAD / CHASE',184,693,145,32,_ch_swap,_BLUE,group='dashboard',size=10)
    _button('dash_classic', 'CLASSIC',335,693,105,32,_dash_classic,_PANEL,group='dashboard',size=10)
    _button('dash_advanced','ADVANCED RESULTS',13,733,133,29,_ch_open,_BLUE,group='dashboard',size=9)
    _button('dash_settings','SETTINGS',152,733,127,29,_settings,_PANEL,group='dashboard',size=10)
    _button('dash_refresh','REFRESH DRIVERS',285,733,155,29,_refresh_drivers,_PANEL,group='dashboard',size=9)
    _label('dash_status', 'Ready', 13,771,426,25,10,_MUTED,group='dashboard')
    _dash_roster_sync()


def _layout(mode=None):
    if _pick_open: _pick_close()
    global _MODE
    if mode:
        _MODE = mode
    width = 814 if (_MODE == 'main' and _SHOW_MESSAGES) else 445
    height = 393 if (_MODE == 'main' and _SHOW_MESSAGES) else 253
    if _MODE == 'dashboard':
        width, height = 458, 808
    elif _MODE == 'mini':
        width, height = 445, 51
    elif _MODE == 'settings':
        width, height = 468, 540
    elif _MODE == 'camera_settings':
        width, height = 468, 540
    elif _MODE == 'championship':
        width, height = 620, 595
    _size(_APP, width, height)
    _visible(_PAGES['dashboard'], _MODE == 'dashboard')
    _visible(_PAGES['main'], _MODE == 'main')
    # Messages are now an independent TDJMessages app, never embedded here.
    _visible(_PAGES['messages'], False)
    _visible(_PAGES['settings'], _MODE == 'settings')
    _visible(_PAGES['camera_settings'], _MODE == 'camera_settings')
    _visible(_PAGES['championship'], _MODE == 'championship')
    _visible([_L.get('minitext')], _MODE == 'mini')
    # Show the original TDJ logo on the new Organizer dashboard as well.
    # The classic title remains hidden there because dash_title supplies its own heading.
    _visible([_L.get('logo')], _MODE in ('dashboard','main','mini','settings','camera_settings'))
    _visible([_L.get('title')], _MODE in ('main','mini','settings','camera_settings'))
    _visible([_B.get('top_settings'), _B.get('top_mini')], _MODE in ('main','mini','settings','camera_settings'))
    _set_text(_B.get('top_settings'), 'BACK' if _MODE in ('settings','camera_settings') else 'SETTINGS')
    _set_text(_B.get('top_mini'), 'SHOW' if _MODE == 'mini' else 'MIN')
    _set_text(_B.get('messages_toggle'), 'CHAT')
    _visible([_B.get('messages_toggle')], _MODE == 'main')
    # Put SHOW/HIDE UNDER SYNC in both widths. Previous hidden-layout x=264,y=8
    # overlapped CAM (x=266..311,y=8..39), so SHOW wrongly opened camera settings.
    # Keep it away from the speed readout and the camera buttons at y=143.
    _pos(_B['messages_toggle'], 324, 101)
    if 'ch_open' in _B:
        _pos(_B['ch_open'], 378 if width == 814 else 13, 8 if width == 814 else 255)
        _size(_B['ch_open'], 118, 31)
    if _MODE == 'main' and width == 445:
        _size(_APP, 445, 292)
    _size(_B['messages_toggle'], 105, 30)
    # Built-in title and icon compete for 30 px in the top-left corner.
    # Draw our own visible cone/checkered-flag logo once; keep app icon in taskbar.
    try:
        ac.setTitle(_APP, '')
        ac.setTitlePosition(_APP, -9000, -9000)
        ac.setIconPosition(_APP, -9000, -9000)
    except Exception:
        pass
    # The full panel's settings are right-aligned; narrow panel keeps them reachable.
    positions = (684, 763) if width == 814 else ((494, 573) if _MODE == 'championship' else (315, 394))
    for key, x, w in (('top_settings',positions[0],75),('top_mini',positions[1],43)):
        if key in _B:
            _pos(_B[key], x, 8)
            _size(_B[key], w, 31)
    _set_text(_B.get('include'), 'DRIVER IN NAME: ' + ('ON' if _CONFIG.get('include_driver') else 'OFF'))
    _set_text(_L.get('preview'), 'Example: ' + _preview_name())
    if _MODE == 'main':
        _pos(_L['status'], 12, 374 if _SHOW_MESSAGES else 238)
        _size(_L['status'], 790 if _SHOW_MESSAGES else 420, 18)
    _refresh_drift_labels()
    if _MODE == 'camera_settings':
        _set_text(_L.get('camera_source'), 'Mouse input: ' + _mouse_source_label())


def _render_ui():
    global _APP
    _APP = ac.newApp('TDJRaceControl')
    ac.setTitle(_APP, '')
    _size(_APP, 814, 253)
    try:
        ac.setBackgroundColor(_APP, .043, .058, .078)
        ac.setBackgroundOpacity(_APP, .96)
        ac.setTitlePosition(_APP, -9000, -9000)
        ac.setIconPosition(_APP, -9000, -9000)
    except Exception:
        pass
    logo = ac.addLabel(_APP, '')
    _L['logo'] = logo
    _pos(logo, 11, 8)
    _size(logo, 35, 34)
    try:
        ac.drawBorder(logo, 0)
        ac.setBackgroundTexture(logo, 'apps/python/TDJRaceControl/assets/header.png')
    except Exception as exc:
        _log('icon render: ' + str(exc))
    _label('title', 'TDJ RACE CONTROL', 52, 12, 209, 27, 16, _TEXT, group=None)
    _button('ch_open', 'CHAMP', 378, 8, 118, 31, _ch_open, _GREEN, group='main', size=10)
    _button('cam_settings_quick', 'CAM', 266, 8, 45, 31, _camera_settings, group='main', size=10)
    _button('open_clip', 'OPEN CLIP', 518, 8, 141, 31, _open_quick_replay, _GREEN, size=11)
    _button('top_settings', 'SETTINGS', 684, 8, 75, 31, _settings, group=None, size=10)
    _button('top_mini', 'MIN', 763, 8, 43, 31, _mini, group=None, size=11)
    _label('minitext', 'JUDGE PANEL  |  EXPAND', 50, 15, 240, 20, 10, _MUTED, group=None)
    # Always-visible left control block, width 438 pixels.
    _label('driver_caption', 'DRIVER', 13, 51, 62, 18, 10, _MUTED)
    _button('prev', '<', 72, 47, 30, 31, _prev, size=12)
    _L['driver'] = _button('driver','LIST ▼',111,50,178,25,_pick('',76,5),_BLUE,group='main',size=10)
    _button('next', '>', 289, 47, 30, 31, _next, size=12)
    _button('refresh', 'SYNC', 324, 47, 105, 31, _refresh_drivers, size=11)
    _label('angle_caption', 'DRIFT ANGLE', 18, 86, 182, 18, 10, _MUTED)
    _label('speed_caption', 'SPEED', 211, 86, 108, 18, 10, _MUTED)
    _label('angle', '--°', 21, 103, 174, 34, 25, (.46, .91, .72))
    _label('speed', '-- km/h', 211, 103, 110, 34, 19, _TEXT)
    for i, name in enumerate(('DRIFT', 'CHASE', 'ORBIT', 'FREE', 'COCKPIT')):
        _button('cam_' + name, name, 12 + 86 * i, 143, 82, 32, _cam_cb(name), size=10)
    _button('start', 'REC', 13, 183, 112, 37, _start, _GREEN, size=15)
    _button('stop', 'STOP', 131, 183, 111, 37, _stop, _RED, size=15)
    _button('replay', 'REPLAY', 248, 183, 106, 37, _game_replay, _BLUE, size=13)
    _label('timer', '', 359, 188, 71, 24, 12, _YELLOW)
    _label('count', 'Saved: 0', 15, 223, 93, 16, 10, _MUTED)
    _label('record_status', 'READY / REPLAY BUFFER', 110, 223, 324, 16, 10, _YELLOW)
    _label('status', 'Ready', 12, 238, 420, 13, 10, _MUTED)
    _button('messages_toggle', 'HIDE', 324, 101, 105, 30, _chat_toggle, group=None, size=10)
    # Right section: completely hidden on HIDE, reducing app width from 814 to 445.
    _button('target_public', 'PUBLIC', 460, 48, 94, 30, _set_target('PUBLIC'), _GREEN, group='messages', size=10)
    _button('target_driver', 'DRIVER', 558, 48, 94, 30, _set_target('DRIVER'), _BLUE, group='messages', size=10)
    _button('target_all', 'ALL', 656, 48, 73, 30, _set_target('ALL'), _BLUE, group='messages', size=10)
    _button('edit_msgs', 'EDIT', 737, 48, 65, 30, _settings, _PANEL, group='messages', size=10)
    _label('recipient', 'GENERAL CHAT (NO @)', 463, 80, 335, 20, 11, _YELLOW, group='messages')
    for i in range(_MESSAGE_COUNT):
        x = 460 + (i % 2) * 174
        y = 103 + (i // 2) * 42
        _button('msg%d' % i, '', x, y, 166, 36, _send_cb(i), _BLUE, group='messages', size=10)
    _label('chat_help', 'PUBLIC = everyone sees chat, without @ALL', 14, 273, 411, 23, 10, _MUTED, group='messages')
    _label('chat_help2', 'DRIVER = @name   |   ALL = @ALL label', 14, 296, 411, 23, 10, _MUTED, group='messages')
    _label('custom_chat_label', 'TYPE A MESSAGE (PUBLIC IS VISIBLE TO EVERYONE)', 460, 311, 341, 17, 9, _MUTED, group='messages')
    _chat_input()
    _button('custom_send', 'SEND', 710, 324, 92, 31, _send_custom, _GREEN, group='messages', size=11)
    # Recording/championship settings tab (separate from camera settings).
    _button('camera_tab', 'DRIFT CAMERA  >', 16, 47, 218, 33, _camera_settings, group='settings', size=11)
    _label('st_head', 'REPLAY / MARSHAL', 251, 54, 196, 22, 13, _YELLOW, group='settings')
    _label('st_title', 'CHAMPIONSHIP TITLE', 15, 82, 370, 17, 10, _MUTED, group='settings')
    _input('title', _CONFIG.get('title',''), 15, 101, 435, 28)
    _label('st_round', 'ROUND / SESSION NAME', 15, 139, 380, 18, 10, _MUTED, group='settings')
    _input('round', _CONFIG.get('round',''), 15, 157, 435, 28)
    _button('include', 'DRIVER IN NAME: OFF', 15, 193, 190, 28, _driver_filename, group='settings', size=10)
    _label('preview', '', 16, 225, 435, 20, 10, _MUTED, group='settings')
    _label('st_msg_head', '10 MARSHAL QUICK MESSAGES', 15, 251, 225, 19, 12, _YELLOW, group='settings')
    _button('msg_page_first', '> 01 - 05', 242, 247, 99, 28, _set_msg_edit_page(0), _BLUE, group='settings', size=10)
    _button('msg_page_second', '06 - 10', 347, 247, 103, 28, _set_msg_edit_page(1), _BLUE, group='settings', size=10)
    for i in range(5):
        _label('number%d' % i, '%02d' % (i+1), 15, 283+i*35, 28, 25, 10, _YELLOW, group='settings')
        _input('m%d' % i, _CONFIG['messages'][i], 44, 280+i*35, 407, 29)
    _label('msg_save_hint', 'SAVE stores all 10 messages on both pages.', 16, 462, 432, 19, 10, _MUTED, group='settings')
    _button('save_settings', 'SAVE', 15, 492, 211, 34, _save_settings, _GREEN, group='settings')
    _button('cancel_settings', 'CANCEL', 237, 492, 212, 34, _settings, group='settings')
    # Independent tuning pane (keeps all camera sliders/controls off main screen).
    _label('camera_head', 'DRIFT CHASE CAMERA', 15, 50, 272, 24, 15, _YELLOW, group='camera_settings')
    _button('general_tab', '< REPLAY / MESSAGES', 290, 48, 160, 31, _settings, group='camera_settings', size=9)
    _label('mouse_help', 'RMB DRAG: rotate  |  WHEEL: zoom if supported', 16, 80, 431, 22, 10, _MUTED, group='camera_settings')
    _label('camera_source', 'Mouse input: checking...', 16, 476, 430, 18, 10, _YELLOW, group='camera_settings')
    _label('camera_page_help', 'Manual +/- settings work even if mouse input is blocked.', 16, 499, 434, 20, 10, _MUTED, group='camera_settings')
    fields = ('drift_distance','drift_pitch','drift_roll','drift_smoothness','drift_sensitivity','drift_zoom_step')
    for i, key in enumerate(fields):
        y = 112 + i * 46
        _label('param_' + key, '', 16, y, 274, 26, 11, _TEXT, group='camera_settings')
        _button('minus_' + key, '-', 315, y, 54, 30, _drift_adjust(key, -1), _BLUE, group='camera_settings', size=14)
        _button('plus_' + key, '+', 380, y, 54, 30, _drift_adjust(key, 1), _BLUE, group='camera_settings', size=14)
    _button('toggle_mouse', '', 16, 395, 209, 31, _camera_toggle('drift_mouse'), group='camera_settings', size=10)
    _button('toggle_lock', '', 235, 395, 207, 31, _camera_toggle('drift_lock'), group='camera_settings', size=10)
    _button('reset_camera', 'RESET DEFAULTS', 16, 440, 205, 34, _camera_reset, _RED, group='camera_settings')
    _button('save_camera', 'SAVE AS DEFAULT', 234, 440, 209, 34, _camera_default, _GREEN, group='camera_settings')
    _update_msg_buttons()
    _ch_ui()
    _dash_ui()
    _layout('dashboard')
    _refresh_drivers()
    _update_cam_buttons()
    _write_drift_params()
    return 'TDJ Race Control'


def acMain(ac_version):
    global _CONFIG, _APP
    _CONFIG = _load_settings()
    _ch_load_names()
    try:
        result = _render_ui()
        _load_backend()
        _status('Ready | one panel for race control', (.42,.92,.62))
        _log('TDJ Race Control v' + VERSION + ' loaded')
        return result
    except Exception as exc:
        _log('UI startup failed: ' + repr(exc))
        try:
            if not _APP:
                _APP = ac.newApp('TDJRaceControl')
            _size(_APP, 320, 90)
            _button('error', 'UI initialization failed - check py_log', 8, 36, 300, 40, lambda *a: None)
        except Exception:
            pass
        return 'TDJ Race Control'


def _ensure_camera_mouse_helper():
    """Win32 camera-only helper, isolated from the existing replay hotkey helper."""
    global _MOUSE_PROC, _MOUSE_SOURCE
    if os.name != 'nt':
        return
    if _REC and getattr(_REC, '_user32', None) is not None:
        _MOUSE_SOURCE = 'Native Windows right-drag ready'
        return
    if _MOUSE_PROC is not None and _MOUSE_PROC.poll() is None:
        return
    try:
        import subprocess
        helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'TDJ_MouseAssist.ps1')
        if not os.path.isfile(helper):
            raise IOError('Mouse assist file missing')
        args = ['powershell.exe','-NoLogo','-NoProfile','-NonInteractive',
                '-ExecutionPolicy','Bypass','-File',helper,
                '-GamePid',str(os.getpid()),'-OutPath',
                os.path.join(_folder(), 'drift_mouse_pipe.txt')]
        _MOUSE_PROC = subprocess.Popen(args, creationflags=0x08000000, close_fds=True)
        _MOUSE_SOURCE = 'Windows mouse helper started'
    except Exception as exc:
        _MOUSE_SOURCE = 'Mouse helper unavailable (use camera settings)'
        _log('Mouse helper launch: ' + str(exc))


def _window_mouse_stream():
    """Optional Win32 right-drag input outside the CSP ImGui app window.

    AC bundled Python 3.3 may omit ctypes. When present, monitor the actual
    right mouse button while the game is foreground; only send position deltas
    to the Lua camera. Lua remains usable with manual +/- controls otherwise.
    No hooks are installed and no input is injected.
    """
    global _MOUSE_LAST, _MOUSE_SEQ, _MOUSE_SOURCE, _MOUSE_POLL_TS, _MOUSE_POINT_TYPE
    if _CAM != 'DRIFT' or not _REC:
        _MOUSE_LAST = None
        return
    user32 = getattr(_REC, '_user32', None)
    ctypes_lib = getattr(_REC, '_ctypes', None)
    if user32 is None or ctypes_lib is None:
        if _MOUSE_SOURCE != 'CSP Lua fallback (Win32 not available)':
            _MOUSE_SOURCE = 'CSP Lua fallback (Win32 not available)'
        return
    # Sample mouse at <=50 Hz: avoids file writes and Windows polling on
    # every rendered frame (particularly important at 144/240 FPS).
    now_ts = time.time()
    if now_ts - _MOUSE_POLL_TS < 0.020:
        return
    _MOUSE_POLL_TS = now_ts
    try:
        if not _REC._focus_is_game():
            _MOUSE_LAST = None
            return
        # ctypes structure is constant; do not create a Python class every frame.
        if _MOUSE_POINT_TYPE is None:
            class POINT(ctypes_lib.Structure):
                _fields_ = [('x', ctypes_lib.c_long), ('y', ctypes_lib.c_long)]
            _MOUSE_POINT_TYPE = POINT
        p = _MOUSE_POINT_TYPE()
        if not user32.GetCursorPos(ctypes_lib.byref(p)):
            return
        held = bool(user32.GetAsyncKeyState(0x02) & 0x8000)
        now = (int(p.x), int(p.y))
        if held and _MOUSE_LAST is not None:
            dx, dy = now[0] - _MOUSE_LAST[0], now[1] - _MOUSE_LAST[1]
            if (dx or dy) and abs(dx) < 160 and abs(dy) < 160:
                _MOUSE_SEQ += 1
                path = os.path.join(_folder(), 'drift_mouse_pipe.txt')
                temp = path + '.tmp'
                with open(temp, 'w') as stream:
                    stream.write('%d|%d|%d\n' % (_MOUSE_SEQ, dx, dy))
                try:
                    os.replace(temp, path)
                except AttributeError:
                    if os.path.isfile(path):
                        os.remove(path)
                    os.rename(temp, path)
                _MOUSE_SOURCE = 'Win32 right-drag active'
        elif not held:
            _MOUSE_SOURCE = 'Win32 ready: hold right mouse button over game'
        _MOUSE_LAST = now if held else None
    except Exception as exc:
        _MOUSE_LAST = None
        _MOUSE_SOURCE = 'Win32 input error, use +/- controls'
        _log('Mouse camera stream: ' + str(exc))


def acUpdate(deltaT):
    global _LAST_UI, _LAST_REFRESH
    _ch_auto_tick(time.monotonic())
    _ch_chat_pump()
    _release_orbit_hotkey()
    _window_mouse_stream()
    now = time.time()
    if now - _LAST_UI < .08:
        return
    _LAST_UI = now
    if now - _LAST_REFRESH > 4.0:
        _refresh_drivers()
    if _MODE in ('championship','dashboard'):
        _ch_refresh()
    if _REC:
        try:
            _REC._preferences()
            if _REC._user32 is not None:
                focus = _REC._focus_is_game()
                for act in ('Start1','End'):
                    held = _REC._down(_REC._code(_REC._keys[act]))
                    if focus and held and not _REC._key_held[act]:
                        if act == 'Start1':
                            _start()
                        else:
                            _stop()
                    _REC._key_held[act] = held
            else:
                _REC._poll_bridge()
            if _REC._state == 'SAVING':
                _REC._check_save()
            _update_rec_state()
        except Exception as exc:
            _log('replay update error: ' + repr(exc))
    _poll_camera_ack()
    _telemetry()
    if _MODE == 'camera_settings':
        _set_text(_L.get('camera_source'), 'Mouse input: ' + _mouse_source_label())


def acShutdown():
    _CH_AUTO['active'] = False
    if _MOUSE_PROC is not None:
        try:
            _MOUSE_PROC.terminate()
        except Exception:
            pass
    _release_orbit_hotkey(force=True)
    _command('release', '')
    if _REC:
        try:
            _REC.acShutdown()
        except Exception:
            pass


_xy={}
_wh={}
_hidden=set()
_mask=set()
_anchor=None

def _pos(b,x,y):
    _xy[b]=(x,y)
    return ac.setPosition(b,x,y)

def _size(b,w,h):
    _wh[b]=(w,h)
    return ac.setSize(b,w,h)

def _vis(b,v):
    if v: _hidden.discard(b)
    else: _hidden.add(b)
    return ac.setVisible(b,0 if b in _mask else v)

def _cover(left,top,bottom):
    global _mask
    covered=set()
    for b,(x,y) in _xy.items():
        if b in _pick_controls or b==_APP: continue
        w,h=_wh.get(b,(0,0))
        if x<left+374 and x+w>left and y<bottom and y+h>top:
            covered.add(b)
    for b in _mask-covered:
        ac.setVisible(b,int(b not in _hidden))
    for b in covered-_mask:
        ac.setVisible(b,0)
    _mask=covered

_pick_controls=[]
_pick_open=False
_pick_rows=[]
_pick_page=0
_pick_role=''
_pick_y=0
_pick_count=10

def _pick_close(*a):
    global _pick_open
    _pick_open=False
    for b in _pick_controls: ac.setVisible(b,0)
    _cover(0,-2,-1)

def _pick_action(i):
    def click(*a):
        if not _pick_open: return
        if i==12: return _pick_close()
        if i>=10: return _pick_draw(_pick_page+(-1 if i==10 else 1))
        if i>=len(_pick_rows): return
        item=_pick_rows[i]
        if item not in _drivers():
            _pick_draw(_pick_page)
            ac.setText(_pick_controls[12],'CHANGED | CLOSE')
            return
        _pick_close()
        _pick_accept(item)
    return click

def _pick_draw(page):
    global _pick_page,_pick_rows
    roster=_drivers()
    n=_pick_count
    pages=max(1,(len(roster)+n-1)//n)
    _pick_page=max(0,min(pages-1,page))
    _pick_rows=roster[n*_pick_page:n*(_pick_page+1)]
    left={200:65,234:65,166:25,182:35,243:35,78:185,101:16,76:14}.get(_pick_y,16)
    _cover(left,_pick_y,_pick_y+27*(max(1,len(_pick_rows))+1))
    for i,b in enumerate(_pick_controls):
        ac.setBackgroundOpacity(b,1)
        ac.setFontSize(b,13 if i<10 else 10)
        ac.setSize(b,374 if i<10 else (252 if i==10 and pages==1 else (126 if i<12 else 122)),27)
        if i==11 and pages==1:
            ac.setVisible(b,0)
            continue
        if i<10:
            show=i<max(1,len(_pick_rows))
            ac.setVisible(b,int(show))
            if not show: continue
            label='No drivers connected'
            if _pick_rows:
                idx,name=_pick_rows[i]
                label='#%d   %s'%(idx,name[:40])
            ac.setPosition(b,left,_pick_y+27*i)
        else:
            ac.setVisible(b,1)
            ac.setPosition(b,left+126*(i-10),_pick_y+27*max(1,len(_pick_rows)))
            label=['REFRESH  (%d)'%len(roster) if pages==1 else '< PREV','NEXT >','%d/%d   CLOSE'%(_pick_page+1,pages)][i-10]
        ac.setText(b,label)

def _pick(role,y,n=10):
    def click(*a):
        global _pick_role,_pick_open,_pick_y,_pick_count
        global _anchor
        if _pick_open:
            _pick_close()
            if _anchor==y: return
        _anchor=y
        _pick_role,_pick_y,_pick_count=role,y,n
        while len(_pick_controls)<13:
            i=len(_pick_controls)
            b=_button('listrow'+str(i),'',16,y,374 if i<10 else 122,25,_pick_action(i),_BLUE,group=None)
            _pick_controls.append(b)
        
        _pick_open=True
        _pick_draw(0)
    click.picker=True
    return click

def _pick_accept(item):
    global _SELECTED
    _SELECTED=item
    _update_driver()
    if _pick_role: _ch_assign(_pick_role,item)()

def _wire_lead():
    name=_ch_display_name('lead') if _CH['leadName'] or _CH['lead'] >= 0 else ''
    return name or ('ALL' if _CH['mode']=='P' else '')
