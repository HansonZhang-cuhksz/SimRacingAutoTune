from __future__ import annotations

import contextlib
import dataclasses
import html
import math
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from ..ac.cars import CarSpec, SetupParameter, derive_stored_scale, scaled, unscaled
from ..ac.setups import SetupValues, read_setup
from ..ac.tracks import read_track
from ..diagnosis.classify import Diagnosis, Symptom, diagnose
from ..diagnosis.pace import compare as compare_pace
from ..diagnosis.pace import steady_laps
from ..diagnosis.playbook import plan as plan_from_playbook
from ..diagnosis.prescribe import hypotheses
from ..diagnosis.rules import Signature, default_rules
from ..diagnosis.verify import verify
from ..paths import AcPaths
from ..reference import channel
from ..reference.rig import Rig
from ..reference.session import DriveError
from ..telemetry.balance import DAMPER_SHARES, BalanceReport, Corner
from ..telemetry.balance import measure as measure_balance
from ..telemetry.features import SessionAnalysis, analyse, corner_columns, select_laps
from ..telemetry.ingest import TelemetryLog, read_log
from .client import http_client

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
    from ..paths import telemetry_root
    from ..reference import channel

    folder = telemetry_root()
    channel.sync_channel_folder(folder)
    return folder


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
    layout_id: str = ""
    laps: int = 4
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
    auto_launch: bool = False
    _started_game: bool = field(default=False, init=False)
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
    #: The stint the next change is judged against, and the stint that just ran.
    _reference_stint: SessionAnalysis | None = field(default=None, init=False)
    _reference_balance: BalanceReport | None = field(default=None, init=False)
    _reference_diagnosis: Diagnosis | None = field(default=None, init=False)
    _latest_stint: SessionAnalysis | None = field(default=None, init=False)
    _latest_balance: BalanceReport | None = field(default=None, init=False)
    _latest_diagnosis: Diagnosis | None = field(default=None, init=False)

    def keep_last_stint(self) -> None:
        """Make the last measured stint the reference for the next change."""
        if self._latest_balance is not None:
            self._reference_stint = self._latest_stint
            self._reference_balance = self._latest_balance
            self._reference_diagnosis = self._latest_diagnosis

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
            "get_setup_for_car_and_track": self.get_setup_for_car_and_track,
            "get_car_setup": self.get_setup_for_car_and_track,
            "set_parameter": self.set_parameter,
            "launch_session": self.launch_session,
            "run_stint": self.run_stint,
            "web_search": self.web_search,
            "web_fetch": self.web_fetch,
            "list_cars": self.list_cars,
            "list_tracks": self.list_tracks,
            "list_cars_and_tracks": self.list_cars_and_tracks,
            "list_setups": self.list_setups,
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

    def _stored_values(self) -> dict[str, float]:
        return self._stored_values_for(self.car_id)

    def _stored_values_for(self, car_id: str) -> dict[str, float]:
        current = self.get_current_setup(car=car_id)
        values = current.get("values")
        if isinstance(values, dict):
            return {str(k).upper(): float(v) for k, v in values.items()}
        return {}

    def _adopted_parameter(
        self,
        key: str,
        values: Mapping[str, float] | None = None,
    ) -> tuple[SetupParameter, float]:
        """The parameter in the unit the car's setup actually stores (`ADR-0064`)."""
        return self._adopted_parameter_for(self.spec, key, values)

    def _adopted_parameter_for(
        self,
        spec: CarSpec,
        key: str,
        values: Mapping[str, float] | None = None,
    ) -> tuple[SetupParameter, float]:
        parameter = spec.parameter(key)
        if values is None:
            values = self._stored_values_for(spec.car_id)
        stored = values.get(parameter.key)
        if stored is None or parameter.is_legal(stored):
            return parameter, 1.0
        family = parameter.key.rsplit("_", 1)[0]
        family_values = [
            val
            for other, val in values.items()
            if other == parameter.key or other.rsplit("_", 1)[0] == family
        ]
        scale = derive_stored_scale(parameter, family_values)
        if scale is None:
            return parameter, 1.0
        adopted = dataclasses.replace(
            parameter,
            minimum=unscaled(parameter.minimum, scale),
            maximum=unscaled(parameter.maximum, scale),
            step=1.0,
        )
        return adopted, scale

    def _car_name(self, car_id: str) -> str:
        try:
            from ..ac.catalog import Catalog

            catalog = Catalog.load(self.paths.install_root)
            if car_id in catalog.cars_by_id:
                return catalog.cars_by_id[car_id].name
        except Exception:
            pass
        return self.spec.screen_name or car_id

    def _track_name(self, track_id: str, layout_id: str = "") -> str:
        try:
            from ..ac.catalog import Catalog

            catalog = Catalog.load(self.paths.install_root)
            key = f"{track_id}/{layout_id}" if layout_id else track_id
            if key in catalog.tracks_by_id:
                return catalog.tracks_by_id[key].name
            if track_id in catalog.tracks_by_id:
                return catalog.tracks_by_id[track_id].name
        except Exception:
            pass
        return track_id

    def _resolve_car_id(self, car: str | None) -> str:
        if not car or not str(car).strip():
            return self.car_id
        target = str(car).strip()
        try:
            from ..ac.catalog import Catalog

            resolved = Catalog.load(self.paths.install_root).resolve_car(target)
            if resolved:
                return resolved
        except Exception:
            pass
        return target

    def _resolve_track_id(self, track: str | None) -> tuple[str, str]:
        if not track or not str(track).strip():
            return self.track_id, self.layout_id
        target = str(track).strip()
        try:
            from ..ac.catalog import Catalog

            catalog = Catalog.load(self.paths.install_root)
            resolved = catalog.resolve_track(target)
            if resolved:
                entry = catalog.tracks_by_id.get(resolved)
                if entry is not None:
                    return entry.track_id or entry.id, entry.layout_id
                if "/" in resolved:
                    t_id, _, l_id = resolved.partition("/")
                    return t_id, l_id
                return resolved, ""
        except Exception:
            pass
        if "/" in target:
            t_id, _, l_id = target.partition("/")
            return t_id, l_id
        return target, ""

    def list_parameters(self, car: str | None = None) -> dict[str, Any]:
        """Every adjustment the car declares, in the stored representation.

        When car is omitted, reports the active car. An agent can specify another
        car name or id to inspect its setup adjustments and compare chassis configurations.
        """
        target_car = self._resolve_car_id(car)
        if target_car == self.car_id:
            spec = self.spec
            values = self._stored_values()
        else:
            from ..ac.cars import CarDataError, read_car

            try:
                spec = read_car(self.paths.install_root, target_car)
            except CarDataError as error:
                return {"error": f"could not read parameters for car '{target_car}': {error}"}
            values = self._stored_values_for(target_car)

        parameters = []
        for key in spec.parameter_keys:
            raw = spec.parameter(key)
            parameter, scale = self._adopted_parameter_for(spec, key, values)
            if parameter.stores_click_index:
                stored_min, stored_max = 0, parameter.click_count - 1
            else:
                stored_min, stored_max = parameter.minimum, parameter.maximum
            entry: dict[str, Any] = {
                "key": key,
                "name": raw.name,
                "tab": raw.tab,
                "stored_as": "click_index" if parameter.stores_click_index else "physical_value",
                "stored_min": stored_min,
                "stored_max": stored_max,
                "physical_min": raw.minimum,
                "physical_max": raw.maximum,
                "physical_step": raw.step,
            }
            if scale != 1.0:
                entry["stored_scale"] = scale
            parameters.append(entry)
        return {
            "car": target_car,
            "car_name": self._car_name(target_car),
            "parameters": parameters,
        }

    def get_current_setup(
        self,
        car: str | None = None,
        track: str | None = None,
        profile: str | None = None,
    ) -> dict[str, Any]:
        """The setup the car is running now, as stored values.

        When car and track are omitted, returns the active car and track's setup.
        Can specify other cars or tracks (by name or ID), or a specific profile name,
        to read configs. Also returns whether the setup is the program-obtained optimal
        setup (`autotune-result.ini`).
        """
        target_car = self._resolve_car_id(car)
        target_track, target_layout = self._resolve_track_id(track)

        # Check for program-obtained optimal setup on disk
        opt_candidates = [
            self.paths.setups_root / target_car / target_track / "autotune-result.ini",
        ]
        if target_layout:
            opt_candidates.append(
                self.paths.setups_root
                / target_car
                / f"{target_track}_{target_layout}"
                / "autotune-result.ini"
            )
        opt_candidates.append(
            self.paths.setups_root / target_car / "generic" / "autotune-result.ini"
        )
        opt_path = next((p for p in opt_candidates if p.is_file()), None)
        opt_values: dict[str, float] | None = None
        if opt_path is not None:
            with contextlib.suppress(Exception):
                opt_values = dict(read_setup(opt_path).values)

        def make_result(
            source: str,
            values: dict[str, float],
            is_optimal: bool | None = None,
        ) -> dict[str, Any]:
            if is_optimal is None:
                is_optimal = bool(
                    (profile and profile.replace(".ini", "").lower() == "autotune-result")
                    or (opt_values is not None and values == opt_values)
                    or ("autotune-result" in source.lower())
                )

            return {
                "source": source,
                "car": target_car,
                "car_name": self._car_name(target_car),
                "track": target_track,
                "track_name": self._track_name(target_track, target_layout),
                "layout": target_layout,
                "is_optimal_setup": is_optimal,
                "optimal_setup_available": opt_path is not None,
                "values": values,
            }

        if target_car == self.car_id and target_track == self.track_id and not profile:
            published = channel.the_current_setup_for(self.car_id)
            if published is not None:
                return make_result("the running game", published)

        from ..ac.setups import default_setup

        if profile:
            prof_name = profile if profile.endswith(".ini") else f"{profile}.ini"
            candidates = [
                self.paths.setups_root / target_car / target_track / prof_name,
            ]
            if target_layout:
                candidates.append(
                    self.paths.setups_root
                    / target_car
                    / f"{target_track}_{target_layout}"
                    / prof_name
                )
            candidates.append(
                self.paths.setups_root / target_car / "generic" / prof_name
            )
            target_path = next((p for p in candidates if p.is_file()), None)
            if target_path is not None:
                try:
                    vals = dict(read_setup(target_path).values)
                    return make_result(
                        f"the driver's saved setup {target_path.name}", vals
                    )
                except Exception as error:
                    return {"error": f"could not read setup file '{target_path.name}': {error}"}
            return {
                "error": f"profile '{profile}' not found for car '{target_car}' and track '{target_track}'"
            }

        last_candidates = [
            self.paths.setups_root / target_car / target_track / "last.ini",
        ]
        if target_layout:
            last_candidates.append(
                self.paths.setups_root
                / target_car
                / f"{target_track}_{target_layout}"
                / "last.ini"
            )
        last_candidates.append(
            self.paths.setups_root / target_car / "generic" / "last.ini"
        )
        last = next((p for p in last_candidates if p.is_file()), None)
        if last is not None:
            try:
                vals = dict(read_setup(last).values)
                return make_result(f"the driver's saved setup {last.name}", vals)
            except Exception as error:
                return {"error": f"could not read setup file '{last.name}': {error}"}

        from ..ac.cars import CarDataError, read_car

        try:
            target_spec = (
                self.spec
                if target_car == self.car_id
                else read_car(self.paths.install_root, target_car)
            )
            return make_result(
                "car default declaration",
                dict(default_setup(target_spec).values),
            )
        except CarDataError as error:
            return {"error": f"could not load setup for car '{target_car}': {error}"}

    def get_setup_for_car_and_track(
        self, car: str, track: str, profile: str | None = None
    ) -> dict[str, Any]:
        """Get the setup for a specified car and track by providing car and track name or id.

        Also returns whether the setup is the program-obtained optimal setup (`autotune-result.ini`).
        """
        return self.get_current_setup(car=car, track=track, profile=profile)

    def list_cars(self) -> dict[str, Any]:
        """List cars available in the game installation to discover other cars."""
        from ..ac.catalog import Catalog

        catalog = Catalog.load(self.paths.install_root)
        return {
            "active_car": self.car_id,
            "active_car_name": self._car_name(self.car_id),
            "cars": [{"id": c.id, "name": c.name} for c in catalog.cars],
        }

    def list_tracks(self) -> dict[str, Any]:
        """List tracks and layouts available in the game installation to discover other tracks."""
        from ..ac.catalog import Catalog

        catalog = Catalog.load(self.paths.install_root)
        return {
            "active_track": self.track_id,
            "active_layout": self.layout_id,
            "active_track_name": self._track_name(self.track_id, self.layout_id),
            "tracks": [
                {"id": t.id, "name": t.name, "layout": t.layout_id}
                for t in catalog.tracks
            ],
        }

    def list_cars_and_tracks(self) -> dict[str, Any]:
        """List all cars and tracks available in the game installation.

        Shows active car and track, installed cars, and installed tracks with layouts.
        """
        from ..ac.catalog import Catalog

        catalog = Catalog.load(self.paths.install_root)
        return {
            "active_car": {
                "id": self.car_id,
                "name": self._car_name(self.car_id),
            },
            "active_track": {
                "id": self.track_id,
                "layout": self.layout_id,
                "name": self._track_name(self.track_id, self.layout_id),
            },
            "cars": [
                {"id": c.id, "name": c.name, "brand": c.brand}
                for c in catalog.cars
            ],
            "tracks": [
                {
                    "id": t.id,
                    "name": t.name,
                    "track": t.track_id or t.id,
                    "layout": t.layout_id,
                }
                for t in catalog.tracks
            ],
        }

    def list_setups(
        self, car: str | None = None, track: str | None = None
    ) -> dict[str, Any]:
        """List saved setup profiles on disk for a car and track."""
        target_car = self._resolve_car_id(car)
        target_track, _ = self._resolve_track_id(track)
        car_dir = self.paths.setups_root / target_car
        if not car_dir.is_dir():
            return {"car": target_car, "track": target_track, "profiles": []}
        profiles = []
        track_dir = car_dir / target_track
        if track_dir.is_dir():
            for p in sorted(track_dir.glob("*.ini")):
                profiles.append({"name": p.name, "folder": target_track})
        gen_dir = car_dir / "generic"
        if gen_dir.is_dir():
            for p in sorted(gen_dir.glob("*.ini")):
                profiles.append({"name": p.name, "folder": "generic"})
        return {"car": target_car, "track": target_track, "profiles": profiles}

    def set_parameter(
        self, key: str, value: Any, car: str | None = None
    ) -> dict[str, Any]:
        """Ask the in-game app to change one adjustment to one stored value.

        The value is checked against the car's own declaration before it is
        sent: a click parameter takes a whole click index, a physical
        parameter takes a value inside its range, and anything else is
        refused rather than quietly moved to the nearest legal value.
        """
        if car and str(car).strip() and str(car).strip() != self.car_id:
            return {
                "error": f"cannot adjust parameter on car '{car}': live game adjustments only apply to the active car '{self.car_id}'"
            }
        wanted = str(key).strip().upper()
        if wanted == "FUEL":
            return {
                "error": "auto tuning cannot change fuel level: fuel load is fixed by session strategy"
            }
        if wanted == "TYRES" or "COMPOUND" in wanted:
            return {
                "error": "auto tuning cannot change the tyre compound: compound selection belongs to the session scenario"
            }
        if (
            wanted in ("ABS", "TC", "TRACTION_CONTROL")
            or "TRACTION_CONTROL" in wanted
            or wanted.startswith("ABS_")
            or wanted.startswith("TC_")
        ):
            return {
                "error": f"auto tuning cannot change driver aids ({wanted}): "
                "ABS and traction control belong to driver preference and are less related to chassis dynamics"
            }
        if not self.spec.has(wanted):
            return {
                "error": f"{wanted} is not an adjustment this car declares; "
                "list_parameters names what the car has"
            }
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return {"error": f"the value has to be a number, not {value!r}"}
        value = float(value)
        before = self.get_current_setup()
        before_values = (
            {str(k).upper(): float(v) for k, v in before["values"].items()}
            if isinstance(before.get("values"), dict)
            else {}
        )
        parameter, scale = self._adopted_parameter(wanted, before_values)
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
        self._request += 1
        answer = self.rig.ask(wanted, value, self._request)
        if answer is None:
            return {"error": "the app in the game did not answer the change request"}
        if answer.get("result") not in {"applied", "ok"}:
            return {"error": f"the game refused the change: {answer}"}
        self._pending = wanted
        physical_value = (
            scaled(value, scale) if scale != 1.0 else parameter.to_physical(value)
        )
        self._last_change = {
            "key": wanted,
            "before": before_values.get(wanted) if before_values else None,
            "stored_value": value,
            "physical_value": physical_value,
        }
        # The mark of the measurement: the lap that is in progress now is a
        # lap of both setups, so the laps that count are the ones that begin
        # after this.
        self._from_row = self._rows_now()
        return {"changed": wanted, **self._last_change, "answer": answer}

    def restore(
        self, key: str, value: float, car: str | None = None
    ) -> dict[str, Any]:
        """Put one adjustment back to a value the car has already been measured on.

        This is the program's own act, not the model's: it is how a change
        that a stint showed to be worse is taken back out before the next
        prescription. It is not a new prescription, so it does not arm the
        one-change gate -- the gate is about changes waiting to be measured,
        and a value the car has already been measured on has nothing left to
        prove.
        """
        if car and str(car).strip() and str(car).strip() != self.car_id:
            return {
                "error": f"cannot restore parameter on car '{car}': live game adjustments only apply to the active car '{self.car_id}'"
            }
        wanted = str(key).strip().upper()
        if wanted == "FUEL":
            return {
                "error": "auto tuning cannot change fuel level: fuel load is fixed by session strategy"
            }
        if wanted == "TYRES" or "COMPOUND" in wanted:
            return {
                "error": "auto tuning cannot change the tyre compound: compound selection belongs to the session scenario"
            }
        if (
            wanted in ("ABS", "TC", "TRACTION_CONTROL")
            or "TRACTION_CONTROL" in wanted
            or wanted.startswith("ABS_")
            or wanted.startswith("TC_")
        ):
            return {
                "error": f"auto tuning cannot change driver aids ({wanted}): "
                "ABS and traction control belong to driver preference and are less related to chassis dynamics"
            }
        if not self.spec.has(wanted):
            return {"error": f"{wanted} is not an adjustment this car declares"}
        parameter, _scale = self._adopted_parameter(wanted)
        if not parameter.is_legal(float(value)):
            return {"error": f"{value} is not a legal stored value for {wanted}"}
        self._request += 1
        answer = self.rig.ask(wanted, float(value), self._request)
        if answer is None:
            return {"error": "the app in the game did not answer the restore request"}
        if answer.get("result") not in {"applied", "ok"}:
            return {"error": f"the game refused the restore: {answer}"}
        return {"restored": wanted, "stored_value": float(value), "answer": answer}

    def launch_session(
        self, car: str | None = None, track: str | None = None
    ) -> dict[str, Any]:
        """Take the car for this car and track, waiting for the session to open.

        The game has to be running with the session this run asked for. When
        auto_launch is enabled, the program starts the game itself if it is not
        already running. This tool waits for the session and says the program
        is driving, so the app in the game hands the car over.
        """
        if car and str(car).strip() and str(car).strip() != self.car_id:
            return {
                "error": f"cannot launch test session for car '{car}': real game test sessions are restricted to the active car '{self.car_id}'"
            }
        if track and str(track).strip() and str(track).strip() != self.track_id:
            return {
                "error": f"cannot launch test session for track '{track}': real game test sessions are restricted to the active track '{self.track_id}'"
            }
        from ..reference.csp import public_state
        from ..reference.screen import the_game_window

        if public_state(self.car_index) is None and the_game_window() is None:
            if self.auto_launch:
                from types import SimpleNamespace

                from ..cli import _start_the_game_if_asked

                args = SimpleNamespace(
                    launch=True,
                    car=self.car_id,
                    track=self.track_id,
                    layout=self.layout_id,
                    car_index=self.car_index,
                )
                if not _start_the_game_if_asked(self.paths, args):
                    return {
                        "error": "could not start the game for this car and track"
                    }
                self._started_game = True
            else:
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
            self._stop_the_heartbeat()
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
        if self._started_game:
            from ..cli import (
                _close_the_game_this_process_started,
                _give_the_display_back,
                _give_the_session_back,
            )

            _close_the_game_this_process_started()
            _give_the_session_back()
            _give_the_display_back()
            self._started_game = False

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

    def run_stint(
        self,
        laps: int | None = None,
        car: str | None = None,
        track: str | None = None,
    ) -> dict[str, Any]:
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
        if car and str(car).strip() and str(car).strip() != self.car_id:
            return {
                "error": f"cannot run test stint for car '{car}': real game test sessions are restricted to the active car '{self.car_id}'"
            }
        if track and str(track).strip() and str(track).strip() != self.track_id:
            return {
                "error": f"cannot run test stint for track '{track}': real game test sessions are restricted to the active track '{self.track_id}'"
            }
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
            if self._reference_balance is not None and self._latest_balance is not None:
                result["behavior_check"] = _check_the_change(
                    self.spec,
                    self._last_change,
                    self._reference_stint,
                    self._reference_balance,
                    self._reference_diagnosis,
                    self._latest_stint,
                    self._latest_balance,
                )
            self._pending = None
            self._last_change = {}
        if self._reference_balance is None or self.drives_itself:
            self.keep_last_stint()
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
            self.http = http_client(timeout=30.0)
        return self.http

    def _corners(self) -> tuple[Corner, ...]:
        try:
            track = read_track(self.paths.install_root, self.track_id, self.layout_id)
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
        steady = steady_laps(stint)
        steady_times = (
            [round(lap_s, 3) for lap_s in steady]
            if steady
            else [round(lap.lap_time_s, 3) for lap in selection.laps]
        )
        mean_steady = (
            round(sum(steady) / len(steady), 3)
            if steady
            else _mean_of(selection.laps)
        )
        best_lap = round(min(steady), 3) if steady else selection.best_lap_s
        pace_variation = (
            _pace_variation_of(steady)
            if len(steady) >= 2
            else selection.pace_variation
        )
        corners = self._corners()
        current_setup = self.get_current_setup()
        setup_values = current_setup.get("values") if "values" in current_setup else None
        balance = measure_balance(telemetry, stint, corners, self.spec.damper_zones)
        diagnosis = diagnose(balance, stint)
        symptoms = [dataclasses.asdict(symptom) for symptom in diagnosis.symptoms]
        reason = diagnosis.reason
        if not corners and not reason:
            reason = (
                "this track has no named corners, so corner phases are read from "
                "braking and throttle"
            )
        self._latest_stint = stint
        self._latest_balance = balance
        self._latest_diagnosis = diagnosis
        dynamics = _dynamics_of(self.paths, self.car_id, telemetry, stint, balance, self.spec, setup_values)
        rule_book = _rule_book_of(self.spec, setup_values, diagnosis)
        measured: dict[str, Any] = {
            "log": str(log),
            "counted_laps": len(stint.valid_laps),
            "lap_times_s": [round(lap.lap_time_s, 3) for lap in stint.valid_laps],
            "steady_laps_s": steady_times,
            "mean_steady_s": mean_steady,
            "best_lap_s": best_lap,
            "pace_variation": round(pace_variation, 4),
            "rejected_laps": [
                f"lap {lap.number}: {why}" for lap, why in selection.rejected
            ],
            "symptoms": symptoms,
            "diagnosis": reason,
            "dynamics": dynamics,
        }
        if rule_book is not None:
            measured["rule_book"] = rule_book
        return measured


