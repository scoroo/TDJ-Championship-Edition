# -*- coding: utf-8 -*-
"""TDJ Race Control: conservative, single-save CSP replay capture.

The marker does not record game footage. CSP saves its configured recent
replay buffer. A save is SUCCESS only when a new .acreplay file is found.
No automatic background clip requests: these were unreliable in tournaments.
Compatible with Assetto Corsa's embedded Python 3.3 and missing _ctypes.
"""
import os
import time
import json
import ac

_app = 0
_header = 0
_lang_btn = 0
_start_btn = 0
_stop_btn = 0
_status_label = 0
_timer_label = 0
_count_label = 0
_name_input = 0
_name_label = 0
_clip_prefix = u''
_active_prefix = u''
_name_index = {}
_listeners = []
_lang = 'ar'
_race_control_english = False  # Override translations only when embedded by TDJ Race Control
_state = 'READY'
_start_time = 0.0
_save_time = 0.0
_start_tick = 0.0  # monotonic marker, unaffected by Windows clock changes
_save_tick = 0.0
_count = 0
_snapshot = {}
_candidate_path = ''
_candidate_size = -1
_candidate_at = 0.0
_last_poll = 0.0
_last_keys_check = 0.0
_keys_stamp = None
_keys = {'Start1': 'NumPad1', 'End': 'NumPad0'}
_key_held = {'Start1': False, 'End': False}
_save_mode = 'auto'  # 'direct' only when End is explicitly bound to CSP's native clip action.
_custom_clip_folder = ''
_ctypes = None
_user32 = None
_kernel32 = None
_bridge = None
_bridge_event_path = ''
_bridge_command_path = ''
_bridge_cursor = 0

# V1.5: do NOT repeatedly press CSP save during a live run.
_CAPTURE_EVERY = 0.0
_capture_next = 0.0
_capture_pending = None
_capture_segments = []
_capture_problem = ''
_capture_wait_final = False
_capture_final_requested = False
_capture_final_sent_at = 0.0

_WHITE = (0.96, 0.96, 0.97)
_RED = (0.97, 0.27, 0.27)
_GREEN = (0.30, 0.86, 0.54)
_AMBER = (0.98, 0.68, 0.31)

_LABELS = {
 'TITLE': (u'TWIN DRIFT | تسجيل المقاطع', 'TWIN DRIFT | CLIPS'),
 'HEADER': (u'TDJ | تسجيل المقاطع', 'TDJ | REPLAY CLIPS'),
 'START': (u'بدء التسجيل', 'START RECORDING'),
 'STOP': (u'إيقاف وحفظ', 'STOP & SAVE'),
 'LIGHT': (u'● تسجيل', '● RECORDING'),
 'READY': (u'جاهز', 'Ready'),
 'RUN': (u'التسجيل جارٍ', 'Recording in progress'),
 'REQUESTED': (u'طلب الحفظ؛ جار التحقق', 'Save requested; checking file...'),
 'CHECKING': (u'جار التحقق من الملف', 'Checking replay file...'),
 'MANUAL': (u'استخدم Ctrl+Shift+S للحفظ', 'No file yet; press Ctrl+Shift+S'),
 'FAILED': (u'لم يتأكد حفظ المقطع', 'Clip save not confirmed'),
 'SAVED': (u'تم حفظ المقطع %d', 'Clip %d saved'),
 'CUT_SAVED': (u'تم قص وحفظ المقطع %d', 'Clip %d trimmed and saved'),
 'UNCUT_SAVED': (u'تنبيه: المقطع ناقص أو لم يكتمل الدمج', 'WARNING: incomplete replay, check raw files'),
 'CAPTURING': (u'جار حفظ أجزاء الجولة تلقائيًا', 'Capturing overlapping replay segments'),
 'PART_MISSED': (u'تحذير: لم يُحفظ جزء التسجيل', 'Warning: a replay segment was not saved'),
 'CSP_UNAVAILABLE': (u'فشل بدء الحفظ: اختصار CSP غير متاح', 'Cannot arm: CSP save shortcut unavailable'),
 'COUNT': (u'المحفوظة: %d', 'Saved: %d'),
 'NAME': (u'اسم المقطع:', 'Clip name:'),
}


def _tr(key, value=None):
    pattern = _LABELS[key][1 if (_race_control_english or _lang != 'ar') else 0]
    return (pattern % value) if value is not None else pattern


