-- TDJ Championship Organizer transport v0.2 (manual driver names/results/recall)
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
      key = ac.StructItem.key('TDJChamp-2026-R01-V2'),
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
      leadName = ac.StructItem.string(40),
      chaseName = ac.StructItem.string(40),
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
ensureTransport()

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
local modeNumbers = {T=1, S=2, Q=3}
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
    leadName = hexDecode(t[12],40),
    chaseName = hexDecode(t[13],40),
    resultCode = tonumber(t[14]) or 0
  }
  -- For all state/result signals, repeat latest event for new connections.
  -- Announcements are transient and should not replay to new arrivals.
  local ok, result = pcall(sendEvent, values, kind ~= 'M')
  if ok and result ~= false then
    status = 'SUBMITTED ' .. kind .. ' #' .. tostring(values.seq)
  else
    status = 'SEND FAILED: ' .. tostring(result)
  end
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
  local ok,result=pcall(chatEvent,{
    seq=seq%1000000000,mode=mode,target=target,text=text
  },false)
  chatStatus=ok and result~=false and ('CHAT SUBMITTED #'..tostring(seq))
               or ('CHAT SEND FAILED: '..tostring(result))
end
function script.update(dt)
  if not chatReady and onlineSession() then ensureChatEvent() end
  if not eventOk and onlineSession() then
    networkRetry=networkRetry+math.max(0,tonumber(dt) or 0)
    if networkRetry>=3 then
      networkRetry=0
      ensureTransport()
    end
  end
  poll = poll + dt
  if poll < 0.12 then return end
  poll = 0
  if not root then return end
  local raw = readText(root .. 'champ_command.txt')
  if raw then process(raw) end
  local chatRaw=readText(root .. 'champ_chat_command.txt')
  if chatRaw then processChat(chatRaw) end
  if os.clock() % 2 < 0.13 then
    writeText(root .. 'champ_ack.txt', status)
  end
end
function script.windowInfo()
  ui.text('TDJ Championship Bridge')
  ui.text(status)
  ui.text(chatStatus)
  ui.textWrapped('Online events use your existing Assetto Corsa server. Driver package must be installed on players PCs.')
end
