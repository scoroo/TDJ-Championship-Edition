-- TDJ Championship Organizer transport v2.5.7 (split Kunos-compatible events)
-- Online event, using the *existing* AC multiplayer connection. No separate server.
-- This is not a Steam authentication system: organizer app is distributed privately.
local root = os.getenv('LOCALAPPDATA')
if not root then
  local profile = os.getenv('USERPROFILE')
  if profile then root = profile .. '\\AppData\\Local' end
end
root = root and (root .. '\\TDJRaceControl\\') or nil
local poll = 0
local lastChatSeq = 0
local chatEvent = nil
local chatReady = false
local chatStatus = "CHAT LOCAL ONLY"
local lastSequence = 0
-- Previous game session's last command must never auto-trigger lights on launch.
local staleRoot=os.getenv('LOCALAPPDATA')
if staleRoot then
  local f=io.open(staleRoot .. '\\TDJRaceControl\\champ_command.txt','rb')
  if f then
    local data=f:read(64);f:close()
    lastSequence=tonumber(data and data:match('^(%d+)|')) or 0
  end
end
-- Avoid replaying an announcement from a previous AC session.
if root then
  local file=io.open(root .. 'champ_chat_command.txt','rb')
  if file then
    local first=file:read(80); file:close()
    lastChatSeq=tonumber(first and first:match('^(%d+)|')) or 0
  end
end
local status = 'LOCAL PREVIEW - network not active'
local sendEvent = nil
local eventOk = false
local lastNetworkError = nil
local networkRetry = 0
-- The original Kunos server transports CSP online events through hidden chat packets.
-- Each event must be <175 bytes and spaced by at least 200 ms.
-- A separate roster packet preserves full UTF-8 name capacity instead of truncating it.
local rosterEvent = nil
local rosterReady = false
local lastSentRoster = nil
local netQueue = {}
local netClock, nextNetSend = 0, 0
local ackTimer = 0
local function queueNet(channel, data, repeatForNew, label)
  netQueue[#netQueue+1]={channel=channel, data=data, repeatForNew=repeatForNew,
                         label=label, attempts=0}
  -- Never queue unlimited outdated packets if server is rate limiting.
  if #netQueue>30 then table.remove(netQueue,1) end
end
local function onlineSession()
  local ok,sim=pcall(ac.getSim)
  return ok and sim and sim.isOnlineRace==true
end
local function ensureTransport()
  if eventOk then return end
  if not onlineSession() then
    status = 'LOCAL PREVIEW - NOT SENT TO PLAYERS'
    return
  end
  local ok,fn=pcall(function()
    return ac.OnlineEvent({
      key = ac.StructItem.key('TDJChamp-2026-R01-V3'),
      seq = ac.StructItem.int32(),
      op = ac.StructItem.int32(),
      mode = ac.StructItem.int32(),
      lead = ac.StructItem.int32(),
      chase = ac.StructItem.int32(),
      light = ac.StructItem.int32(),
      winner = ac.StructItem.int32(),
      score = ac.StructItem.int32(),
      maxScore = ac.StructItem.int32(),
      published = ac.StructItem.int32(),
      text = ac.StructItem.string(96),
      resultCode = ac.StructItem.int32()
    }, function(sender, message) end)
  end)
  if ok and type(fn)=='function' then
    sendEvent=fn
    eventOk=true
    lastNetworkError=nil
    status='ONLINE EVENT READY'
    if ac.log then ac.log('TDJ Champ Bridge: online event ready') end
  else
    local err=tostring(ok and 'no event handle' or fn)
    status='NETWORK ERROR: '..err
    if lastNetworkError~=err and ac.log then
      ac.log('TDJ Champ Bridge: '..status)
      lastNetworkError=err
    end
  end