def _folder():
    folder = os.path.join(os.environ.get('LOCALAPPDATA', os.path.expanduser('~')), 'TwinDriftJudge')
    if not os.path.isdir(folder):
        try:
            os.makedirs(folder)
        except OSError:
            pass
    return folder


def _log(kind, data=None):
    try:
        record = {'event': kind, 'time': time.time()}
        if data:
            record.update(data)
        with open(os.path.join(_folder(), 'clip_events.jsonl'), 'a') as stream:
            stream.write(json.dumps(record, ensure_ascii=True) + '\n')
    except Exception:
        pass


def _unicode_value(value):
    # AC's embedded interpreter returns str on supported builds; some
    # versions return UTF-8 bytes from the native text input widget.
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace')
    return value if isinstance(value, str) else u''


def _clean_prefix(value):
    # AC can ship a minimal Python 3.3 with no optional unicodedata/re modules.
    # Keep the APP importable without any optional standard-library dependencies.
    source = _unicode_value(value)
    safe = []
    for character in source:
        if ord(character) < 32 or character in u'\\/:*?"<>|':
            safe.append(u' ')
        else:
            safe.append(character)
    name = u' '.join(u''.join(safe).split()).strip(u' .')[:75].rstrip(u' .')
    if name.upper() in ('CON', 'PRN', 'AUX', 'NUL', 'COM1', 'COM2', 'COM3',
                        'COM4', 'COM5', 'COM6', 'COM7', 'COM8', 'COM9',
                        'LPT1', 'LPT2', 'LPT3', 'LPT4', 'LPT5', 'LPT6',
                        'LPT7', 'LPT8', 'LPT9'):
        name = u'_' + name
    return name


def _naming_state_path():
    return os.path.join(_folder(), 'clip_naming.json')


def _load_naming():
    global _clip_prefix, _name_index
    try:
        with open(_naming_state_path(), 'r') as f:
            doc = json.load(f)
        if isinstance(doc, dict):
            _clip_prefix = _clean_prefix(doc.get('prefix', u''))
            saved = doc.get('last_numbers', {})
            if isinstance(saved, dict):
                _name_index = {}
                for key, value in saved.items():
                    name = _clean_prefix(key)
                    if name and isinstance(value, int) and 0 <= value <= 10000000:
                        _name_index[name] = value
    except (IOError, OSError, ValueError, TypeError):
        pass


def _save_naming():
    # ASCII-only JSON preserves Arabic across Python 3.3 and PowerShell tools.
    try:
        temp = _naming_state_path() + '.tmp'
        with open(temp, 'w') as f:
            json.dump({'prefix': _clip_prefix, 'last_numbers': _name_index},
                      f, ensure_ascii=True)
        try:
            os.replace(temp, _naming_state_path())
        except AttributeError:  # Assetto Corsa's Python 3.3
            if os.path.exists(_naming_state_path()):
                os.remove(_naming_state_path())
            os.rename(temp, _naming_state_path())
    except Exception as exc:
        _log('clip_naming_settings_failed', {'reason': str(exc)})


def _read_and_save_prefix():
    global _clip_prefix
    if _name_input:
        try:
            requested = ac.getText(_name_input)
            if requested == -1:
                requested = _clip_prefix
            cleaned = _clean_prefix(requested)
            if cleaned != _clip_prefix:
                _clip_prefix = cleaned
                _save_naming()
        except Exception as exc:
            _log('clip_name_input_unavailable', {'reason': str(exc)})
    return _clip_prefix


def _cb_name_validated(*unused):
    _read_and_save_prefix()


def _next_named_filename(raw_path, prefix):
    # Counters survive app/game restart, and existing files are never replaced.
    if not prefix:
        return '', 0
    folder = os.path.dirname(raw_path)
    number = max(0, _name_index.get(prefix, 0)) + 1
    while number <= 10000000:
        candidate = os.path.join(folder, u'%s %d.acreplay' % (prefix, number))
        if not os.path.exists(candidate) and not os.path.exists(candidate + '.tmp'):
            return candidate, number
        number += 1
    raise RuntimeError('Clip sequence exhausted')


