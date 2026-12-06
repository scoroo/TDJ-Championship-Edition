# -*- coding: utf-8 -*-
"""TDJ Messages / Chat: independently movable Assetto Corsa Python app.

Two optional channels: ordinary AC chat and the organizer's CSP driver HUD.
DRIVER mode uses @name in public AC chat (not a private server message);
HUD transport filters by the target's session ID. The organizer package alone
contains this app. Compatible with AC embedded Python 3.3.
"""
import os
import json
import time
import binascii
import ac

W, H = 414, 602
APP = 0
B, T, L, CB = {}, {}, {}, []
DEFAULTS = [
    'GET READY AT THE START LINE', 'WAIT FOR MARSHAL SIGNAL',
    'START YOUR RUN NOW', 'RETURN TO THE START LINE',
    'STOP DRIFTING AND HOLD POSITION', 'SESSION COMPLETE - THANK YOU',
    'LEAD AND CHASE - GET READY', 'LEAD DRIVER - MOVE TO START LINE',
    'CHASE DRIVER - MOVE TO START LINE', 'NEXT PAIR - PROCEED TO START LINE'
]
DARK = (.06, .08, .11)
PANEL = (.15, .20, .26)
GREEN = (.09, .38, .24)
RED = (.52, .14, .19)
BLUE = (.10, .28, .44)
YELLOW = (.95, .75, .19)
WHITE = (.94, .95, .97)
MUTED = (.67, .76, .82)
MESSAGES = list(DEFAULTS)
TARGET = 'PUBLIC'
CHAT = True
HUD = True
SELECTED = (-1, '')
EDITING = -1
LAST_SEND = 0.0
LAST_UI = 0.0
LAST_SELECTION = 0.0
LAST_COMMAND = -1
LOG = []


def _folder():
    root = os.environ.get('LOCALAPPDATA', os.path.expanduser('~'))
    path = os.path.join(root, 'TDJRaceControl')
    if not os.path.isdir(path):
        try: os.makedirs(path)
        except OSError: pass
    return path


def _settings():
    return os.path.join(_folder(), 'settings.json')


def _clean(s, limit=170):
    if not isinstance(s, str):
        try: s = s.decode('utf-8', 'replace')
        except Exception: return ''
    return ' '.join(''.join(c if ord(c) >= 32 else ' ' for c in s).split())[:limit]


def _reload_messages():
    try:
        with open(_settings(), 'r', encoding='utf-8') as f:
            doc = json.load(f)
        items = doc.get('messages', [])
        if isinstance(items, list):
            for n in range(min(10, len(items))): MESSAGES[n] = _clean(items[n])
    except (OSError, IOError, ValueError, TypeError): pass


def _atomic(path, text):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f: f.write(text)
    try: os.replace(tmp, path)
    except AttributeError:
        if os.path.isfile(path): os.remove(path)
        os.rename(tmp, path)


def _save_messages():
    try:
        try:
            with open(_settings(), 'r', encoding='utf-8') as f: doc = json.load(f)
            if not isinstance(doc, dict): doc = {}
        except (OSError, IOError, ValueError, TypeError): doc = {}
        doc['messages'] = list(MESSAGES)
        _atomic(_settings(), json.dumps(doc, ensure_ascii=True, indent=2))
        _status('Preset saved (also kept after restarting the game)', GREEN)
        return True
    except Exception as exc:
        _status('Could not save preset: ' + str(exc)[:48], RED)
        return False


def _label(name, text, x, y, w, size=11, color=WHITE):
    h = ac.addLabel(APP, text)
    _pos(h, x, y); _size(h, w, 22); ac.setFontSize(h, size)
    ac.setFontColor(h, color[0], color[1], color[2], 1)
    L[name] = h
    return h


def _button(name, text, x, y, w, h, cb, color=PANEL, size=11):
    b = ac.addButton(APP, text)
    _pos(b, x, y); _size(b, w, h); ac.setFontSize(b, size)
    ac.setBackgroundColor(b, color[0], color[1], color[2])
    try: ac.setBackgroundOpacity(b, .95)
    except Exception: pass
    if not name.startswith('listrow') and not getattr(cb,'picker',False):
        original=cb
        def cb(*args):
            if _pick_open: _pick_close()
            return original(*args)
    CB.append(cb)
    ac.addOnClickedListener(b, cb)
    B[name] = b
    return b


