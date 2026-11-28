-- TDJ Race Bridge v2.4.10: v2.4.8 CAMERA/MOUSE RESTORED + deferred replay toggle.
-- DRIFT is not a fake native camera selection. Return OK only after ac.grabCamera succeeded.
-- Other camera types, replay toggle and recording are preserved from previous version.
local root = os.getenv('LOCALAPPDATA')
if not root then
  local profile = os.getenv('USERPROFILE')
  if profile then root = profile .. '\\AppData\\Local' end
end
root = root and (root .. '\\TDJRaceControl\\') or nil
local lastCmd = 0
local replayWas=nil
local replayCooldown=0
local elapsed=0
local replayGuardUntil=0
local pendingReplayToggle=nil
local pendingReplayAt=0
local poll, heartbeat, paramsPoll = 0, 0, 0
local status = root and 'READY 2.4.10' or 'LOCALAPPDATA UNAVAILABLE'
local grab = nil
local watchedCar = nil
local smoothDir = nil
-- Networked cars can jump a few centimetres between server updates.
-- Filter target position, velocity, direction and final camera pose separately.
local filteredPos = nil
local filteredVelocity = nil
local filteredHeading = nil
local cameraPos = nil
local cameraAim = nil
local distance, pitch, roll = 6, 12, 0
local followSmooth, mouseSensitivity, zoomStep = 65, 50, 50
local mouseEnabled, lockAngle = true, false
local yawOffset, pitchOffset = 0, 0
local lastWheelTick = 0
local dirLocked = nil
local mouseLastError = nil
local lastWinMouseSeq = 0
local mouseInputSource = 'NOT DETECTED'
local baseDistanceFromSettings = nil
local baseYawFromSettings = nil
local inputFeedbackAt = 0
local mouseReadTimer = 0.1 -- Poll the optional mouse file up to ~75 Hz, not every high-FPS frame.
local clamp = function(v, lo, hi) return math.max(lo, math.min(hi, v)) end

local function readText(path)
  local f = io.open(path, 'rb')
  if not f then return nil end
  local data = f:read('*a')
  f:close()
  return data
end
local function writeText(path, value)
  local f = io.open(path, 'wb')
  if f then f:write(value); f:close() end
end

-- A stale command from the prior run must not restart replay or re-grab camera.
if root then
  local old=readText(root .. 'bridge_command.txt')
  local seq=old and tonumber(old:match('^(%d+)|'))
  if seq then lastCmd=seq end
end
local function closeGrab()
  -- Immediately clear the grab reference, then dispose the previous handle.
  -- Avoid a stale camera being updated while replay is switching states.
  local old = grab
  grab = nil
  watchedCar = nil
  smoothDir = nil
  filteredPos, filteredVelocity, filteredHeading = nil, nil, nil
  cameraPos, cameraAim, dirLocked = nil, nil, nil
  if old then pcall(function() old:dispose() end) end
end