def _archive_raw_replay(raw_path):
    """Keep CSP original in a backup subfolder; only the named file stays in clips."""
    try:
        backup = os.path.join(os.path.dirname(raw_path), '_TDJ_RawBackup')
        if not os.path.isdir(backup):
            os.makedirs(backup)
        base = os.path.basename(raw_path)
        target = os.path.join(backup, base)
        root, ext = os.path.splitext(base)
        suffix = 2
        while os.path.exists(target):
            target = os.path.join(backup, '%s_%d%s' % (root, suffix, ext))
            suffix += 1
        os.rename(raw_path, target)
        _log('raw_clip_archived', {'from': raw_path, 'backup': target})
        return target
    except Exception as exc:
        # A failed backup move must not invalidate the successfully named clip.
        _log('raw_clip_archive_failed', {'source': raw_path, 'reason': str(exc)})
        return raw_path


def _fallback_name_raw_clip(path):
    """Name a verified CSP clip when format-safe trimming fails.

    A named RAW/uncut replay is not marked as a complete trimmed round.
    Copy into a temporary file and publish only after a successful full copy.
    The original is archived by _check_save() only on success.
    """
    if not _active_prefix:
        return '', 0
    import shutil
    destination, number = _next_named_filename(path, _active_prefix)
    if not destination:
        return '', 0
    temp = destination + '.tmp'
    try:
        shutil.copyfile(path, temp)
        # The source is stable and verified; refuse an empty/incomplete copy.
        if os.path.getsize(temp) != os.path.getsize(path):
            raise IOError('Raw clip copy incomplete')
        if os.path.exists(destination):
            raise IOError('Named replay already exists')
        os.rename(temp, destination)
    except Exception:
        try:
            if os.path.exists(temp):
                os.remove(temp)
        except Exception:
            pass
        raise
    _commit_named_clip(_active_prefix, number)
    _log('raw_replay_named_without_cut', {'source':path, 'named':destination,
                                         'number':number})
    return destination, number


def _commit_named_clip(prefix, number):
    if prefix and number > 0:
        _name_index[prefix] = max(_name_index.get(prefix, 0), number)
        _save_naming()


def _code(key):
    if not isinstance(key, str):
        return None
    try:
        if key.startswith('NumPad') and len(key) == 7 and key[6] in '0123456789':
            return 0x60 + int(key[6])
        if len(key) == 1 and key in '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ':
            return ord(key)
        if key.startswith('F') and key[1:].isdigit():
            digit = int(key[1:])
            if 4 <= digit <= 12:
                return 0x6F + digit
    except Exception:
        pass
    return None


def _preferences(force=False):
    global _lang, _keys, _keys_stamp, _last_keys_check, _save_mode, _custom_clip_folder
    now = time.time()
    if not force and now - _last_keys_check < 1.5:
        return
    _last_keys_check = now
    filename = os.path.join(_folder(), 'preferences.json')
    try:
        stamp = os.path.getmtime(filename)
        if not force and stamp == _keys_stamp:
            return
        with open(filename, 'r') as stream:
            prefs = json.load(stream)
        if not isinstance(prefs, dict):
            return
        before = _lang
        if prefs.get('language') in ('ar','en'):
            _lang = prefs['language']
        candidate = dict(_keys)
        raw = prefs.get('keys', {})
        if isinstance(raw, dict):
            for action in ('Start1','End'):
                value = raw.get(action)
                if _code(value) is not None:
                    candidate[action] = value
        if len(set(candidate.values())) == 2:
            _keys = candidate
        mode = prefs.get('saveMode')
        _save_mode = 'direct' if mode == 'direct' else 'auto'
        custom = prefs.get('replayFolder', '')
        _custom_clip_folder = custom if isinstance(custom, str) else ''
        _keys_stamp = stamp
        if _app and before != _lang:
            _refresh()
    except (OSError, IOError, ValueError, TypeError):
        pass


def _init_keyboard():
    global _ctypes, _user32, _kernel32
    try:
        import ctypes
        _ctypes = ctypes
        _user32 = ctypes.windll.user32
        _kernel32 = ctypes.windll.kernel32
    except Exception as exc:
        _ctypes = None
        _user32 = None
        _kernel32 = None
        _log('ctypes_unavailable', {'reason': str(exc)})


def _focus_is_game():
    if _user32 is None:
        return False
    try:
        handle = _user32.GetForegroundWindow()
        pid = _ctypes.c_ulong(0)
        if handle:
            _user32.GetWindowThreadProcessId(handle, _ctypes.byref(pid))
        return handle and pid.value == _kernel32.GetCurrentProcessId()
    except Exception:
        return False