def _input(name, x, y, w, text=''):
    t = ac.addTextInput(APP, '')
    _pos(t, x, y); _size(t, w, 29); ac.setFontSize(t, 12)
    ac.setText(t, text)
    T[name] = t
    return t


def _txt(handle, s):
    if handle:
        try: ac.setText(handle, s)
        except Exception: pass


def _status(s, color=MUTED):
    _txt(L.get('status'), _clean(s, 120))
    try: ac.setFontColor(L['status'], color[0], color[1], color[2], 1)
    except Exception: pass


def _refresh_buttons():
    for mode in ('PUBLIC', 'DRIVER', 'ALL'):
        b = B.get('target_' + mode)
        _txt(b, ('> ' if mode == TARGET else '') + mode)
        if b:
            color = BLUE if mode == TARGET else PANEL
            ac.setBackgroundColor(b, color[0], color[1], color[2])
    _txt(B.get('chat'), 'GAME CHAT: ' + ('ON' if CHAT else 'OFF'))
    _txt(B.get('hud'), 'DRIVER HUD: ' + ('ON' if HUD else 'OFF'))
    for i in range(10):
        text = MESSAGES[i]
        text = text[:17] + '...' if len(text) > 20 else text
        _txt(B.get('msg%d' % i), '%d  %s' % (i + 1, text))
    _txt(L.get('target'), 'LIST ▼  ' + (SELECTED[1] or 'NONE')[:32])
    for i in range(10):
        try: ac.setBackgroundColor(B['edit%d' % i], *(YELLOW if i == EDITING else PANEL))
        except Exception: pass


def _set_target(m):
    def cb(*a):
        global TARGET, CHAT, HUD
        global _pinned
        if m != "DRIVER": _pinned=None
        previous = TARGET
        TARGET = m
        # Named driver mode is HUD-only by default: @name in game chat is public.
        # When returning to PUBLIC/ALL, restore public chat default.
        if m == 'DRIVER':
            CHAT = False
            HUD = True
        elif previous == 'DRIVER':
            CHAT = True
            HUD = True
        _refresh_buttons()
        _status('DRIVER: HUD only by default; enable GAME CHAT for public @name' if m == 'DRIVER'
                else ('PUBLIC: plain chat + all driver HUDs' if m == 'PUBLIC'
                      else 'ALL: @ALL DRIVERS prefix + all HUDs'))
    return cb


def _toggle_channel(c):
    def cb(*a):
        global CHAT, HUD
        if c == 'CHAT': CHAT = not CHAT
        else: HUD = not HUD
        _refresh_buttons()
    return cb


def _read_selected():
    global SELECTED
    if _pinned is not None:
        SELECTED=_pinned if _pinned in _drivers() else (-1,'Disconnected - select again')
        _txt(L.get('target'),'LIST ▼  '+SELECTED[1][:32])
        return
    path = os.path.join(_folder(), 'chat_selected.json')
    try:
        with open(path, 'r', encoding='utf-8') as f: data = json.load(f)
        idx, name = int(data.get('index', -1)), _clean(data.get('name', ''), 60)
        if 0 <= idx < 128 and ac.isConnected(idx):
            SELECTED = (idx, name or _clean(ac.getDriverName(idx), 48))
        else:
            SELECTED = (-1, name)
    except (IOError, OSError, TypeError, ValueError):
        SELECTED = (-1, '')
    _txt(L.get('target'), 'LIST ▼  ' + (SELECTED[1] or 'NONE')[:32])


def _append_log(s):
    LOG.append(time.strftime('%H:%M:%S') + '  ' + s)
    del LOG[:-4]
    for i in range(4): _txt(L.get('history%d' % i), LOG[i][-55:] if i < len(LOG) else '')


def _queue_hud(message):
    try:
        idx = SELECTED[0] if TARGET == 'DRIVER' else -1
        mode = {'PUBLIC': 1, 'DRIVER': 2, 'ALL': 3}[TARGET]
        # This command has a distinct key and does not modify race results/lights.
        seq = int(time.time() * 1000)
        encoded = binascii.hexlify(message.encode('utf-8')).decode('ascii')
        path = os.path.join(_folder(), 'champ_chat_command.txt')
        _atomic(path, '%d|%d|%d|%s\n' % (seq, mode, idx, encoded))
        return True
    except Exception as exc:
        _status('HUD command failed: ' + str(exc)[:45], RED)
        return False


