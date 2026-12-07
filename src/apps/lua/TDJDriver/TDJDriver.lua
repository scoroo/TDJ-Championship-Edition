-- TDJ Championship v2.4.8: Start Lights behaviour traced from actual 2026-11-24 video.
-- Recorded START: OFF -> R--- (1s) -> RR-- (1s) -> RRR- (1s) -> ---G (2s) -> OFF.
-- Audio verified against Start_Lights original MP3s: shortBeep x3 then longBeep x1.
-- Recorded manual YELLOW: YYYY with longBeep repeating approximately every 2s.
-- Manual RED/STOP uses RRRR based on organizer's stated requirement (not shown in clip).
-- No invented simultaneous red-to-green fade. Other TDJ features unchanged.
local state={seq=-1,mode=1,lead=-1,chase=-1,leadName='',chaseName='',light=0,winner=-1,score=0,maxScore=100,
  result='',resultTime=-1000,announcement='',announceTime=-1000,published=0,online=false,messageCleared=false}
local eventError=nil
local preferences = ac.storage({startVolume = 45, backgroundOpacity = 100, themeIndex = 1})
local audioPlayers={}
local yellowElapsed=0
-- The audio files are byte-identical to the supplied Start_Lights.rar sounds.
-- Keep sound source independent from the visual lamp layout.
local function tone(name)
  local filename=(name=='short') and 'shortBeep.mp3' or ((name=='long') and 'longBeep.mp3' or nil)
  if not filename then return end
  local ok,err=pcall(function()
    local player=audioPlayers[filename]
    if not player then
      player=ui.MediaPlayer()
      player:setSource('./'..filename):setAutoPlay(false)
      audioPlayers[filename]=player
    end
    local volume = math.max(0, math.min(100, preferences.startVolume))
    player:setVolume(volume / 100)
    if volume > 0 then player:play() end
  end)
  if not ok and ac.log then ac.log('TDJ Driver audio: '..tostring(err)) end
end
-- Stage IDs shared with TDJ Organizer Python and TDJChampBridge.
-- 0 idle/off, 1 red 1, 2 red 2, 3 red 3, 4 fourth green GO,
-- 5 manual red STOP, 6 manual yellow, 7 manual HOLD (all red).
local function applyLight(stage)
  stage=math.max(0,math.min(7,tonumber(stage) or 0))
  if stage~=state.light then
    state.light=stage
    yellowElapsed=0
    if stage>=1 and stage<=3 then tone('short')
    elseif stage==4 or stage==6 or stage==7 then tone('long') end
  end
end
local function updateYellowSound(dt)
  if state.light~=6 then return end
  yellowElapsed=yellowElapsed+math.max(0,tonumber(dt) or 0)
  if yellowElapsed>=2.0 then
    yellowElapsed=yellowElapsed%2.0
    tone('long')
  end
end
local resultByCode = {[1]='LEAD',[2]='CHASE',[3]='OMT',[4]='PASS',
  [5]='FAIL',[6]='SCORE',[7]='ZERO'}
local function applyEvent(event)
  if not event then return end
  local seq=tonumber(event.seq) or -1
  if seq<=state.seq then return end
  state.seq=seq; state.online=true
  state.mode=tonumber(event.mode) or 1
  state.lead=tonumber(event.lead) or -1
  state.chase=tonumber(event.chase) or -1
  -- Network state packets omit long names to stay below the original AC server
  -- packet cap. Organizer-local preview still contains the names directly.
  if event.leadName~=nil then state.leadName=tostring(event.leadName) end
  if event.chaseName~=nil then state.chaseName=tostring(event.chaseName) end
  applyLight(event.light)
  state.winner=tonumber(event.winner) or -1
  state.score=tonumber(event.score) or 0
  state.maxScore=math.max(1,tonumber(event.maxScore) or 100)
  state.published=tonumber(event.published) or 0
  -- Keep results through SYNC, messages, and new light commands; only an explicit
  -- HIDE or new round clears them. This also restores results for late joiners.
  local newResult=state.published==1 and (resultByCode[tonumber(event.resultCode) or 0] or '') or ''
  if event.op==4 and newResult~='' then
    state.resultTime=os.clock()
    state.announcement=''
    state.messageCleared=true
  end
  state.result=newResult
  if event.op==3 then
    state.announcement=tostring(event.text or '')
    state.announceTime=os.clock()
    state.messageCleared=false
  elseif event.op==5 then
    state.announcement=''
    state.announceTime=-1000
    state.messageCleared=true
  elseif event.op==6 then
    state.announcement=''
    state.announceTime=-1000
    state.messageCleared=false
    state.result=''
  end