def _down(code):
    if _user32 is None or code is None:
        return False
    try:
        return bool(_user32.GetAsyncKeyState(code) & 0x8000)
    except Exception:
        return False


def _start_bridge():
    global _bridge, _bridge_event_path, _bridge_command_path, _bridge_cursor
    if _user32 is not None or os.name != 'nt':
        return
    try:
        import subprocess
        base = os.path.dirname(os.path.abspath(__file__))
        script = os.path.join(base, 'TDJ_HotkeyBridge.ps1')
        if not os.path.isfile(script):
            return
        _bridge_event_path = os.path.join(_folder(), 'in_game_key_events.jsonl')
        _bridge_command_path = os.path.join(_folder(), 'in_game_save_requests.jsonl')
        _bridge_cursor = 0
        for filename in (_bridge_event_path, _bridge_command_path):
            with open(filename, 'w') as stream:
                stream.write('')
        args = ['powershell.exe', '-NoLogo', '-NoProfile', '-NonInteractive',
                '-ExecutionPolicy', 'Bypass', '-File', script, '-GamePid', str(os.getpid()),
                '-EventPath', _bridge_event_path, '-PreferencePath',
                os.path.join(_folder(), 'preferences.json'), '-CommandPath', _bridge_command_path]
        _bridge = subprocess.Popen(args, creationflags=0x08000000, close_fds=True)
        _log('bridge_started', {'pid': _bridge.pid})
    except Exception as exc:
        _log('bridge_failed', {'reason': str(exc)})


def _poll_bridge():
    global _bridge_cursor
    if not _bridge_event_path:
        return
    try:
        with open(_bridge_event_path, 'r') as stream:
            stream.seek(0, 2)
            end = stream.tell()
            if end < _bridge_cursor:
                _bridge_cursor = 0
            stream.seek(_bridge_cursor)
            lines = stream.readlines()
            _bridge_cursor = stream.tell()
        for item in lines[-16:]:
            try:
                record = json.loads(item)
                age = time.time() - float(record.get('ts', 0))
                if 0 <= age <= 3:
                    _handle_key(record.get('key'))
            except (ValueError, TypeError):
                pass
    except (IOError, OSError):
        pass


def _clip_folders():
    paths = []
    if _custom_clip_folder:
        paths.append(_custom_clip_folder)
    documents = os.path.join(os.environ.get('USERPROFILE', ''), 'Documents')
    if _ctypes is not None:
        try:
            buf = _ctypes.create_unicode_buffer(1024)
            if _ctypes.windll.shell32.SHGetFolderPathW(0, 5, 0, 0, buf) == 0 and buf.value:
                documents = buf.value
        except Exception:
            pass
    roots = [documents]
    for key in ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial'):
        cloud = os.environ.get(key)
        if cloud:
            roots.append(os.path.join(cloud, 'Documents'))
    profile = os.environ.get('USERPROFILE', '')
    if profile:
        roots.append(os.path.join(profile, 'OneDrive', 'Documents'))
    for root in roots:
        replay = os.path.join(root, 'Assetto Corsa', 'replay')
        paths.append(os.path.join(replay, 'clips'))
        paths.append(replay)
    unique = []
    for path in paths:
        if path not in unique:
            unique.append(path)
    return unique


def _scan():
    files = {}
    for folder in _clip_folders():
        try:
            for name in os.listdir(folder):
                if not name.lower().endswith('.acreplay'):
                    continue
                path = os.path.join(folder, name)
                try:
                    stat = os.stat(path)
                    files[os.path.normcase(os.path.abspath(path))] = (path, stat.st_size, stat.st_mtime)
                except (IOError, OSError):
                    pass
        except (IOError, OSError):
            pass
    return files


def _set_status(text, rgb=_WHITE):
    if not _status_label:
        return
    ac.setText(_status_label, text)
    try:
        ac.setFontColor(_status_label, rgb[0], rgb[1], rgb[2], 1.0)
    except Exception:
        pass


