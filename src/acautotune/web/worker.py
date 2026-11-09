"""The work that takes time, run off the request thread.

A stint takes minutes and a model's answer takes as long as the model takes.
Neither can sit inside the request that asked for it, because the standard
library's server answers one request at a time. So the work runs here, on a
thread of its own, and reports back through the state the page reads.

This is the same reaching and deciding split the loop uses. The game is
reached on the worker; the page decides nothing and only shows what the
worker reports.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable
from pathlib import Path

from ..paths import app_root
from .state import PageState, locked

_REPO_ROOT = app_root()

#: How wide a sweep the one-click optimizer drives, either side of the value
#: the car is running. Three values bracket a minimum on both sides when one
#: is there, and the sweep's own yardstick says when they do not.
SWEEP_SPREAD = 1


def _start_the_game(paths) -> None:
    """Start the game when it is not running, the way the sweep does."""
    from acautotune.cli import _give_the_display_back, _reduce_the_display
    from acautotune.reference.csp import public_state
    from acautotune.reference.screen import the_game_window

    if public_state(0) is not None or the_game_window() is not None:
        return
    from acautotune.reference.game import start_game

    _reduce_the_display(paths)
    try:
        start_game(paths.install_root)
    except Exception:
        _give_the_display_back()
        raise


def _telemetry_folder() -> Path:
    from acautotune.cli import _telemetry_folder as folder

    return folder()


def start_sweep(
    state: PageState,
    paths,
    car_id: str,
    track_id: str,
    parameter: str,
    laps: int,
    layout_id: str = "",
) -> None:
    """Run the optimizer on a worker thread, reporting through the state."""
    thread = threading.Thread(
        target=_run_sweep,
        args=(state, paths, car_id, track_id, parameter, laps, layout_id),
        daemon=True,
    )
    thread.start()


def start_global_optimize(
    state: PageState,
    paths,
    car_id: str,
    track_id: str,
    laps: int = 4,
    starting_profile: str = "",
    starting_folder: str = "",
    layout_id: str = "",
) -> None:
    """Run the staged all-parameter optimizer on a worker thread."""
    thread = threading.Thread(
        target=_run_global_optimize,
        args=(
            state,
            paths,
            car_id,
            track_id,
            laps,
            starting_profile,
            starting_folder,
            layout_id,
        ),
        daemon=True,
    )
    thread.start()


def stop_optimize(state: PageState) -> None:
    """Request the active optimization run and game test to stop."""
    from acautotune.reference import channel

    with locked():
        state.run.stop_requested = True
        if state.run.running:
            state.run.stage = "stopping search..."
            state.run.thought = "Stop requested by user. Terminating game stint and saving current setup..."
    try:
        channel.write_drive(False)
    except Exception:
        pass


def _build_the_envelope(
    paths, car_id: str, track_id: str, layout_id: str = ""
) -> Path | None:
    """Build the sensitivity envelope from the evidence on disk, if it validates.

    The command is the same one the driver can run by hand; it refuses when
    the evidence is too sparse or refutes the estimate, and this run then
    goes ahead without a certificate, measuring the fastest setup it tries
    and not claiming more.
    """
    track_tag = f"{track_id}__{layout_id}" if layout_id else track_id
    evidence_file = (
        _REPO_ROOT
        / "var"
        / "optimization"
        / f"{car_id}__{track_tag}.json"
    )
    if not evidence_file.is_file():
        evidence_file = (
            _REPO_ROOT
            / "var"
            / "optimization"
            / f"{car_id}__{track_id}.json"
        )
        if not evidence_file.is_file():
            return None

    from argparse import Namespace
    from io import StringIO

    from rich.console import Console

    from acautotune import cli
    from acautotune.cli import cmd_envelope

    args = Namespace(
        install=str(paths.install_root),
        documents=str(paths.documents_root),
        content_manager=(
            str(paths.content_manager) if paths.content_manager is not None else None
        ),
        car=car_id,
        track=track_id,
        parameters="",
        driver="project_reference_ai",
        evidence=(str(evidence_file),),
        out=None,
        margin=1.0,
        bound_noise=0.0,
        no_sweeps=False,
    )
    capture = StringIO()
    old_console = cli.console
    cli.console = Console(file=capture, force_terminal=False, width=120)
    try:
        status = cmd_envelope(args)
    finally:
        cli.console = old_console

    if status != 0:
        return None
    target = (
        _REPO_ROOT
        / "var"
        / "envelopes"
        / f"{car_id}__{track_id}.json"
    )
    return target


def _first_stage_domain(car_id: str, paths) -> str:
    """The domain a one-click run moves: the first stage of the tuning order.

    The page's button is for a driver with no opinion yet, and the hard
    order says the same thing the button should: pressures first. It also
    makes the button work at all on a real car, whose whole declared domain
    cannot be built while some stored units are unreadable (ADR-0062,
    ADR-0005). The certificate records the domain, so the claim stays
    honest about what was searched.
    """
    from acautotune.ac.cars import read_car
    from acautotune.diagnosis.playbook import order_key

    try:
        spec = read_car(paths.install_root, car_id)
    except Exception:  # noqa: BLE001 - a button must not fail on a lookup
        return ""
    def _is_disallowed(key: str) -> bool:
        k = key.upper()
        return (
            k == "FUEL"
            or k == "TYRES"
            or "COMPOUND" in k
            or k in ("ABS", "TC", "TRACTION_CONTROL")
            or "TRACTION_CONTROL" in k
            or k.startswith("ABS_")
            or k.startswith("TC_")
        )

    candidates = [
        parameter
        for parameter in spec.parameters.values()
        if not _is_disallowed(parameter.key)
    ]
    if not candidates:
        return ""
    first = min(order_key(parameter.key) for parameter in candidates)
    keys = sorted(
        parameter.key
        for parameter in candidates
        if order_key(parameter.key) == first
    )
    return ",".join(keys)


def _run_global_optimize(
    state: PageState,
    paths,
    car_id: str,
    track_id: str,
    laps: int = 4,
    starting_profile: str = "",
    starting_folder: str = "",
    layout_id: str = "",
) -> None:
    """Invoke the command-line optimizer with the web server's discovered paths."""
    import json
    from argparse import Namespace

    param_label = (
        f"from {starting_profile}" if starting_profile else "all declared adjustments"
    )
    initial_thought = (
        f"Starting optimization search from {starting_profile}..."
        if starting_profile
        else "Starting optimization search..."
    )

    display_track = f"{track_id}/{layout_id}" if layout_id else track_id
    with locked():
        state.run = type(state.run)(
            running=True,
            car=car_id,
            track=display_track,
            parameter=param_label,
            laps=laps or 4,
            stage="starting global search",
            thought=initial_thought,
            step=0,
        )

    def on_progress(kind: str, text: object) -> None:
        with locked():
            if kind == "thought":
                state.run.thought = str(text)
            elif kind == "stage":
                state.run.stage = str(text)
            elif kind == "lap":
                if isinstance(text, (tuple, list)) and len(text) >= 2:
                    state.run.counted = int(text[0])
                    state.run.laps = int(text[1])
            elif kind == "step":
                state.run.stage = str(text)
                state.run.step += 1
                state.run.counted = 0
                if starting_profile:
                    try:
                        res_ini = paths.setups_root / car_id / track_id / "autotune-result.ini"
                        target_ini = paths.setups_root / car_id / (starting_folder or track_id) / (
                            starting_profile if starting_profile.endswith(".ini") else f"{starting_profile}.ini"
                        )
                        if res_ini.is_file():
                            import shutil
                            shutil.copyfile(res_ini, target_ini)
                    except Exception:
                        pass
    try:
        # The envelope is what upgrades the run's certificate from
        # best_measured to certified: it prices every setup the run never
        # drives. It is built from the evidence already on disk -- earlier
        # runs and the recorded sweeps -- before the car turns a wheel,
        # because the run has to hold the envelope while it drives. This
        # run's own evidence joins the pile afterwards, so the certificate
        # grows with every run even though one run certifies on what came
        # before it.
        with locked():
            state.run.stage = "global search: building the sensitivity envelope"
        envelope_path = _build_the_envelope(paths, car_id, track_id, layout_id)
        from acautotune.cli import cmd_optimize

        with locked():
            state.run.stage = "global search: vehicle prior and adaptive model"
        args = Namespace(
            install=str(paths.install_root),
            documents=str(paths.documents_root),
            content_manager=(
                str(paths.content_manager) if paths.content_manager is not None else None
            ),
            car=car_id,
            track=track_id,
            layout=layout_id,
            parameters=_first_stage_domain(car_id, paths),
            laps=laps,
            evaluations=24,
            max_stalled=2,
            prior_radius=1.0,
            model_radius=0.25,
            epsilon=None,
            sensitivity_file=str(envelope_path) if envelope_path is not None else None,
            envelope=False,
            bound_noise=0.0,
            wait=300.0,
            car_index=0,
            launch=True,
            on_progress=on_progress,
            should_stop=lambda: bool(state.run.stop_requested),
        )
        from io import StringIO

        from rich.console import Console

        from acautotune import cli

        capture = StringIO()
        old_console = cli.console
        cli.console = Console(file=capture, force_terminal=False, width=120)
        try:
            result = cmd_optimize(args)
        finally:
            cli.console = old_console
        if state.run.stop_requested:
            res_ini = paths.setups_root / car_id / track_id / "autotune-result.ini"
            if res_ini.is_file():
                if starting_profile:
                    target_ini = paths.setups_root / car_id / (starting_folder or track_id) / (
                        starting_profile if starting_profile.endswith(".ini") else f"{starting_profile}.ini"
                    )
                    try:
                        import shutil
                        shutil.copyfile(res_ini, target_ini)
                    except Exception:
                        pass
                last_ini = paths.setups_root / car_id / track_id / "last.ini"
                try:
                    import shutil
                    shutil.copyfile(res_ini, last_ini)
                except Exception:
                    pass
            evidence_path = (
                _REPO_ROOT
                / "var"
                / "optimization"
                / f"{car_id}__{track_id}.json"
            )
            with locked():
                state.run.stage = "stopped: kept current setup"
                state.run.thought = "Search stopped by user. Current setup kept as final result."
                if evidence_path.is_file():
                    try:
                        ev = json.loads(evidence_path.read_text(encoding="utf-8"))
                        inc = ev.get("incumbent", {})
                        if "mean_lap_s" in inc:
                            state.run.best_s = inc.get("mean_lap_s")
                    except Exception:
                        pass
            return
        if result != 0:
            lines = [line.strip() for line in capture.getvalue().splitlines() if line.strip()]
            cleanup_prefixes = (
                "the owner's display settings are back",
                "the game session file is back",
                "the game this run started has been closed",
                "the session was let go",
                "written ",
                "evidence: ",
                "certificate: ",
                "certificate reason: ",
            )
            filtered = [
                line for line in lines
                if not any(line.startswith(prefix) for prefix in cleanup_prefixes)
            ]
            stopped_lines = [line for line in filtered if "optimization stopped:" in line]
            if stopped_lines:
                reason = stopped_lines[-1]
            elif filtered:
                reason = filtered[-1]
            else:
                reason = "the global optimizer did not produce a setup"
            raise RuntimeError(reason)
        evidence_path = (
            _REPO_ROOT
            / "var"
            / "optimization"
            / f"{car_id}__{track_id}.json"
        )
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        incumbent = evidence.get("incumbent", {})
        certificate = evidence.get("certificate", {})
        with locked():
            state.run.best_s = incumbent.get("mean_lap_s")
            state.run.log = str(evidence_path)
            state.run.certificate = certificate.get("status", "best_measured")
            state.run.certificate_reason = certificate.get("reason", "")
            state.run.stage = f"done: {state.run.certificate}"
    except Exception as error:
        with locked():
            state.run.error = str(error)
    finally:
        with locked():
            state.run.running = False
            state.run.done = True
            state.run.stop_requested = False