end

-- Detached message channel. This does not alter the race mode, start lights or score.
local chatSeq=-1
local function applyChat(event, localPreview)
  if not event then return end
  local seq=tonumber(event.seq) or -1
  if seq<=chatSeq then return end
  chatSeq=seq
  local mode=tonumber(event.mode) or 1
  if mode==2 and not localPreview then
    local own=ac.getCar(0)
    local ownID=own and tonumber(own.sessionID) or -1
    if ownID<0 or tonumber(event.target)~=ownID then return end
  end
  -- An announcement can arrive before the first SYNC; show it immediately.
  state.online=true
  if mode==4 then
    state.announcement=''
    state.announceTime=-1000
    state.messageCleared=true
    return
  end
  local text=tostring(event.text or '')
  if text=='' then return end
  state.announcement=text
  state.announceTime=os.clock()
  state.messageCleared=false
end
local chatRegistered=false
local chatRetry=0
local function registerChatNetwork()
  if chatRegistered then return end
  local ok,sim=pcall(ac.getSim)
  if not ok or not sim or sim.isOnlineRace~=true then return end
  local success,handle=pcall(function()
    return ac.OnlineEvent({
      key=ac.StructItem.key('TDJChat-2026-R01-V1'),
      seq=ac.StructItem.int32(),mode=ac.StructItem.int32(),
      target=ac.StructItem.int32(),text=ac.StructItem.string(96)
    },function(sender,event) applyChat(event,false) end)
  end)
  if success and type(handle)=='function' then
    chatRegistered=true
  elseif ac.log then
    ac.log('TDJ Driver: chat transport not ready: '..tostring(handle))
  end
end
-- ac.OnlineEvent is available in online sessions; offline Practice/Replay must
-- never hide local messages/results behind a network error banner.
local networkReady=false
local networkRetry=0
local lastLoggedNetworkError=nil
local function onlineSession()
  local ok,sim=pcall(ac.getSim)
  return ok and sim and sim.isOnlineRace==true
end
local function registerNetwork()
  if networkReady or not onlineSession() then return end
  local ok,handle=pcall(function()
    return ac.OnlineEvent({
      key=ac.StructItem.key('TDJChamp-2026-R01-V3'),
      seq=ac.StructItem.int32(),op=ac.StructItem.int32(),mode=ac.StructItem.int32(),
      lead=ac.StructItem.int32(),chase=ac.StructItem.int32(),light=ac.StructItem.int32(),
      winner=ac.StructItem.int32(),score=ac.StructItem.int32(),maxScore=ac.StructItem.int32(),
      published=ac.StructItem.int32(),text=ac.StructItem.string(96),
      resultCode=ac.StructItem.int32()
    },function(sender,event) applyEvent(event) end)
  end)
  if ok and type(handle)=='function' then
    networkReady=true
    eventError=nil
    lastLoggedNetworkError=nil
    if ac.log then ac.log('TDJ Driver: online event registration ready') end
  else
    eventError=tostring(ok and 'no event handle' or handle)
    if lastLoggedNetworkError~=eventError and ac.log then
      ac.log('TDJ Driver: online event registration failed: '..eventError)
      lastLoggedNetworkError=eventError
    end
  end
end
-- A second 84-byte event carries the full driver names; this is also replayed
-- to late joiners independently of the championship-state event.
local rosterRegistered=false
local rosterSeq=-1
local function registerRosterNetwork()
  if rosterRegistered or not onlineSession() then return end
  local ok,handle=pcall(function()
    return ac.OnlineEvent({
      key=ac.StructItem.key('TDJChampRoster-2026-R01-V1'),
      seq=ac.StructItem.int32(),
      leadName=ac.StructItem.string(40),chaseName=ac.StructItem.string(40)
    },function(sender,event)
      local seq=tonumber(event.seq) or -1
      if seq<=rosterSeq then return end
      rosterSeq=seq
      state.leadName=tostring(event.leadName or '')
      state.chaseName=tostring(event.chaseName or '')
      state.online=true
    end)
  end)
  if ok and type(handle)=='function' then
    rosterRegistered=true
    if ac.log then ac.log('TDJ Driver: roster event registration ready') end
  elseif ac.log then
    ac.log('TDJ Driver: roster event registration failed: '..tostring(handle))
  end