def _pace_variation_of(times: Sequence[float]) -> float:
    valid = [float(t) for t in times if t > 0]
    if len(valid) < 2:
        return 0.0
    mean = sum(valid) / len(valid)
    if mean <= 0:
        return 0.0
    variance = sum((t - mean) ** 2 for t in valid) / len(valid)
    return math.sqrt(variance) / mean


def _rounded(value: float | None, digits: int = 4) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def _median_of_floats(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _dynamics_of(
    paths: AcPaths,
    car_id: str,
    telemetry: TelemetryLog,
    stint: SessionAnalysis,
    balance: BalanceReport,
    spec: CarSpec,
    setup_values: dict[str, float] | None,
) -> dict[str, Any]:
    """The dynamic behaviour of the car across the stint's counted laps."""
    valid = stint.valid_laps
    declared_bias = None
    if setup_values is not None and "FRONT_BIAS" in setup_values:
        declared_bias = float(setup_values["FRONT_BIAS"]) / 100.0

    front_heights = [
        lap.min_ride_height_front_m * 1000.0
        for lap in valid
        if lap.min_ride_height_front_m is not None
    ]
    rear_heights = [
        lap.min_ride_height_rear_m * 1000.0
        for lap in valid
        if lap.min_ride_height_rear_m is not None
    ]
    rakes = [lap.mean_rake_m * 1000.0 for lap in valid if lap.mean_rake_m is not None]
    dives = [
        lap.dive_under_braking_m * 1000.0
        for lap in valid
        if lap.dive_under_braking_m is not None
    ]
    squats = [
        lap.squat_under_braking_m * 1000.0
        for lap in valid
        if lap.squat_under_braking_m is not None
    ]

    damper_shares: dict[str, float] = {}
    for name, _axle, _band in DAMPER_SHARES:
        values = [float(value) for value in balance.attribute(name)]
        median = _median_of_floats(values)
        if median is not None:
            damper_shares[name] = round(median, 4)

    hot_pressures = _hot_pressures_of(telemetry, valid)
    ideal_pressures = _ideal_pressures_of(spec, setup_values)
    corner_summaries = _corner_summaries_of(balance)
    grip = _grip_of(paths, car_id, telemetry, spec)

    dynamics: dict[str, Any] = {
        "understeer_ratio": _rounded(balance.understeer_ratio, 4),
        "entry_understeer_ratio": _rounded(balance.entry_understeer_ratio, 4),
        "midcorner_understeer_ratio": _rounded(balance.midcorner_understeer_ratio, 4),
        "exit_understeer_ratio": _rounded(balance.exit_understeer_ratio, 4),
        "front_roll_share": _rounded(balance.front_roll_share, 4),
        "rear_roll_share": _rounded(balance.rear_roll_share, 4),
        "braking_front_share": _rounded(balance.braking_front_share, 4),
        "declared_brake_bias": _rounded(declared_bias, 4),
        "braking_front_slip": _rounded(balance.braking_front_slip, 4),
        "braking_rear_slip": _rounded(balance.braking_rear_slip, 4),
        "power_rear_slip": _rounded(balance.power_rear_slip, 4),
        "tyre_temperature_spread_c": _rounded(balance.tyre_temperature_spread, 2),
        "tyre_temperature_middle_excess_c": _rounded(balance.tyre_temperature_middle_excess, 2),
        "bottoming_events": balance.bottoming_events,
        "min_ride_height_front_mm": _rounded(min(front_heights) if front_heights else None, 2),
        "min_ride_height_rear_mm": _rounded(min(rear_heights) if rear_heights else None, 2),
        "mean_rake_mm": _rounded(sum(rakes) / len(rakes) if rakes else None, 2),
        "dive_under_braking_mm": _rounded(sum(dives) / len(dives) if dives else None, 2),
        "squat_under_braking_mm": _rounded(sum(squats) / len(squats) if squats else None, 2),
        "max_lat_g": _rounded(max((lap.max_lat_g for lap in valid), default=None), 3),
        "max_brake_g": _rounded(max((lap.max_brake_g for lap in valid), default=None), 3),
        "mean_top_speed_kmh": _rounded(stint.mean_top_speed_kmh, 2),
        "mean_accel_ms2": _rounded(stint.mean_accel_ms2, 3),
        "contacts": stint.contacts,
        "kerb_strikes": stint.kerb_strikes,
        "wheel_lifts": sum(lap.wheel_lift_events for lap in valid),
    }
    if grip is not None:
        dynamics["tyre_grip"] = _rounded(grip, 4)
    if hot_pressures:
        dynamics["hot_tyre_pressures_psi"] = hot_pressures
    if ideal_pressures:
        dynamics["ideal_tyre_pressures_psi"] = ideal_pressures
    if damper_shares:
        dynamics["dampers"] = damper_shares
    if corner_summaries:
        dynamics["corners"] = corner_summaries
    if balance.notes:
        dynamics["notes"] = list(balance.notes)
    return dynamics


def _hot_pressures_of(telemetry: TelemetryLog, valid_laps: tuple) -> dict[str, float]:
    """Median hot tyre pressure per wheel across the stint's counted laps."""
    columns = corner_columns(telemetry, "pressure_psi")
    if len(columns) != 4 or not valid_laps:
        return {}
    names = ("FL", "FR", "RL", "RR")
    pressures: dict[str, float] = {}
    for label, column_name in zip(names, columns, strict=True):
        series = telemetry.column(column_name)
        samples: list[float] = []
        for lap in valid_laps:
            for row in range(lap.start_row, min(lap.end_row + 1, len(series))):
                value = series[row]
                if value is not None and value > 0:
                    samples.append(float(value))
        median = _median_of_floats(samples)
        if median is not None:
            pressures[label] = round(median, 2)
    return pressures


def _ideal_pressures_of(
    spec: CarSpec, setup_values: dict[str, float] | None
) -> dict[str, float]:
    """The compound's declared ideal hot pressure per axle, when available."""
    if not spec.compounds:
        return {}
    index = 0
    if setup_values is not None and "TYRE_COMPOUND" in setup_values:
        candidate = int(setup_values["TYRE_COMPOUND"])
        if 0 <= candidate < len(spec.compounds):
            index = candidate
    compound = spec.compounds[index]
    out: dict[str, float] = {}
    if compound.ideal_pressure_front is not None:
        out["front"] = round(float(compound.ideal_pressure_front), 2)
    if compound.ideal_pressure_rear is not None:
        out["rear"] = round(float(compound.ideal_pressure_rear), 2)
    return out


def _corner_summaries_of(balance: BalanceReport) -> list[dict[str, Any]]:
    """Per-corner understeer ratios by phase across the stint's laps."""
    by_name: dict[str, dict[str, list[float]]] = {}
    order: list[str] = []
    for lap in balance.laps:
        for corner in lap.corners:
            if corner.name not in by_name:
                order.append(corner.name)
                by_name[corner.name] = {
                    "entry": [],
                    "mid": [],
                    "exit": [],
                    "speed": [],
                }
            bucket = by_name[corner.name]
            if corner.entry_ratio is not None:
                bucket["entry"].append(float(corner.entry_ratio))
            if corner.midcorner_ratio is not None:
                bucket["mid"].append(float(corner.midcorner_ratio))
            if corner.exit_ratio is not None:
                bucket["exit"].append(float(corner.exit_ratio))
            if corner.mean_speed_kmh > 0:
                bucket["speed"].append(float(corner.mean_speed_kmh))
    summaries: list[dict[str, Any]] = []
    for name in order:
        bucket = by_name[name]
        summaries.append(
            {
                "name": name,
                "entry_understeer_ratio": _rounded(_median_of_floats(bucket["entry"]), 4),
                "midcorner_understeer_ratio": _rounded(_median_of_floats(bucket["mid"]), 4),
                "exit_understeer_ratio": _rounded(_median_of_floats(bucket["exit"]), 4),
                "mean_speed_kmh": _rounded(_median_of_floats(bucket["speed"]), 1),
            }
        )
    return summaries


def _grip_of(
    paths: AcPaths, car_id: str, telemetry: TelemetryLog, spec: CarSpec
) -> float | None:
    """The tyre grip the car used in the stint, when mass and tyres can be read."""
    if not spec.mass_kg:
        return None
    from ..ac.cars import read_car_file
    from ..ac.tyres import read_tyres
    from ..optimization.grip import GripError
    from ..optimization.grip import measure as measure_grip

    try:
        tyres = read_tyres(lambda name: read_car_file(paths.install_root, car_id, name))
        curve = None
        if tyres and tyres[0].performance_curve.points:
            curve = tyres[0].performance_curve
        measured = measure_grip(telemetry, spec.mass_kg, curve)
    except (GripError, Exception):
        return None
    return measured.mu_corrected if measured.mu_corrected is not None else measured.mu


def _adopted_spec(spec: CarSpec, setup_values: Mapping[str, float]) -> CarSpec:
    """The car's specification with any finer-unit family reconciled (`ADR-0064`)."""
    adopted_parameters = dict(spec.parameters)
    upper_values = {str(k).upper(): float(v) for k, v in setup_values.items()}
    for key in spec.parameter_keys:
        parameter = spec.parameter(key)
        stored = upper_values.get(key)
        if stored is None or parameter.is_legal(stored):
            continue
        family = key.rsplit("_", 1)[0]
        family_values = [
            val
            for other, val in upper_values.items()
            if other == key or other.rsplit("_", 1)[0] == family
        ]
        scale = derive_stored_scale(parameter, family_values)
        if scale is not None:
            adopted_parameters[key] = dataclasses.replace(
                parameter,
                minimum=unscaled(parameter.minimum, scale),
                maximum=unscaled(parameter.maximum, scale),
                step=1.0,
            )
    return dataclasses.replace(spec, parameters=adopted_parameters)


def _rule_book_of(
    spec: CarSpec,
    setup_values: dict[str, float] | None,
    diagnosis: Diagnosis,
) -> dict[str, Any] | None:
    """What the causal rule book prescribes for this stint's symptoms."""
    if not diagnosis.actionable or setup_values is None:
        return None
    try:
        reconciled = _adopted_spec(spec, setup_values)
        planned = plan_from_playbook(reconciled, SetupValues(values=dict(setup_values)), diagnosis)
    except Exception:
        return None
    if planned.made and planned.change is not None and planned.prescription is not None and planned.candidate is not None:
        return {
            "rule_id": planned.prescription.rule_id,
            "order": planned.prescription.order,
            "mechanism": planned.prescription.mechanism,
            "falsifier": planned.prescription.falsifier,
            "parameter": planned.change.parameter,
            "direction": planned.change.direction,
            "before_stored": planned.change.before_stored,
            "after_stored": planned.change.after_stored,
            "expected": planned.change.expected,
            "counter_effect": planned.change.counter_effect,
            "signature": [
                {"measure": item.measure, "direction": item.direction}
                for item in planned.candidate.signature
            ],
        }
    if planned.prescription is not None:
        return {
            "rule_id": planned.prescription.rule_id,
            "order": planned.prescription.order,
            "mechanism": planned.prescription.mechanism,
            "falsifier": planned.prescription.falsifier,
            "skipped": [
                {"parameter": candidate.parameter, "why": why}
                for candidate, why in planned.skipped
            ],
        }
    return None


def _symptom_signature(symptom: Symptom, balance: BalanceReport) -> tuple[Signature, ...]:
    """The dynamic signature that tests whether a diagnosed symptom improved."""
    if symptom.symptom_class == "understeer":
        if symptom.phase == "entry":
            return (
                Signature("entry_understeer_ratio", "falls"),
                Signature("understeer_ratio", "falls"),
            )
        if symptom.phase == "mid_corner":
            return (
                Signature("midcorner_understeer_ratio", "falls"),
                Signature("understeer_ratio", "falls"),
            )
        if symptom.phase == "exit":
            return (
                Signature("exit_understeer_ratio", "falls"),
                Signature("understeer_ratio", "falls"),
            )
        return (Signature("understeer_ratio", "falls"),)
    if symptom.symptom_class == "oversteer":
        if symptom.phase == "entry":
            return (
                Signature("entry_understeer_ratio", "rises"),
                Signature("understeer_ratio", "rises"),
            )
        if symptom.phase == "mid_corner":
            return (
                Signature("midcorner_understeer_ratio", "rises"),
                Signature("understeer_ratio", "rises"),
            )
        if symptom.phase == "exit":
            return (
                Signature("exit_understeer_ratio", "rises"),
                Signature("understeer_ratio", "rises"),
            )
        return (Signature("understeer_ratio", "rises"),)
    if symptom.symptom_class == "ride":
        return (Signature("bottoming_events", "falls"),)
    if symptom.symptom_class == "braking" and balance.braking_front_slip is not None:
        return (Signature("braking_front_slip", "falls"),)
    return ()


def _signature_for_change(
    spec: CarSpec,
    change: dict[str, Any],
    reference_balance: BalanceReport,
    reference_diagnosis: Diagnosis | None,
) -> tuple[tuple[Signature, ...], str, str, str]:
    """The signature, rule id, expected prose, and falsifier for a change."""
    key = str(change.get("key") or "").strip().upper()
    before = change.get("before")
    after = change.get("stored_value", change.get("after"))
    actionable = [
        symptom
        for symptom in (reference_diagnosis.symptoms if reference_diagnosis is not None else ())
        if symptom.is_actionable
    ]
    active_classes = {symptom.symptom_class for symptom in actionable}
    active_phases = {(symptom.symptom_class, symptom.phase) for symptom in actionable}

    if key and spec.has(key) and before is not None and after is not None and active_classes:
        matched = hypotheses(spec.parameter(key), default_rules(), float(before), float(after))
        relevant = [
            (rule, candidate)
            for rule, candidate in matched
            if rule.symptom_class in active_classes and candidate.signature
        ]
        if relevant:
            relevant.sort(
                key=lambda pair: (
                    0
                    if (pair[0].symptom_class, pair[0].phase) in active_phases
                    or pair[0].phase == "any"
                    else 1,
                    pair[0].order,
                )
            )
            rule, candidate = relevant[0]
            return candidate.signature, rule.id, candidate.expected, rule.falsifier

    if actionable:
        primary = actionable[0]
        signature = _symptom_signature(primary, reference_balance)
        return (
            signature,
            f"symptom:{primary.symptom_class}:{primary.phase}",
            f"the {primary.symptom_class} in {primary.phase} eases",
            f"the {primary.symptom_class} measure moves the wrong way",
        )
    return (), "", "", ""


def _check_the_change(
    spec: CarSpec,
    change: dict[str, Any],
    reference_stint: SessionAnalysis | None,
    reference_balance: BalanceReport,
    reference_diagnosis: Diagnosis | None,
    latest_stint: SessionAnalysis | None,
    latest_balance: BalanceReport,
) -> dict[str, Any]:
    """Check what the change did to the car's behaviour and pace."""
    signature, rule_id, expected, falsifier = _signature_for_change(
        spec, change, reference_balance, reference_diagnosis
    )
    verdict = verify(reference_balance, latest_balance, signature)
    out: dict[str, Any] = {
        "verdict": verdict.verdict,
        "reason": verdict.reason,
        "rule_id": rule_id,
        "expected": expected,
        "falsifier": falsifier,
        "measurements": [
            {
                "measure": item.measure,
                "before": round(item.before, 4),
                "after": round(item.after, 4),
                "direction": item.direction,
                "moved_as_expected": item.moved,
                "significant": item.significant,
            }
            for item in verdict.measurements
        ],
    }
    if reference_stint is not None and latest_stint is not None:
        pace = compare_pace(reference_stint, latest_stint)
        if pace is not None:
            out["pace"] = {
                "before_mean_s": round(pace.before_mean_s, 3),
                "after_mean_s": round(pace.after_mean_s, 3),
                "difference_s": round(pace.difference_s, 3),
                "limit_s": round(pace.limit_s, 3),
                "is_a_gain": pace.is_a_gain,
                "is_a_loss": pace.is_a_loss,
                "reason": pace.reason(),
            }
    return out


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
            "name": "list_cars_and_tracks",
            "description": (
                "List all cars and tracks available in the game installation, "
                "along with the active car and track."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_cars",
            "description": (
                "List cars available in the game installation to discover other cars."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_tracks",
            "description": (
                "List tracks and layouts available in the game installation to discover other tracks."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_setups",
            "description": (
                "List saved setup profiles on disk for a car and track."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "car": {
                        "type": "string",
                        "description": "optional car name or id; defaults to the active car",
                    },
                    "track": {
                        "type": "string",
                        "description": "optional track name or id; defaults to the active track",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_parameters",
            "description": (
                "List every adjustment the car declares: names, tabs, and the "
                "stored representation each one takes (a whole click index, or a "
                "physical value with its range and step)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "car": {
                        "type": "string",
                        "description": "optional car name or id to inspect; defaults to the active car",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_current_setup",
            "description": (
                "The setup the car is running now, as stored values, from the "
                "running game when it has published one and from the driver's "
                "saved setup otherwise. Can inspect other cars, tracks, or saved profiles. "
                "Returns whether the setup is the program-obtained optimal setup (autotune-result.ini)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "car": {
                        "type": "string",
                        "description": "optional car name or id; defaults to the active car",
                    },
                    "track": {
                        "type": "string",
                        "description": "optional track name or id; defaults to the active track",
                    },
                    "profile": {
                        "type": "string",
                        "description": "optional saved profile name (e.g. 'autotune-result.ini', 'last.ini')",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_setup_for_car_and_track",
            "description": (
                "Get the setup for a car and track by providing their names or IDs. "
                "Returns the stored values and indicates whether the setup is the "
                "program-obtained optimal setup (autotune-result.ini)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "car": {
                        "type": "string",
                        "description": "the car name or id (e.g. 'Ferrari 458 Italia' or 'ferrari_458')",
                    },
                    "track": {
                        "type": "string",
                        "description": "the track name or id (e.g. 'Vallelunga-Club' or 'ks_vallelunga')",
                    },
                    "profile": {
                        "type": "string",
                        "description": "optional saved profile name (e.g. 'autotune-result.ini', 'last.ini')",
                    },
                },
                "required": ["car", "track"],
            },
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
                "be measured: run_stint settles it before the next change. "
                "Live game adjustments can only be applied to the active car."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "the adjustment's key"},
                    "value": {"type": "number", "description": "the stored value to set"},
                    "car": {
                        "type": "string",
                        "description": "optional car id; can only match the active car",
                    },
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
                "car over, so stints can be driven. Starts the game session if not already running. "
                "Real game sessions can only be launched for the active car and track."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "car": {
                        "type": "string",
                        "description": "optional car id; can only match the active car",
                    },
                    "track": {
                        "type": "string",
                        "description": "optional track id; can only match the active track",
                    },
                },
            },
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
                "restarted first so the laps belong to this setup. "
                "Real game test stints can only be driven for the active car and track."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "laps": {
                        "type": "integer",
                        "description": f"how many laps to drive; at least {MIN_STINT_LAPS}",
                    },
                    "car": {
                        "type": "string",
                        "description": "optional car id; can only match the active car",
                    },
                    "track": {
                        "type": "string",
                        "description": "optional track id; can only match the active track",
                    },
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