def _run_sweep(
    state: PageState,
    paths,
    car_id: str,
    track_id: str,
    parameter: str,
    laps: int,
    layout_id: str = "",
) -> None:
    display_track = f"{track_id}/{layout_id}" if layout_id else track_id
    with locked():
        state.run = type(state.run)(
            running=True,
            car=car_id,
            track=display_track,
            parameter=parameter,
            laps=laps,
            stage="starting",
        )
    try:
        result = _optimize(
            paths, car_id, track_id, parameter, laps, state, layout_id=layout_id
        )
    except Exception as error:
        with locked():
            state.run.running = False
            state.run.error = str(error)
            state.run.done = True
        return
    with locked():
        state.run.running = False
        state.run.done = True
        state.run.stage = "done"
        state.run.best_s = result.get("best_s")
        state.run.log = result.get("log", "")


def _sweep_values(spec, base, key: str) -> list[float]:
    """The values the one-click optimizer drives, from the car's declaration.

    The value the car is running is the anchor, and one step either side of it
    is swept. That brackets a minimum when one is there, and it is the sweep's
    own yardstick that says whether the differences are the car or the
    driving.
    """
    parameter = spec.parameter(key)
    stored = base.get(key)
    anchor = (
        parameter.to_physical(stored) if stored is not None else parameter.minimum
    )
    step = parameter.step if parameter.step else (parameter.maximum - parameter.minimum) / 10.0
    values = []
    for offset in (-SWEEP_SPREAD, 0, SWEEP_SPREAD):
        value = anchor + offset * step
        if parameter.physical_is_legal(value):
            values.append(round(value, 6))
    # The anchor first is not required, but a run that starts where the car
    # is reads more naturally to a driver watching it.
    return sorted(set(values), key=lambda v: (v != anchor, values.index(v)))