end
-- TDJ v1.2: second transport over regular Assetto Corsa chat.
-- CSP OnlineEvent remains first choice; this fallback is useful if a server
-- drops large event packets or disables the optional network feature.
-- Technical chat lines are consumed and hidden by modern CSP when supported.
local chatFallbackAvailable=false
local chatFallbackError=nil
local fallbackAnnouncementSeq=-1
local function fromHex(hex,maxBytes)
  if type(hex)~='string' or #hex>maxBytes*2 or #hex%2~=0 then return '' end
  if hex:find('[^0-9a-fA-F]') then return '' end
  return (hex:gsub('..',function(pair)
    return string.char(tonumber(pair,16) or 32)
  end))
end
local function parseFallback(message)
  if type(message)~='string' or message:sub(1,6)~='TDJC1|' then return false end
  local tokens={}
  for token in (message..'|'):gmatch('(.-)|') do
    tokens[#tokens+1]=token
  end
  if #tokens<4 then return true end
  local kind=tokens[2]
  local seq=tonumber(tokens[3])
  if not seq or seq<0 then return true end
  if kind=='S' and #tokens>=10 then
    local data={
      seq=seq,op=tonumber(tokens[4]) or 1,
      mode=tonumber(tokens[5]) or 1,
      light=tonumber(tokens[6]) or 0,
      score=tonumber(tokens[7]) or 0,
      maxScore=tonumber(tokens[8]) or 100,
      published=tonumber(tokens[9]) or 0,
      resultCode=tonumber(tokens[10]) or 0
    }
    applyEvent(data)
  elseif kind=='N' and #tokens>=5 and seq>rosterSeq then
    rosterSeq=seq
    state.leadName=fromHex(tokens[4],40)
    state.chaseName=fromHex(tokens[5],40)
    state.online=true
  elseif kind=='A' and #tokens>=4 and seq>=fallbackAnnouncementSeq and seq>=state.seq then
    fallbackAnnouncementSeq=seq
    local text=fromHex(tokens[4],90)
    if text~='' then
      state.announcement=text
      state.announceTime=os.clock()
      state.messageCleared=false
      state.online=true
    end
  end
  return true
end
if type(ac.onChatMessage)=='function' then
  local ok,err=pcall(function()
    ac.onChatMessage(function(message,senderCarIndex,senderSessionID)
      if parseFallback(message) then
        -- Returning true hides the technical control line on supported CSP.
        return true
      end
    end)
  end)
  chatFallbackAvailable=ok
  if not ok then chatFallbackError=tostring(err) end
else
  chatFallbackError='ac.onChatMessage is missing from this CSP build'
end
if chatFallbackError and ac.log then
  ac.log('TDJ Driver chat fallback unavailable: '..chatFallbackError)
end

-- Only register transport when online; local organizer HUD uses its own file bridge.
registerNetwork()
registerRosterNetwork()
local function updateNetwork(dt)
  if networkReady or not onlineSession() then return end
  networkRetry=networkRetry+math.max(0,tonumber(dt) or 0)
  if networkRetry>=3 then
    networkRetry=0
    registerNetwork()
  end
end

local function carName(session)
  if not session or session<0 then return '--' end
  local sim=ac.getSim()
  local count=tonumber(sim and sim.carsCount) or 0
  for i=0,math.min(127,count-1) do
    local car=ac.getCar(i)
    if car and car.isConnected~=false and tonumber(car.sessionID)==session then
      return tostring(ac.getDriverName(i) or 'DRIVER')
    end
  end
  return 'DRIVER #'..tostring(session)
end
local function driverName(role)
  local explicit=role=='lead' and state.leadName or state.chaseName
  if explicit and explicit~='' then return explicit end
  return carName(role=='lead' and state.lead or state.chase)
end
local function headline()
  -- Connection faults are logged, not shown over a marshal announcement.
  if not state.online then return 'WAITING FOR ORGANIZER' end
  -- Recall is urgent: always override the result or older announcement.
  if state.light==7 then return 'RETURN TO START LINE  |  العودة إلى خط الانطلاق' end
  if state.light==5 then return 'STOP  |  توقف' end
  if state.announcement~='' and state.announceTime>=state.resultTime then
    return state.announcement
  end
  if state.published==1 and state.result~='' then
    local code=state.result
    if code=='LEAD' then return driverName('lead')..' WINS' end
    if code=='CHASE' then return driverName('chase')..' WINS' end
    if code=='SCORE' then return 'QUALIFYING: '..state.score..' / '..state.maxScore end
    if code=='OMT' then return 'ONE MORE TIME' end
    if code=='ZERO' then return 'ZERO RUN' end
    if code=='PASS' then return 'PASS' end
    if code=='FAIL' then return 'FAIL' end
    return code
  end
  -- PUBLISH must be visible even if the last manual GO/YELLOW lamp is still lit.
  -- STOP and RECALL remain emergency overrides above the results section.
  if state.light==4 then return 'GO!  |  انطلق' end
  if state.light==6 then return 'YELLOW — GET READY  |  استعد' end
  if state.light>=1 and state.light<=3 then return 'START SEQUENCE  |  انتظر الأخضر' end
  if state.announcement~='' then return state.announcement end
  if state.messageCleared then return '' end
  if state.mode==4 then return 'PRACTICE RUN  |  جولة تجريبية' end
  if state.mode==3 then return 'QUALIFYING RUN  |  الجولة التأهيلية' end
  if state.mode==2 then return 'SOLO RUN  |  الجولة الفردية' end
  return 'DRIVERS TO START LINE  |  توجه إلى خط الانطلاق'
end

local hudScale = 1
local function point(x, y)
  return vec2(x * hudScale, y * hudScale)
end
local function background(r,g,b,alpha)
  return rgbm(r,g,b,alpha * preferences.backgroundOpacity / 100)
end
local function paintText(t,size,x,y,color,center,maxWidth)
  size = size * hudScale
  if maxWidth then maxWidth = maxWidth * hudScale end
  t=tostring(t or '')
  if maxWidth then
    -- Use font metrics where supported; no tiny fixed font for announcements.
    if ui.measureDWriteText then
      local success,measured=pcall(ui.measureDWriteText,t,size)
      if success and measured and measured.x then
        while measured.x>maxWidth and size>16 * hudScale do
          size=size-1
          success,measured=pcall(ui.measureDWriteText,t,size)
          if not success or not measured or not measured.x then break end
        end
      end
    else
      size=math.max(17 * hudScale, math.min(size, maxWidth / math.max(1,#t*.52)))
    end
  end
  if center then
    local success,measured=pcall(function() return ui.measureDWriteText(t,size) end)
    if success and measured and measured.x then x=x-measured.x/(2*hudScale) end
  end
  if ui.dwriteDrawText then
    if preferences.backgroundOpacity < 55 then
      local edge = rgbm(0,0,0,1)
      local origin = math.max(5,x)
      for _,offset in ipairs({{-1,0},{1,0},{0,-1},{0,1}}) do
        ui.dwriteDrawText(t,size,point(origin+offset[1],y+offset[2]),edge)
      end
    end
    local done=pcall(ui.dwriteDrawText,t,size,point(math.max(5,x),y),color)
    if done then return end
  end
  ui.setCursor(point(math.max(5,x),y));ui.text(t)
end
local themes = {
  {name='Classic', colors={rgbm(0.99,0.68,0.09,1),rgbm(0.77,0.98,0.20,1),
  rgbm(0.27,0.91,0.62,1),rgbm(0.21,0.71,0.93,1),rgbm(0.84,0.31,0.99,1)}},
  {name='Carbon', dark=true, colors={rgbm(.09,.10,.12,1),rgbm(.23,.25,.27,1),rgbm(.09,.10,.12,1)}},
  {name='Midnight Blue', dark=true, colors={rgbm(.04,.09,.19,1),rgbm(.10,.32,.48,1),rgbm(.04,.09,.19,1)}},
  {name='Desert Sand', colors={rgbm(.78,.62,.42,1),rgbm(.97,.87,.66,1),rgbm(.81,.66,.45,1)}}
}
local function currentThemeIndex()
  local index = tonumber(preferences.themeIndex)
  return themes[index] and index or 1
end
local white=rgbm(1,1,1,1)

local RED=rgbm(1,.08,.13,1)
local YELLOW=rgbm(1,.89,.02,1)
local GREEN=rgbm(.35,1,.04,1)
local function gradientColor(t, colors)
  local position = t * (#colors-1)
  local n = math.min(#colors-1, math.floor(position)+1)
  local a = position-(n-1)
  local c1,c2=colors[n],colors[n+1]
  return background(c1.r+(c2.r-c1.r)*a,c1.g+(c2.g-c1.g)*a,c1.b+(c2.b-c1.b)*a,1)
end
-- Reference video: first three red lamps fill left-to-right; GO lights only fourth green.
-- Manual RED/STOP: all four red. Manual YELLOW: all four yellow.
local OFF=rgbm(.29,.31,.34,1)
local function lampColor(i)
  local stage=state.light
  if stage>=1 and stage<=3 then return i<=stage and RED or OFF end
  if stage==4 then return i==4 and GREEN or OFF end
  if stage==5 or stage==7 then return RED end
  if stage==6 then return YELLOW end
  return OFF
end
function script.windowMain(dt)
  -- Preserve the existing 960x112 readable HUD dimensions and placement.
  local w,h=960,124
  local space = ui.windowSize()
  hudScale = math.max(0.1,math.min(space.x/w, space.y/h))
  local theme = themes[currentThemeIndex()]
  local caption = (theme.dark or preferences.backgroundOpacity < 55) and white or rgbm(0,0,0,1)
  ui.drawRectFilled(point(0,0),point(w,h),background(.05,.06,.08,.91),23*hudScale)
  for i=0,47 do
    local x=9+i*(942/48)
    ui.drawRectFilled(point(x,9),point(x+942/48+0.8,91),gradientColor((i+.5)/48, theme.colors),0)
  end
  -- Inner dark panels match the Start Lights reference bar.
  ui.drawRectFilled(point(28,46),point(265,77),background(.07,.08,.09,.95),8*hudScale)
  ui.drawRectFilled(point(695,46),point(932,77),background(.07,.08,.09,.95),8*hudScale)
  ui.drawRectFilled(point(365,11),point(595,48),background(0,0,0,0.97),19*hudScale)
  local chasemode=state.mode==1
  local left=chasemode and driverName('chase') or driverName('lead')
  local right=chasemode and driverName('lead') or (state.mode==3 and 'QUALIFYING' or state.mode==4 and 'جولة تجريبية' or 'SOLO RUN')
  paintText(chasemode and 'CHASE' or 'DRIVER',25,146,12,caption,true,240)
  paintText(chasemode and 'LEAD' or (state.mode==3 and 'QUALIFYING' or state.mode==4 and 'PRACTICE RUN' or 'SOLO'),25,813,12,caption,true,240)
  -- DWrite visually renders lower than its Y anchor. Use Y=41 to center
  -- both driver names within their 46..77 dark strips (not beneath them).
  paintText(left,25,146,41,rgbm(1,.97,.15,1),true,215)
  paintText(right,25,813,41,rgbm(1,.97,.15,1),true,215)
  for i=1,4 do
    local center=point(397+(i-1)*54.5,29)
    ui.drawCircleFilled(center,17*hudScale,lampColor(i))
    if ui.drawCircle then ui.drawCircle(center,17.4*hudScale,rgbm(.06,.07,.09,.9),2*hudScale) end
  end
  -- Real OAA badge to the LEFT of the original Oman Digital Motorsports wordmark.
  -- A compact center-only placement keeps names, lamps and announcements unobstructed.
  -- Image lies directly under start lights and over message strip.
  if ui.drawImage then
    local ok=pcall(ui.drawImage,'./championship_logos.png',point(368,49),point(592,92),white)
    if not ok and ac.log and not state._logoErrorLogged then
      state._logoErrorLogged=true
      ac.log('TDJ Driver: logo image unavailable')
    end
  end
  ui.drawRectFilled(point(9,93),point(951,121),background(.12,.13,.15,.98),6*hudScale)
  local message=headline()
  local msgSize=#message<=46 and 24 or 20
  -- Lift the message slightly for balanced upper/lower padding.
  if message~='' then paintText(message,msgSize,480,87,white,true,910) end
end


function script.windowOptions()
  local index = currentThemeIndex()
  ui.text('HUD 1.8  |  Background theme')
  for i,theme in ipairs(themes) do
    if i==2 or i==4 then ui.sameLine() end
    local label = (index==i and '> ' or '') .. theme.name
    if ui.button(label,vec2(130,23)) then preferences.themeIndex=i end
  end
  local volume = ui.slider('Start light volume', preferences.startVolume, 0, 100, '%.0f%%')
  volume = math.floor(volume + 0.5)
  if volume ~= preferences.startVolume then
    preferences.startVolume = volume
    for _,player in pairs(audioPlayers) do player:setVolume(volume/100) end
  end
  if ui.button('Test beep') then tone('short') end
  local opacity = ui.slider('Background opacity', preferences.backgroundOpacity, 0, 100, '%.0f%%')
  opacity = math.floor(opacity + 0.5)
  if opacity ~= preferences.backgroundOpacity then preferences.backgroundOpacity = opacity end
  ui.text('Resize the HUD by dragging its lower-right corner.')
end

-- Organizer edition only: same driver HUD also displays OWN local messages.
-- CSP OnlineEvent broadcasts might not echo back to the sender; local state fixes that.
-- No external process or second server needed.
local localFolder = os.getenv('LOCALAPPDATA')
if not localFolder then
  local p = os.getenv('USERPROFILE')
  if p then localFolder = p .. '\\AppData\\Local' end
end
local commandFile = localFolder and (localFolder .. '\\TDJRaceControl\\champ_command.txt') or nil
local chatCommandFile = localFolder and (localFolder .. '\\TDJRaceControl\\champ_chat_command.txt') or nil
local localChatSeq=-1

local localLastSequence = -1
if commandFile then
  local prior=io.open(commandFile,'rb')
  if prior then
    local data=prior:read(50);prior:close()
    local old=tonumber(data and data:match('^(%d+)|'))
    if old then localLastSequence=old end
  end
end
if chatCommandFile then
  local previous=io.open(chatCommandFile,'rb')
  if previous then
    local data=previous:read(60);previous:close()
    local old=tonumber(data and data:match('^(%d+)|'))
    if old then localChatSeq=old end
  end
end
local pollLocal = 0
local function decodeHex(data)
  if not data or #data % 2 ~= 0 or #data > 192 then return '' end
  return (data:gsub('..',function(v) return string.char(tonumber(v,16) or 32) end))
end
local function carSession(index)
  index = tonumber(index) or -1
  if index < 0 or index > 127 then return -1 end
  local car = ac.getCar(index)
  return car and tonumber(car.sessionID) or -1
end
local function readLocalCommand()
  if not commandFile then return end
  local f=io.open(commandFile,'rb')
  if not f then return end
  local raw=f:read('*a'); f:close()
  if type(raw)~='string' or #raw>1024 then return end
  local t={}
  for chunk in (raw:gsub('[\r\n]+$','') .. '|'):gmatch('(.-)|') do
    t[#t+1]=chunk
  end
  if #t<14 then return end
  local seq=tonumber(t[1])
  if not seq or seq<=localLastSequence then return end
  localLastSequence=seq
  -- The command file stores car indices for the local process.
  -- The network stream stores session IDs, so convert here for identical display.
  local event={
    seq=seq, op=({S=1,L=2,M=3,R=4,C=5,N=6})[t[2]] or 1,
    mode=t[15]=='P' and 4 or ({T=1,S=2,Q=3,P=4})[t[3]] or 1,
    lead=carSession(t[4]),chase=carSession(t[5]),light=tonumber(t[6]) or 0,
    winner=carSession(t[7]),score=tonumber(t[8]) or 0,
    maxScore=tonumber(t[9]) or 100,
    published=tonumber(t[10]) or 0,
    text=decodeHex(t[11]),
    leadName=decodeHex(t[12]),chaseName=decodeHex(t[13]),
    resultCode=tonumber(t[14]) or 0
  }
  applyEvent(event)

end
local function readLocalChat()
  if not chatCommandFile then return end
  local f=io.open(chatCommandFile,'rb')
  if not f then return end
  local raw=f:read('*a'); f:close()
  if type(raw)~='string' or #raw>512 then return end
  local t={}
  for x in (raw:gsub('[\r\n]+$','') .. '|'):gmatch('(.-)|') do t[#t+1]=x end
  if #t<4 then return end
  local seq=tonumber(t[1])
  if not seq or seq<=localChatSeq then return end
  localChatSeq=seq
  applyChat({seq=seq%1000000000,mode=tonumber(t[2]) or 1,
             target=carSession(t[3]),text=decodeHex(t[4])},true)
end
function script.update(dt)
  updateYellowSound(dt)
  updateNetwork(dt)
  if not chatRegistered or not rosterRegistered then
    chatRetry=chatRetry+math.max(0,tonumber(dt) or 0)
    if chatRetry>=3 then
      chatRetry=0
      if not chatRegistered then registerChatNetwork() end
      if not rosterRegistered then registerRosterNetwork() end
    end
  end
  pollLocal=pollLocal+(dt or 0)
  if pollLocal >= 0.08 then
    pollLocal=0
    pcall(readLocalCommand)
    pcall(readLocalChat)
  end
end