def _send(message):
    global LAST_SEND
    message = _clean(message)
    if not message:
        _status('Type or select a message first', YELLOW); return False
    if time.time() - LAST_SEND < 1.25:
        _status('Please wait 1.25 seconds between messages', YELLOW); return False
    if not CHAT and not HUD:
        _status('Enable GAME CHAT or DRIVER HUD', YELLOW); return False
    _read_selected()
    if TARGET == 'DRIVER' and SELECTED[0] < 0:
        _status('Choose a CONNECTED driver in Race Control first', YELLOW); return False
    if HUD and len(message.encode('utf-8')) > 96:
        _status('HUD allows 96 UTF-8 bytes. Shorten message or turn HUD off.', YELLOW)
        return False
    chat_ok, hud_ok = False, False
    if CHAT:
        prefix = '' if TARGET == 'PUBLIC' else ('@ALL DRIVERS | ' if TARGET == 'ALL' else '@' + SELECTED[1] + ' | ')
        try:
            result = ac.sendChatMessage(prefix + message)
            if result == -1: raise RuntimeError('AC chat unavailable')
            chat_ok = True
        except Exception as exc:
            _status('Chat failed: ' + str(exc)[:60], YELLOW)
    if HUD:
        hud_ok = _queue_hud(message)
    if chat_ok or hud_ok:
        LAST_SEND = time.time()
        _append_log('%s [%s] %s' % (TARGET, ('CHAT+' if chat_ok else '') + ('HUD' if hud_ok else ''), message[:32]))
        _status(('Chat sent' if chat_ok else 'Chat not sent') +
                (' | HUD queued (check bridge)' if hud_ok else ' | HUD off/failed'), GREEN if chat_ok or hud_ok else YELLOW)
        return True
    return False


def _preset(i):
    def cb(*a): _send(MESSAGES[i])
    return cb


def _edit(i):
    def cb(*a):
        global EDITING
        EDITING = i
        _txt(T['edit'], MESSAGES[i])
        _txt(L['editor'], 'EDIT MESSAGE %02d' % (i + 1))
        _refresh_buttons()
        _status('Edit text, then press SAVE PRESET')
    return cb


def _save_edit(*a):
    global EDITING
    if EDITING < 0:
        _status('Click a pencil icon to select a message', YELLOW); return
    text = _clean(ac.getText(T['edit']))
    if not text:
        _status('Preset cannot be blank', YELLOW); return
    MESSAGES[EDITING] = text
    if _save_messages():
        EDITING = -1
        _txt(T['edit'], '')
        _txt(L['editor'], 'EDIT PRESET (CLICK A PENCIL)')
        _refresh_buttons()


def _send_custom(*a):
    if _send(ac.getText(T['custom'])): _txt(T['custom'], '')


def _clear_hud(*a):
    # Standalone clear action: chat messages already in AC chat cannot be erased.
    try:
        _atomic(os.path.join(_folder(), 'champ_chat_command.txt'),
                '%d|4|-1|\n' % int(time.time() * 1000))
        _status('HUD announcement cleared. Previous game chat stays visible.', GREEN)
    except Exception as exc:
        _status('HUD clear failed: ' + str(exc)[:50], RED)


def _clear_log(*a):
    LOG[:] = []
    for i in range(4): _txt(L.get('history%d' % i), '')
    _status('Local sent-message log cleared')


def _close(*a):
    try: _vis(APP, 0)
    except Exception: pass


def _show_hide(seq, state):
    try: _vis(APP, int(bool(state)))
    except Exception: pass