local function driftParams()
  if not root then return end
  local raw = readText(root .. 'drift_camera_params.txt')
  if raw then
    local tokens = {}
    for field in raw:gmatch('[^|\r\n]+') do tokens[#tokens + 1] = tonumber(field) end
    if #tokens >= 3 and tokens[1] and tokens[2] and tokens[3] then
      local newDistance = clamp(tokens[1], 2, 15)
      if baseDistanceFromSettings == nil then
        distance = newDistance
      else
        -- Preserve any wheel zoom when settings are polled every 0.2s.
        distance = clamp(distance + newDistance - baseDistanceFromSettings, 2, 15)
      end
      baseDistanceFromSettings = newDistance
      pitch = clamp(tokens[2], -15, 35)
      roll = clamp(tokens[3], -25, 25)
      if tokens[4] then followSmooth = clamp(tokens[4], 0, 100) end
      if tokens[5] then mouseSensitivity = clamp(tokens[5], 10, 100) end
      if tokens[6] then lockAngle = tokens[6] > 0 end
      if tokens[7] then mouseEnabled = tokens[7] > 0 end
      if tokens[8] then zoomStep = clamp(tokens[8], 10, 100) end
      if tokens[9] then
        local newYaw = clamp(tokens[9], -180, 180)
        if baseYawFromSettings == nil then
          yawOffset = newYaw
        else
          yawOffset = yawOffset + newYaw - baseYawFromSettings
        end
        baseYawFromSettings = newYaw
      end
    end
  end
end

local function activateDrift(index)
  if type(ac.grabCamera) ~= 'function' then
    error('CSP ac.grabCamera unavailable: update CSP')
  end
  local car = ac.getCar(index)
  if not car then error('Selected driver is unavailable') end
  closeGrab()
  if type(ac.focusCar) == 'function' then ac.focusCar(index) end
  local new = ac.grabCamera('TDJ Drift Chase')
  if not new then error('ac.grabCamera rejected this session') end
  grab = new
  watchedCar = index
  smoothDir = nil
  filteredPos, filteredVelocity, filteredHeading = nil, nil, nil
  cameraPos, cameraAim = nil, nil
  yawOffset, pitchOffset = 0, 0
  dirLocked = nil
  baseDistanceFromSettings = nil
  baseYawFromSettings = nil
  grab.ownShare = 1
  grab.cameraRestoreThreshold = 0.15
  -- Ignore any cursor movement queued by the previous game session.
  local stale = root and readText(root .. 'drift_mouse_pipe.txt') or nil
  local staleSeq = stale and tonumber(stale:match('^(%d+)|')) or nil
  if staleSeq then lastWinMouseSeq = staleSeq end
  mouseInputSource = 'WAITING FOR RIGHT DRAG'
  mouseReadTimer = 0.1
  driftParams()
end

local function safeDir(v, fallback)
  if v and #v > 0.001 then return v:normalize() end
  return fallback
end
-- Frame-rate-independent smoothing (stable at 30, 60 or 144 FPS).
local function blendFactor(dt, tau)
  return clamp(1 - math.exp(-clamp(dt, 0.0001, 0.1) / math.max(tau, 0.001)), 0, 1)
end

local function driftFrame(dt)
  if not grab or watchedCar == nil then return end
  local car = ac.getCar(watchedCar)
  if not car then closeGrab(); status = 'DRIFT driver disconnected'; return end
  dt = clamp(dt, 0.0001, 0.10)

  local rawPos = vec3(car.position.x, car.position.y, car.position.z)
  local rawHeading = safeDir(vec3(car.look.x, 0, car.look.z), vec3(0, 0, 1))
  local rawVelocity = vec3(car.velocity.x, 0, car.velocity.z)
  -- Reset rather than interpolate across teleports, car switches or scene jumps.
  local jump = filteredPos ~= nil and #(rawPos - filteredPos) > 25
  if filteredPos == nil or jump then
    filteredPos = rawPos:clone()
    filteredVelocity = rawVelocity:clone()
    filteredHeading = rawHeading:clone()
    smoothDir = rawHeading:clone()
    cameraPos, cameraAim = nil, nil
  end

  -- Low-latency filters: earlier code stacked ~0.45s of direction filtering
  -- and ~0.22s of position filtering at FOLLOW SMOOTH 65. That feels like
  -- a camera lag when a judge follows a fast tandem drift.
  -- Keep independent frame-rate-safe filters for online position jitter,
  -- but give camera/heading faster response without a hard snap.
  local level = clamp(followSmooth / 100, 0, 1)
  local posAlpha = blendFactor(dt, 0.018 + level * 0.055)
  local velAlpha = blendFactor(dt, 0.050 + level * 0.100)
  local headingAlpha = blendFactor(dt, 0.018 + level * 0.050)
  local dirAlpha = blendFactor(dt, 0.018 + level * 0.050)
  filteredPos = filteredPos + (rawPos - filteredPos) * posAlpha
  filteredVelocity = filteredVelocity + (rawVelocity - filteredVelocity) * velAlpha
  filteredHeading = safeDir(filteredHeading * (1 - headingAlpha) + rawHeading * headingAlpha, rawHeading)

  local speed = #filteredVelocity
  local vdir = safeDir(filteredVelocity, filteredHeading)
  local blend = clamp((speed - 4) / 12, 0, 1) * 0.55
  local target = safeDir(filteredHeading * (1 - blend) + vdir * blend, filteredHeading)
  smoothDir = safeDir(smoothDir * (1 - dirAlpha) + target * dirAlpha, target)

  -- LOCK means lock direction while continuing to follow the selected car.
  if not lockAngle then dirLocked = nil end
  if lockAngle and dirLocked == nil then dirLocked = smoothDir:clone() end
  local forwardReference = dirLocked or smoothDir
  local yawR = math.rad(yawOffset)
  local sideways = vec3(forwardReference.z, 0, -forwardReference.x)
  local orbitDir = safeDir(forwardReference * math.cos(yawR) + sideways * math.sin(yawR), forwardReference)
  local pitchR = math.rad(clamp(pitch + pitchOffset, -55, 65))

  -- Predict only a short distance along velocity to offset follow delay.
  -- This prediction is bounded in time and never advances sideways on its own.
  local lead = filteredVelocity * (0.035 + 0.050 * level)
  local center = filteredPos + lead
  local desiredPosition = center - orbitDir * (distance * math.cos(pitchR))
       + vec3(0, 1.35 + distance * math.sin(pitchR), 0)
  local desiredAim = center + vec3(0, 1.1, 0)
  if cameraPos == nil then cameraPos = desiredPosition:clone() end
  if cameraAim == nil then cameraAim = desiredAim:clone() end
  local camAlpha = blendFactor(dt, 0.018 + level * 0.055)
  local aimAlpha = blendFactor(dt, 0.013 + level * 0.045)
  cameraPos = cameraPos + (desiredPosition - cameraPos) * camAlpha
  cameraAim = cameraAim + (desiredAim - cameraAim) * aimAlpha

  -- Orthogonal camera basis avoids shaking from an invalid up/look pair.
  local facing = safeDir(cameraAim - cameraPos, forwardReference)
  local worldUp = vec3(0, 1, 0)
  local right = safeDir(math.cross(worldUp, facing), vec3(1, 0, 0))
  local up = safeDir(math.cross(facing, right), worldUp)
  local rollR = math.rad(roll)
  local rolledUp = safeDir(up * math.cos(rollR) + right * math.sin(rollR), up)
  grab.transform.position = cameraPos
  grab.transform.look = facing
  grab.transform.up = rolledUp
  grab.ownShare = 1
end

-- Mouse input for the grabbed camera.
-- v2.0 depended on ui.mouseDelta() inside script.update(), outside ImGui
-- context: many CSP versions refuse that call. Use the Python Win32 right-
-- drag bridge when present; otherwise attempt CSP UI methods defensively.
-- Never install a global mouse hook, and never fake successful input.
local function applyDrag(dx, dy)
  if not mouseEnabled or lockAngle then return end
  if math.abs(dx) > 160 or math.abs(dy) > 160 then return end
  local sensitivity = 0.025 + 0.0027 * mouseSensitivity
  yawOffset = ((yawOffset + dx * sensitivity + 180) % 360) - 180
  pitchOffset = clamp(pitchOffset - dy * sensitivity, -55, 55)
end

local function driftMouse(dt)
  if not grab or not mouseEnabled then return end
  -- Poll right-drag pipe no more than ~75 times/second, even at 144+ FPS.
  -- Native writer is throttled to 50 Hz; avoid unnecessary disk reads.
  mouseReadTimer = mouseReadTimer + clamp(dt, 0, 0.1)
  if mouseReadTimer >= 0.013 then
    mouseReadTimer = 0
    local raw = root and readText(root .. 'drift_mouse_pipe.txt') or nil
    if raw then
      local seq, dx, dy = raw:match('^(%d+)|([%-]?%d+)|([%-]?%d+)')
      seq, dx, dy = tonumber(seq), tonumber(dx), tonumber(dy)
      if seq and seq > lastWinMouseSeq and dx and dy then
        lastWinMouseSeq = seq
        applyDrag(dx, dy)
        mouseInputSource = 'WIN32 RIGHT-DRAG'
      end
    end
  end
  -- CSP versions can allow UI input outside app windows; use these values
  -- only if actually accessible in the update context. Incompatible builds
  -- still have fully functional distance, pitch and roll +/- settings.
  if ui then
    local ok, wheel = pcall(function() return ui.mouseWheel() end)
    if ok and type(wheel) == 'number' and wheel ~= 0 then
      local overUI = false
      local busyOK, busy = pcall(function() return ui.mouseBusy() end)
      if busyOK then overUI = not not busy end
      if not overUI then
        distance = clamp(distance - wheel * (0.2 + zoomStep * 0.016), 2, 15)
        mouseInputSource = 'CSP WHEEL'
      end
    end
    if mouseInputSource ~= 'WIN32 RIGHT-DRAG' then
      local okDown, rightDown = pcall(function() return ui.mouseDown(1) end)
      if okDown and rightDown then
        local okDelta, delta = pcall(function() return ui.mouseDelta() end)
        if okDelta and delta and delta.x and delta.y then
          applyDrag(delta.x, delta.y)
          mouseInputSource = 'CSP RIGHT-DRAG'
        end
      end
    end
  end
  -- CSP 0.3 has ac.accessMouseDelta(), but its returned capture structure
  -- can differ by build. Don't assume it is a vec2, and only read it when
  -- UI mouseDown detects right dragging. Otherwise don't rotate at all.
  if root and os.clock() - inputFeedbackAt >= 0.25 then
    inputFeedbackAt = os.clock()
    writeText(root .. 'drift_live_values.txt', ('%.3f|%.3f|%.3f'):format(distance,yawOffset,pitchOffset))
    writeText(root .. 'drift_mouse_status.txt', mouseInputSource)
  end
end

local function chooseCamera(mode, carIndex)
  if carIndex < 0 or carIndex > 127 then error('Invalid driver index') end
  if mode == 'DRIFT' then
    activateDrift(carIndex)
    return 'DRIFT GRABBED ACTIVE'
  end
  closeGrab()
  if type(ac.focusCar) ~= 'function' or type(ac.setCurrentCamera) ~= 'function' then
    error('CSP native camera APIs unavailable')
  end
  ac.focusCar(carIndex)
  local cams = ac.CameraMode
  if not cams then error('CameraMode API unavailable') end
  local modes = {CHASE='Drivable', ORBIT='Car', FREE='Free', COCKPIT='Cockpit'}
  local key = modes[mode]
  if not key or cams[key] == nil then error('Camera mode unavailable: ' .. tostring(mode)) end
  ac.setCurrentCamera(cams[key])
  if mode == 'CHASE' and ac.setCurrentDrivableCamera and ac.DrivableCamera and ac.DrivableCamera.Chase then
    ac.setCurrentDrivableCamera(ac.DrivableCamera.Chase)
  end
  return 'native camera selected'
end

local function action(seq, cmd, value)
  if cmd == 'replay' then
    if pendingReplayToggle ~= nil or elapsed < replayCooldown then
      status = 'REPLAY: TRANSITION BUSY'
      return
    end
    local sim = ac.getSim()
    if not sim then error('Simulation is not ready') end
    -- Release the custom camera before asking Assetto Corsa to change session.
    closeGrab()
    pendingReplayToggle = not not (not sim.isReplayActive)
    pendingReplayAt = elapsed + 0.35
    replayCooldown = elapsed + 2.4
    replayGuardUntil = elapsed + 1.3
    status = 'REPLAY: CAMERA RELEASED, SWITCH QUEUED'
  elseif cmd == 'release' then
    closeGrab()
    status = 'DRIFT RELEASED'
  elseif cmd == 'camera' then
    local mode, index = value:match('^([%u_]+):(%d+)$')
    local ok, msg = pcall(function()
      if not mode or not index then error('Bad camera command') end
      if pendingReplayToggle ~= nil or elapsed < replayGuardUntil then
        error('Replay transition in progress: wait before selecting camera')
      end
      return chooseCamera(mode, tonumber(index))
    end)
    status = ok and ('CAMERA '..tostring(mode)..': '..tostring(msg)) or ('CAMERA ERROR: '..tostring(msg))
    if root then
      writeText(root .. 'camera_ack.txt', tostring(seq)..'|'..(ok and 'OK' or 'ERROR')..'|'..tostring(mode)..'|'..tostring(msg))
    end
  elseif cmd == 'reset_drift' then
    yawOffset, pitchOffset, dirLocked = 0, 0, nil
    baseDistanceFromSettings = nil
    baseYawFromSettings = nil
    driftParams()
    status = 'DRIFT CAMERA RESET'
  elseif cmd == 'chase_exact' then
    closeGrab()
    if ac.setCurrentDrivableCamera and ac.DrivableCamera and ac.DrivableCamera.Chase then
      ac.setCurrentDrivableCamera(ac.DrivableCamera.Chase)
      status = 'CHASE SELECTED'
    else status = 'CHASE CAMERA API UNAVAILABLE' end
  end
end

function script.update(dt)
  dt = clamp(tonumber(dt) or 0.016, 0, 0.2)
  elapsed = elapsed + dt
  -- External ESC, session change or internal REPLAY request all follow the
  -- same lifetime guard. A camera must not animate across an invalid replay state.
  local sim = ac.getSim()
  if sim then
    local current = not not sim.isReplayActive
    if replayWas == nil then
      replayWas = current
    elseif current ~= replayWas then
      replayWas = current
      closeGrab()
      replayGuardUntil = math.max(replayGuardUntil, elapsed + 0.95)
      replayCooldown = math.max(replayCooldown, elapsed + 1.2)
      status = 'REPLAY STATE CHANGED: CAMERA RELEASED'
    end
  end
  -- Deferred replay switch, after a full frame with no custom camera.
  if pendingReplayToggle ~= nil and elapsed >= pendingReplayAt then
    local target = pendingReplayToggle
    pendingReplayToggle = nil
    local currentSim = ac.getSim()
    if currentSim and (not not currentSim.isReplayActive) ~= target then
      local ok, err = pcall(function() ac.tryToToggleReplay(target, 30) end)
      status = ok and 'REPLAY REQUEST SENT - WAIT FOR STATE' or ('REPLAY FAILED: '..tostring(err))
    else
      status = 'REPLAY ALREADY AT REQUESTED STATE'
    end
  end
  -- Never animate a held camera while replay/loading is changing.
  if grab and pendingReplayToggle == nil and elapsed >= replayGuardUntil then
    driftMouse(dt)
    local ok, err = pcall(driftFrame, dt)
    if not ok then
      closeGrab()
      status = 'CAMERA FRAME ERROR: '..tostring(err)
      if root then writeText(root .. 'drift_camera_error.txt', status) end
    end
  end
  if not root then return end
  poll = poll + dt
  paramsPoll = paramsPoll + dt
  heartbeat = heartbeat + dt
  if paramsPoll >= 0.20 then paramsPoll = 0; driftParams() end
  if poll >= 0.10 then
    poll = 0
    local raw = readText(root .. 'bridge_command.txt')
    if raw then
      local num, cmd, value = raw:match('^(%d+)|([%w_]+)|([^\r\n]*)')
      num = tonumber(num)
      if num and num > lastCmd then
        lastCmd = num
        local ok, err = pcall(action, num, cmd, value)
        if not ok then status = 'COMMAND FAILED: '..tostring(err) end
      end
    end
  end
  if heartbeat >= 1 then
    heartbeat = 0
    writeText(root .. 'bridge_heartbeat.txt', tostring(os.time())..'|'..status)
    writeText(root .. 'replay_state.txt', (sim and sim.isReplayActive) and '1' or '0')
  end
end
function script.windowInfo()
  ui.text('TDJ Race Bridge v2.4.10')
  ui.text(status)
  ui.text(('DRIFT: %.1fm  PITCH: %+.0f  ROLL: %+.0f'):format(distance, pitch, roll))
  ui.text('Mouse: '..mouseInputSource)
  ui.textWrapped('Right-drag: Win32/CSP when available. Wheel depends on CSP input; camera +/- settings always work.')
end
if ac.onRelease then ac.onRelease(closeGrab) end