end
local function ensureRosterEvent()
  if rosterReady or not onlineSession() then return end
  local ok,fn=pcall(function()
    return ac.OnlineEvent({
      key=ac.StructItem.key('TDJChampRoster-2026-R01-V1'),
      seq=ac.StructItem.int32(),
      leadName=ac.StructItem.string(40),
      chaseName=ac.StructItem.string(40)
    }, function(sender, event) end)
  end)
  if ok and type(fn)=='function' then
    rosterEvent=fn
    rosterReady=true
    if ac.log then ac.log('TDJ Champ Bridge: roster event ready') end
  elseif ac.log then
    ac.log('TDJ Champ Bridge: roster event unavailable: '..tostring(fn))
  end
end
ensureTransport()
ensureRosterEvent()

local function writeText(path, data)
  local f = io.open(path, 'wb')
  if f then f:write(data); f:close() end
end
local function readText(path)
  local f = io.open(path, 'rb')
  if not f then return nil end
  local str = f:read('*a')
  f:close()
  return str
end
local function hexDecode(s, maxBytes)
  if type(s) ~= 'string' or #s > 2*(maxBytes or 96) or (#s % 2) ~= 0 then return '' end
  return (s:gsub('..', function(h)
    local n = tonumber(h, 16)
    return n and string.char(n) or ''
  end))
end
local function toSession(index)
  index = tonumber(index) or -1
  if index < 0 or index > 127 then return -1 end
  local car = ac.getCar(index)
  if not car or car.isConnected == false then return -1 end
  return tonumber(car.sessionID) or -1