def _optimize(
    paths,
    car_id: str,
    track_id: str,
    key: str,
    laps: int,
    state: PageState,
    layout_id: str = "",
) -> dict:
    """The sweep, driven the way the loop drives it, with live progress."""
    from acautotune.ac.cars import corner_sibling, read_car
    from acautotune.ac.setups import last_setup_path, read_setup, set_physical, write_setup
    from acautotune.ac.tracks import read_track
    from acautotune.cli import _wait_for_the_session
    from acautotune.reference import channel
    from acautotune.reference.csp import SessionControl
    from acautotune.reference.readiness import readiness
    from acautotune.reference.rig import the_game
    from acautotune.reference.session import (
        DriveError,
        ask_for_the_setup_change,
        wait_for_the_session,
    )
    from acautotune.telemetry.features import analyse
    from acautotune.telemetry.ingest import read_log

    spec = read_car(paths.install_root, car_id)
    track_data = read_track(paths.install_root, track_id, layout_id)
    if track_data.ai_line is None:
        raise RuntimeError(f"{track_id} has no racing line")
    if not spec.has(key):
        raise RuntimeError(f"{car_id} has no adjustment called {key}")

    start = last_setup_path(paths.setups_root, car_id)
    if start is None:
        raise RuntimeError(f"{car_id} has no setup the game keeps")
    base = read_setup(start)
    values = _sweep_values(spec, base, key)
    if len(values) < 2:
        raise RuntimeError(f"{key} has too few legal values to sweep")

    ready = readiness(paths.install_root, paths.documents_root, car_id, _telemetry_folder())
    if not ready.ready:
        raise RuntimeError("the car cannot drive itself yet: " + "; ".join(ready.reasons))

    # The game is started by the program when it is not running, so a one-click
    # optimize needs nobody at the keyboard.
    _start_the_game(paths)

    sibling = corner_sibling(key) if not key.startswith("PRESSURE_") else None
    partner = spec.parameters.get(sibling) if sibling else None

    rig = the_game(0)
    _session_control = SessionControl()
    channel.write_drive(True)
    points: list[dict] = []
    try:
        _wait_for_the_session(
            lambda timeout, hint: wait_for_the_session(0, timeout_s=timeout, hint=hint),
            paths,
            300,
            0,
        )
        previous = None
        best_s = None
        for index, value in enumerate(values, start=1):
            if state.run.stop_requested:
                break
            with locked():
                state.run.stage = f"value {index} of {len(values)}: {key} = {value:g}"
            changed = set_physical(spec, base, key, value)
            if partner is not None:
                changed = set_physical(spec, changed, partner.key, value)
            name = f"{car_id}-sweep-{key.lower()}-{value:g}.ini"
            written = paths.setups_root / car_id / track_id / name
            write_setup(written, changed)
            stored = changed.get(key)
            answer = ask_for_the_setup_change(key, stored, index)
            if answer is None:
                raise DriveError(f"the app did not answer the change to {key} = {value:g}")

            before = None if index == 1 and _laps_in_the_session() == 0 else _newest_log()
            _wait_for_the_session(
                lambda timeout, hint: wait_for_the_session(0, timeout_s=timeout, hint=hint),
                paths,
                300,
                0,
            )
            try:
                report = rig.drive(
                    laps,
                    _telemetry_folder(),
                    before,
                    restart_expected=False,
                    should_stop=lambda: bool(state.run.stop_requested),
                )
            except TypeError:
                try:
                    report = rig.drive(laps, _telemetry_folder(), before, restart_expected=False)
                except TypeError:
                    report = rig.drive(laps, _telemetry_folder(), before)
            if state.run.stop_requested or getattr(report, "user_stopped", False):
                break
            with locked():
                state.run.counted = len(report.laps)
            if not report.laps:
                continue
            log = report.log if report.log is not None else _newest_log()
            session = analyse(read_log(log))
            timed = (
                session.valid_laps[-len(report.laps):]
                if len(session.valid_laps) >= len(report.laps)
                else session.valid_laps
            )
            best = min((lap.lap_time_s for lap in timed), default=None)
            points.append({"value": value, "best_s": best})
            if best is not None and (best_s is None or best < best_s):
                best_s = best
            previous = log
        return {"best_s": best_s, "log": previous.name if previous else "", "points": points}
    finally:
        from acautotune.cli import _give_the_display_back

        channel.write_drive(False)
        rig.close()
        _give_the_display_back()


