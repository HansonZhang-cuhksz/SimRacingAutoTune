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

--: The change the program asked for last, so that a change is made once.
local appliedRequest = 0

--: Whether the duty that changes the setup is still working. A failure
--: there stops that duty and leaves the driving alone.
local setupBroken = false

--: The value that says the setup has no such adjustment.
local NO_SUCH_VALUE = -2147483648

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
  -- A car the game already drives by itself is left alone, and the switch
  -- is made once: it invalidates the lap it is made in.
  if not autopilotOn and car.isAIControlled ~= true then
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

local function applySetup()
  -- The change the program asks for is a request with a number in it, and
  -- a change is made only when the number is one that has not been made
  -- before.
  local request = readNumber(PREFIX .. ".setup.request", 0.0)
  if request <= appliedRequest then
    return
  end
  appliedRequest = request

  local key = ac.load(PREFIX .. ".setup.key")
  local value = readNumber(PREFIX .. ".setup.value", 0.0)
  if key == nil or key == "" then
    ac.store(PREFIX .. ".setup.result", "no adjustment named")
    ac.store(PREFIX .. ".setup.done", request)
    return
  end

  local result = "the setup cannot be edited now"
  local applied = NO_SUCH_VALUE
  if ac.isSetupAvailableToEdit() then
    if ac.setSetupSpinnerValue(key, value) then
      -- The value the car has afterwards is the one that counts, so it is
      -- read back rather than assumed.
      local now = ac.getSetupSpinnerValue(key, NO_SUCH_VALUE)
      applied = now
      if now == NO_SUCH_VALUE or now == nil then
        result = "the adjustment could not be read back"
      elseif math.abs(now - value) > 0.0001 then
        result = "the value did not take"
      else
        result = "ok"
      end
    else
      result = "the adjustment was refused"
    end
  end

  ac.store(PREFIX .. ".setup.result", result)
  ac.store(PREFIX .. ".setup.applied", applied)
  ac.store(PREFIX .. ".setup.done", request)
  ac.log(string.format(
    "ACAutoTune: setup %s %s -> %s (%s)", tostring(key), tostring(value),
    tostring(applied), result))
end

-- The patch calls this after every simulation update, which is where the
-- car's inputs belong.
function script.simUpdate(dt)
  local ok, problem = pcall(apply)
  if not ok then
    ac.log("ACAutoTune: " .. tostring(problem))
    script.simUpdate = function() end
    script.update = function() end
    return
  end

  -- The change of the setup is a duty of its own, so that a failure in it
  -- leaves the car driving.
  if not setupBroken then
    local worked, why = pcall(applySetup)
    if not worked then
      setupBroken = true
      ac.log("ACAutoTune: the change of the setup was not made: " .. tostring(why))
    end
  end
end

-- The patch's other per-frame callback, for the versions that call it.
function script.update(dt)
  script.simUpdate(dt)
end