end
local opNumbers = {S=1, L=2, M=3, R=4, C=5, N=6}
local modeNumbers = {T=1, S=2, Q=3,P=2}
local function process(raw)
  raw = raw:gsub('[\r\n]+$', '')
  local t = {}
  for value in (raw .. '|'):gmatch('(.-)|') do t[#t + 1] = value end
  if #t < 14 then return end
  local seq = tonumber(t[1])
  if not seq or seq <= lastSequence then return end
  lastSequence = seq
  local kind = t[2]
  local op = opNumbers[kind]
  if not op then return end
  if not onlineSession() then
    status = 'LOCAL PREVIEW - NOT SENT TO PLAYERS'
    return
  end
  ensureTransport()
  if not eventOk or not sendEvent then
    -- Keep the real error from ensureTransport() for troubleshooting.
    return
  end
  local values = {
    seq = seq % 1000000000,
    op = op,
    mode = modeNumbers[t[3]] or 1,
    lead = toSession(t[4]),
    chase = toSession(t[5]),
    light = tonumber(t[6]) or 0,
    winner = toSession(t[7]),
    score = tonumber(t[8]) or 0,
    maxScore = tonumber(t[9]) or 100,
    published = tonumber(t[10]) or 0,
    text = hexDecode(t[11],96),
    resultCode = tonumber(t[14]) or 0
  }
  -- 140-byte championship event, safely below the original-server 175-byte cap.
  -- Announcements are transient; state/results repeat for new connections.
  for i=#netQueue,1,-1 do
    local p=netQueue[i]
    if p.channel=='state' and p.data.op==2 and p.data.light~=values.light then
      table.remove(netQueue,i)
    end
  end
  queueNet('state', values, kind ~= 'M', 'CHAMP '..kind)
  local leadName=hexDecode(t[12],40)
  local chaseName=hexDecode(t[13],40)
  local rosterKey=leadName .. '\0' .. chaseName
  if lastSentRoster~=rosterKey or kind=='S' then
    ensureRosterEvent()
    if rosterReady then
      -- 84-byte roster event preserving full 40-byte names.
      queueNet('roster', {seq=values.seq,leadName=leadName,chaseName=chaseName},
               true, 'ROSTER')
      lastSentRoster=rosterKey
    else
      status='ROSTER EVENT NOT READY'
    end
  end
  status = 'QUEUED '..kind..' #'..tostring(values.seq)
end
-- A separate small broadcast event for the optional detached chat window.
-- Existing championship packets, camera helper and START sequence are untouched.
local function ensureChatEvent()
  if chatReady then return end
  if not onlineSession() then
    chatStatus='CHAT: LOCAL PREVIEW'
    return
  end
  local ok,fn=pcall(function()
    return ac.OnlineEvent({
      key=ac.StructItem.key('TDJChat-2026-R01-V1'),
      seq=ac.StructItem.int32(), mode=ac.StructItem.int32(),
      target=ac.StructItem.int32(), text=ac.StructItem.string(96)
    },function(sender,data) end)
  end)
  if ok and type(fn)=='function' then
    chatEvent=fn
    chatReady=true
    chatStatus='CHAT EVENT READY'
  else
    chatStatus='CHAT NETWORK ERROR: '..tostring(fn)
  end
end
local function processChat(raw)
  if not raw or #raw>512 then return end
  local t={}
  for part in (raw:gsub('[\r\n]+$','') .. '|'):gmatch('(.-)|') do
    t[#t+1]=part
  end
  if #t<4 then return end
  local seq=tonumber(t[1])
  if not seq or seq<=lastChatSeq then return end
  lastChatSeq=seq
  if not onlineSession() then
    chatStatus='CHAT: LOCAL PREVIEW, NOT SENT'
    return
  end
  ensureChatEvent()
  if not chatReady or not chatEvent then return end
  local mode=tonumber(t[2]) or 1
  local target=mode==2 and toSession(t[3]) or -1
  if mode==2 and target<0 then
    chatStatus='CHAT: TARGET DISCONNECTED'
    return
  end
  local text=(mode==4) and '' or hexDecode(t[4],96)
  queueNet('chat',{seq=seq%1000000000,mode=mode,target=target,text=text},
           false,'CHAT')
  chatStatus='CHAT QUEUED #'..tostring(seq)
end
local function pumpNetQueue()
  if not onlineSession() or netClock<nextNetSend or #netQueue==0 then return end
  local p=netQueue[1]
  local fn=p.channel=='state' and sendEvent or
           (p.channel=='roster' and rosterEvent or chatEvent)
  if not fn then return end
  local ok,result=pcall(fn,p.data,p.repeatForNew)
  if ok and result~=false then
    if p.channel=='chat' then
      chatStatus='CHAT SUBMITTED #'..tostring(p.data.seq)
    else
      status=p.label..' SUBMITTED #'..tostring(p.data.seq)
    end
    table.remove(netQueue,1)
    nextNetSend=netClock+0.32
  else
    p.attempts=p.attempts+1
    nextNetSend=netClock+0.48
    if p.attempts>=7 then
      local failure='NETWORK SEND FAILED: '..p.label..' '..tostring(result)
      if p.channel=='chat' then chatStatus=failure else status=failure end
      if ac.log then ac.log('TDJ Champ Bridge: '..failure) end
      table.remove(netQueue,1)
    end
  end
end
function script.update(dt)
  dt=math.max(0,tonumber(dt) or 0)
  netClock=netClock+dt
  if onlineSession() then
    if not chatReady then ensureChatEvent() end
    if not rosterReady then ensureRosterEvent() end
    if not eventOk then
      networkRetry=networkRetry+dt
      if networkRetry>=3 then
        networkRetry=0
        ensureTransport()
      end
    end
  else
    -- Never submit stale championship commands after joining a different session.
    if #netQueue>0 then netQueue={} end
  end
  poll=poll+dt
  if poll>=0.12 and root then
    poll=0
    local raw=readText(root..'champ_command.txt')
    if raw then process(raw) end
    local chatRaw=readText(root..'champ_chat_command.txt')
    if chatRaw then processChat(chatRaw) end
  end
  pumpNetQueue()
  ackTimer=ackTimer+dt
  if root and ackTimer>=0.5 then
    ackTimer=0
    writeText(root..'champ_ack.txt',status)
  end
end
function script.windowInfo()
  ui.text('TDJ Championship Bridge')
  ui.text(status)
  ui.text(chatStatus)
  ui.textWrapped('Online events use your existing Assetto Corsa server. Driver package must be installed on players PCs.')
end