def _laps_in_the_session() -> int:
    from acautotune.telemetry.live import LiveLaps

    return LiveLaps(_telemetry_folder()).read()


def _newest_log() -> Path | None:
    logs = sorted(_telemetry_folder().glob("*.csv"), key=lambda p: p.stat().st_mtime)
    return logs[-1] if logs else None


#: The agent conversations the page has opened, one per car and track. A
#: conversation is kept, because one that forgot what it did would do it
#: again.
_CONVERSATIONS: dict = {}


def reset_agent_chat(
    state: PageState,
    car_id: str,
    track_id: str,
    layout_id: str = "",
) -> None:
    """Close and discard the conversation for this car and track, and clear history."""
    key = (car_id, track_id, layout_id)
    conversation = _CONVERSATIONS.pop(key, None)
    if conversation is not None and hasattr(conversation, "toolkit"):
        with contextlib.suppress(Exception):
            conversation.toolkit.close()
    track_tag = f"{track_id}__{layout_id}" if layout_id else (track_id or "generic")
    transcript = (
        _REPO_ROOT
        / "var"
        / "agent"
        / f"web__{car_id}__{track_tag}.json"
    )
    if transcript.is_file():
        with contextlib.suppress(OSError):
            transcript.unlink()
    with locked():
        state.chat.said = []
        state.chat.thinking = False
        state.chat.car = ""
        state.chat.track = ""