def _refresh():
    if not _app:
        return
    ac.setTitle(_app, _tr('TITLE'))
    ac.setText(_header, _tr('HEADER'))
    ac.setText(_lang_btn, 'English' if _lang == 'ar' else u'العربية')
    ac.setText(_start_btn, _tr('START'))
    ac.setText(_stop_btn, _tr('STOP'))
    ac.setText(_count_label, _tr('COUNT', _count))
    if _name_label:
        ac.setText(_name_label, _tr('NAME'))
    if _state == 'READY':
        _set_status(_tr('READY'), _GREEN)
    elif _state == 'RECORDING':
        _set_status(_tr('LIGHT'), _RED)
    elif _state == 'SAVING':
        _set_status(_tr('CHECKING'), _AMBER)
    _update_record_light()


def _update_record_light():
    # The recording LED and text share one line to avoid overlap.
    if _state == 'RECORDING':
        _set_status(_tr('LIGHT'), _RED)


def _marked_seconds():
    # For matching replay frames, a monotonic stopwatch is safer than wall time.
    if _start_tick > 0 and _save_tick >= _start_tick:
        return max(0.0, _save_tick - _start_tick)
    return max(0.0, _save_time - _start_time)


def _write_marker(clip_path, byte_count, trimmed_path='', cut_info=None, error=''):
    """Keep both raw save and output provenance; wall-clock cuts are approximate."""
    try:
        record = {'clip': trimmed_path if trimmed_path else clip_path,
                  'raw_clip': clip_path, 'bytes': int(byte_count),
                  'start_epoch': round(_start_time, 3),
                  'end_epoch': round(_save_time, 3),
                  'marked_seconds': round(_marked_seconds(), 3),
                   'wall_clock_seconds': round(max(0.0, _save_time - _start_time), 3),
                  'format': 'CSP-replay-buffer', 'exact_trimmed': False,
                  'trimmed_to_marker_duration': bool(trimmed_path),
                  'trimmed_clip': trimmed_path, 'trim_error': error,
                  'requested_name': _active_prefix,
                  'part_files':[],
                  'part_error':'periodic capture disabled in v1.5'}
        if cut_info:
            record['source_frames'] = cut_info.get('source_frames')
            record['cut_frames'] = cut_info.get('trimmed_frames')
            record['cut_seconds'] = cut_info.get('seconds')
            record['name_number'] = cut_info.get('named_number')
        filename = os.path.join(_folder(), 'clip_markers.jsonl')
        with open(filename, 'a') as target:
            target.write(json.dumps(record, ensure_ascii=True, separators=(',', ':')) + '\n')
    except Exception as error:
        _log('marker_write_failed', {'reason': str(error)})


def _trim_verified_clip(path):
    """Cut the one verified CSP file to the marked start/stop interval.

    Do not silently claim exact capture if the rolling buffer is too short,
    the replay layout differs, or the game was paused while marking.
    """
    seconds = _marked_seconds()
    module_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               'TDJ_ReplayCut.py')
    if not os.path.isfile(module_path):
        raise RuntimeError('Replay cutter module missing')
    try:
        import imp
        cutter = imp.load_source('TDJ_ReplayCut', module_path)
    except ImportError:
        from importlib.machinery import SourceFileLoader
        cutter = SourceFileLoader('TDJ_ReplayCut', module_path).load_module()
    dest, number = _next_named_filename(path, _active_prefix)
    if not dest:
        stem, ext = os.path.splitext(path)
        dest = stem + '_TDJ_CUT' + ext
        idx = 2
        while os.path.exists(dest):
            dest = stem + '_TDJ_CUT_%d' % idx + ext
            idx += 1
    result = cutter.save_cut(path, dest, seconds=seconds)
    if abs(result['seconds'] - seconds) > 0.65:
        try:
            os.remove(dest)
        except OSError:
            pass
        raise RuntimeError('Replay duration mismatch - original preserved')
    if number:
        _commit_named_clip(_active_prefix, number)
    result['named_number'] = number
    result['custom_name'] = _active_prefix
    _log('single_save_cut_success', {'output':dest,'source':path,
                                     'marked_seconds':round(seconds,3),
                                     'actual_seconds':round(result['seconds'],3)})
    return dest, result

