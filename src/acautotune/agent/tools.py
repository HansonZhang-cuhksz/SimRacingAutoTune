from __future__ import annotations

import dataclasses
import html
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from ..ac.cars import CarSpec
from ..ac.setups import last_setup_path, read_setup
from ..ac.tracks import read_track
from ..diagnosis.classify import diagnose
from ..paths import AcPaths
from ..reference import channel
from ..reference.rig import Rig
from ..reference.session import DriveError
from ..telemetry.balance import Corner
from ..telemetry.balance import measure as measure_balance
from ..telemetry.features import analyse, select_laps
from ..telemetry.ingest import read_log

# The tunnel the agent acts through.
#
# The model behind the agent never sees a file, a path, or the game: it sees
# these seven tools and nothing else. That is what "only allow the agent to
# touch car parameters with the provided tunnel" means in code -- there is no
# second way in, because there is no second thing given to it.
#
# What the tools keep from the rest of the program:
# - a parameter is written only in the representation the car declares, and
#   a value outside the declaration is refused, not clamped (rules R1 and R2);
# - one change at a time: a second change before the stint that measures the
#   first is refused (rule R3);
# - the change travels the same request-numbered channel the rest of the
#   program uses, so the app in the game treats it exactly like a change the
#   optimizer asked for;
# - the stint is measured the way `diagnose` measures it: lap times from the
#   game's own counter, behaviour from the balance per corner phase.

#: How long the session is left alone after a restart, in seconds. The same
#: constant the optimizer's loop waits, so a stint after a restart starts in
#: a session that has actually restarted.
RESTART_SETTLE_S = 3.0

#: How often the word that the program is driving is written again, in
#: seconds. The word goes stale after a minute in the app in the game, and a
#: model that thinks for five minutes is still here.
HEARTBEAT_S = 1.0

#: The least laps a stint may ask for: the diagnosis needs four steady laps
#: before the car and the driver can be told apart.
MIN_STINT_LAPS = 4

#: Where the in-game bridge writes the telemetry logs.
def _telemetry_folder() -> Path:
    return Path(__file__).resolve().parents[3] / "var" / "telemetry"


def _newest_log() -> Path | None:
    """The newest log the bridge wrote, or None when there are none."""
    logs = sorted(_telemetry_folder().glob("*.csv"), key=lambda path: path.stat().st_mtime)
    return logs[-1] if logs else None


class ToolError(RuntimeError):
    """Raised when a tool is asked for something it cannot do."""


#: The tools that start a session and drive a stint. They are the program's
#: own act in an automatic run, and the model's in a free one.
_THE_PROGRAMS = frozenset({"launch_session", "run_stint"})