def start_agent_chat(
    state: PageState,
    paths,
    car_id: str,
    track_id: str,
    message: str,
    layout_id: str = "",
) -> None:
    """Answer one driver message with the agent, on a worker thread."""

    def _run() -> None:
        display_track = f"{track_id}/{layout_id}" if layout_id else track_id
        with locked():
            state.chat.thinking = True
            state.chat.car = car_id
            state.chat.track = display_track
            state.chat.said = [{"who": "you", "text": message}]

        def on_chunk(token: str) -> None:
            with locked():
                if (
                    state.chat.said
                    and state.chat.said[-1].get("who") == "mechanic"
                    and not state.chat.said[-1].get("text", "").startswith("tool: ")
                ):
                    state.chat.said[-1]["text"] += token
                else:
                    state.chat.said.append({"who": "mechanic", "text": token})

        try:
            reply = _agent_say(
                paths,
                car_id,
                track_id,
                message,
                state,
                layout_id=layout_id,
                on_chunk=on_chunk,
            )
            with locked():
                if (
                    state.chat.said
                    and state.chat.said[-1].get("who") == "mechanic"
                    and not state.chat.said[-1].get("text", "").startswith("tool: ")
                ):
                    state.chat.said[-1]["text"] = reply
                else:
                    state.chat.said.append({"who": "mechanic", "text": reply})
        except Exception as error:
            with locked():
                state.chat.said.append({"who": "mechanic", "text": f"error: {error}"})
        finally:
            with locked():
                state.chat.thinking = False

    threading.Thread(target=_run, daemon=True).start()