def _keyboard_shortcut():
    """Try CSP's default shortcut. This is a request, not proof of a saved replay."""
    if _user32 is not None:
        if not _focus_is_game():
            return False
        pressed = []
        try:
            for key in (0x11, 0x10, 0x53):  # Ctrl + Shift + S
                _user32.keybd_event(key, 0, 0, 0)
                pressed.append(key)
                time.sleep(0.025)
        except Exception as exc:
            _log('win32_save_shortcut_failed', {'reason': str(exc)})
            return False
        finally:
            for key in reversed(pressed):
                try:
                    _user32.keybd_event(key, 0, 2, 0)
                except Exception:
                    pass
        return True
    if _bridge_command_path:
        try:
            with open(_bridge_command_path, 'a') as stream:
                stream.write(json.dumps({'cmd':'save', 'ts': time.time()}) + '\n')
            return True
        except Exception as exc:
            _log('bridge_save_failed', {'reason': str(exc)})
    return False


def _begin():
    global _state, _start_time, _start_tick, _active_prefix, _capture_segments
    global _capture_problem, _capture_final_requested
    if _state != 'READY':
        return False
    # Refuse fake "recording" if the button cannot later request a CSP save.
    if os.name == 'nt' and _user32 is None:
        try:
            ready = _bridge is not None and _bridge.poll() is None
        except Exception:
            ready = False
        if not ready:
            _set_status(_tr('CSP_UNAVAILABLE'), _RED)
            _log('start_refused_no_save_helper')
            return False
    _active_prefix = _read_and_save_prefix()
    _start_tick = time.monotonic()
    _start_time = time.time()
    _state = 'RECORDING'
    _capture_segments = []
    _capture_problem = ''
    _capture_final_requested = False
    if _timer_label:
        ac.setText(_timer_label, '00:00')
    _set_status(_tr('LIGHT'), _RED)
    _log('round_start_marked', {'start': _start_time,'name':_active_prefix,
                                'capture':'CSP rolling buffer - no new recording starts'})
    return True

def _end(from_hotkey=False):
    global _state, _save_time, _save_tick, _snapshot, _candidate_path, _candidate_size
    global _candidate_at, _capture_final_sent_at, _capture_final_requested
    if _state != 'RECORDING':
        return False
    _snapshot = _scan()
    _save_tick = time.monotonic()
    _save_time = time.time()
    _state = 'SAVING'
    _candidate_path = ''
    _candidate_size = -1
    _candidate_at = 0.0
    _capture_final_sent_at = _save_time
    _capture_final_requested = True
    _update_record_light()
    # In direct mode, the same physical NumPad0 key is explicitly mapped to
    # CSP Save Clip. Do not also send Ctrl+Shift+S and produce duplicates.
    direct = from_hotkey and _save_mode == 'direct'
    attempted = direct or _keyboard_shortcut()
    _set_status(_tr('REQUESTED') if attempted else _tr('MANUAL'), _AMBER)
    _log('single_save_requested', {'attempted':attempted, 'direct':direct,
                'seconds':round(_marked_seconds(),3),
                'candidate_folders':_clip_folders()})
    return attempted

def _check_save():
    global _state, _candidate_path, _candidate_size, _candidate_at, _count
    if _state != 'SAVING':
        return
    now = time.time()
    found = []
    for key, entry in _scan().items():
        previous = _snapshot.get(key)
        if entry[2] >= _save_time - 2 and (previous is None or
                previous[1] != entry[1] or previous[2] < entry[2]):
            found.append(entry)
    if found:
        found.sort(key=lambda item: item[2], reverse=True)
        path, size, modified = found[0]
        if path != _candidate_path or size != _candidate_size:
            _candidate_path = path
            _candidate_size = size
            _candidate_at = now
        elif size > 1024 and now - _candidate_at >= 1.2:
            trimmed_path = ''
            cut_info = None
            cut_error = ''
            try:
                trimmed_path, cut_info = _trim_verified_clip(path)
            except Exception as exc:
                # Preserve CSP's original file if the format is unfamiliar or
                # the marked interval is longer than the available buffer.
                cut_error = str(exc)
                _log('clip_trim_skipped', {'source': path,
                                           'reason': cut_error})
            named_uncut_path = ''
            if not trimmed_path and cut_error and _active_prefix:
                try:
                    named_uncut_path, unused_number = _fallback_name_raw_clip(path)
                except Exception as exc:
                    _log('raw_replay_naming_failed', {'path':path, 'reason':str(exc)})
            raw_for_marker = path
            if (trimmed_path or named_uncut_path) and _active_prefix:
                raw_for_marker = _archive_raw_replay(path)
            _count += 1
            _state = 'READY'
            _write_marker(raw_for_marker, size, trimmed_path or named_uncut_path,
                          cut_info, cut_error)
            if _timer_label:
                ac.setText(_timer_label, '')
            if named_uncut_path:
                _set_status('NAMED RAW | replay not trimmed: check duration', _AMBER)
            elif trimmed_path and cut_info and cut_info.get('first_frame', 0) > 0:
                _set_status(_tr('CUT_SAVED', _count), _GREEN)
            elif trimmed_path:
                _set_status(_tr('SAVED', _count), _GREEN)
            elif cut_error:
                _set_status(_tr('UNCUT_SAVED'), _RED)
            else:
                _set_status(_tr('SAVED', _count), _GREEN)
            ac.setText(_count_label, _tr('COUNT', _count))
            _update_record_light()
            _log('clip_verified', {'path': path, 'trimmed_path': trimmed_path,
                                    'bytes': size, 'raw_backup': raw_for_marker})
            return
    if 8 <= now - _capture_final_sent_at < 9:
        _set_status(_tr('MANUAL'), _AMBER)
    elif now - _capture_final_sent_at > 35:
        _state = 'READY'
        if _timer_label:
            ac.setText(_timer_label, '')
        _set_status(_tr('FAILED'), _RED)
        _update_record_light()
        _log('clip_not_verified', {'folders': _clip_folders()})


