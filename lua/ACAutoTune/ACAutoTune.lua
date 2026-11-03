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

--: How often the app looks at the car, in seconds.
--:
--: The autopilot is switched on at most this often, because the switch
--: invalidates the lap it is made in. Once a second is quick enough for a
--: session that starts again, and slow enough not to spoil a lap.
local TICK_S = 1.0

--: The change the program asked for last, so that a change is made once.
local appliedRequest = 0

--: Whether the duty that changes the setup is still working. A failure
--: there stops that duty and leaves the driving alone.
local setupBroken = false

--: The value that says the setup has no such adjustment.
local NO_SUCH_VALUE = -2147483648

--: When the app last looked at the car.
local lastTick = 0.0

--: Whether the app has handed the car over at all.
local switched = false

--: How long the car has to stand still in the pits before the app presses the
--: game's own Start button, in seconds.
--:
--: A session that has loaded leaves the car in the pits and waits for the
--: Start button of the pits menu before it lets the car out. Nothing outside
--: the game can see that the button is there, and a program outside the game
--: cannot press it -- but the app that runs inside the game can, and this is
--: the game's own way of doing it.
local PIT_START_WAIT_S = 3.0

--: When the car was first seen standing still in the pits.
local stillSince = 0.0

--: Whether the Start button has been pressed for this session.
local startPressed = false

--: How long the program's word that it is driving holds, in seconds.
--:
--: The patch keeps whatever was last written into its storage, so an answer on
--: its own cannot say whether the program is still there. Measured on this
--: machine: the app was loaded again in the middle of a stint, read the "not
--: driving" the run before had left behind, and parked a car that was being
--: driven at a hundred kilometres an hour. The car coasted to a stop in the
--: middle of a lap, the session counted no more laps, and the stint was lost.
--:
--: So the answer carries the time it was written and a word older than this is
--: a program that has stopped, which is also how a program that is killed hands
--: the car back.
local DRIVE_FRESH_S = 60.0

--: Whether the car has been handed back because the program is not driving.
local parked = false

--: The last setup the app published, so it is only published when it changed.
local publishedSetup = nil

local function publishTheSetup()
  -- What the car is actually set up as, right now.
  --
  -- The program reads the car's setup from the file the game keeps, and that
  -- file is not always what the car is running: the program changes the setup
  -- in the running session, and the game writes the file only when the
  -- session ends. Measured on this machine: the file said the front toe was
  -- at five and the front-left pressure at nineteen, while the car was
  -- running with the toe at two -- so a change prescribed against the file
  -- started from a number the car did not have.
  --
  -- So the app publishes the values the game itself holds, and the program
  -- prefers them over the file. The game is the only one that knows.
  local spinners = ac.getSetupSpinners()
  if spinners == nil then
    return
  end
  local parts = {}
  for _, spinner in ipairs(spinners) do
    parts[#parts + 1] = string.format(
      "%s=%s", tostring(spinner.name), tostring(spinner.value))
  end
  local text = table.concat(parts, "\n")
  if text == publishedSetup then
    return
  end
  publishedSetup = text
  ac.store(PREFIX .. ".setup.current", text)
end

local function toldToStop()
  -- The program says whether it is still driving. It hands the car to the
  -- game's autopilot and only the game can take the car back, so a stint
  -- that ends without saying so leaves the car lapping for as long as the
  -- game is open. Measured on this machine: a stint the program had
  -- finished went on past a hundred laps.
  --
  -- It also gives back the reason, because a driver reading that the car was
  -- handed back needs to know which of the two it was.
  local value = ac.load(PREFIX .. ".drive.active")
  if value == nil then
    return false, ""
  end
  local number = tonumber(value)
  if number == nil then
    return false, ""
  end
  local written = tonumber(tostring(ac.load(PREFIX .. ".drive.written_at") or ""))
  if written ~= nil then
    local age = os.time() - written
    if age > DRIVE_FRESH_S then
      return true, string.format(
        "the program has not written for %d seconds, so it has stopped",
        age)
    end
  end
  if number < 0.5 then
    return true, "the program said it had finished"
  end
  return false, ""
end