def _agent_say(
    paths,
    car_id: str,
    track_id: str,
    message: str,
    state: PageState,
    layout_id: str = "",
    on_chunk: Callable[[str], None] | None = None,
) -> str:
    """One message through the conversation this car and track keeps."""
    from acautotune.ac.cars import read_car
    from acautotune.agent.client import NvidiaClient, chain_from_environment
    from acautotune.agent.conversation import Conversation
    from acautotune.agent.tools import Toolkit
    from acautotune.reference.rig import the_game

    key = (car_id, track_id, layout_id)
    conversation = _CONVERSATIONS.get(key)
    if conversation is None:
        from acautotune.cli import _wait_for_the_session

        spec = read_car(paths.install_root, car_id)
        rig = the_game()
        # The rig lives as long as the conversation: it is the conversation's
        # hands, and the game takes the car back when the word that the
        # program is driving goes stale, so hands left open are hands the
        # app has already let go of.
        toolkit = Toolkit(
            paths=paths,
            car_id=car_id,
            track_id=track_id,
            layout_id=layout_id,
            rig=rig,
            spec=spec,
            auto_launch=True,
            wait_for_session=lambda: _wait_for_the_session(
                rig.wait, paths, 300, 0
            ),
        )
        track_tag = f"{track_id}__{layout_id}" if layout_id else (track_id or "generic")
        transcript = (
            _REPO_ROOT
            / "var"
            / "agent"
            / f"web__{car_id}__{track_tag}.json"
        )
        conversation = Conversation(
            toolkit,
            NvidiaClient(
                chain=chain_from_environment(),
                timeout_s=90.0,
                probe_timeout_s=15.0,
            ),
            transcript,
        )
        _CONVERSATIONS[key] = conversation

    def watch(step) -> None:
        outcome = "error" if "error" in step.result else "ok"
        why = f": {step.result['error']}" if "error" in step.result else ""
        with locked():
            state.chat.said.append(
                {"who": "mechanic", "text": f"tool: {step.call.name} -> {outcome}{why}"}
            )

    return conversation.say(message, on_step=watch, on_chunk=on_chunk)