def _handle_key(action):
    if action == 'Start1':
        _begin()
    elif action == 'End':
        _end(from_hotkey=True)


def _cb_lang(*unused):
    global _lang
    _lang = 'en' if _lang == 'ar' else 'ar'
    try:
        path = os.path.join(_folder(), 'preferences.json')
        try:
            with open(path, 'r') as stream:
                prefs = json.load(stream)
        except Exception:
            prefs = {}
        prefs['language'] = _lang
        with open(path, 'w') as stream:
            json.dump(prefs, stream)
    except Exception:
        pass
    _refresh()


def _cb_start(*unused):
    _begin()


def _cb_stop(*unused):
    _end(from_hotkey=False)


def _button(x, y, w, h, text, bg, callback, font=13):
    ctrl = ac.addButton(_app, text)
    ac.setPosition(ctrl, x, y)
    ac.setSize(ctrl, w, h)
    ac.setBackgroundColor(ctrl, bg[0], bg[1], bg[2])
    ac.setFontSize(ctrl, font)
    _listeners.append(callback)
    ac.addOnClickedListener(ctrl, callback)
    return ctrl


def _acMain_inner(ac_version):
    global _app, _header, _lang_btn, _start_btn, _stop_btn
    global _status_label, _timer_label, _count_label, _name_input, _name_label
    _preferences(force=True)
    _load_naming()
    _app = ac.newApp('TwinDriftJudge')
    ac.setSize(_app, 350, 191)
    try:
        ac.setBackgroundColor(_app, 0.08, 0.10, 0.13)
        ac.setBackgroundOpacity(_app, 0.96)
        # Hide only AC's duplicated native header icon/title. CSP still
        # provides its usual close/drag affordances, while we draw our logo.
        ac.setIconPosition(_app, -9000, -9000)
        ac.setTitlePosition(_app, -9000, -9000)
    except Exception:
        pass
    # Brand the visible window with the actual TDJ cone icon, not a generic
    # Assetto Corsa emblem. CSP may separately draw its own window chrome.
    try:
        logo = ac.addLabel(_app, '')
        ac.setPosition(logo, 10, 8)
        ac.setSize(logo, 31, 31)
        ac.setBackgroundTexture(logo, 'apps/python/TwinDriftJudge/icon.png')
    except Exception:
        pass
    _header = ac.addLabel(_app, '')
    ac.setPosition(_header, 48, 12)
    ac.setSize(_header, 190, 24)
    ac.setFontSize(_header, 13)
    _lang_btn = _button(262, 8, 76, 28, 'English', (0.20, 0.23, 0.29), _cb_lang, 10)
    _name_label = ac.addLabel(_app, '')
    ac.setPosition(_name_label, 12, 48)
    ac.setSize(_name_label, 81, 22)
    ac.setFontSize(_name_label, 11)
    # Input exists in native Assetto Corsa Python API. No text input widget
    # on unusual builds? Keep old recording workflow active instead of crashing.
    try:
        _name_input = ac.addTextInput(_app, '')
        ac.setPosition(_name_input, 98, 42)
        ac.setSize(_name_input, 240, 30)
        ac.setFontSize(_name_input, 12)
        ac.setText(_name_input, _clip_prefix)
        if hasattr(ac, 'addOnValidateListener'):
            _listeners.append(_cb_name_validated)
            ac.addOnValidateListener(_name_input, _cb_name_validated)
    except Exception as exc:
        _name_input = 0
        try:
            ac.setVisible(_name_label, 0)
        except Exception:
            pass
        _log('clip_name_input_missing', {'reason': str(exc)})
    _start_btn = _button(12, 82, 154, 38, '', _GREEN, _cb_start, 12)
    _stop_btn = _button(174, 82, 164, 38, '', _RED, _cb_stop, 12)
    _status_label = ac.addLabel(_app, '')
    ac.setPosition(_status_label, 12, 133)
    ac.setSize(_status_label, 226, 20)
    ac.setFontSize(_status_label, 12)
    _timer_label = ac.addLabel(_app, '')
    ac.setPosition(_timer_label, 285, 134)
    ac.setSize(_timer_label, 48, 20)
    ac.setFontSize(_timer_label, 12)
    _count_label = ac.addLabel(_app, '')
    ac.setPosition(_count_label, 12, 159)
    ac.setSize(_count_label, 290, 18)
    ac.setFontSize(_count_label, 11)
    _refresh()
    _init_keyboard()
    _start_bridge()
    _log('app_loaded', {'build': '2026.11.22-named-clips-recovery-v3',
                        'bridge': _bridge is not None, 'win32_keyboard': _user32 is not None})
    return 'Twin Drift Judge'


