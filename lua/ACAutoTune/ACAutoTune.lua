-- Hands the car the program wants driven to the game's own autopilot, and
-- reports what the game made of it.
--
-- The game's autopilot follows the racing line and drives lap after lap with
-- nobody at the wheel. The program asks for the laps and measures them; the
-- driving is the game's own.
--
-- The patch offers other ways of driving a car from a program: the control
-- override, the forced pedals, the gear helper. Each of them reaches into the
-- physics of the car, and how much physics a car has depends on the patch's
-- own settings. One of those calls is what stopped the game, and none of them
-- is needed here: the autopilot does the driving.

local PREFIX = "acautotune"

--: How often the app says what it is doing, in seconds.
local REPORT_INTERVAL_S = 1.0

--: Whether the autopilot has been switched on. The switch invalidates the
--: lap it is made in, so it is made once and once only.
local autopilotOn = false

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

local function apply()
  -- The car the program wants driven.
  local index = readNumber(PREFIX .. ".car", 0.0)
  local car = ac.getCar(index)
  if car == nil then
    return
  end

  -- The autopilot is the game's own driver and it drives the player's car.
  -- A car the game already drives by itself is left alone.
  if not autopilotOn and car.isUserControlled == true and car.isAIControlled ~= true then
    physics.setCarAutopilot(true)
    autopilotOn = true
  end

  -- What the game made of it, once a second, so that a session that does not
  -- drive says why.
  local now = os.time()
  if lastReport == 0.0 or now - lastReport >= REPORT_INTERVAL_S then
    lastReport = now
    ac.log(string.format(
      "ACAutoTune: car %d ai %s user %s pit %s speed %.1f gear %s autopilot %s",
      index,
      tostring(car.isAIControlled),
      tostring(car.isUserControlled),
      tostring(car.isInPit),
      car.speedKmh or 0.0,
      tostring(car.gear),
      tostring(autopilotOn)))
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
