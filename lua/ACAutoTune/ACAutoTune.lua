-- Applies the controls a program asks for to the car's own controls.
--
-- A program outside the game cannot reach the car's inputs. The patch's
-- custom-AI interface lets a program write a file of controls, but the
-- patch does not hand the car over on this machine, so the controls are
-- applied here instead.
--
-- The program writes five numbers into the session's shared storage, which
-- the patch calls the Lua/Python storage: the throttle, the brake, the
-- clutch, the steering and the handbrake. This script reads them after
-- every frame and applies them to the car's controls.
--
-- Everything is inside a guard: an error in a Lua app stops the app, and a
-- car with no controls is a car that stands still.

local PREFIX = "acautotune"

--: The share of a gear's speed at which the car is shifted.
local SHIFT_AT = 0.94

--: The speed below which the car is not shifted up, in km/h.
local MINIMUM_SHIFT_SPEED_KMH = 20.0

local lastReport = 0.0

local function readNumber(key, fallback)
  local value = ac.load(key)
  if value == nil then
    return fallback
  end
  local number = tonumber(value)
  if number == nil then
    return fallback
  end
  return number
end

local function applyGear(car, controls, index)
  -- Shift up when the car is going faster than the gear can hold, and down
  -- when the gear below can hold it.
  local gear = car.gear
  if gear == nil then
    return
  end
  -- A car that is sitting in neutral with the throttle pressed has to be
  -- put in gear first.
  if gear < 1 then
    controls.requestedGearIndex = 1
    physics.engageGear(index, 1)
    return
  end
  local top = ac.getCarMaxSpeedWithGear(index, gear)
  if top == nil or top <= 0 then
    return
  end
  local speed = car.speedKmh or 0.0
  if speed > MINIMUM_SHIFT_SPEED_KMH and speed > top * SHIFT_AT then
    controls.requestedGearIndex = gear + 1
    return
  end
  if gear > 1 then
    local below = ac.getCarMaxSpeedWithGear(index, gear - 1)
    if below ~= nil and below > 0 and speed < below * SHIFT_AT then
      controls.requestedGearIndex = gear - 1
    end
  end
end

local function apply()
  local gas = readNumber(PREFIX .. ".gas", 0.0)
  local brake = readNumber(PREFIX .. ".brake", 0.0)
  local clutch = readNumber(PREFIX .. ".clutch", 0.0)
  local steer = readNumber(PREFIX .. ".steer", 0.0)
  local handbrake = readNumber(PREFIX .. ".handbrake", 0.0)
  -- The car the program wants driven.
  local index = readNumber(PREFIX .. ".car", 0.0)

  local controls = ac.overrideCarControls(index)
  if controls == nil then
    return
  end

  -- The car has to be under the game's own control before the patch reads
  -- the controls a program asks for, so the autopilot is switched on for it
  -- once. The car state says whether that has happened.
  local car = ac.getCar(index)
  if car ~= nil and car.isAIControlled ~= true then
    physics.setCarAutopilot(true)
  end

  controls.steer = steer
  controls.gas = gas
  controls.brake = brake
  controls.clutch = clutch
  controls.handbrake = handbrake

  -- The patch's other way of pressing the pedals for the user car. It is
  -- used as well as the override, because the override is only read by the
  -- cars that run the patch's own physics.
  physics.forceUserThrottleFor(0.5, gas)
  physics.forceUserBrakesFor(0.5, brake)
  physics.forceUserClutchFor(0.5, clutch)
  physics.overrideUserSteering(steer, 1.0)

  if car ~= nil then
    applyGear(car, controls, index)
  end

  -- What the app has been asked for and what the game made of it, once a
  -- second, so that the patch's log says where the controls stop.
  local now = os.time()
  if lastReport == 0.0 or now - lastReport > 1.0 then
    lastReport = now
    local active = "?"
    if controls.active ~= nil then
      active = tostring(controls:active())
    end
    local speed = 0.0
    if car ~= nil and car.speedKmh ~= nil then
      speed = car.speedKmh
    end
    -- What the game made of the inputs, so the log says whether the force
    -- reached the car.
    local inputs = "?"
    local state = physics.getCarInputControls()
    if state ~= nil then
      inputs = string.format("gas %.3f brake %.3f steer %.3f clutch %.3f",
        state.gas, state.brake, state.steer, state.clutch)
    end
    ac.log(string.format(
      "ACAutoTune: gas %.3f brake %.3f clutch %.3f steer %.3f handbrake %.3f active %s speed %.1f rpm %.0f gear %s ai %s pit %s game %s",
      gas, brake, clutch, steer, handbrake, active, speed,
      car and car.rpm or 0.0, car and tostring(car.gear) or "-",
      car and tostring(car.isAIControlled) or "-",
      car and tostring(car.isInPit) or "-", inputs))
  end
end

-- The patch calls this after every simulation update, which is where the
-- car's inputs belong.
function script.simUpdate(dt)
  local ok, problem = pcall(apply)
  if not ok then
    ac.log("ACAutoTune: " .. tostring(problem))
    script.simUpdate = function() end
    script.update = function() end
  end
end

-- The patch's other per-frame callback, for the versions that call it.
function script.update(dt)
  script.simUpdate(dt)
end