def acMain(ac_version):
    """Keep the app visible even if new optional UI features fail to initialize."""
    global _app, _header, _lang_btn, _start_btn, _stop_btn
    global _status_label, _timer_label, _count_label
    try:
        return _acMain_inner(ac_version)
    except Exception as exc:
        _log('app_startup_failed', {'error': repr(exc),
                                     'stage': 'named_clip_ui'})
        # A failed input field or native UI call must not remove the app from
        # the in-game sidebar. Recover a minimal two-button recording UI.
        try:
            if not _app:
                _app = ac.newApp('TwinDriftJudge')
            ac.setTitle(_app, 'TWIN DRIFT | CLIPS')
            ac.setSize(_app, 320, 164)
            if not _start_btn:
                _start_btn = _button(8, 47, 148, 40, _tr('START'),
                                     _GREEN, _cb_start, 12)
            if not _stop_btn:
                _stop_btn = _button(162, 47, 148, 40, _tr('STOP'),
                                    _RED, _cb_stop, 12)
            if not _status_label:
                _status_label = ac.addLabel(_app, _tr('READY'))
                ac.setPosition(_status_label, 10, 95)
                ac.setSize(_status_label, 240, 21)
            if not _count_label:
                _count_label = ac.addLabel(_app, _tr('COUNT', _count))
                ac.setPosition(_count_label, 10, 124)
                ac.setSize(_count_label, 270, 20)
            _init_keyboard()
            _start_bridge()
            _log('fallback_app_loaded', {'reason': 'optional UI initialization failed'})
        except Exception as secondary:
            _log('fallback_app_failed', {'error': repr(secondary)})
        return 'Twin Drift Judge'


def acUpdate(deltaT):
    global _last_poll
    now = time.time()
    if now - _last_poll < 0.05:
        return
    _last_poll = now
    _preferences()
    if _user32 is not None:
        focused = _focus_is_game()
        for action in ('Start1','End'):
            held = _down(_code(_keys[action]))
            if focused and held and not _key_held[action]:
                _handle_key(action)
            _key_held[action] = held
    else:
        _poll_bridge()
    if _state == 'RECORDING':
        elapsed = int(now - _start_time)
        ac.setText(_timer_label, '%02d:%02d' % (elapsed // 60, elapsed % 60))
    elif _state == 'SAVING':
        _check_save()


def acShutdown():
    if _bridge is not None:
        try:
            _bridge.terminate()
        except Exception:
            pass
    if _state == 'RECORDING':
        _log('recording_closed_without_clip')