local function releaseTheCar(index, car, now)
  -- Press the Start button of the pits menu, once, for a session that has
  -- loaded and left the car standing in the pits.
  --
  -- Measured on this machine: the session ran, the car sat in its pit box
  -- with the engine turning and the brakes on, the session clock ran on, and
  -- no lap was ever counted. The game was waiting for that button.
  if startPressed then
    if (car.speedKmh or 0.0) > 1.0 then
      -- The car is moving, so the session is running. The next session needs
      -- its own press.
      startPressed = false
      stillSince = 0.0
      return
    end
    -- If we pressed start but the car is still stationary after a while, retry:
    if now - stillSince > (PIT_START_WAIT_S + 5.0) then
      ac.log("ACAutoTune: car still stationary after Start pressed, retrying...")
      startPressed = false
      stillSince = now
    end
    return
  end

  if (car.speedKmh or 0.0) > 1.0 then
    stillSince = 0.0
    return
  end

  if stillSince == 0.0 then
    stillSince = now
    return
  end
  if now - stillSince < PIT_START_WAIT_S then
    return
  end

  if ac.tryToStart == nil then
    -- The game does not offer the call, so there is nothing to press with.
    startPressed = true
    ac.log("ACAutoTune: the game offers no way to start the session from the pits")
    return
  end

  local pressed = ac.tryToStart(true)
  startPressed = true
  ac.log(string.format(
    "ACAutoTune: pressed the Start button of the pits menu for car %d: %s",
    index, tostring(pressed)))
end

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

  local now = os.time()
  if lastTick ~= 0.0 and now - lastTick < TICK_S then
    return
  end
  lastTick = now

  -- The program has finished with the car, so the car is handed back. The
  -- car stops lapping instead of going on until the session ends, which on
  -- a practice session is when the game is closed.
  local stopping, reason = toldToStop()
  if stopping then
    if parked ~= true then
      parked = true
      if car.isAIControlled == true then
        physics.setCarAutopilot(false)
      end
      switched = false
      startPressed = false
      stillSince = 0.0
      local why = "the program gave no reason"
      if reason ~= nil and reason ~= "" then
        why = reason
      end
      ac.log("ACAutoTune: the car is handed back because " .. why)
    end
    return
  end

  if parked then
    -- The program is driving again, so this is a session to be driven from
    -- the start: the Start button is looked for and pressed again.
    parked = false
    startPressed = false
    stillSince = 0.0
    ac.log("ACAutoTune: the program is driving again")
  end

  -- The autopilot is the game's own driver and it drives the player's car.
  -- A car the game already drives by itself is left alone, and the switch
  -- is made again when the session starts again and the car is back under
  -- the driver's control.
  if car.isAIControlled ~= true then
    physics.setCarAutopilot(true)
    switched = true
  end

  -- The game waits for the Start button of the pits menu before it lets the
  -- car out of the pits.
  releaseTheCar(index, car, now)

  -- What the car is set up as, so the program does not prescribe against a
  -- file the game has not written yet.
  publishTheSetup()

  -- What the game made of it, once a second, so that a session that does
  -- not drive says why.
  ac.log(string.format(
    "ACAutoTune: car %d ai %s user %s pit %s pitlane %s speed %.1f gear %s autopilot %s",
    index,
    tostring(car.isAIControlled),
    tostring(car.isUserControlled),
    tostring(car.isInPit),
    tostring(car.isInPitlane),
    car.speedKmh or 0.0,
    tostring(car.gear),
    tostring(switched)))
end

local function describeSpinner(key)
  -- What the game thinks the adjustment is, so that a value the game
  -- refuses can be read against what the game expects.
  local spinners = ac.getSetupSpinners()
  if spinners == nil then
    return ""
  end
  for _, spinner in ipairs(spinners) do
    if spinner.name == key then
      return string.format(
        " (the game has %s at %s, range %s..%s, step %s, clicks %s)",
        tostring(spinner.name), tostring(spinner.value),
        tostring(spinner.min), tostring(spinner.max), tostring(spinner.step),
        tostring(spinner.showClicksMode))
    end
  end
  return " (the game has no adjustment named " .. tostring(key) .. ")"
end

local function applySetup()
  -- The change the program asks for is a request with a number in it, and
  -- a change is made only when the number is one the app has not acted on.
  -- The number only has to be different: the program numbers its requests
  -- as it likes, and a request that is new is a request to act on.
  local request = readNumber(PREFIX .. ".setup.request", 0.0)
  if request == appliedRequest then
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
    "ACAutoTune: setup %s %s -> %s (%s)%s", tostring(key), tostring(value),
    tostring(applied), result, describeSpinner(key)))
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