@dataclass
class Toolkit:
    """The tools one agent run acts through, and the state they carry.

    `rig` is where a test stands in for the game; everything else here is
    real: the declarations are the car's own, the channel is the real
    channel (its files are scratch files under test), the measurement is the
    real measurement.
    """

    paths: AcPaths
    car_id: str
    track_id: str
    rig: Rig
    spec: CarSpec
    laps: int = 8
    car_index: int = 0
    wait_s: float = 300.0
    #: Whether the model drives the stints itself. In the automatic run the
    #: program drives them, and the model prescribes; a stint the model
    #: drove as well would be a stint it did not prescribe for.
    drives_itself: bool = True
    #: How the session is waited for. The caller supplies it, because starting
    #: a session is the game's own dance -- the program finds the game's
    #: window, brings it forward and drives its menu to Drive -- and that
    #: belongs to the entry point, not to the tunnel. Without one, the tunnel
    #: waits for a session that is already running.
    wait_for_session: Callable[[], object] | None = None
    http: httpx.Client | None = None
    #: The request number the channel counts by, and the change waiting to
    #: be measured, if there is one.
    _request: int = field(default=0, init=False)
    _pending: str | None = field(default=None, init=False)
    _last_change: dict[str, Any] = field(default_factory=dict, init=False)
    _previous_log: Path | None = field(default=None, init=False)
    _launched: bool = field(default=False, init=False)
    #: When the session was taken, and the log that was newest then: what
    #: tells a log of this session from a log of the run before it.
    _log_at_start: Path | None = field(default=None, init=False)
    #: The thread that keeps the word that the program is driving fresh, and
    #: the event that stops it.
    _heartbeat: threading.Thread | None = field(default=None, init=False)
    _stop_heartbeat: threading.Event = field(
        default_factory=threading.Event, init=False
    )
    #: The row of the log from which laps count. A lap that began before it
    #: is a lap of what the car was before.
    _from_row: int = field(default=0, init=False)
    #: The log the mark was taken in.
    _from_log: Path | None = field(default=None, init=False)

    # -- the surface the model sees --------------------------------------

    @property
    def session_opened(self) -> bool:
        """Whether a session has been opened for this car and track.

        The caller needs to know: a game left sitting at its menu, with the
        owner's session file back in place, would join the owner's multiplayer
        session the moment Drive was pressed.
        """
        return self._launched

    def schemas(self) -> list[dict[str, Any]]:
        """The tools as the model's API describes them.

        The two tools that drive and start the session are left out when the
        program is driving: a model offered them in the automatic run would
        drive a stint nobody prescribed for, and its measurement would land
        where the run's next stint meant to be.
        """
        if self.drives_itself:
            return list(_SCHEMAS)
        return [schema for schema in _SCHEMAS if schema["function"]["name"] not in _THE_PROGRAMS]

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Run one tool call, and give back what it said.

        A call the program refuses comes back with an "error" key saying
        why, because a refusal the model can read and answer is the point of
        the tunnel: the alternative, an exception into the loop, ends a run
        that could have carried on.
        """
        methods = {
            "list_parameters": self.list_parameters,
            "get_current_setup": self.get_current_setup,
            "set_parameter": self.set_parameter,
            "launch_session": self.launch_session,
            "run_stint": self.run_stint,
            "web_search": self.web_search,
            "web_fetch": self.web_fetch,
        }
        method = methods.get(name)
        if method is None:
            return {"error": f"there is no tool named {name}"}
        if name in _THE_PROGRAMS and not self.drives_itself:
            return {
                "error": f"{name} is the program's own act in this run: the program "
                "drives the stints and starts the session, and gives you each "
                "measurement. Prescribe the change and it will be measured next"
            }
        try:
            return method(**arguments)
        except TypeError as error:
            return {"error": f"the arguments for {name} do not fit: {error}"}

    # -- the car ----------------------------------------------------------

    def list_parameters(self) -> dict[str, Any]:
        """Every adjustment the car declares, in the stored representation."""
        parameters = []
        for key in self.spec.parameter_keys:
            parameter = self.spec.parameter(key)
            if parameter.stores_click_index:
                stored_min, stored_max = 0, parameter.click_count - 1
            else:
                stored_min, stored_max = parameter.minimum, parameter.maximum
            parameters.append(
                {
                    "key": key,
                    "name": parameter.name,
                    "tab": parameter.tab,
                    "stored_as": "click_index" if parameter.stores_click_index else "physical_value",
                    "stored_min": stored_min,
                    "stored_max": stored_max,
                    "physical_min": parameter.minimum,
                    "physical_max": parameter.maximum,
                    "physical_step": parameter.step,
                }
            )
        return {"car": self.car_id, "parameters": parameters}

    def get_current_setup(self) -> dict[str, Any]:
        """The setup the car is running right now, in stored values."""
        published = channel.the_current_setup_for(self.car_id)
        if published is not None:
            return {"source": "the running game", "values": published}
        last = last_setup_path(self.paths.setups_root, self.car_id)
        if last is not None:
            return {
                "source": f"the driver's saved setup {last.name}",
                "values": dict(read_setup(last).values),
            }
        return {
            "error": "no setup has been published by the running game and the driver "
            "has no saved setup for this car; launch the session first"
        }

    def set_parameter(self, key: str, value: Any) -> dict[str, Any]:
        """Ask the in-game app to change one adjustment to one stored value.

        The value is checked against the car's own declaration before it is
        sent: a click parameter takes a whole click index, a physical
        parameter takes a value inside its range, and anything else is
        refused rather than quietly moved to the nearest legal value.
        """
        wanted = str(key).strip().upper()
        if not self.spec.has(wanted):
            return {
                "error": f"{wanted} is not an adjustment this car declares; "
                "list_parameters names what the car has"
            }
        parameter = self.spec.parameter(wanted)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return {"error": f"the value has to be a number, not {value!r}"}
        value = float(value)
        if not parameter.is_legal(value):
            if parameter.stores_click_index:
                legal = f"a whole click index from 0 to {parameter.click_count - 1}"
            else:
                legal = f"a value from {parameter.minimum} to {parameter.maximum}"
            return {"error": f"{value} is not a legal stored value for {wanted}; the car takes {legal}"}
        if self._pending is not None:
            return {
                "error": f"one change at a time: {self._pending} was changed and the stint "
                "that measures it has not run yet; call run_stint first"
            }
        before = self.get_current_setup()
        self._request += 1
        answer = self.rig.ask(wanted, value, self._request)
        if answer is None:
            return {"error": "the app in the game did not answer the change request"}
        if answer.get("result") not in {"applied", "ok"}:
            return {"error": f"the game refused the change: {answer}"}
        self._pending = wanted
        self._last_change = {
            "key": wanted,
            "before": before.get("values", {}).get(wanted) if "values" in before else None,
            "stored_value": value,
            "physical_value": parameter.to_physical(value),
        }
        # The mark of the measurement: the lap that is in progress now is a
        # lap of both setups, so the laps that count are the ones that begin
        # after this.
        self._from_row = self._rows_now()
        return {"changed": wanted, **self._last_change, "answer": answer}

    def restore(self, key: str, value: float) -> dict[str, Any]:
        """Put one adjustment back to a value the car has already been measured on.

        This is the program's own act, not the model's: it is how a change
        that a stint showed to be worse is taken back out before the next
        prescription. It is not a new prescription, so it does not arm the
        one-change gate -- the gate is about changes waiting to be measured,
        and a value the car has already been measured on has nothing left to
        prove.
        """
        wanted = str(key).strip().upper()
        if not self.spec.has(wanted):
            return {"error": f"{wanted} is not an adjustment this car declares"}
        parameter = self.spec.parameter(wanted)
        if not parameter.is_legal(float(value)):
            return {"error": f"{value} is not a legal stored value for {wanted}"}
        self._request += 1
        answer = self.rig.ask(wanted, float(value), self._request)
        if answer is None:
            return {"error": "the app in the game did not answer the restore request"}
        if answer.get("result") not in {"applied", "ok"}:
            return {"error": f"the game refused the restore: {answer}"}
        return {"restored": wanted, "stored_value": float(value), "answer": answer}

    def launch_session(self) -> dict[str, Any]:
        """Take the car for this car and track, waiting for the session to open.

        The game has to be running with the session this run asked for: the
        command starts it with --launch before the agent's loop begins. This
        tool waits for the session and says the program is driving, so the
        app in the game hands the car over.
        """
        from ..reference.csp import public_state
        from ..reference.screen import the_game_window

        if public_state(self.car_index) is None and the_game_window() is None:
            return {
                "error": "the game is not running. Start the run with --launch so the "
                "program starts the game itself, or start the game and press Drive "
                "in the session this car and track were asked for"
            }
        return self.take_the_session()

    def take_the_session(self) -> dict[str, Any]:
        """Say the program is driving and wait for the session to answer.

        This is the part of launching that does not look at the machine: the
        caller -- the tool's guard, or an automatic run whose command already
        started the game -- is the one that decides the game is there.
        """
        channel.write_drive(True)
        # A request an earlier run left behind is one the app has not seen,
        # and it would land in this session; the same rule the optimizer
        # follows at its start.
        channel.clear_setup_request()
        # The log that is newest now belongs to the session that was running
        # before this one, if any: it is what tells a stint whether the
        # session it drives has written a log of its own.
        self._log_at_start = _newest_log()
        self._start_the_heartbeat()
        try:
            if self.wait_for_session is not None:
                self.wait_for_session()
            else:
                self.rig.wait(self.wait_s, "")
        except DriveError as error:
            return {"error": str(error)}
        self._launched = True
        return {"session": "open", "car": self.car_id, "track": self.track_id}

    def _start_the_heartbeat(self) -> None:
        """Keep the word that the program is driving fresh for as long as it
        holds the session.

        The word is what the app in the game reads to know that somebody is
        still there, and it goes stale after a minute. A model that thinks
        for five minutes is still here, and the app parks the car when the
        word goes stale: measured on this machine on 2026-11-01, the car sat
        in the pit box and the stint counted nothing, because the gap was
        the model's thinking and not the program's absence.

        So the word is written again from a thread of its own, for as long as
        the session is held.
        """
        if self._heartbeat is not None:
            return

        def beat() -> None:
            while not self._stop_heartbeat.wait(HEARTBEAT_S):
                channel.keep_driving()

        self._stop_heartbeat = threading.Event()
        self._heartbeat = threading.Thread(target=beat, daemon=True)
        self._heartbeat.start()

    def close(self) -> None:
        """Let the car go, and stop saying the program is driving."""
        self._stop_the_heartbeat()
        self.rig.close()

    def _stop_the_heartbeat(self) -> None:
        """Stop the thread, and wait for it to stop.

        The thread is joined, so that no write of the word can land after
        this returns: the caller says the program has stopped driving, and
        that has to be true when it says it.
        """
        thread, self._heartbeat = self._heartbeat, None
        if thread is None:
            return
        self._stop_heartbeat.set()
        thread.join(timeout=HEARTBEAT_S * 3)

    def run_stint(self, laps: int | None = None) -> dict[str, Any]:
        """Drive a stint and measure it: lap times and what the car did.

        The session is not started again. A stint measures the laps it drove
        -- the ones that began after the stint began, and after a change the
        ones that began after the change -- and the session carries on. That
        is the only way it can be done here: the game's own restart request
        is not taken by the game, measured on this machine on 2026-11-01,
        so a run that waited for the session to start again waited for
        something that did not happen.

        The result carries the lap times the game's own counter accepted, the
        steady laps the measurement gate kept, and the symptoms the
        behaviour shows, and it settles the waiting change.
        """
        if not self._launched:
            return {"error": "there is no session yet; call launch_session first"}
        count = self.laps if laps is None else int(laps)
        if count < MIN_STINT_LAPS:
            return {
                "error": f"a stint needs at least {MIN_STINT_LAPS} laps; fewer cannot be "
                "told apart from the driver"
            }
        changed = self._pending is not None
        if not changed:
            # A baseline stint measures the laps that begin now.
            self._from_row = self._rows_now()
        # The log the session had before this stint: its laps are the ones
        # the car drove before the stint, and the stint counts the ones after.
        earlier = _newest_log()
        try:
            report = self.rig.drive(count, _telemetry_folder(), earlier, restart_expected=False)
        except DriveError as error:
            return {"error": f"the stint could not be driven: {error}"}
        log = report.log if report.log is not None else _newest_log()
        if log is None:
            return {"error": "the bridge wrote no telemetry log, so the stint cannot be measured"}
        self._previous_log = log
        result = self._measure(log)
        result["laps_asked"] = count
        result["session_restarts"] = report.restarts
        if changed:
            result["change_measured"] = self._last_change
            self._pending = None
            self._last_change = {}
        return result

    def _rows_now(self) -> int:
        """How many rows the log holds right now.

        This is the mark a measurement starts from: a lap that began before
        the mark is a lap of what the car was before, and a lap that began
        after it is a lap of what the car is now. The mark belongs to the
        log it was taken in.
        """
        newest = _newest_log()
        if newest is None:
            self._from_log = None
            return 0
        self._from_log = newest
        try:
            with newest.open("rb") as handle:
                rows = 0
                while True:
                    chunk = handle.read(1 << 20)
                    if not chunk:
                        break
                    rows += chunk.count(b"\n")
        except OSError:
            return 0
        return max(0, rows - 1)

    def _an_earlier_log(self) -> Path | None:
        """The log of an earlier session, when the running session has not
        written one of its own.

        The bridge writes one log per session. The log that was newest when
        the session was taken belongs to the run before this one; when the
        session running has written a log of its own, the newest is that one
        and the stint may read it as it stands.
        """
        if self._log_at_start is None:
            return None
        newest = _newest_log()
        if newest is None or newest != self._log_at_start:
            return None
        return self._log_at_start

    # -- the web ----------------------------------------------------------

    def web_search(self, query: str) -> dict[str, Any]:
        """Search the web, and give back the first few results."""
        try:
            response = self._http().get(
                "https://html.duckduckgo.com/html/",
                params={"q": str(query)},
                headers={"User-Agent": "acautotune-agent/1.0"},
                follow_redirects=True,
            )
        except httpx.HTTPError as error:
            return {"error": f"the search could not be reached: {error}"}
        if response.status_code >= 400:
            return {"error": f"the search answered {response.status_code}"}
        results = _duckduckgo_results(response.text)
        if not results:
            return {"results": [], "note": f"nothing was found for {query!r}"}
        return {"results": results}

    def web_fetch(self, url: str) -> dict[str, Any]:
        """Fetch one page, as readable text."""
        parsed = urlparse(str(url))
        if parsed.scheme not in {"http", "https"}:
            return {
                "error": f"only http and https pages can be fetched, and {url!r} is not one"
            }
        try:
            response = self._http().get(str(url), follow_redirects=True)
        except httpx.HTTPError as error:
            return {"error": f"the page could not be fetched: {error}"}
        if response.status_code >= 400:
            return {"error": f"the page answered {response.status_code}"}
        text = response.text[:200_000]
        if "html" in response.headers.get("content-type", ""):
            text = _html_text(text)
        return {"url": str(response.url), "text": text[:8_000]}

    # -- underneath -------------------------------------------------------

    def _http(self) -> httpx.Client:
        if self.http is None:
            self.http = httpx.Client(timeout=30.0)
        return self.http

    def _corners(self) -> tuple[Corner, ...]:
        try:
            track = read_track(self.paths.install_root, self.track_id)
        except Exception:
            return ()
        return tuple(
            Corner(section.name, section.start, section.end) for section in track.sections
        )

    def _measure(self, log: Path) -> dict[str, Any]:
        """One measured stint: lap times, and the behaviour behind them.

        Only the laps that belong to the stint are measured: the ones that
        began after the stint began, and after a change the ones that began
        after the change. The lap that was in progress when the change landed
        is a lap of both, and it is left out.

        The mark belongs to the log it was taken in: a session that wrote a
        new log has its own laps, and the mark does not reach into it.
        """
        telemetry = read_log(log)
        analysis = analyse(telemetry)
        from_row = self._from_row if self._from_log == log else 0
        stint_laps = tuple(lap for lap in analysis.laps if lap.start_row >= from_row)
        stint = dataclasses.replace(analysis, laps=stint_laps)
        selection = select_laps(stint)
        corners = self._corners()
        symptoms: list[dict[str, Any]] = []
        if corners:
            balance = measure_balance(telemetry, stint, corners, self.spec.damper_zones)
            diagnosis = diagnose(balance, stint)
            symptoms = [dataclasses.asdict(symptom) for symptom in diagnosis.symptoms]
            reason = diagnosis.reason
        else:
            reason = (
                "this track has no named corners, so the balance could not be read; "
                "lap times only"
            )
        return {
            "log": str(log),
            "counted_laps": len(stint.valid_laps),
            "lap_times_s": [round(lap.lap_time_s, 3) for lap in stint.valid_laps],
            "steady_laps_s": [round(lap.lap_time_s, 3) for lap in selection.laps],
            "mean_steady_s": _mean_of(selection.laps),
            "best_lap_s": selection.best_lap_s,
            "pace_variation": round(selection.pace_variation, 4),
            "rejected_laps": [
                f"lap {lap.number}: {why}" for lap, why in selection.rejected
            ],
            "symptoms": symptoms,
            "diagnosis": reason,
        }


def _mean_of(laps: tuple) -> float | None:
    """The mean of the laps, or None when there are none."""
    if not laps:
        return None
    return round(sum(lap.lap_time_s for lap in laps) / len(laps), 3)


def _duckduckgo_results(page: str) -> list[dict[str, str]]:
    """The result titles, links and snippets in a DuckDuckGo answer page."""
    links = re.findall(
        r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page, flags=re.S
    )
    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', page, flags=re.S)
    results = []
    for index, (href, title) in enumerate(links[:5]):
        snippet = snippets[index] if index < len(snippets) else ""
        results.append(
            {
                "title": _html_text(title).strip(),
                "url": _unwrapped(href),
                "snippet": _html_text(snippet).strip(),
            }
        )
    return results


def _unwrapped(href: str) -> str:
    """The page a DuckDuckGo redirect link actually points at."""
    parsed = urlparse(href)
    target = parse_qs(parsed.query).get("uddg")
    if target:
        return target[0]
    return href if href.startswith(("http://", "https://")) else f"https:{href}"


_TAGGED = re.compile(r"<[^>]+>")
_SCRIPT = re.compile(r"<(script|style)[^>]*>.*?</\1>", flags=re.S | re.I)


def _html_text(document: str) -> str:
    """The readable text of an HTML page, with the markup taken out."""
    without_blocks = _SCRIPT.sub(" ", document)
    text = html.unescape(_TAGGED.sub(" ", without_blocks))
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


_SCHEMAS: tuple[dict[str, Any], ...] = (
    {
        "type": "function",
        "function": {
            "name": "list_parameters",
            "description": (
                "List every adjustment the car declares: names, tabs, and the "
                "stored representation each one takes (a whole click index, or a "
                "physical value with its range and step)."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_current_setup",
            "description": (
                "The setup the car is running now, as stored values, from the "
                "running game when it has published one and from the driver's "
                "saved setup otherwise."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_parameter",
            "description": (
                "Change one adjustment of the car's setup to one stored value, "
                "through the game itself. The value must be legal in the stored "
                "representation list_parameters reports: whole clicks for a "
                "click parameter, inside the range for a physical one; illegal "
                "values are refused, not clamped. Only one change may wait to "
                "be measured: run_stint settles it before the next change."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "the adjustment's key"},
                    "value": {"type": "number", "description": "the stored value to set"},
                },
                "required": ["key", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "launch_session",
            "description": (
                "Wait for the game's session for this car and track and take the "
                "car over, so stints can be driven. The game has to be running "
                "already; the run's command starts it when asked to."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_stint",
            "description": (
                "Drive a stint with the game's autopilot and measure it: the lap "
                "times the game counted, the steady laps the measurement kept, "
                "and the symptoms the car's behaviour shows (balance per corner "
                "phase, braking, ride). When a change is waiting, the session is "
                "restarted first so the laps belong to this setup."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "laps": {
                        "type": "integer",
                        "description": f"how many laps to drive; at least {MIN_STINT_LAPS}",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "Search the web for information (setup theory, a parameter's "
                "meaning, a track's corner names), and get back the first few "
                "results with titles, links and snippets."
            ),
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_fetch",
            "description": (
                "Fetch one http or https page and get it back as readable text, "
                "trimmed to what fits an answer."
            ),
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
)