def acMain(ac_version):
    global APP, LAST_COMMAND
    _reload_messages()
    APP = ac.newApp('TDJ Messages')
    _size(APP, W, H)
    try:
        ac.setTitle(APP, 'TDJ MESSAGES / CHAT')
        ac.setBackgroundColor(APP, DARK[0], DARK[1], DARK[2])
        ac.setBackgroundOpacity(APP, .96)
    except Exception: pass
    # The Assetto Corsa/CSP app title bar already carries the TDJ icon and
    # title. Do not draw a second title or logo inside the content area.
    # Keep one compact HIDE control on the first content row.
    _button('close', 'HIDE', 342, 12, 57, 26, _close, PANEL, 10)
    _label('target_title', 'SEND TO', 16, 19, 180, 11, MUTED)
    for i, mode in enumerate(('PUBLIC', 'DRIVER', 'ALL')):
        _button('target_' + mode, mode, 15 + i*129, 44, 122, 30,
                _set_target(mode), BLUE if not i else PANEL, 11)
    L['target']=_button('target','LIST ▼',16,76,380,24,_pick('',101),BLUE)
    _label('note', 'DRIVER in game chat = public @name, not private DM', 16, 101, 382, 9, MUTED)
    _button('chat', 'GAME CHAT: ON', 16, 123, 184, 29, _toggle_channel('CHAT'), GREEN, 11)
    _button('hud', 'DRIVER HUD: ON', 213, 123, 184, 29, _toggle_channel('HUD'), GREEN, 11)
    _label('presets', '10 QUICK MESSAGES  (CLICK TO SEND)', 16, 160, 365, 11, YELLOW)
    for i in range(10):
        col, row = i//5, i%5
        x,y = 15 + col*195, 186 + row*36
        _button('msg%d' % i, '', x, y, 165, 31, _preset(i), PANEL, 10)
        _button('edit%d' % i, 'E', x+168, y, 26, 31, _edit(i), PANEL, 10)
    _label('editor', 'EDIT PRESET (CLICK E)', 16, 373, 372, 10, YELLOW)
    _input('edit', 16, 395, 287)
    _button('save_edit', 'SAVE PRESET', 308, 395, 91, 29, _save_edit, GREEN, 10)
    _label('custom_lbl', 'CUSTOM MESSAGE   (AR / EN)', 16, 431, 370, 11, YELLOW)
    _input('custom', 16, 453, 283)
    _button('send', 'SEND', 303, 453, 96, 29, _send_custom, BLUE, 12)
    _button('clear_hud', 'CLEAR HUD MSG', 16, 487, 185, 28, _clear_hud, RED, 10)
    _button('clear_log', 'CLEAR SENT LOG', 209, 487, 190, 28, _clear_log, PANEL, 10)
    _label('hist_head', 'SENT LOG (local only)', 16, 518, 380, 10, YELLOW)
    for i in range(2):
        _label('history%d' % i, '', 16, 537+i*19, 383, 9, MUTED)
    _label('status', 'Ready | select an output, then a message', 16, 578, 390, 10, MUTED)
    _refresh_buttons()
    _read_selected()
    # Ignore a stale toggle from the previous game session.
    try:
        with open(os.path.join(_folder(), 'chat_visibility.txt'), 'r') as f:
            LAST_COMMAND = int(f.readline().strip().split('|')[0])
    except Exception: LAST_COMMAND = -1
    return 'TDJ Messages'


def acUpdate(deltaT):
    global LAST_UI, LAST_SELECTION, LAST_COMMAND
    now = time.time()
    if now - LAST_UI < .2: return
    LAST_UI = now
    if now - LAST_SELECTION > .6:
        _read_selected()
        LAST_SELECTION = now
    try:
        with open(os.path.join(_folder(), 'chat_visibility.txt'), 'r') as f:
            raw = f.read(80).strip().split('|')
        seq, flag = int(raw[0]), int(raw[1])
        if seq > LAST_COMMAND:
            LAST_COMMAND = seq
            _show_hide(seq, flag)
    except (IOError, OSError, ValueError, IndexError): pass


def acShutdown():
    return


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
        if b in _pick_controls or b==APP: continue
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
            b=_button('listrow'+str(i),'',16,y,374 if i<10 else 122,25,_pick_action(i),BLUE)
            _pick_controls.append(b)
        
        _pick_open=True
        _pick_draw(0)
    click.picker=True
    return click

_pinned=None
def _pick_show(flag):
    for controls in (B,T,L):
        for b in controls.values():
            if b not in _pick_controls: ac.setVisible(b,flag)
def _drivers():
    rows=[]
    for i in range(min(128,ac.getCarsCount())):
        try:
            if ac.isConnected(i):
                name=_clean(ac.getDriverName(i),48)
                if name: rows.append((i,name))
        except Exception: pass
    return rows
def _pick_accept(item):
    global _pinned
    _pinned=item
    _read_selected()
    _set_target('DRIVER')()
