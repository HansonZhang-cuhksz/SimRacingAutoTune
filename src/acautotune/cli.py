"""The command line interface.

This is the surface a human uses, and it is deliberately thin: every command
reads the game's own files and prints what it finds. Commands that produce a
setup write a *new* file in the driver's setups folder rather than touching
the one the game is using, so a mistimed prescription cannot destroy a setup
the driver already had.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.table import Table

from .ac.cars import CarDataError, classify_cars, corner_sibling, list_cars_with_physics, read_car
from .ac.setups import (
    describe_change,
    differences,
    last_setup_path,
    list_setups,
    nudge,
    read_setup,
    session_setup,
    set_physical,
    write_setup,
)
from .ac.tracks import list_layouts, list_tracks, read_track
from .paths import AcPaths, PathsError, discover
from .telemetry.balance import Corner

console = Console()

#: How long the car is given to settle after the session is restarted.
RESTART_SETTLE_S = 3.0

#: The steady laps the measurement gate needs before a stint is evidence
#: (`optimization.telemetry`).
MIN_LAPS_ASKED_FOR = 3

#: The least laps a stint may ask for. The gate needs at least three steady laps;
#: the first lap of a stint is the run out of the pits and is not one of them,
#: so a stint of four laps provides three steady laps.
LEAST_LAPS_PER_STINT = 4

#: How long the program waits for a session before it drives the game's menu to
#: Drive. A session that is already running appears at once, and the game takes
#: a few seconds to show its menu.
PRESS_DRIVE_AFTER_S = 6.0

#: How many times the game's menu is driven to Drive before the run says the
#: session would not start.
#:
#: More than once because the game takes tens of seconds to open its menu
#: after it is started: a single press sent while the game is still loading is
#: a press the menu never sees, and the run would then wait out its whole
#: timeout for a session nobody asked for. Bounded because a game that will
#: not start is a fault to be reported, not waited on.
PRESS_DRIVE_ATTEMPTS = 3

#: How long each press is given to produce a session, in seconds. Long enough
#: for a track to load, short enough that three of them still finish inside a
#: minute and a half.
PRESS_DRIVE_WAIT_S = 45.0

#: The word that makes the conversation write the change it was given.
APPLY_COMMAND = "apply"

#: The word that makes the conversation drive the car and measure it.
DRIVE_COMMAND = "drive"


def _paths(args: argparse.Namespace) -> AcPaths:
    return discover(
        install_root=Path(args.install) if args.install else None,
        documents_root=Path(args.documents) if args.documents else None,
        content_manager=Path(args.content_manager) if args.content_manager else None,
    )


def cmd_paths(args: argparse.Namespace) -> int:
    paths = _paths(args)
    console.print(paths.describe())
    console.print()
    console.print(f"cars with physics : {len(list_cars_with_physics(paths.install_root))}")
    console.print(f"tracks            : {len(list_tracks(paths.install_root))}")
    console.print(f"setups folder     : {paths.setups_root}")
    return 0


def _physics_note(paths: AcPaths, spec) -> str:
    """What the car says about the physics it runs, and what it means.

    The patch reads the controls a program writes through its own physics,
    so a car that does not run that physics cannot be driven by a program.
    The game's own autopilot drives any car, so this says what is different
    about this one rather than what cannot be done.
    """
    from .reference.settings import car_runs_patch_physics, extended_physics

    if car_runs_patch_physics(spec.version):
        return (
            f"the patch's own physics: the car carries it (its own car.ini says "
            f"VERSION={spec.version})"
        )

    switch = extended_physics(paths.install_root, paths.documents_root)
    state = "on" if switch.value else "off"
    return (
        f"the patch's own physics: the car does not carry it (its own car.ini says "
        f"VERSION={spec.version}), and the patch's own physics for every car is {state} "
        f"({switch.source}). A program cannot drive this car by hand; the game's own "
        f"autopilot drives any car."
    )


def _aero_note(spec) -> None:
    """What the car declares about its wings, and what one click of a wing does.

    The lift and the drag of a wing come from the car's own tables, so the
    force a wing makes at a speed is a fact about the car rather than an
    estimate by this tool. The angle the wing is shown at is the one the car
    declares, which is the angle it runs at before anybody moves it.
    """
    from .ac.aero import downforce_difference_n

    for wing in spec.aero.wings:
        if wing.section not in spec.parameters:
            continue
        before = wing.angle_deg
        difference = downforce_difference_n(
            spec.aero, 200.0, {wing.section: before}, {wing.section: before + 1.0}
        )
        console.print(
            f"the {wing.name.lower()} wing: the car declares it at {before:g} degrees "
            f"of angle, and one more click at 200 km/h adds {difference:.0f} N of "
            f"downforce"
        )


def cmd_cars(args: argparse.Namespace) -> int:
    paths = _paths(args)
    kinds = classify_cars(paths.install_root)

    if not args.car:
        table = Table("car id", "physics", title="Assetto Corsa cars")
        for car_id, kind in sorted(kinds.items()):
            if kind == "stub" and not args.all:
                continue
            table.add_row(car_id, kind)
        console.print(table)
        console.print(
            f"{len(list_cars_with_physics(paths.install_root))} cars with physics, "
            f"{sum(1 for k in kinds.values() if k == 'stub')} DLC stubs"
        )
        return 0

    spec = read_car(paths.install_root, args.car)
    console.print(f"[bold]{spec.car_id}[/]  ({spec.source}, {len(spec.parameters)} adjustments)")
    if spec.compounds:
        compound = spec.compounds[0]
        front = compound.ideal_pressure_front
        rear = compound.ideal_pressure_rear
        console.print(
            f"compound {compound.name}: ideal "
            f"{front if front is not None else '?'} / {rear if rear is not None else '?'} psi"
        )
    console.print(_physics_note(paths, spec))
    _aero_note(spec)
    table = Table("parameter", "name", "tab", "range", "step", "stored as")
    for parameter in spec.parameters.values():
        table.add_row(
            parameter.key,
            parameter.name,
            parameter.tab,
            f"{parameter.minimum:g}..{parameter.maximum:g}",
            f"{parameter.step:g}",
            "click index" if parameter.stores_click_index else "physical",
        )
    console.print(table)
    return 0


def cmd_tracks(args: argparse.Namespace) -> int:
    paths = _paths(args)

    if not args.track:
        table = Table("track id", "layouts", title="Assetto Corsa tracks")
        for track_id in list_tracks(paths.install_root):
            layouts = list_layouts(paths.install_root, track_id)
            table.add_row(track_id, ", ".join(layouts) if layouts else "-")
        console.print(table)
        return 0

    track = read_track(paths.install_root, args.track, args.layout or "")
    console.print(
        f"[bold]{track.track_id}[/]" + (f"  layout {track.layout_id}" if track.layout_id else "")
    )
    if track.ai_line:
        console.print(
            f"AI line: {len(track.ai_line.points)} points, "
            f"{track.ai_line.length_m:.0f} m, version {track.ai_line.version}"
        )
    else:
        console.print("AI line: none (or not readable)")
    if track.alignment:
        console.print(f"map: {track.alignment.width:.0f} x {track.alignment.height:.0f}")
    if track.sections:
        console.print(f"sections: {len(track.sections)}")
        table = Table("corner", "from", "to")
        for section in track.sections[: args.limit or 12]:
            table.add_row(section.name, f"{section.start:.3f}", f"{section.end:.3f}")
        console.print(table)
    if track.drs:
        console.print(f"DRS zones: {len(track.drs)}")
    return 0


def cmd_setups(args: argparse.Namespace) -> int:
    from .ac.cars import derive_stored_scale

    paths = _paths(args)
    folder = paths.setups_root / args.car / args.track

    if not args.name:
        found = list_setups(paths.setups_root, args.car, args.track)
        if not found:
            console.print(f"[yellow]no setups saved for {args.car} at {args.track}[/]")
            return 1
        table = Table("setup", "size", "modified", title=f"{args.car} at {args.track}")
        for path in found:
            stat = path.stat()
            table.add_row(path.name, f"{stat.st_size} B", f"{stat.st_mtime:.0f}")
        console.print(table)
        return 0

    path = folder / f"{args.name}.ini"
    if not path.is_file():
        console.print(f"[red]no such setup: {path}[/]")
        return 1

    setup = read_setup(path)
    spec = read_car(paths.install_root, args.car)
    console.print(f"[bold]{path.name}[/]  ({len(setup.values)} adjustments)")
    table = Table("parameter", "stored", "physical", "unit")
    problems: list[tuple[str, float, object]] = []
    for key in sorted(setup.values):
        parameter = spec.parameters.get(key)
        if parameter is None:
            table.add_row(key, f"{setup.values[key]:g}", "-", "not declared")
            continue
        stored = setup.values[key]
        table.add_row(
            key,
            f"{stored:g}",
            f"{parameter.to_physical(stored):g}",
            "index" if parameter.stores_click_index else "value",
        )
        if not parameter.is_legal(stored):
            problems.append((key, stored, parameter))
    console.print(table)

    if problems:
        console.print("[yellow]these values are outside the range the car declares:[/]")
        for key, stored, parameter in problems:
            same_unit = [
                setup.values[other]
                for other in setup.values
                if other.upper() == key.upper() or other.upper().rsplit("_", 1)[0] == key.upper().rsplit("_", 1)[0]
            ]
            scale = derive_stored_scale(parameter, same_unit)
            # A factor that makes every value of the family legal is the file
            # saying what unit it holds; a value with no such factor is one the
            # tool cannot read, and it says so rather than rounding it.
            detail = (
                f", and {stored:g} × {scale:g} = {stored * scale:g} is inside it, so the "
                "file holds this family in a finer unit"
                if scale is not None
                else ", and no whole power of ten reconciles them"
            )
            console.print(
                f"  {key} = {stored:g}, declared "
                f"{parameter.minimum:g}..{parameter.maximum:g} step {parameter.step:g}"
                f"{detail}"
            )
        console.print(
            "[dim]the stored number is the one the game reads; the declared range "
            "does not always describe it. See docs/decisions/ADR-0005-stored-units.md[/]"
        )
    return 0


def cmd_nudge(args: argparse.Namespace) -> int:
    paths = _paths(args)
    spec = read_car(paths.install_root, args.car)
    source = list_setups(paths.setups_root, args.car, args.track)
    if not source:
        console.print(f"[red]no setup to start from for {args.car} at {args.track}[/]")
        return 1

    setup = read_setup(source[0])
    try:
        changed = nudge(spec, setup, args.key, args.clicks)
    except Exception as error:
        console.print(f"[red]{error}[/]")
        return 1

    parameter = spec.parameter(args.key)
    before = setup.get(parameter.key)
    after = changed.get(parameter.key)
    console.print(describe_change(spec, parameter, before, after))

    if not args.save:
        console.print("[dim]dry run; pass --save to write a new setup file[/]")
        return 0

    name = f"{args.car}_{args.track}_{args.key.lower()}{args.clicks:+d}".replace("+", "p").replace(
        "-", "m"
    )
    target = paths.setups_root / args.car / args.track / f"{name}.ini"
    write_setup(target, changed)
    console.print(f"[green]written[/] {target}")
    return 0


def cmd_bests(args: argparse.Namespace) -> int:
    paths = _paths(args)
    from .ac.laptimes import read_personal_bests

    bests = read_personal_bests(paths.personal_best_file)
    if not bests:
        console.print("[yellow]no personal bests recorded[/]")
        return 0
    table = Table("car", "track", "layout", "lap", "date")
    for best in bests:
        table.add_row(
            best.car_id,
            best.track_id,
            best.layout_id or "-",
            f"{best.lap_time_ms / 1000:.3f}s",
            "-" if best.date_ms is None else f"{best.date_ms}",
        )
    console.print(table)
    console.print(f"{len(bests)} personal bests")
    return 0


def cmd_sessions(args: argparse.Namespace) -> int:
    paths = _paths(args)
    from .ac.laptimes import driver_laps, list_sessions, pace_variability, read_session

    files = list_sessions(paths.progress_root)
    if not files:
        console.print("[yellow]no session records found[/]")
        return 0

    if args.driver:
        # The gate needs pace variation, so show it rather than only the time.
        rows = []
        for path in files:
            record = read_session(path)
            laps = driver_laps(record, args.driver)
            times = [lap.time_ms for lap in laps if lap.is_valid]
            if not times:
                continue
            rows.append(
                (
                    path.name,
                    record.track_id,
                    record.layout_id,
                    len(times),
                    min(times),
                    pace_variability(times),
                )
            )
        if not rows:
            console.print(f"[yellow]no laps for {args.driver}[/]")
            return 0
        table = Table("session", "track", "layout", "laps", "best", "pace variation")
        for name, track_id, layout_id, count, best, variation in rows[-args.limit :]:
            table.add_row(
                name,
                track_id,
                layout_id or "-",
                str(count),
                f"{best / 1000:.3f}s",
                f"{variation * 100:.2f}%",
            )
        console.print(table)
        console.print(
            "[dim]pace variation is the spread of lap times as a percentage of the mean; "
            "without it, a symptom cannot be told apart from a habit[/]"
        )
        return 0

    table = Table("session", "track", "layout", "players", "laps", "car")
    for path in files[-args.limit :]:
        record = read_session(path)
        table.add_row(
            path.name,
            record.track_id,
            record.layout_id or "-",
            str(len(record.players)),
            str(len(record.laps)),
            record.car_id or "-",
        )
    console.print(table)
    console.print(f"{len(files)} session records; pass --driver to see one driver's pace")
    return 0


def cmd_windows(args: argparse.Namespace) -> int:
    """Say what is open on the screen, and which window is in front.

    This is the question a person would answer by looking, so it is answered by
    looking: every visible window with the program that owns it, and the one
    that has the focus.
    """
    from .reference import screen

    front = screen._user32.GetForegroundWindow()
    console.print("[bold]the windows on this screen:[/]")
    for hwnd, title, program in screen.visible_windows():
        mark = " (in front)" if hwnd == front else ""
        console.print(
            f"  {program or 'an unknown program':<28} {screen.the_size(hwnd):<24} "
            f"{title or 'no title'}{mark}"
        )

    handles = screen.game_windows()
    if handles:
        console.print(
            f"the game's window is the one of {len(handles)}, "
            f"{screen.the_size(screen.the_largest(handles))}"
        )
    else:
        console.print("[yellow]the game's window is not on the screen[/]")
    return 0


def cmd_gui(args: argparse.Namespace) -> int:
    """Open the graphical interface.

    By default, opens the native local desktop GUI window (Tkinter). If --web
    is passed, starts the local loopback web server for browser access.
    """
    if getattr(args, "web", False):
        from .web import server

        console.print(f"[bold]the web GUI is at http://{server.HOST}:{server.PORT}[/]")
        console.print("[dim]open it in a browser; Ctrl+C here stops the server[/]")
        return server.main()

    from .gui import app

    return app.main()


def cmd_telemetry(args: argparse.Namespace) -> int:
    """Summarise the logs the in-game bridge wrote."""
    from .telemetry.ingest import list_logs, read_log

    folder = (
        Path(args.dir) if args.dir else Path(__file__).resolve().parents[2] / "var" / "telemetry"
    )
    logs: list[Path] = []
    if args.file:
        logs = [Path(args.file)]
    else:
        logs = list_logs(folder)
        if not logs:
            console.print(f"[yellow]no telemetry logs in {folder}[/]")
            console.print("[dim]install the bridge and drive a session; see bridge/README.md[/]")

    lost: list[str] = []
    if logs:
        table = Table("log", "rows", "duration", "rate", "channels", "min height")
        for path in logs:
            try:
                log = read_log(path)
            except Exception as error:
                console.print(f"[red]{path.name}: {error}[/]")
                continue
            height = log.min_height_m
            table.add_row(
                path.name,
                str(len(log.rows)),
                f"{log.duration_s:.1f}s",
                f"{log.sample_hz:.0f} Hz",
                str(len(log.columns)),
                "-" if height is None else f"{height * 1000:.0f} mm",
            )
            if not log.rows:
                lost.append(path.name)
        console.print(table)

    for name in lost:
        console.print(
            f"[yellow]{name} has a header and no rows: the bridge started the log and "
            "then stopped writing. The session was lost. Run the self-test below; if it "
            "fails, install the current bridge build before the next stint.[/]"
        )

    from .telemetry.bridge import state as bridge_state
    from .telemetry.bridge_check import check as check_bridge

    paths = _paths(args)
    install_root = paths.install_root
    installed = bridge_state(install_root)
    console.print(f"[dim]{installed.description}[/]")

    result = check_bridge(install_root)
    if result.ok:
        console.print(f"[green]{result.description}[/]")
    else:
        console.print(f"[red]{result.description}[/]")
        console.print(
            "[yellow]the next stint would be lost: install the current bridge build "
            "before driving[/]"
        )

    from .reference.lua import state as lua_state
    from .reference.settings import custom_ai, extended_physics

    app = lua_state(install_root)
    console.print(f"[dim]{app.description}[/]")

    physics = extended_physics(install_root, paths.documents_root)
    console.print(f"[dim]{physics.description}[/]")
    interface = custom_ai(install_root, paths.documents_root)
    console.print(f"[dim]{interface.description}[/]")
    return 0 if logs else 1


def _parse_lap_time(text: str) -> float:
    """A lap time as seconds, written either way a driver would say it.

    ``1:14`` is a minute and fourteen seconds, ``74`` is seventy-four
    seconds, and ``1:14.5`` is the half second in between.
    """
    text = text.strip()
    try:
        if ":" in text:
            minutes, _, seconds = text.partition(":")
            return float(minutes) * 60.0 + float(seconds)
        return float(text)
    except ValueError:
        raise ValueError(f"cannot read {text!r} as a lap time") from None


def cmd_laps(args: argparse.Namespace) -> int:
    """The laps of the last session, from the telemetry the game wrote itself.

    The game writes a dump of its own telemetry at the end of every
    session. It is a backstop: a session our own bridge lost is still a
    session that can be measured.
    """
    from datetime import datetime, timedelta

    from .ac.setups import setup_between
    from .diagnosis.rules import default_rules
    from .telemetry.act_dump import (
        LAP_CHANNEL,
        DumpError,
        Pace,
        counted_laps,
        find_dump,
        format_lap_time,
        read_channels,
    )

    paths = _paths(args)
    dump = Path(args.file) if args.file else find_dump(paths.documents_root)
    if dump is None:
        console.print(
            f"[yellow]the game has written no telemetry dump in {paths.documents_root / 'aim'}[/]"
        )
        console.print("[dim]the dump is written when a session ends[/]")
        return 1

    try:
        channels = read_channels(dump)
        laps = counted_laps(channels)
    except DumpError as error:
        console.print(f"[red]{error}[/]")
        return 1

    if not laps:
        console.print(
            f"[yellow]{dump} holds no lap the game counted[/]"
        )
        console.print(
            "[dim]the dump is written when a session ends, and it holds the session "
            "that ended last. Drive a session in the game and this command reads it; "
            "`acautotune telemetry` reads the logs this project's own bridge wrote, "
            "which are written as the laps happen[/]"
        )
        return 1

    table = Table("lap", "time", "from", "to", "min speed")
    for lap in laps:
        table.add_row(
            str(lap.number),
            format_lap_time(lap.time_s),
            f"{lap.start_s:.1f}s",
            f"{lap.end_s:.1f}s",
            f"{lap.min_speed_kmh:.0f} km/h",
        )
    console.print(table)

    times = [lap.time_ms for lap in laps]
    pace = Pace.of(times)
    console.print(
        f"[bold]{pace.laps} laps[/]   best {format_lap_time(pace.best_s)}   "
        f"mean {format_lap_time(pace.mean_s)}   median {format_lap_time(pace.median_s)}   "
        f"spread {pace.spread_s:.3f} s"
    )
    if args.faster_than:
        limit = _parse_lap_time(args.faster_than)
        quick = [value for value in times if value / 1000.0 < limit]
        console.print(
            f"{len(quick)} of {len(times)} laps under {format_lap_time(limit)}"
        )

    if args.car:
        duration = channels[LAP_CHANNEL].duration_s
        try:
            end = datetime.fromtimestamp(dump.stat().st_mtime)
        except OSError:
            end = datetime.now()
        fitted = setup_between(
            paths.setups_root, args.car, end - timedelta(seconds=duration), end
        )
        if fitted is None:
            console.print(
                "[dim]the game did not record which setup this session ran[/]"
            )
            return 0
        wanted = {
            candidate.parameter
            for rule in default_rules()
            for candidate in rule.candidates
        }
        # A change to one corner of an axle is made to the whole axle, so the
        # other corner is part of the same fact and is shown with it.
        for key in list(wanted):
            sibling = corner_sibling(key)
            if sibling:
                wanted.add(sibling)
        shown = [
            f"{key}={fitted.get(key):g}"
            for key in sorted(wanted)
            if fitted.get(key) is not None
        ]
        console.print("[dim]the setup this session ran:[/] " + "  ".join(shown))
    return 0


def _say_how_much_of_the_log_was_a_paused_frame(log) -> None:
    """Say it when much of a log is the same frame handed over again.

    The game goes on answering with the frame it last had while it is paused,
    and a bridge older than 0.8.0 wrote that frame again every time. Those
    rows carry no new state, and every share taken over the samples counts
    them as though they were measurements -- so a session that is mostly
    nothing reads as a session that was measured.

    Measured on a real log: 16621 of 21425 rows, 77.6 per cent, in one run.
    """
    share = log.share_repeated
    if share < 0.1:
        return
    console.print(
        f"[yellow]{share * 100:.0f} per cent of this log is the same frame handed "
        f"over again ({log.repeated_rows} of {len(log.rows)} rows): the game was "
        f"paused, and the shares taken over the samples count that time as if it "
        f"were measured. The lap times are the game's own and are not affected[/]"
    )


def cmd_analyse(args: argparse.Namespace) -> int:
    """Per-lap features of a telemetry log."""
    from .telemetry.features import analyse, lap_state, select_laps
    from .telemetry.ingest import read_log

    path = Path(args.file)
    try:
        log = read_log(path)
    except Exception as error:
        console.print(f"[red]{error}[/]")
        return 1

    limit = None
    if args.faster_than:
        try:
            limit = _parse_lap_time(args.faster_than)
        except ValueError as error:
            console.print(f"[red]{error}[/]")
            return 2

    session = analyse(log)
    selection = select_laps(session, limit)
    console.print(
        f"[bold]{path.name}[/]  {len(log.rows)} samples, {log.duration_s:.0f} s, "
        f"{log.sample_hz:.0f} Hz, {len(session.laps)} laps found"
    )
    _say_how_much_of_the_log_was_a_paused_frame(log)

    table = Table("lap", "game", "time", "state")
    for lap in session.laps:
        table.add_row(
            str(lap.number),
            "-" if lap.game_lap_number is None else str(lap.game_lap_number),
            f"{lap.lap_time_s:.3f}",
            lap_state(lap, limit),
        )
    console.print(table)

    response = Table("lap", "lat g", "brake g", "km/h", "hits", "lift", "kerb", "rake mm", "dive mm", "squat mm")
    for lap in session.valid_laps:
        dive = (
            "-" if lap.dive_under_braking_m is None else f"{lap.dive_under_braking_m * 1000:+.1f}"
        )
        rake = "-" if lap.mean_rake_m is None else f"{lap.mean_rake_m * 1000:+.1f}"
        squat = (
            "-" if lap.squat_under_braking_m is None else f"{lap.squat_under_braking_m * 1000:+.1f}"
        )
        response.add_row(
            str(lap.number),
            f"{lap.max_lat_g:.2f}",
            f"{lap.max_brake_g:.2f}",
            f"{lap.mean_speed_kmh:.0f}",
            str(lap.impact_events),
            str(lap.wheel_lift_events),
            str(lap.kerb_events),
            rake,
            dive,
            squat,
        )
    console.print(response)

    counted = len(session.valid_laps)
    invalidated = sum(1 for lap in session.laps if lap.invalidated)
    console.print(
        f"{counted} laps the game counted, {invalidated} invalidated by the game"
    )
    if limit is not None:
        console.print(
            f"[bold]{selection.count} laps[/] are not invalidated and faster than "
            f"{limit:.3f} s"
        )
    else:
        console.print(f"[bold]{selection.count} laps[/] are not invalidated")
    if selection.best_lap_s is not None:
        console.print(
            f"best {selection.best_lap_s:.3f}s; "
            f"pace variation {selection.pace_variation * 100:.2f}% "
            f"over the {selection.count} counted laps"
        )
    lifts = sum(lap.wheel_lift_events for lap in session.valid_laps)
    kerbs = sum(lap.kerb_events for lap in session.valid_laps)
    if lifts or kerbs:
        console.print(
            f"{lifts} kerb strikes with a wheel off the ground and {kerbs} vertical "
            f"bounces over the counted laps"
        )
    top_speed = session.mean_top_speed_kmh
    accel = session.mean_accel_ms2
    if top_speed is not None and accel is not None:
        console.print(
            f"the car reached {top_speed:.1f} km/h on the average lap and accelerated "
            f"at {accel:.2f} m/s² at full throttle"
        )
    console.print(
        "[dim]time is the game's own lap time; hits are contacts beyond what the "
        "tyres can do[/]"
    )
    for note in session.corner_channel_notes:
        console.print(f"[yellow]note:[/] {note}")
    return 0


def cmd_atlas(args: argparse.Namespace) -> int:
    """What this car has been told here, and what came of it.

    The record is the history; the knowledge is what a change does on this
    car, here: how far one step of an adjustment moves the symptom it was
    meant to move, and what it costs in lap time. The sweeps are shown too,
    because a sweep is the strongest thing the tool knows about an
    adjustment: it held everything else still.
    """
    from .diagnosis.atlas import Atlas
    from .diagnosis.priors import priors

    paths = _paths(args)
    spec = read_car(paths.install_root, args.car)
    track_id = args.at or "unknown"
    atlas = Atlas.load(
        Path(__file__).resolve().parents[2] / "var" / "atlas" / f"{args.car}__{track_id}.json"
    )

    if not atlas.responses and not atlas.sweeps and not atlas.baselines:
        console.print(f"[yellow]nothing has been tried on {args.car} at {track_id} yet[/]")
        return 0

    if atlas.baselines:
        console.print(f"[bold]the car as it started at {track_id}:[/]")
        for item in atlas.baselines:
            lap = (
                f"{item.lap_time_s:.3f} s" if item.lap_time_s is not None else "not timed"
            )
            console.print(
                f"  {item.measured_at[:10]}  {lap} over {item.laps} laps"
                + (f", grip {item.grip:.3f}" if item.grip is not None else "")
                + (f"  [{item.log}]" if item.log else "")
            )

    if atlas.responses:
        console.print(f"[bold]what {args.car} has been told at {track_id}:[/]")
        for response in atlas.responses:
            console.print(
                f"  {response.measured_at[:10]}  {response.parameter} "
                f"{response.before:g} -> {response.after:g}  "
                f"({response.rule_id}, {response.verdict})"
            )

    if atlas.sweeps:
        console.print(f"[bold]what has been swept on {args.car} at {track_id}:[/]")
        for sweep in atlas.sweeps:
            timed = sweep.timed
            best = sweep.best
            shape = (
                f"{best.value:g} was fastest at {float(best.best_lap_s or 0.0):.3f} s"
                if best is not None
                else "no value produced a lap the game counted"
            )
            console.print(
                f"  {sweep.measured_at[:10]}  {sweep.parameter} at {len(timed)} values: "
                f"{shape}"
            )
            for point in sweep.points:
                console.print(
                    f"    {point.value:g}: "
                    + (
                        f"{float(point.best_lap_s or 0.0):.3f} s"
                        if point.best_lap_s is not None
                        else "no lap"
                    )
                    + (f", grip {point.grip:.3f}" if point.grip is not None else "")
                    + f", {point.laps} laps"
                )
            for note in sweep.notes:
                console.print(f"    [yellow]{note}[/]")

    found = priors(atlas, spec, args.car, track_id)
    if not found:
        console.print(
            "[dim]no change has been measured on this car here yet, so there is "
            "nothing to know about it[/]"
        )
        return 0

    console.print("[bold]what one step of an adjustment does on this car here:[/]")
    for prior in found:
        console.print(f"  {prior.describe()}")
    return 0


def cmd_grip(args: argparse.Namespace) -> int:
    """The grip the tyres made, measured from a log.

    A lap time says how fast the car went; the grip says how much of the tyre
    was used getting there. It is the sideways force over the load, on the
    samples where the car was cornering hard, with the car's own temperature
    curve divided out so that two runs at different tyre temperatures can be
    compared.
    """
    from .ac.cars import read_car_file
    from .ac.tyres import read_tyres
    from .optimization.grip import GripError, measure
    from .telemetry import car_of_log
    from .telemetry.ingest import read_log

    paths = _paths(args)
    spec = read_car(paths.install_root, args.car)
    if not spec.mass_kg:
        console.print(f"[red]{args.car} does not declare its mass, so the grip cannot "
                      "be worked out[/]")
        return 2

    tyres = read_tyres(lambda name: read_car_file(paths.install_root, args.car, name))
    curve = None
    if tyres:
        candidate = tyres[0].performance_curve
        if candidate.points:
            curve = candidate

    log = read_log(Path(args.file))
    wrong_car = car_of_log.the_car_is_wrong(log, spec)
    if wrong_car is not None:
        console.print(f"[red]{wrong_car}[/]")
        return 1
    if car_of_log.the_car_is_not_sayable(log) is not None:
        console.print(
            "[yellow]the log does not say whose car it was, so this figure cannot be "
            "checked against the car it was read against[/]"
        )

    try:
        grip = measure(log, spec.mass_kg, curve)
    except GripError as error:
        console.print(f"[red]{error}[/]")
        return 1

    console.print(f"[bold]{args.car}[/] on {Path(args.file).name}")
    console.print(f"  the grip the tyres made : {grip.mu:.3f}")
    if grip.mu_corrected is not None:
        console.print(
            f"  with the temperature divided out: {grip.mu_corrected:.3f} "
            f"(the car's own curve, at {grip.temperature_c[0]:.0f} to "
            f"{grip.temperature_c[1]:.0f} °C)"
        )
    else:
        console.print(
            "  [dim]no temperature correction: the car declares no curve the tool "
            "could read, or the log carries no tyre temperature[/]"
        )
    if grip.pressure_psi is not None:
        console.print(
            f"  the pressure it ran at  : {grip.pressure_psi[0]:.1f} to "
            f"{grip.pressure_psi[1]:.1f} psi"
        )
    if grip.load_n is not None:
        console.print(
            f"  the load it carried    : {grip.load_n[0]:.0f} to {grip.load_n[1]:.0f} N"
        )
    for note in grip.notes:
        console.print(f"  [dim]{note}[/]")
    return 0


def _prior_note(spec, atlas, car_id: str, track_id: str, parameter: str) -> str | None:
    """What this car has already shown for the adjustment a change is about."""
    from .diagnosis.priors import for_parameter

    found = for_parameter(atlas, spec, car_id, track_id, parameter)
    if not found:
        return None
    return "; ".join(prior.describe() for prior in found)


def _swept_note(atlas, car_id: str, track_id: str, parameter: str) -> str | None:
    """What a sweep of this adjustment here measured, when one was run.

    A sweep is the strongest thing the tool knows about an adjustment, because
    it held everything else still. Where there is one, the prescription quotes
    it before the rule's own expectation: the rule says what should happen and
    the sweep says what did.
    """
    found = atlas.sweeps_of(car_id, track_id, parameter)
    if not found:
        return None
    newest = found[0]
    best = newest.best
    if best is None:
        return None
    timed = newest.timed
    if len(timed) == 1:
        return (
            f"a sweep on {newest.measured_at[:10]} drove {parameter} = "
            f"{best.value:g} and it was the only value that produced a lap"
        )
    return (
        f"a sweep on {newest.measured_at[:10]} drove {parameter} at "
        f"{len(timed)} values and {best.value:g} was fastest, at "
        f"{float(best.best_lap_s or 0.0):.3f} s"
        + (f" with a grip of {best.grip:.3f}" if best.grip is not None else "")
    )


def _setup_for(paths: AcPaths, car_id: str, track_id: str, name: str):
    """The setup the command works from: the one named, or the first one.

    A setup filed under the track comes first, because that is the one the
    driver uses there; the generic folder holds the fallback.
    """
    from .ac.setups import SetupValues

    folders = [track_id] if track_id else []
    folders += [folder for folder in ("generic", "downloaded") if folder not in folders]
    candidates: list[Path] = []
    for folder in folders:
        candidates.extend(list_setups(paths.setups_root, car_id, folder))
    if name:
        for candidate in candidates:
            if candidate.stem == name or candidate.name == name:
                return read_setup(candidate), candidate
        return None, None
    if candidates:
        return read_setup(candidates[0]), candidates[0]
    return SetupValues(), None


def _pricer_for(paths: AcPaths, spec, setup, car_id: str, track_id: str, log) -> object:
    """The pricer the prescription asks, or None when there is no reference.

    The reference is a measured lap of this car at this track, and the
    yardstick is how much the lap time moves on its own here. Without
    either, the pricer is silent rather than made up: a model measured
    against nothing is worse than none.

    `log` is the session already read. Reading it here would read the same
    forty megabytes a second time in the same round, which is several seconds
    of nothing on every round of the loop.
    """
    from .optimization.pricing import make_pricer
    from .optimization.reference import ReferenceError, measure_reference
    from .optimization.vehicle import read_vehicle

    if log is None:
        return None

    try:
        reference = measure_reference(log, car_id, track_id)
    except ReferenceError:
        return None

    from .diagnosis.atlas import Atlas

    atlas = Atlas.load(
        Path(__file__).resolve().parents[2] / "var" / "atlas" / f"{car_id}__{track_id}.json"
    )
    vehicle = read_vehicle(paths, car_id)
    return make_pricer(
        reference,
        vehicle,
        spec,
        setup,
        reference.ride_height_m or None,
        atlas.lap_time_scatter(car_id, track_id),
    )


def cmd_predict(args: argparse.Namespace) -> int:
    """Say what the model makes of a setup on this track.

    The time layer works from a measured lap: the path the reference driver
    took, the speeds it took it at, and what the car could do under braking
    and under power. What it adds is the car's own aerodynamics, so that a
    change of wing or of the ride height can be priced in lap time.

    The baseline is the measured lap, and the model is checked against it
    before anything is said about a change.
    """
    from .ac.setups import diff as setup_diff
    from .optimization.evaluate import predict
    from .optimization.reference import measure_reference
    from .optimization.vehicle import (
        axle_of_ride_height,
        read_vehicle,
        rod_scale_m,
        wing_angles,
        wing_heights,
    )
    from .telemetry import car_of_log
    from .telemetry.ingest import read_log

    paths = _paths(args)
    spec = read_car(paths.install_root, args.car)
    vehicle = read_vehicle(paths, args.car)

    log_path = Path(args.file) if args.file else _newest_log(paths)
    if log_path is None or not log_path.is_file():
        console.print("[red]there is no telemetry log to work from[/]")
        return 2

    log_data = read_log(log_path)

    # The time layer prices the car's own aerodynamics against what the
    # session measured, so a log of another car would be priced as this one.
    wrong_car = car_of_log.the_car_is_wrong(log_data, spec)
    if wrong_car is not None:
        console.print(f"[red]{wrong_car}[/]")
        return 1
    if car_of_log.the_car_is_not_sayable(log_data) is not None:
        console.print(
            "[yellow]the log does not say whose car it was, so the price cannot be "
            "checked against the car it is read against[/]"
        )

    reference = measure_reference(log_data, args.car, args.at or "")

    setup, setup_path = _setup_for(paths, args.car, args.at or "generic", args.setup or "")
    if setup is None:
        console.print(f"[red]there is no setup called {args.setup!r} for this car[/]")
        return 2

    base_angles = wing_angles(spec, setup)
    base_heights = wing_heights(spec, setup, reference.ride_height_m or None)
    base = predict(reference, vehicle, base_angles, base_angles, base_heights, base_heights)

    console.print(f"[bold]the time layer on {args.car} at {args.at or 'this track'}:[/]")
    console.print(f"  the log              : {log_path.name}")
    console.print(f"  the measured lap     : {reference.lap_time_s:.3f} s over {reference.length_m:.0f} m")
    if setup_path is not None:
        console.print(f"  the setup            : {setup_path.name}")
    console.print(f"  the model's lap      : {base.lap_time_s:.3f} s")
    console.print(
        f"  the model is off by  : {base.error_s:+.3f} s "
        f"({base.error_s / reference.lap_time_s * 100:+.2f} %)"
    )
    console.print(
        "[dim]the model is measured against this lap, so the difference it "
        "reports for a change is the difference it can see[/]"
    )

    if not args.set:
        return 0

    console.print()
    console.print("[bold]what the change is worth:[/]")
    for item in args.set:
        key, _, raw = item.partition("=")
        key = key.strip().upper()
        if not key or not raw:
            console.print(f"[red]{item!r} is not written as NAME=VALUE[/]")
            return 2
        try:
            physical = float(raw)
        except ValueError:
            console.print(f"[red]{raw!r} is not a number[/]")
            return 2
        if not spec.has(key):
            console.print(
                f"[red]{args.car} has no adjustment called {key}[/]"
            )
            return 2
        parameter = spec.parameter(key)
        if not parameter.physical_is_legal(physical):
            console.print(
                f"[red]{key} is outside the range the car declares "
                f"({parameter.minimum:g} to {parameter.maximum:g})[/]"
            )
            return 2
        changed = set_physical(spec, setup, key, physical)
        moved = setup_diff(spec, setup, changed)
        axle = axle_of_ride_height(key)
        heights = dict(base_heights)
        if axle is not None:
            # A ride height is priced through the aero table of the wing that
            # hangs off its axle, and not at all when the car has no such
            # table: the height moves nothing in this model then. The unit of
            # the adjustment has to be known too, or the height cannot be
            # worked out at all.
            reads_the_height = any(
                wing.height_lift.points
                and (
                    (axle == "front" and wing.position_m[2] > 0.0)
                    or (axle == "rear" and wing.position_m[2] < 0.0)
                )
                for wing in spec.aero.wings
            )
            scale = rod_scale_m(
                vehicle.rod_length_m,
                {
                    rod_key: spec.parameter(rod_key).to_physical(stored_value)
                    for rod_key, stored_value in setup.values.items()
                    if axle_of_ride_height(rod_key) is not None
                    and spec.has(rod_key)
                },
            )
            if not reads_the_height:
                console.print(
                    f"  {key}: {physical:g} -- the car's aero does not read the "
                    "ride height, so this model has nothing to say"
                )
                continue
            if scale is None:
                console.print(
                    f"  {key}: {physical:g} -- the unit the car stores the ride "
                    "height in is not settled, so the height cannot be worked out"
                )
                continue
            for rod_key, delta in moved.items():
                if axle_of_ride_height(rod_key) != axle:
                    continue
                metres = delta * scale
                for wing in spec.aero.wings:
                    if wing.section in heights and (
                        (axle == "front" and wing.position_m[2] > 0.0)
                        or (axle == "rear" and wing.position_m[2] < 0.0)
                    ):
                        heights[wing.section] = base_heights[wing.section] + metres
            angles = base_angles
        else:
            angles = wing_angles(spec, changed)
        after = predict(reference, vehicle, base_angles, angles, base_heights, heights)
        delta = after.lap_time_s - base.lap_time_s
        stored = setup.get(key)
        if stored is None:
            before_physical = base_angles.get(key, parameter.minimum)
        else:
            before_physical = parameter.to_physical(stored)
        how = describe_change(
            spec,
            parameter,
            parameter.from_physical(before_physical),
            parameter.from_physical(physical),
        )
        console.print(f"  {how}: {delta:+.3f} s a lap")
        if abs(delta) < 5e-4:
            if axle is not None:
                console.print(
                    f"    [dim]the height you asked for sits on a flat part of the "
                    f"car's own aero table, so a step of {10 * (scale or 0.0) * 1000:.0f} mm "
                    "is worth less than this model can show[/]"
                )
            else:
                console.print(
                    "    [dim]this change does not touch the aerodynamics, so this "
                    "model says nothing about it[/]"
                )
    return 0


def cmd_diagnose(args: argparse.Namespace) -> int:
    """Diagnose a session and prescribe one change."""
    from .diagnosis.classify import diagnose
    from .diagnosis.playbook import Complaint, Playbook, plan, refuses_tried
    from .diagnosis.prescribe import watched
    from .diagnosis.rules import default_rules
    from .telemetry import car_of_log
    from .telemetry.balance import measure
    from .telemetry.bridge import state as bridge_state
    from .telemetry.bridge_check import check as check_bridge
    from .telemetry.features import analyse
    from .telemetry.ingest import read_log

    paths = _paths(args)
    spec = read_car(paths.install_root, args.car)

    installed = bridge_state(paths.install_root)
    if not installed.current:
        console.print(f"[yellow]{installed.description}[/]")

    # The instruction below asks the driver to run a session and bring back
    # a log. If the bridge in the game cannot write a row, that session is
    # lost before it starts, so the tool says so here rather than after the
    # next stint.
    probe = check_bridge(paths.install_root)
    if not probe.ok:
        console.print(
            f"[red]the telemetry bridge in the game is not working: {probe.detail}[/]"
        )
        console.print(
            "[yellow]the session you are about to drive would be lost. Install the "
            "current bridge build first; `acautotune telemetry` says how.[/]"
        )

    try:
        log = read_log(Path(args.file))
    except Exception as error:
        console.print(f"[red]{error}[/]")
        return 1

    # Whose car the log was written in. The diagnosis reads the log against
    # this car's own files -- its setup, its damper bands, its brake bias -- so
    # a log of another car would be diagnosed as this one.
    wrong_car = car_of_log.the_car_is_wrong(log, spec)
    if wrong_car is not None:
        console.print(f"[red]{wrong_car}[/]")
        return 1
    if car_of_log.the_car_is_not_sayable(log) is not None:
        console.print(
            "[yellow]the log does not say whose car it was, so the diagnosis cannot "
            "be checked against the car it is read against[/]"
        )
    said_track = car_of_log.which_track(log)
    if said_track and args.at and said_track.lower() != args.at.lower():
        console.print(
            f"[yellow]the log was written on {said_track}, and the diagnosis is "
            f"being made for {args.at}[/]"
        )

    track = args.track or "generic"
    source = list_setups(paths.setups_root, args.car, track)
    if not source:
        console.print(f"[red]no setup saved for {args.car} at {track}[/]")
        return 1
    if args.setup:
        named = [path for path in source if path.stem.lower() == args.setup.lower()]
        if not named:
            console.print(
                f"[red]no setup named {args.setup!r} for {args.car} at {track}[/]"
            )
            return 1
        source = named

    # The setup the car was actually running is the baseline a prescription
    # has to be computed from. The game recorded it, and the log did not.
    fitted = session_setup(paths.setups_root, args.car, Path(args.file))
    if fitted is not None:
        setup = fitted
        setup_name = last_setup_path(paths.setups_root, args.car).name
        console.print(
            f"[dim]setup fitted in this session, from the game's own record: "
            f"{last_setup_path(paths.setups_root, args.car)}[/]"
        )
    else:
        setup = read_setup(source[0])
        setup_name = source[0].name
        console.print(
            f"[dim]setup from {source[0].name}; the game did not record which setup "
            "this session ran[/]"
        )

    session = analyse(log)
    report = measure(log, session, _corners(paths.install_root, args.at), spec.damper_zones)

    bias = None
    bias_parameter = spec.find_by_name("brake", "bias")
    if bias_parameter is not None:
        value = setup.get(bias_parameter.key)
        bias = float(value) if value is not None else None

    diagnosis = diagnose(report, session, declared_brake_bias=bias)

    # What this car has already been told here, and what came of it. The
    # memory is the point of the atlas: a prescription that ignores it will
    # walk the car back into a setup that was already found wanting.
    from .diagnosis.atlas import Atlas

    track_id = args.at or "unknown"
    atlas_path = (
        Path(__file__).resolve().parents[2] / "var" / "atlas" / f"{args.car}__{track_id}.json"
    )
    atlas = Atlas.load(atlas_path)
    if atlas.responses:
        console.print("[bold]what this car has tried here:[/]")
        for response in atlas.responses:
            worth = ""
            if (
                response.lap_time_before_s is not None
                and response.lap_time_after_s is not None
            ):
                worth = (
                    f", the best lap {response.lap_time_before_s:.3f} s -> "
                    f"{response.lap_time_after_s:.3f} s"
                )
            console.print(
                f"  {response.measured_at[:10]}  {response.parameter} "
                f"{response.before:g} -> {response.after:g}  "
                f"({response.rule_id}, {response.verdict}{worth})"
            )

    console.print(
        f"[bold]{Path(args.file).name}[/]  {len(report.laps)} laps the game counted, "
        f"pace variation {report.pace_variation * 100:.2f} %"
    )
    _say_how_much_of_the_log_was_a_paused_frame(log)
    for name, value in diagnosis.measurements:
        console.print(f"  {name} = {value:.4f}")

    # The damper bands, measured from the rate the travel moves at. The bands
    # are the car's own declaration, so a car that declares no boundary is
    # reported as declaring none rather than as having one the tool invented.
    from .telemetry import dampers

    try:
        histogram = dampers.histogram(log, None, spec.damper_zones)
    except dampers.DamperError as error:
        console.print(f"[yellow]the dampers cannot be measured:[/] {error}")
    else:
        console.print(
            f"[bold]the dampers:[/] the rate the travel moves at, taken over "
            f"{histogram.window_samples} samples at {log.sample_hz:.0f} Hz, which resolves "
            f"to {histogram.resolution_m_s:.4f} m/s"
        )
        for entry in histogram.corners:
            bands = "  ".join(f"{band.name} {band.share * 100:.0f}%" for band in entry.bands)
            line = f"  {entry.corner}: {bands}  ({entry.measured_samples} samples, peak {entry.peak_m_s:.4f} m/s"
            if entry.unresolved_samples:
                line += f", {entry.unresolved_samples} samples the channel cannot resolve"
            if entry.airborne_samples:
                line += f", {entry.airborne_samples} samples with the corner in the air"
            if entry.bump_stop_samples is not None:
                line += f", the stop engaged on {entry.bump_stop_samples} samples"
            console.print(line + ")")
        for note in histogram.notes:
            console.print(f"  [yellow]{note}[/]")

    if not diagnosis.symptoms:
        console.print(f"[yellow]nothing to change:[/] {diagnosis.reason}")
        return 0

    for symptom in diagnosis.symptoms:
        console.print(
            f"[bold]the car:[/] {symptom.symptom_class} "
            f"(confidence {symptom.confidence * 100:.0f} %)"
        )
        for line in symptom.evidence:
            console.print(f"  {line}")
    if diagnosis.reason:
        console.print(f"  [yellow]{diagnosis.reason}[/]")

    book = Playbook(default_rules())
    proposals: list[tuple[int, float, int, object, object]] = []
    for symptom in diagnosis.symptoms:
        prescription = book.prescribe(
            Complaint(
                symptom_class=symptom.symptom_class,
                phase=symptom.phase,
                speed_regime=symptom.speed_regime,
                persists=symptom.persists,
            )
        )
        if prescription is None:
            console.print(f"[yellow]no rule covers {symptom.symptom_class} yet[/]")
            continue
        console.print(f"[bold]rule:[/] {prescription.rule_id}")
        console.print(f"  {prescription.mechanism}")
        if prescription.prerequisites:
            console.print("  [dim]this rule needs:[/]")
            for requirement in prescription.prerequisites:
                console.print(f"    - {requirement}")
        for candidate in prescription.candidates:
            proposals.append(
                (
                    book.order_key(candidate.parameter),
                    -symptom.confidence,
                    prescription.order,
                    prescription,
                    candidate,
                )
            )

    # The discipline in requirement R4 is a gate on the parameters, not a
    # preference, and it applies across every symptom that was found: the
    # first change is the earliest one in the order of the parameters. Within
    # a stage, the stronger finding goes first. The atlas is asked what has
    # already been tried here, so that a change the car has already had is
    # not offered again and a change that moved nothing is not repeated in
    # the same direction.
    found = plan(
        spec,
        setup,
        diagnosis,
        refuses_tried(atlas, args.car, track_id),
        _pricer_for(paths, spec, setup, args.car, track_id, log),
        atlas.swept_values(args.car, track_id),
    )
    change = found.change
    chosen = found.prescription
    chosen_candidate = found.candidate
    resolutions = list(found.skipped)

    if change is None or chosen is None:
        console.print("[yellow]no change can be made on this car:[/]")
        for candidate, reason in resolutions:
            console.print(f"  {candidate.parameter}: {reason}")
        return 0

    parameter = spec.parameter(change.parameter)
    described = describe_change(
        spec, parameter, change.before_stored, change.after_stored
    )
    if change.sibling is not None:
        key, before, after = change.sibling
        described += "  " + describe_change(spec, spec.parameter(key), before, after)
    console.print(f"[bold]the change to make now:[/] {described}")
    console.print(f"  expected: {change.expected}")
    console.print(f"  the cost: {change.counter_effect}")
    console.print(f"  if it does not work: {chosen.falsifier}")
    if found.worth_s is not None and found.worth_s != 0.0:
        sign = "faster" if found.worth_s < 0 else "slower"
        console.print(
            f"  the time layer: this change is {abs(found.worth_s):.3f} s a lap "
            f"{sign} on this track"
        )
        # How the model has done here, where its price is quoted. A price from
        # a model that has been wrong every time it was asked is not the same
        # statement as one from a model that has held, and the driver is told
        # which of the two this is.
        record = atlas.prediction_record(args.car, track_id)
        if record.scored:
            console.print(f"  [dim]{record.description}[/]")

    # What this car has already shown for the adjustment the change is
    # about. The rule says what should happen; this says what happened here.
    # A sweep is quoted first, because it held everything else still.
    swept = _swept_note(atlas, args.car, track_id, change.parameter)
    if swept:
        console.print(f"  measured here: {swept}")
        measured_values = atlas.swept_values(args.car, track_id)
        if change.parameter.upper() in measured_values:
            console.print(
                "  [dim]the change is to the value the sweep measured, not one step "
                "from where the car is: the sweep held everything else still[/]"
            )
    note = _prior_note(spec, atlas, args.car, track_id, change.parameter)
    if note:
        console.print(f"  on this car here: {note}")

    # The plan's own record of what it passed over is already only the
    # candidates that could not be made, with the reason for each. It is a pair
    # of a candidate and a reason, not a resolution, and reading it as a
    # resolution is what made this command fall over whenever it had anything
    # to pass over.
    if resolutions:
        console.print("[dim]not chosen:[/]")
        for candidate, reason in resolutions:
            console.print(
                f"  {candidate.parameter} "
                f"{candidate.change} {candidate.amount:g}: {reason}"
            )

    # The instruction to the driver comes from the same code that made the
    # prescription, so the two cannot disagree. The rule in AGENTS.md is
    # that there is only ever one standing instruction.
    moves = f"{change.parameter} {change.before_stored:g} -> {change.after_stored:g}"
    if change.sibling is not None:
        key, before, after = change.sibling
        moves += f" and {key} {before:g} -> {after:g}"
    console.print("[bold]to run it:[/]")
    console.print(f"  car      {args.car}")
    console.print(f"  track    {args.at or track}")
    console.print(f"  setup    {setup_name} with {moves}")
    console.print(f"  rule     {chosen.rule_id}")
    console.print(
        "  laps     8 to 10; the tool counts the ones the game counted, and "
        "you do not have to chase a clean one"
    )
    watch_values = []
    if chosen_candidate is not None:
        for item in chosen_candidate.signature:
            value = getattr(report, item.measure, None)
            if value is not None:
                watch_values.append(f"{item.measure} {value:.3f}")
    if watch_values:
        console.print(
            f"  watch    {', '.join(watch_values)} -- and the tool will say whether "
            "they moved"
        )
    else:
        console.print(
            f"  watch    {watched(change)} -- now "
            f"{report.understeer_ratio:.3f} on the balance and "
            f"{report.front_roll_share:.3f} on the roll, and the tool will say "
            "whether they moved"
        )
    if chosen_candidate is not None and chosen_candidate.signature:
        claims = ", ".join(
            f"{item.measure} {item.direction}" for item in chosen_candidate.signature
        )
        console.print(f"  expect   {claims}")

    # The instruction is written down, so that there is only ever one of them
    # and the check that follows the session is made against this
    # prescription rather than against what somebody remembers of it.
    from .diagnosis.instruction import DEFAULT_PATH as INSTRUCTION_PATH
    from .diagnosis.instruction import Expectation, Instruction
    from .diagnosis.instruction import write as write_instruction

    instruction = Instruction(
        car_id=args.car,
        track_id=args.at or track,
        rule_id=chosen.rule_id,
        parameter=change.parameter,
        before=change.before_stored,
        after=change.after_stored,
        log=Path(args.file).name,
        written_at=datetime.now().isoformat(timespec="seconds"),
        expectations=(
            tuple(
                Expectation(measure=item.measure, direction=item.direction)
                for item in chosen_candidate.signature
            )
            if chosen_candidate is not None
            else ()
        ),
        sibling=change.sibling,
        expected=change.expected,
        counter_effect=change.counter_effect,
        setup=dict(setup.values),
        predicted_s=found.worth_s,
    )
    instruction_path = write_instruction(INSTRUCTION_PATH, instruction)
    console.print(f"[dim]the standing instruction is written to {instruction_path}[/]")

    if not args.save:
        console.print("[dim]dry run; pass --save to write a new setup file[/]")
        return 0

    changed = setup.with_value(change.parameter, change.after_stored)
    if change.sibling is not None:
        key, _before, after = change.sibling
        changed = changed.with_value(key, after)
    name = f"{args.car}_{track}_{change.parameter.lower()}_{change.before_stored:g}_to_{change.after_stored:g}"
    target = paths.setups_root / args.car / track / f"{name}.ini"
    write_setup(target, changed)
    console.print(f"[green]written[/] {target}")
    return 0


def _plural(count: int, one: str, many: str) -> str:
    """A count and the word that goes with it."""
    return f"{count} {one if count == 1 else many}"


def _corners(install_root: Path, track_id: str | None) -> tuple[Corner, ...]:
    """The named corners of a track, for the balance to split by phase.

    A track with no sections, or one that cannot be read, gives no corners
    and the balance falls back to the driver's own inputs to tell the parts
    of a corner apart.
    """
    if not track_id:
        return ()
    try:
        track = read_track(install_root, track_id)
    except Exception:
        return ()
    return tuple(Corner(section.name, section.start, section.end) for section in track.sections)


#: The rig the tuning loop drives through, when one has been supplied. It is
#: built on the first use and kept, because a session control belongs to the
#: run and closing it twice is not a thing to do.
_rig: object | None = None


def _rig_for(args: argparse.Namespace):
    """The rig the loop drives through: the game, unless one was supplied."""
    global _rig
    if _rig is None:
        from .reference.rig import the_game

        _rig = the_game(getattr(args, "car_index", 0))
    return _rig


def _atlas_path_for(car_id: str, track_id: str) -> Path:
    """Where this car and track's memory lives."""
    return Path(__file__).resolve().parents[2] / "var" / "atlas" / f"{car_id}__{track_id}.json"


def _start_the_game_if_asked(paths: AcPaths, args) -> bool:
    """Start the game when the command was asked to, and say what happened.

    A game that is already up is left alone: the program presses Drive in it
    rather than starting a second instance, which the game closes at once.

    When the game is started from here, the session file is taken over first,
    so the session that opens is the car and track the run asked for. That is
    the same two steps Content Manager takes, and it is what makes `--launch`
    a session rather than a resume: without it, Drive opens whatever session
    the file last described, which on this machine is a multiplayer server.
    """
    if not getattr(args, "launch", False):
        return True

    from .reference.csp import public_state
    from .reference.game import GameError, start_game
    from .reference.screen import the_game_window
    from .reference.session_config import SessionFileError

    index = getattr(args, "car_index", 0)
    if public_state(index) is not None or the_game_window() is not None:
        console.print("[dim]the game is already up; the program presses Drive in it[/]")
        return True

    console.print("starting the game")
    try:
        _reduce_the_display(paths)
        _take_the_session_over(paths, args)
        start_game(paths.install_root)
    except (GameError, SessionFileError) as error:
        _give_the_session_back()
        _give_the_display_back()
        console.print(f"[red]{error}[/]")
        return False
    global _STARTED_THE_GAME
    _STARTED_THE_GAME = True
    return True


#: The owner's display, reduced for as long as the game is up.
_REDUCED_DISPLAY = None


def _reduce_the_display(paths: AcPaths) -> None:
    """Run the game windowed and cheap, and remember how to put it back.

    The game reads its display settings when it starts, so the reduction has
    to be in place before that. The framerate limit is left alone: the bridge
    writes one row of telemetry per rendered frame, and the simulation runs
    at the frame rate, so a run that measures the car keeps the owner's
    framerate.
    """
    global _REDUCED_DISPLAY
    from .reference.display import DisplayError, ReducedDisplay

    if _REDUCED_DISPLAY is not None:
        return
    import atexit

    _REDUCED_DISPLAY = ReducedDisplay(paths, cap_framerate=False)
    # A run before this one may have left the reduced settings on disk,
    # because the game writes its own when it closes. The copy is the
    # authority, and it is put back before the reduction is made.
    _REDUCED_DISPLAY.restore_a_later_run_would_have_left()
    try:
        if not _REDUCED_DISPLAY.apply():
            _REDUCED_DISPLAY = None
            return
        atexit.register(_give_the_display_back)
    except DisplayError as error:
        console.print(f"[yellow]{error}[/]")
        _REDUCED_DISPLAY = None
        return
    console.print(f"[dim]{_REDUCED_DISPLAY.describe()}[/]")


def _give_the_display_back() -> None:
    """Put the owner's display settings back."""
    global _REDUCED_DISPLAY
    if _REDUCED_DISPLAY is None:
        return
    reduced, _REDUCED_DISPLAY = _REDUCED_DISPLAY, None
    from .reference.display import DisplayError

    try:
        reduced.restore()
    except DisplayError as error:
        console.print(f"[yellow]{error}[/]")
        return
    console.print("[dim]the owner's display settings are back[/]")


#: The session file this process has taken over, if it has.
_TAKEN_OVER = None


def _take_the_session_over(paths: AcPaths, args) -> None:
    """Point the game's session file at this run's car and track.

    The file is held until the process ends rather than given back after the
    launch: the game reads it when the session opens, which is the press
    after the window appears. `atexit` carries the undo, so a run that raises
    still gives the owner's file back.
    """
    import atexit

    from .reference.session_config import SessionOverride, SessionRequest

    global _TAKEN_OVER
    car = getattr(args, "car", None)
    track = getattr(args, "track", None)
    if not car or not track:
        return
    layout = getattr(args, "layout", "") or ""
    if _TAKEN_OVER is not None:
        if (
            _TAKEN_OVER.request.car_id == car
            and _TAKEN_OVER.request.track_id == track
            and _TAKEN_OVER.request.layout == layout
        ):
            return
        _give_the_session_back()
    override = SessionOverride(
        paths.documents_root,
        SessionRequest(
            car_id=car,
            track_id=track,
            layout=layout,
        ),
    )
    override.__enter__()
    _TAKEN_OVER = override
    atexit.register(_give_the_session_back)
    console.print(
        f"[dim]the session file now describes {car} at {track}; it is given back "
        "when the run ends[/]"
    )


#: Whether this process started the game itself, as against finding one
#: already up.
#:
#: It matters at the end of a run. The session file has to go back to its
#: owner, and the owner's file describes the multiplayer session they last
#: played -- so a game left sitting at its menu would join that server the
#: moment somebody pressed Drive, which is what happened here: the game was
#: started by a run that gave the file back before the game had read it, and
#: the game then opened the owner's server and failed its handshake.
#:
#: So a game this process started is closed before the file is given back,
#: unless a session opened -- a game with a session open has already read the
#: file and will write its own when the session ends. A game the owner
#: started is never closed: it is theirs.
_STARTED_THE_GAME = False


def _give_the_session_back() -> None:
    """Write the game's own session file back, if this process took it over."""
    global _TAKEN_OVER
    if _TAKEN_OVER is None:
        return
    override, _TAKEN_OVER = _TAKEN_OVER, None
    override.__exit__(None, None, None)


def _a_session_opened(paths: AcPaths, args: argparse.Namespace) -> bool:
    """Whether a session is running for this car right now.

    The patch publishes the cars of a running session, so a session that is
    up says so. What this is for: the session file has to go back to its
    owner, and a game sitting at its menu with the owner's file back in
    place would join the owner's multiplayer session the moment Drive was
    pressed -- the handshake failure this machine produced.
    """
    from .reference.csp import public_state

    try:
        return public_state(getattr(args, "car_index", 0)) is not None
    except Exception:
        return False


def _close_the_game_this_process_started() -> None:
    """Close the game, when this process was the one that started it.

    The session file is about to go back to its owner, and the owner's file
    describes a multiplayer session. A game left at its menu would open it
    the moment Drive was pressed, and the owner would see a handshake
    failure that has nothing to do with the run. Closing the game this
    process started leaves the machine as the run found it.
    """
    global _STARTED_THE_GAME
    if not _STARTED_THE_GAME:
        return
    _STARTED_THE_GAME = False
    from .reference.screen import close_the_game_window

    if close_the_game_window():
        console.print("[dim]the game this run started has been closed[/]")
    else:
        console.print(
            "[yellow]the game this run started did not close; it may read the "
            "owner's session file when it is used[/]"
        )


def _declared_parameters(raw: str) -> tuple[str, ...] | None:
    """The search domain a run was asked for, or None for the whole car.

    A real car declares fifty parameters and no evening of stints certifies
    a claim over all of them, so a run names the domain it will move. An
    empty string means the whole car, which is what the desk checks use and
    what a small synthetic car can afford.
    """
    if raw is None:
        return None
    names = tuple(part.strip().upper() for part in raw.split(",") if part.strip())
    return names or None


def _envelope_before_the_run(args: argparse.Namespace) -> str | None:
    """Build the sensitivity envelope from the evidence on disk, if asked and if it validates.

    This is the same head start the page gives a run: the envelope prices
    every setup the run will not drive, and it has to exist before the car
    turns a wheel because the run holds it while it drives. A build that is
    refused is not an error here — the run goes ahead and reports
    best_measured, claiming nothing about the setups it never tried.
    """
    if not getattr(args, "envelope", False):
        return None
    default_evidence = (
        Path(__file__).resolve().parents[2]
        / "var"
        / "optimization"
        / f"{args.car}__{args.track}.json"
    )
    if not default_evidence.is_file() and not getattr(args, "evidence", ()):
        return None
    envelope_args = argparse.Namespace(
        install=args.install,
        documents=args.documents,
        content_manager=args.content_manager,
        car=args.car,
        track=args.track,
        parameters=args.parameters,
        driver="project_reference_ai",
        evidence=getattr(args, "evidence", ()),
        out=None,
        margin=1.0,
        bound_noise=args.bound_noise,
        no_sweeps=False,
    )
    if cmd_envelope(envelope_args) != 0:
        console.print(
            "[dim]no validated envelope could be built; the run will report "
            "best_measured[/]"
        )
        return None
    return str(
        Path(__file__).resolve().parents[2]
        / "var"
        / "envelopes"
        / f"{args.car}__{args.track}.json"
    )


def cmd_optimize(args: argparse.Namespace) -> int:
    """Search legal setup changes with the Assetto Corsa autopilot."""
    from .ac.acd import AcdError
    from .ac.cars import CarDataError
    from .optimization.bayesian import GaussianResidualPredictor
    from .optimization.bounds import (
        load_validated_sensitivity_envelope,
        tightest_region_bounds,
    )
    from .optimization.guided import DiagnosisGuidedPredictor
    from .optimization.optimizer import OptimizationUserStop
    from .optimization.predictor import PhysicsPrior
    from .optimization.pricing import make_pricer
    from .optimization.reference import ReferenceError, measure_reference
    from .optimization.run import optimize
    from .optimization.search import SearchSpace, SearchSpaceError
    from .optimization.telemetry import MIN_STEADY_LAPS
    from .optimization.vehicle import read_vehicle
    from .reference import channel
    from .reference.session import DriveError
    from .telemetry.features import analyse
    from .telemetry.ingest import read_log

    paths = _paths(args)
    spec = read_car(paths.install_root, args.car)
    setup = _fitted_setup(paths, args.car)
    if setup is None:
        console.print("[red]no fitted setup was found for this car[/]")
        return 1
    try:
        space = SearchSpace.from_car(spec, setup, keys=_declared_parameters(args.parameters))
    except SearchSpaceError as error:
        console.print(f"[red]{error}[/]")
        return 1
    try:
        vehicle = read_vehicle(paths, args.car)
    except (AcdError, CarDataError, OSError, ValueError) as error:
        vehicle = None
        console.print(f"[yellow]vehicle physics prior unavailable: {error}[/]")
    try:
        prior = PhysicsPrior(
            space,
            unknown_radius_s=args.prior_radius,
            known_radius_s=args.model_radius,
        )
    except ValueError as error:
        console.print(f"[red]{error}[/]")
        return 1
    # The measurement gate needs four steady laps, and a stint's first lap is
    # the run out of the pits, which is not one of them. Asking for exactly
    # four therefore measures two or three and the run stops after the first
    # stint has already been driven -- measured on this machine.
    if args.laps < LEAST_LAPS_PER_STINT:
        console.print(
            f"[red]a stint of {args.laps} laps cannot be measured: the gate needs "
            f"{MIN_STEADY_LAPS} steady laps, the first lap is the run out of the pits "
            f"and is not one of them, and a lap the game does not count is another, "
            f"so ask for at least {LEAST_LAPS_PER_STINT}[/]"
        )
        return 2
    proposal_model = DiagnosisGuidedPredictor(
        space, GaussianResidualPredictor(space, prior)
    )
    regions = ()
    assumptions = ["project reference AI driver", "fixed session conditions"]
    if not args.parameters:
        assumptions.append("search domain: every parameter the car declares")
    else:
        # A claim about a subset must never read as a claim about the car.
        assumptions.append(
            f"search domain: {len(space.keys)} named parameters "
            f"({', '.join(space.keys)}); the others were not searched"
        )
    sensitivity_path = args.sensitivity_file
    if getattr(args, "envelope", False) and not sensitivity_path:
        # The same head start the page gives a run: build the envelope from
        # the evidence on disk, and certify on what came before this run. A
        # file named explicitly always wins over the convenience build.
        built = _envelope_before_the_run(args)
        if built is not None:
            sensitivity_path = built
    if sensitivity_path:
        sensitivity_path = Path(sensitivity_path)
        try:
            sensitivities = load_validated_sensitivity_envelope(
                sensitivity_path,
                car_id=args.car,
                track_id=args.track,
                driver="project_reference_ai",
                noise_radius_s=args.bound_noise,
            )
        except SearchSpaceError as error:
            console.print(f"[red]{error}[/]")
            return 1

        def regions(measurements):
            return tightest_region_bounds(
                space,
                tuple(measurements),
                sensitivities,
                noise_radius_s=args.bound_noise,
            )
        assumptions.append(f"validated Lipschitz envelope from {sensitivity_path}")
    rig = _rig_for(args)
    if not _start_the_game_if_asked(paths, args):
        rig.close()
        return 1
    should_stop = getattr(args, "should_stop", None)
    request = 0
    physical = space.baseline
    previous_log = None
    #: What each measured setup did, as the car's own behaviour measured it,
    #: and the signature the rule predicted for the change that got there.
    #: Together they let a change be judged by the car rather than by the
    #: clock.
    behaviour: dict = {}
    predicted: dict = {}
    #: What the car said after each stint and what the rule book made of it,
    #: in order. It goes into the evidence, so the reasoning a run followed can
    #: be read afterwards and not only while it was printing.
    heard: list = []
    try:
        channel.write_drive(True)
        # A request a previous run left in the file is one the app has not
        # seen, so it would be applied when this run's session opens. Cleared
        # here so the only change in the car is the one this run asks for.
        channel.clear_setup_request()
        on_progress = getattr(args, "on_progress", None)
        stint_summaries: list[str] = []
        latest_setup_change_msg = ""
        latest_diagnosis_msg = ""
        last_stint_label = "Stint 1 (baseline)"

        def _update_thought() -> None:
            if not callable(on_progress):
                return
            lines: list[str] = []
            if latest_setup_change_msg:
                lines.append(latest_setup_change_msg)
            if latest_diagnosis_msg:
                lines.append(latest_diagnosis_msg)
            if stint_summaries:
                lines.extend(stint_summaries[-4:])
            if lines:
                on_progress("thought", "\n".join(lines))

        def _thought_progress(kind: str, value) -> None:
            nonlocal latest_diagnosis_msg
            if kind == "thought":
                latest_diagnosis_msg = str(value)
                _update_thought()
            elif callable(on_progress):
                on_progress(kind, value)

        if callable(on_progress):
            on_progress("stage", "Waiting for Assetto Corsa session...")
            latest_setup_change_msg = f"Waiting for Assetto Corsa session ({args.car} at {args.track})..."
            _update_thought()

        _wait_for_the_session(rig.wait, paths, args.wait, args.car_index)

        last_applied_changes = ()

        def apply(point):
            nonlocal request, physical, last_applied_changes, latest_setup_change_msg
            diffs = space.changes(physical, point)
            last_applied_changes = diffs
            # Grouped axles and multi-parameter moves are applied in order:
            # each setting and its corner members are asked before the stint
            # that measures them. Each ask is a request of its own.
            for change in diffs:
                axis = space.axis(change.parameter)
                keys = axis.members or (change.parameter,)
                for key in keys:
                    request += 1
                    answer = rig.ask(key, change.after_stored, request)
                    if answer is None or answer.get("result") not in {"applied", "ok"}:
                        raise SearchSpaceError(f"the game refused {key} = {change.after_stored}")
            physical = point
            if diffs:
                change_desc = ", ".join(
                    f"{c.parameter}: {c.before_stored:g} -> {c.after_stored:g}" for c in diffs
                )
                latest_setup_change_msg = f"Setup change applied: {change_desc}"
                if callable(on_progress):
                    on_progress("stage", latest_setup_change_msg)
                _update_thought()

        stint_index = 0

        def drive(point):
            nonlocal previous_log, stint_index, latest_setup_change_msg, last_stint_label
            if callable(should_stop) and should_stop():
                raise OptimizationUserStop("optimization stopped by user")
            stint_index += 1
            if point == space.baseline:
                label = f"Stint {stint_index} (baseline)"
                if last_applied_changes:
                    restore_desc = ", ".join(
                        f"{c.parameter}: {c.before_stored:g} -> {c.after_stored:g}"
                        for c in last_applied_changes
                    )
                    latest_setup_change_msg = (
                        f"Setup change applied (restored baseline): {restore_desc} — driving {label}"
                    )
                else:
                    latest_setup_change_msg = (
                        f"Driving {label} ({args.laps} laps) to measure reference pace and handling balance."
                    )
            else:
                diffs = last_applied_changes or space.changes(space.baseline, point)
                desc = ", ".join(f"{c.parameter}={c.after_stored:g}" for c in diffs) if diffs else "proposal"
                label = f"Stint {stint_index} ({desc})"
                step_desc = (
                    ", ".join(f"{c.parameter}: {c.before_stored:g} -> {c.after_stored:g}" for c in diffs)
                    if diffs
                    else "proposal"
                )
                latest_setup_change_msg = f"Testing setup change in {label}: {step_desc}"

            last_stint_label = label

            if callable(on_progress):
                on_progress("stage", f"{label}: driving stint: {args.laps} laps on track...")
                on_progress("lap", (0, args.laps))
            _update_thought()

            def _on_lap(stint_lap, total_laps, session_lap):
                if callable(on_progress):
                    on_progress("lap", (stint_lap, total_laps))
                    on_progress(
                        "stage",
                        f"{label}: lap {stint_lap} of {total_laps} (session lap {session_lap})",
                    )

            try:
                report = rig.drive(
                    args.laps,
                    _telemetry_folder(),
                    previous_log,
                    restart_expected=False,
                    on_lap=_on_lap,
                    should_stop=should_stop,
                )
            except TypeError:
                try:
                    report = rig.drive(
                        args.laps,
                        _telemetry_folder(),
                        previous_log,
                        restart_expected=False,
                        on_lap=_on_lap,
                    )
                except TypeError:
                    report = rig.drive(args.laps, _telemetry_folder(), previous_log)
            if (callable(should_stop) and should_stop()) or getattr(report, "user_stopped", False):
                raise OptimizationUserStop("optimization stopped by user")
            log = report.log if report.log is not None else _newest_log(paths)
            if log is None:
                raise SearchSpaceError("the bridge wrote no telemetry log")
            previous_log = log
            telemetry = read_log(log)
            analysis = analyse(telemetry)
            if report.laps and len(analysis.laps) > len(report.laps):
                import dataclasses

                analysis = dataclasses.replace(
                    analysis,
                    laps=tuple(analysis.laps[-len(report.laps):]),
                )
            # What the car's behaviour says the next change should be. The
            # rule book is asked in the same terms `diagnose` uses, and its
            # answer steers the next proposal; the laps still decide whether
            # the change worked, unless the behaviour has already said it did
            # not.
            proposal_model.from_point = point
            heard_by_the_car = _steer_the_search(
                proposal_model,
                spec,
                setup,
                telemetry,
                analysis,
                paths,
                args.track,
                on_progress=_thought_progress,
            )
            behaviour[point], predicted[point] = heard_by_the_car[:2]
            heard.append(
                {
                    "point": list(point.values),
                    **(heard_by_the_car[2] if len(heard_by_the_car) > 2 else {}),
                }
            )
            if point == space.baseline and prior.pricer is None and vehicle is not None:
                try:
                    reference = measure_reference(telemetry, args.car, args.track)
                    prior.pricer = make_pricer(
                        reference,
                        vehicle,
                        spec,
                        setup,
                        measured_ride_height=reference.ride_height_m,
                    )
                except (ReferenceError, ValueError) as error:
                    console.print(f"[yellow]vehicle physics prior unavailable: {error}[/]")
            return analysis

        def judge(before, after):
            """Whether a change helped, by what the car did rather than the clock.

            The rule that was followed said which measures would move and
            which way. If one of them moved the other way, the change is
            refused however fast the lap was; if they moved as predicted it is
            kept even when the stopwatch has not caught up yet. When the
            measures cannot tell, the lap time decides as it always did.
            """
            from .diagnosis.verify import verify

            signature = predicted.get(before) or predicted.get(after, ())
            was = behaviour.get(before)
            now = behaviour.get(after)
            if was is not None and now is not None:
                # Dynamic Physical State Target Gating (Rule R16, ADR-0076)
                # 1. Platform Bottoming: Refuse severe bottoming / chassis strike increases
                if getattr(now, "bottoming_events", 0) > getattr(was, "bottoming_events", 0) + 2:
                    console.print(
                        f"  [yellow]the change is refused: platform bottoming increased from {was.bottoming_events} to {now.bottoming_events}[/]"
                    )
                    _thought_progress("thought", f"Severe platform bottoming ({now.bottoming_events} strikes). Refusing proposal.")
                    return "worse"

                # 2. Tyre Thermal Gating: Excessive tyre crown overheating / middle excess
                was_excess = getattr(was, "tyre_temperature_middle_excess", None)
                now_excess = getattr(now, "tyre_temperature_middle_excess", None)
                if was_excess is not None and now_excess is not None and now_excess > was_excess + 4.0:
                    console.print(
                        f"  [yellow]the change is refused: tyre crown overheating increased by {now_excess - was_excess:.1f} °C[/]"
                    )
                    _thought_progress("thought", f"Tyre center overheated by {now_excess - was_excess:.1f} °C. Refusing over-inflation.")
                    return "worse"

            if not signature or was is None or now is None:
                return "unclear"
            verdict = verify(was, now, signature)
            if verdict.falsified:
                console.print(
                    f"  [yellow]the change is refused: {verdict.reason}[/]"
                )
                _thought_progress("thought", f"The change didn't work as predicted: {verdict.reason}. Putting it back.")
                return "worse"
            if verdict.confirmed or verdict.partly:
                console.print(f"  [green]the change did what the rule said: {verdict.reason}[/]")
                _thought_progress("thought", f"Balance improved as predicted: {verdict.reason}.")
                return "better"
            return "unclear"

        def _on_step(step_num, best, current):
            summary = (
                f"Stint {step_num} complete ({last_stint_label}): "
                f"mean lap {current.mean_lap_s:.3f} s (best {best.mean_lap_s:.3f} s)"
            )
            stint_summaries.append(summary)
            if callable(on_progress):
                on_progress("step", summary)
            _update_thought()

        artifact = optimize(
            space,
            apply_setup=apply,
            drive_session=drive,
            predictor=proposal_model,
            setup_path=paths.setups_root / args.car / args.track / "autotune-result.ini",
            evidence_path=Path(__file__).resolve().parents[2] / "var" / "optimization" / f"{args.car}__{args.track}.json",
            max_evaluations=args.evaluations,
            max_non_improving_per_stage=args.max_stalled,
            max_passes=getattr(args, "passes", 2),
            epsilon_s=args.epsilon,
            regions=regions,
            assumptions=assumptions,
            # A run asked for a certificate spends its budget on coverage,
            # because that is what an envelope is built from: without this
            # the bootstrap deadlocks -- no envelope means no exploration,
            # and no exploration means evidence too sparse to validate one.
            explore_unmeasured=bool(getattr(args, "envelope", False) or sensitivity_path),
            judge=judge,
            should_stop=should_stop,
            metadata={
                "track_id": args.track,
                "driver": "project_reference_ai",
                "proposal_model": "vehicle_physics_prior+gaussian_residual",
                # The domain as data, not only as prose in the assumptions, so
                # a claim about a subset can be audited mechanically.
                "search_domain": list(space.keys),
                "grid_size": space.candidate_count,
                # What the car said after each stint, and what the rule book
                # made of it: the reasoning the run followed, kept where it
                # can be read afterwards.
                "behaviour": heard,
            },
            on_step=_on_step,
        )
    except OptimizationUserStop as stop_err:
        console.print(f"[yellow]optimization stopped by user: {stop_err}[/]")
        return 0
    except (SearchSpaceError, DriveError) as error:
        console.print(f"[red]optimization stopped: {error}[/]")
        return 1
    finally:
        channel.write_drive(False)
        rig.close()
        if _STARTED_THE_GAME:
            _close_the_game_this_process_started()
        _give_the_session_back()
        _give_the_display_back()
    console.print(f"[green]written[/] {artifact.setup_path}")
    console.print(f"evidence: {artifact.evidence_path}")
    certificate = artifact.run.certificate
    console.print(f"certificate: {certificate.status}")
    console.print(f"certificate reason: {certificate.reason}")
    return 0


def cmd_envelope(args: argparse.Namespace) -> int:
    """Build a validated sensitivity envelope from measured optimization evidence.

    The certificate layer needs to know how much one physical unit of each
    adjustment can be worth before it can say anything about the setups it
    never drove. This command estimates that from the setups the optimizer
    already measured — pairs that differ in one parameter only — tries to
    refute the estimate against every measurement in turn, and writes the
    envelope document only when nothing refutes it.
    """
    from .optimization.envelope import (
        build_envelope,
        certifiable_epsilon,
        measurements_from_sweep,
        merge_measurements,
        read_evidence_measurements,
    )
    from .optimization.search import SearchSpace, SearchSpaceError

    paths = _paths(args)
    spec = read_car(paths.install_root, args.car)
    setup = _fitted_setup(paths, args.car)
    if setup is None:
        console.print(f"[red]no fitted setup was found for {args.car}[/]")
        return 1
    try:
        space = SearchSpace.from_car(spec, setup, keys=_declared_parameters(args.parameters))
    except SearchSpaceError as error:
        console.print(f"[red]{error}[/]")
        return 1

    evidence_paths = [Path(raw) for raw in args.evidence]
    if not evidence_paths:
        default = (
            Path(__file__).resolve().parents[2]
            / "var"
            / "optimization"
            / f"{args.car}__{args.track}.json"
        )
        if not default.exists():
            console.print(
                f"[red]no evidence file was found at {default}; run optimize first "
                "or name the evidence with --evidence[/]"
            )
            return 1
        evidence_paths = [default]

    evidence_measurements = []
    try:
        for evidence_path in evidence_paths:
            evidence_measurements.extend(
                read_evidence_measurements(
                    evidence_path,
                    space=space,
                    car_id=args.car,
                    track_id=args.track,
                    driver=args.driver,
                )
            )
    except SearchSpaceError as error:
        console.print(f"[red]{error}[/]")
        return 1

    # Sweeps are the dense evidence per adjustment: several values with
    # everything else held still. The ones this car and track hold in the
    # atlas are rebuilt into full setups and judged by the same gate as the
    # optimize evidence.
    notes: list[str] = []
    sweep_measurements = []
    if not args.no_sweeps:
        from .diagnosis.atlas import Atlas

        atlas_path = (
            Path(__file__).resolve().parents[2]
            / "var"
            / "atlas"
            / f"{args.car}__{args.track}.json"
        )
        atlas = Atlas.load(atlas_path)
        for sweep in atlas.sweeps:
            if (
                sweep.car_id.casefold() != args.car.casefold()
                or sweep.track_id.casefold() != args.track.casefold()
            ):
                continue
            found, sweep_notes = measurements_from_sweep(
                space, sweep, driver=args.driver
            )
            sweep_measurements.extend(found)
            notes.extend(sweep_notes)

    measurements, merge_notes = merge_measurements(
        tuple(evidence_measurements), tuple(sweep_measurements)
    )
    notes.extend(merge_notes)

    try:
        document = build_envelope(
            space,
            measurements,
            track_id=args.track,
            driver=args.driver,
            noise_radius_s=args.bound_noise,
            margin=args.margin,
        )
    except SearchSpaceError as error:
        console.print(f"[red]{error}[/]")
        return 1

    out = Path(args.out) if args.out else (
        Path(__file__).resolve().parents[2]
        / "var"
        / "envelopes"
        / f"{args.car}__{args.track}.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    console.print(f"[green]written[/] {out}")
    console.print(
        f"[dim]evidence: {len(evidence_measurements)} measured setups from the "
        f"evidence files, {len(sweep_measurements)} rebuilt from sweeps[/]"
    )
    for key in space.keys:
        console.print(f"  {key}: {document['sensitivities'][key]:.6g} s per unit")
    epsilon = certifiable_epsilon(
        space,
        measurements,
        document["sensitivities"],
        noise_radius_s=args.bound_noise,
    )
    if epsilon is not None:
        console.print(
            f"[bold]a run holding this envelope certifies the measured setups to "
            f"epsilon {epsilon:.3f} s[/]"
        )
    else:
        console.print("[dim]nothing measured to certify against yet[/]")
    for note in notes:
        console.print(f"  [yellow]{note}[/]")
    console.print(
        "[dim]the envelope survived every held-out check in this evidence; that "
        "is an empirical gate, not a proof for untested setups[/]"
    )
    return 0


def _steer_the_search(
    proposal_model,
    spec,
    setup,
    telemetry,
    analysis,
    paths: AcPaths,
    track_id: str,
    on_progress: Callable[[str, str], None] | None = None,
) -> tuple:
    """Ask the rule book what the car's behaviour says, and steer by it.

    This is the difference between a search that reads the car and one that
    only reads the stopwatch. The session is measured exactly as `diagnose`
    measures it, the rule book names the mechanism and the change, and that
    change is what the next stint tries first.

    The return value is the report this session was measured into and the
    signature the rule predicted for the next change, so the change can
    afterwards be judged by what the car did rather than only by its lap
    time.

    A diagnosis that cannot be made — too few laps, or pace that does not
    vary — leaves the search as it was, and the reason is printed where a
    driver can see it rather than being swallowed.
    """
    from .diagnosis.classify import diagnose
    from .diagnosis.playbook import plan
    from .optimization.guided import indication_from_plan
    from .telemetry.balance import measure as measure_balance

    corners = _corners(paths.install_root, track_id)
    if not corners:
        console.print(
            "[dim]no corner names for this track, so the car's behaviour cannot be "
            "read; the search carries on by lap time alone[/]"
        )
        if callable(on_progress):
            on_progress(
                "thought",
                "Searching next setup candidate by lap time (no corner definitions for this track).",
            )
        return None, ()
    report = measure_balance(telemetry, analysis, corners, spec.damper_zones)
    diagnosis = diagnose(report, analysis)
    if diagnosis.symptom is None:
        console.print(f"[dim]the car is not saying anything to change: {diagnosis.reason}[/]")
        if callable(on_progress):
            on_progress("thought", f"The car balance looks steady: {diagnosis.reason}.")
        return report, ()
    if getattr(proposal_model, "from_point", None) is not None and getattr(proposal_model, "space", None) is not None:
        setup = proposal_model.space.setup_for(proposal_model.from_point)
    found = plan(spec, setup, diagnosis)
    indication = indication_from_plan(found, diagnosis.symptom.symptom_class)
    if indication is None:
        console.print(
            f"[dim]{diagnosis.symptom.symptom_class}: the rule book has nothing this car "
            "can change, so the search carries on by lap time[/]"
        )
        if callable(on_progress):
            on_progress(
                "thought",
                f"Detected {diagnosis.symptom.symptom_class}, searching next parameter by pace.",
            )
        return report, ()
    arrow = "more" if indication.direction > 0 else "less"
    param_clean = indication.parameter.replace("_", " ")
    thought_msg = (
        f"Oh, the car is a bit {diagnosis.symptom.symptom_class} in this setup; "
        f"let's adjust {param_clean} ({arrow})."
    )
    console.print(
        f"[bold]{diagnosis.symptom.symptom_class}[/] -> {indication.parameter} "
        f"{arrow} ({indication.rule_id}); it is tried next"
    )
    if callable(on_progress):
        on_progress("thought", thought_msg)
    proposal_model.guide(indication)
    signature = tuple(getattr(found.candidate, "signature", ()) or ())
    return report, signature, {
        "symptom": indication.symptom,
        "rule": indication.rule_id,
        "parameter": indication.parameter,
        "direction": "more" if indication.direction > 0 else "less",
        "mechanism": indication.mechanism,
        "predicted": [item.measure for item in signature],
        "falsifier": indication.falsifier,
    }


def cmd_tune(args: argparse.Namespace) -> int:
    """Drive, measure, prescribe, and drive again.

    The loop is the point of the program: the car drives itself, the tool
    measures what it did, decides one change, and the car drives again. The
    change is written to a setup file in the user's own setups folder; with
    `--apply` it is also written to the file the game keeps, which is the
    only way the loop can go from one change to the next without a person
    loading the setup by hand.
    """
    from .ac.tracks import read_track
    from .diagnosis.atlas import Atlas
    from .diagnosis.classify import diagnose
    from .diagnosis.playbook import plan, refuses_tried
    from .reference.driver import distance_to_line
    from .reference.readiness import readiness
    from .reference.session import DriveError
    from .telemetry.balance import measure
    from .telemetry.features import analyse
    from .telemetry.ingest import read_log

    paths = _paths(args)
    spec = read_car(paths.install_root, args.car)
    track_data = read_track(paths.install_root, args.track, args.layout)
    if track_data.ai_line is None:
        console.print(f"[red]{args.track} has no racing line[/]")
        return 1

    state = readiness(
        paths.install_root, paths.documents_root, args.car, _telemetry_folder()
    )
    if not state.ready:
        console.print("[red]the car cannot drive itself yet:[/]")
        for reason in state.reasons:
            console.print(f"  - {reason}")
        return 1
    for note in state.notes():
        console.print(f"[dim]{note}[/]")

    # The four calls that need the game come from a rig, so the loop's own
    # logic can be run against a recorded log by a test. See
    # `reference/rig.py` for what is stood in for and what is not.
    from .reference.rig import TRACK_TOLERANCE_M

    rig = _rig_for(args)
    atlas = Atlas.load(_atlas_path_for(args.car, args.track))
    previous_log: Path | None = None
    last_change: tuple[str, float, float] | None = None

    # The game is started by the program when it is asked for, so that the
    # search needs nobody at the keyboard from the first round to the last.
    if not _start_the_game_if_asked(paths, args):
        return 1

    # The app in the game hands the car to the autopilot and only the game can
    # take it back, so the program says that it is driving before it asks for
    # anything. Measured on this machine: a stint that ended without saying so
    # went on past a hundred laps, because the autopilot was still on.
    from .reference import channel

    channel.write_drive(True)

    try:
        for round_number in range(1, args.rounds + 1):
            console.print(f"[bold]round {round_number} of {args.rounds}[/]")
            try:
                if round_number == 1:
                    console.print(
                        "[dim]waiting for the session; the program presses Drive in the "
                        "game if it is at its main menu[/]"
                    )
                car_state = _wait_for_the_session(rig.wait, paths, args.wait, 0)
                distance = distance_to_line(track_data.ai_line, car_state)
                if distance > TRACK_TOLERANCE_M:
                    console.print(
                        f"[red]the car is {distance:.0f} m from the racing line it should "
                        f"be on, so the session is not on that track[/]"
                    )
                    return 1

                # Every round runs in a session of its own, so the laps that
                # are counted are the ones this round drove. The session
                # before it is named, and the log of this round is the one
                # that is not that.
                #
                # The first round is the exception, and it is not a small
                # one: the session it measures is the one the program has just
                # started, so there is nothing to restart. Asking for a
                # restart there is refused, because the session has not begun
                # -- the car is still in its pit box waiting to be let out --
                # and a refused restart leaves the round with the session it
                # was supposed to replace.
                if round_number == 1 and _laps_already_in_the_session(paths) == 0:
                    # A session the program has just started has no laps in
                    # it, and the game refuses a restart while the car is
                    # still in its pit box waiting to be let out.
                    before = None
                else:
                    before = _newest_log(paths)
                    rig.restart()
                    time.sleep(RESTART_SETTLE_S)
                report = rig.drive(args.laps, _telemetry_folder(), before)
            except DriveError as error:
                console.print(f"[red]{error}[/]")
                return 1

            if not report.laps:
                # The likeliest first failure of the whole loop: the session
                # started, the laps were not completed, and the round has
                # nothing to measure. Said plainly and named, rather than
                # failing inside a min() of an empty list.
                console.print(
                    "[red]the car finished no lap in this round[/]"
                )
                console.print(
                    "[yellow]the session started but no lap was completed. What to "
                    "check, in order: that the app in the game took the car over "
                    "(`acautotune telemetry` says which build is installed and the "
                    "app reports its own state), and that the laps were driven on the "
                    f"track named here ({args.track}).[/]"
                )
                return 1

            console.print(
                f"  driven {len(report.laps)} laps, best {min(report.laps) / 1000:.3f} s"
            )
            _say_when_the_stint_was_started_again(report)

            log = report.log if report.log is not None else _newest_log(paths)
            if log is None:
                console.print("[red]the bridge wrote no log for that session[/]")
                return 1
            console.print(f"  measured {log.name}")

            # The change the round before this one made is checked now, because
            # its laps have only just been driven. Each round is checked against
            # the round before it, so every change the search made is verified
            # and recorded and not only the last one: a search that remembers
            # one round out of many cannot say which of its rounds was fastest,
            # and that is the answer it is looking for.
            if previous_log is not None and last_change is not None:
                checked = _verify_round(
                    paths,
                    args,
                    atlas,
                    previous_log,
                    log,
                    last_change.parameter,
                    last_change.before,
                    last_change.after,
                    last_change.rule_id,
                    spec.damper_zones,
                )
                # A change that cost more than the driving could have made it
                # comes back out before the next round is planned. The atlas
                # already refuses that direction again; leaving it fitted would
                # mean the next round diagnoses a car that is worse than the one
                # before it and builds its change on top of the loss, which is a
                # search walking away from the optimum it was asked to find.
                if checked.worth_reverting:
                    _take_the_change_back(paths, args, last_change, checked)
                elif checked.worth_keeping:
                    # A change the pace can see is kept, and said to be a gain:
                    # the search has to know which of its moves were worth
                    # something, or it is walking blind.
                    console.print(
                        "[green]the change stays in the car: the pace says it was "
                        "worth something[/]"
                    )
                previous_log = None
                last_change = None

            # The session is read once for the whole round. It was being read
            # four or five times here, at nearly three seconds a read, which is
            # most of a round's wall clock spent parsing the same file again.
            log_data = read_log(log)
            session = analyse(log_data)
            balance = measure(
                log_data, session, _corners_for(paths, args.track), spec.damper_zones
            )
            diagnosis = diagnose(balance, session)

            # The first round changes nothing, and what it measured is the car
            # as it started. That measurement is the one every later round is
            # compared with, so it is kept: without it the search can say which
            # of its rounds was fastest and not whether it beat where it began,
            # and a run of one round would measure the car and keep nothing.
            if round_number == 1:
                from .diagnosis.atlas import Baseline

                setup_at_start = _fitted_setup(paths, args.car)
                atlas.record_baseline(
                    Baseline(
                        car_id=args.car,
                        track_id=args.track,
                        measured_at=datetime.now().isoformat(timespec="seconds"),
                        lap_time_s=session.best_lap_s,
                        lap_time_median_s=session.median_lap_s,
                        pace_variation=session.pace_variation,
                        laps=len(session.valid_laps),
                        grip=_grip_of_log(paths, args.car, log_data),
                        setup=dict(setup_at_start.values) if setup_at_start else {},
                        log=log.name,
                    )
                )
                console.print(f"  the baseline is recorded in {atlas.path}")

            # A round is a stint of the car, and the time layer can price the
            # change before that stint is spent on it. A change the model says
            # costs more than this car's lap time moves on its own here is
            # passed over, so a round is not spent finding out what the car's
            # own aero tables already say.
            fitted = _fitted_setup(paths, args.car)
            pricer = _pricer_for(paths, spec, fitted, args.car, args.track, log_data)
            found = plan(
                spec,
                fitted,
                diagnosis,
                refuses_tried(atlas, args.car, args.track),
                pricer,
                atlas.swept_values(args.car, args.track),
            )
            if not found.made:
                # The search has finished, which is an ending and not an exit:
                # the driver is still owed the fastest setup that was measured,
                # so this breaks to the report rather than returning past it.
                console.print("[yellow]nothing more to change on this car:[/]")
                for candidate, reason in found.skipped:
                    console.print(f"  {candidate.parameter}: {reason}")
                break

            change = found.change
            console.print(
                f"  rule {found.prescription.rule_id}: {change.parameter} "
                f"{change.before_stored:g} -> {change.after_stored:g}"
            )
            if found.worth_s is not None and found.worth_s != 0.0:
                sign = "faster" if found.worth_s < 0 else "slower"
                console.print(
                    f"  the time layer: {abs(found.worth_s):.3f} s a lap {sign}"
                )

            # A change worth less than the lap time moves here cannot be told
            # from the driving by any number of stints, so there is nothing to
            # learn by spending one. The decision is the time layer's and the
            # atlas's together, and it is made in one place.
            from .optimization.stopping import nothing_left_to_learn

            decided = nothing_left_to_learn(
                found.worth_s, atlas.lap_time_scatter(args.car, args.track)
            )
            if decided.stop:
                console.print(
                    f"[yellow]the car is where this tool can still see it:[/] "
                    f"{decided.reason}."
                )
                break

            if round_number == args.rounds:
                break

            setup = _fitted_setup(paths, args.car)
            written = _write_setup(paths, args, spec, setup, change, round_number)
            console.print(f"  written {written}")
            # The contract the change is. It replaces any earlier one, because
            # there is only ever one standing instruction, and the check next
            # round is made against this rather than against what the loop
            # remembers having asked for.
            instruction_path = _write_the_instruction(
                args,
                change,
                found.prescription,
                found.candidate,
                setup,
                log,
                found.worth_s,
                args.track,
            )
            console.print(f"  the instruction is written to {instruction_path}")
            if args.apply:
                console.print(
                    "  the setup is also written to the file the game keeps, and the "
                    "change is asked for in the running session; the next round "
                    "starts a session of its own"
                )
                answer = rig.ask(
                    change.parameter, change.after_stored, round_number
                )
                if answer is None:
                    console.print(
                        "[yellow]the app in the game did not answer the change of "
                        "the setup[/]"
                    )
                else:
                    console.print(f"  the app says: {answer.get('result', '?')}")
            else:
                # The loop cannot go on without somebody loading the file, but
                # what it has measured so far is still the answer it owes, so
                # this breaks to the report rather than returning past it.
                console.print(
                    "[yellow]load that setup in the game and the loop continues[/]"
                )
                break
            previous_log = log
            last_change = RoundChange(
                parameter=change.parameter,
                before=change.before_stored,
                after=change.after_stored,
                rule_id=found.prescription.rule_id,
                sibling=change.sibling,
            )
    finally:
        # The car is handed back before the program lets go of the game. The
        # autopilot is the game's own, and leaving it on leaves the car
        # lapping until somebody closes the game -- which is what happened on
        # this machine, a stint that had finished going on past a hundred
        # laps. This is in the `finally` so that a run that fails, or that is
        # interrupted, hands the car back too.
        _close_the_game_this_process_started()
        _give_the_session_back()
        _give_the_display_back()
        channel.write_drive(False)
        console.print(
            "[dim]the car is handed back to the game, so it stops lapping[/]"
        )
        rig.close()

    _report_the_best(paths, args, atlas)
    return 0


def _print_the_pressure_the_car_asks_for(spec, key: str, base) -> None:
    """Say what the car itself asks for, when pressure is what is being swept.

    The compound declares the cold pressure the car is set up with and the
    pressure it wants once the tyre is hot. The sweep changes the cold one, so
    the values belong near the cold number and not near the hot one -- which is
    not where somebody reading "pressure" would look.
    """
    if not key.startswith("PRESSURE"):
        return
    if not spec.compounds:
        return

    compound = spec.compounds[0]
    axle = "front" if key.endswith("LF") or key.endswith("RF") else "rear"
    cold = (
        compound.static_pressure_front
        if axle == "front"
        else compound.static_pressure_rear
    )
    hot = (
        compound.ideal_pressure_front
        if axle == "front"
        else compound.ideal_pressure_rear
    )
    current = base.get(key) if base is not None else None

    console.print(
        f"[dim]the car asks for {cold:g} psi cold and {hot:g} psi hot on the "
        f"{axle} ({compound.name}); a cold setting of {current:g} psi is what it "
        f"runs at now, and the sweep changes the cold one[/]"
        if cold is not None and hot is not None
        else f"[dim]the car's {compound.name} compound declares no pressure[/]"
    )


def cmd_sweep(args: argparse.Namespace) -> int:
    """Drive one adjustment at several values and say which was fastest.

    This is the instrument for measuring a law. The loop the rule book drives
    changes one thing and reads the lap time, which is right for finding out
    whether a mechanism held and wrong for measuring a law: a law needs
    several points, and the points have to differ in the one thing being
    measured and nothing else.

    The car, the track and the reference driver are the same at every point.
    The reference driver is what makes it controlled, because a person learns
    the track over a session and the sweep would measure the learning.
    """
    from .ac.setups import describe_change, last_setup_path, read_setup, write_setup
    from .ac.tracks import read_track
    from .diagnosis.pace import steady_laps
    from .optimization.grip import GripError, pressures_of
    from .optimization.grip import measure as measure_grip
    from .optimization.sweep import Point, Sweep
    from .reference.csp import SessionControl
    from .reference.driver import distance_to_line
    from .reference.readiness import readiness
    from .reference.screen import bring_the_game_to_the_front
    from .reference.session import (
        TRACK_TOLERANCE_M,
        DriveError,
        ask_for_the_setup_change,
        drive_the_laps,
        wait_for_the_session,
    )
    from .telemetry.features import analyse
    from .telemetry.ingest import read_log

    paths = _paths(args)
    spec = read_car(paths.install_root, args.car)
    track_data = read_track(paths.install_root, args.track, args.layout)
    if track_data.ai_line is None:
        console.print(f"[red]{args.track} has no racing line[/]")
        return 1

    # What was asked for is checked before what the machine is: a mistyped
    # adjustment should not print a page about the patch's settings.
    key = args.parameter.strip().upper()
    if key == "FUEL":
        console.print(
            "[red]auto tuning cannot change fuel level: fuel load is fixed by session strategy[/]"
        )
        return 2
    if key == "TYRES" or "COMPOUND" in key:
        console.print(
            "[red]auto tuning cannot change the tyre compound: compound selection belongs to the session scenario[/]"
        )
        return 2
    if (
        key in ("ABS", "TC", "TRACTION_CONTROL")
        or "TRACTION_CONTROL" in key
        or key.startswith("ABS_")
        or key.startswith("TC_")
    ):
        console.print(
            f"[red]auto tuning cannot change driver aids ({key}): "
            "ABS and traction control belong to driver preference and are less related to chassis dynamics[/]"
        )
        return 2
    if not spec.has(key):
        console.print(f"[red]{args.car} has no adjustment called {key}[/]")
        return 2
    parameter = spec.parameter(key)

    values: list[float] = []
    for raw in args.values.split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            value = float(raw)
        except ValueError:
            console.print(f"[red]{raw!r} is not a number[/]")
            return 2
        if not parameter.physical_is_legal(value):
            console.print(
                f"[red]{value:g} is outside the range {args.car} declares for "
                f"{key} ({parameter.minimum:g} to {parameter.maximum:g})[/]"
            )
            return 2
        values.append(value)
    if len(values) < 2:
        console.print(
            "[red]a sweep needs at least two values; with one it measures nothing[/]"
        )
        return 2

    start = last_setup_path(paths.setups_root, args.car)
    if start is None:
        console.print(
            f"[red]{args.car} has no setup the game keeps, so there is nothing to "
            "sweep[/]"
        )
        return 1
    base = read_setup(start)

    # What the car itself says about pressure, when pressure is what is being
    # swept. The compound declares the cold pressure the car is set up with and
    # the pressure it wants once the tyre is hot, and the sweep changes the
    # cold one. Without this, the values look like they should be near the hot
    # number, and they are not.
    #
    # It is printed before the pre-flight check, so that somebody who is told
    # the stint cannot happen yet still learns what the sweep would be.
    _print_the_pressure_the_car_asks_for(spec, key, base)

    state = readiness(
        paths.install_root, paths.documents_root, args.car, _telemetry_folder()
    )
    if not state.ready:
        console.print("[red]the car cannot drive itself yet:[/]")
        for reason in state.reasons:
            console.print(f"  - {reason}")
        return 1
    for note in state.notes():
        console.print(f"[dim]{note}[/]")

    # The same adjustment on the other corner of the axle is part of the same
    # setting: a car with one soft front spring and one stiff is a car that
    # pulls, and what it does in a corner then says more about the asymmetry
    # than about the value being swept. Tyre pressures are excluded from
    # automatic axle mirroring because track corners can be biased left or
    # right, making asymmetric tyre pressures optimal.
    sibling = corner_sibling(key) if not key.startswith("PRESSURE_") else None
    partner = spec.parameters.get(sibling) if sibling else None

    console.print(
        f"[bold]{key}[/] on {args.car} at {args.track}: {len(values)} values, "
        f"{args.laps} laps each"
    )
    console.print(
        "[dim]the car, the track and the reference driver are the same at every "
        "value; only the setting changes[/]"
    )

    # The game is started by the program when it is asked for, so that a sweep
    # needs nobody at the keyboard from the first value to the last.
    if not _start_the_game_if_asked(paths, args):
        return 1

    # The app hands the car to the game's autopilot and only the game can take
    # it back, so the program says it is driving before it asks for anything.
    # Without this a sweep that ends leaves the car lapping until the game is
    # closed, which is exactly what a tune stint did on this machine.
    from .reference import channel

    channel.write_drive(True)

    points: list[Point] = []
    stored_by_value: dict[float, dict[str, float]] = {}
    session_control = SessionControl()
    notes: list[str] = []
    best_log: Path | None = None

    try:
        # The sweep needs a session before it can restart one, so the session
        # is asked for first -- and the game is pressed to start one if it is
        # waiting at its menu.
        _wait_for_the_session(
            lambda timeout, hint: wait_for_the_session(
                args.car_index, timeout_s=timeout, hint=hint
            ),
            paths,
            args.wait,
            args.car_index,
        )

        for index, value in enumerate(values, start=1):
            console.print(f"[bold]value {index} of {len(values)}: {key} = {value:g}[/]")

            # The setting is written to a file of its own and asked for in the
            # running session, so the game makes it in the car and the file is
            # there for the session that follows.
            changed = set_physical(spec, base, key, value)
            if partner is not None:
                changed = set_physical(spec, changed, partner.key, value)
            name = f"{args.car}-sweep-{key.lower()}-{value:g}.ini"
            written = paths.setups_root / args.car / args.track / name
            write_setup(written, changed)
            if partner is not None:
                # Both corners of the axle are set, and both are described, so
                # the driver is told the same thing for each of them.
                for moved, target in ((parameter, key), (partner, partner.key)):
                    stored = base.get(target)
                    before = (
                        moved.minimum if stored is None else moved.to_physical(stored)
                    )
                    console.print(
                        "  "
                        + describe_change(
                            spec,
                            moved,
                            moved.from_physical(before),
                            moved.from_physical(value),
                        )
                    )
            console.print(f"  written {written.name}")

            stored = changed.get(key)
            if stored is None:
                # The value was just put into this setup by `set_physical`, so
                # its absence is a mistake in this code and not something the
                # car did. It is raised where it happens rather than asked for
                # as a value of zero, which is what the car would then be given.
                raise RuntimeError(
                    f"{key} was not in the setup after it was set; the sweep cannot "
                    "ask the car for a value it does not have"
                )
            # The stored values the car was asked for, kept beside the point so
            # the point can be rebuilt into the setup that was in the car. The
            # envelope generator prices full setup points, and a record that
            # cannot say what the other parameters held is not evidence.
            stored_by_value[value] = {key: stored}
            if partner is not None:
                partner_stored = changed.get(partner.key)
                if partner_stored is not None:
                    stored_by_value[value][partner.key] = partner_stored
            answer = ask_for_the_setup_change(key, stored, index)
            if answer is None:
                notes.append(
                    f"the app in the game did not answer the change to {value:g}; the "
                    "session may have run the previous value"
                )
            else:
                console.print(f"  the app says: {answer.get('result', '?')}")

            try:
                # The first value measures the session the program has just
                # started, and the game refuses a restart while the car is
                # still in its pit box waiting to be let out -- so that one is
                # not restarted. A session that already has laps in it is a
                # session from before, and it has to be replaced or the value
                # would be measured on laps nobody asked for.
                if index == 1 and _laps_already_in_the_session(paths) == 0:
                    previous = None
                else:
                    previous = _newest_log(paths)
                    session_control.restart()
                    time.sleep(RESTART_SETTLE_S)
                car_state = wait_for_the_session(
                    args.car_index, timeout_s=args.wait, hint=_session_hint(paths)
                )
                distance = distance_to_line(track_data.ai_line, car_state)
                if distance > TRACK_TOLERANCE_M:
                    console.print(
                        f"[red]the car is {distance:.0f} m from the racing line, so the "
                        f"session is not on {args.track}[/]"
                    )
                    return 1
                report = drive_the_laps(
                    args.laps,
                    _telemetry_folder(),
                    previous_log=previous,
                    # The same two things the loop's own rig asks for: the game's
                    # window put back in front when the log stops growing, and
                    # the session started again for a car that has stopped.
                    on_stall=bring_the_game_to_the_front,
                    restart=session_control.restart,
                )
                _say_when_the_stint_was_started_again(report)
            except DriveError as error:
                console.print(f"[red]{error}[/]")
                return 1

            if not report.laps:
                notes.append(f"{key} = {value:g} produced no lap the car finished")
                points.append(Point(value=value, laps=0))
                continue

            log = report.log if report.log is not None else _newest_log(paths)
            if log is None:
                notes.append(f"{key} = {value:g} produced no log")
                points.append(Point(value=value, laps=0))
                continue

            session = analyse(read_log(log))
            timed = session.valid_laps
            if not timed:
                notes.append(
                    f"{key} = {value:g} produced no lap the game counted as valid"
                )
                points.append(Point(value=value, laps=0))
                continue

            best = min(lap.lap_time_s for lap in timed)
            middle = session.median_lap_s
            grip = None
            grip_samples = 0
            log_data = read_log(log)
            if spec.mass_kg:
                from .ac.cars import read_car_file
                from .ac.tyres import read_tyres

                tyres = read_tyres(
                    lambda filename: read_car_file(paths.install_root, args.car, filename)
                )
                curve = tyres[0].performance_curve if tyres else None
                try:
                    found = measure_grip(
                        log_data, spec.mass_kg, curve if curve and curve.points else None
                    )
                except GripError:
                    found = None
                if found is not None:
                    grip = found.mu_corrected if found.mu_corrected is not None else found.mu
                    grip_samples = found.samples

            pressures, pressures_samples = pressures_of(log_data)
            console.print(
                f"  best {best:.3f} s over {len(timed)} laps"
                + (f", grip {grip:.3f}" if grip is not None else "")
            )
            points.append(
                Point(
                    value=value,
                    best_lap_s=best,
                    median_lap_s=middle,
                    pace_variation=session.pace_variation,
                    grip=grip,
                    grip_samples=grip_samples,
                    laps=len(timed),
                    # The laps at this value that are the car lapping, so the
                    # verdict is measured from the driving and not from the
                    # values being compared.
                    steady_laps=steady_laps(session),
                    pressures=pressures,
                    pressures_samples=pressures_samples,
                )
            )
            best_log = log
    finally:
        # The car is handed back before the program lets go of the game, so a
        # sweep that ends -- or that fails part way through -- leaves a car
        # that stops rather than one that laps until the game is closed.
        channel.write_drive(False)
        console.print(
            "[dim]the car is handed back to the game, so it stops lapping[/]"
        )
        session_control.close()
        _close_the_game_this_process_started()
        _give_the_session_back()
        _give_the_display_back()

    sweep = Sweep(parameter=key, points=tuple(points), notes=tuple(notes))
    console.print()
    table = Table("value", "best lap", "median", "pace", "grip", "laps")
    for point in sweep.points:
        table.add_row(
            f"{point.value:g}",
            f"{point.best_lap_s:.3f} s" if point.best_lap_s is not None else "-",
            f"{point.median_lap_s:.3f} s" if point.median_lap_s is not None else "-",
            f"{point.pace_variation * 100:.2f} %" if point.pace_variation else "-",
            f"{point.grip:.3f}" if point.grip is not None else "-",
            str(point.laps),
        )
    console.print(table)
    console.print(f"[bold]{sweep.describe()}[/]")
    if sweep.is_at_the_edge() and sweep.best is not None:
        # The best value is the first or the last one tried, so the sweep has
        # found the best of the values it drove and not the best the car will
        # take. Saying so is the difference between an answer and a boundary.
        console.print(
            f"[yellow]{sweep.parameter} = {sweep.best.value:g} was also the "
            f"{'highest' if sweep.best.value == max(p.value for p in sweep.points) else 'lowest'} "
            f"value tried, so the best may lie past the end of this sweep[/]"
        )
    for note in sweep.notes:
        console.print(f"  [yellow]{note}[/]")
    if not sweep.is_a_result() and sweep.best is not None:
        console.print(
            "[dim]a sweep whose own points scatter by more than the gap has found "
            "nothing, and it will not pretend otherwise[/]"
        )

    # The value that was fastest is left with the driver, and the sweep is
    # kept, because a law is measured over several of them and the answer is
    # per car, per compound and per track temperature.
    from .diagnosis.atlas import Atlas, SweepRecord, Swept

    track_id = args.track
    atlas_path = (
        Path(__file__).resolve().parents[2] / "var" / "atlas" / f"{args.car}__{track_id}.json"
    )
    atlas = Atlas.load(atlas_path)
    atlas.record_sweep(
        SweepRecord(
            car_id=args.car,
            track_id=track_id,
            parameter=key,
            measured_at=datetime.now().isoformat(timespec="seconds"),
            points=tuple(
                Swept(
                    value=point.value,
                    best_lap_s=point.best_lap_s,
                    median_lap_s=point.median_lap_s,
                    pace_variation=point.pace_variation,
                    grip=point.grip,
                    grip_samples=point.grip_samples,
                    laps=point.laps,
                    steady_laps=point.steady_laps,
                    pressures=point.pressures,
                    pressures_samples=point.pressures_samples,
                    stored=stored_by_value.get(point.value, {}),
                )
                for point in sweep.points
            ),
            notes=sweep.notes,
            base=dict(base.values),
            driver="project_reference_ai",
        )
    )
    console.print(f"[dim]recorded in {atlas_path}[/]")

    # A value is only written out when the sweep could actually tell it apart
    # from the others. A file carrying the value that merely looked fastest is
    # a file chosen by the scatter of its own laps, and it would be loaded into
    # a car by somebody who read "fastest" and not "not a result".
    if sweep.best is not None and sweep.is_a_result():
        chosen = set_physical(spec, base, key, sweep.best.value)
        if partner is not None:
            chosen = set_physical(spec, chosen, partner.key, sweep.best.value)
        target = paths.setups_root / args.car / args.track / f"autotune-{args.car}-sweep.ini"
        write_setup(target, chosen)
        console.print(f"[green]written[/] {target}")
        # The sweep changes the setting in the running session, value by
        # value, and never touches the setup the game keeps. Saying so is the
        # difference between a driver who knows what to load and one who
        # reloads the game and finds the old value in the car.
        held = base.get(key)
        console.print(
            f"  the game's own setup still holds {key} = {held:g}; load this file to "
            f"put {sweep.best.value:g} in the car"
            if held is not None
            else f"  load this file to put {sweep.best.value:g} in the car"
        )
    elif sweep.best is not None:
        console.print(
            "[dim]nothing is written: the value that looked fastest is inside this "
            "sweep's own scatter, so a file carrying it would be a guess[/]"
        )
    if best_log is not None:
        console.print(f"[dim]the last log measured: {best_log.name}[/]")
    return 0


def _report_the_best(paths: AcPaths, args: argparse.Namespace, atlas) -> None:
    """The fastest setup the loop found, and where the driver can load it.

    The lap time is the objective of the search. A change whose mechanism
    held can still have made the car slower, so the setup the driver is
    left with is the fastest one that was measured, and not the last one
    that was tried. The baseline counts as one of the measurements: if no
    change beat the car as it started, the answer is to leave it alone, and
    saying that is more useful than handing over a slower setup.
    """
    from .ac.setups import last_setup_path, read_setup, write_setup

    fastest = atlas.fastest(args.car, args.track)
    if fastest is None:
        console.print("[yellow]no run of this loop was timed[/]")
        return
    lap, what, when = fastest
    console.print(f"[bold]the fastest setup[/]: {lap:.3f} s on {when}, {what}")

    baseline = None
    for item in reversed(atlas.baselines):
        if (
            item.car_id.casefold() == args.car.casefold()
            and item.track_id.casefold() == args.track.casefold()
            and item.lap_time_s is not None
        ):
            baseline = item
            break

    # The run that holds the fastest lap, and whether it was a change or the
    # car as it started. A search that never beat where it began has nothing
    # to hand over, and writing a slower setup while the headline says the
    # baseline was fastest is the one thing this must not do.
    if baseline is not None and baseline.lap_time_s is not None and abs(
        baseline.lap_time_s - lap
    ) < 1e-9:
        gain = baseline.lap_time_s - lap
        console.print(
            f"  that is {gain:.3f} s a lap better than the car as it started "
            f"({baseline.lap_time_s:.3f} s)"
            if gain > 0.0
            else "  no change beat the car as it started, so the setup to leave in "
            "the car is the one it came in with"
        )
        console.print(
            "[bold]nothing is written[/]: the car is at its starting setup, and a "
            "file of the same values would only be a second copy of it"
        )
        return

    best = atlas.best(args.car, args.track)
    if best is None or best.lap_time_after_s is None:
        return
    if baseline is not None and baseline.lap_time_s is not None:
        console.print(
            f"  that is {baseline.lap_time_s - lap:.3f} s a lap better than the car "
            f"as it started ({baseline.lap_time_s:.3f} s)"
        )
    if best.lap_time_median_after_s is not None:
        console.print(
            f"  its median lap was {best.lap_time_median_after_s:.3f} s over "
            f"{best.laps_after or 0} laps, and the pace variation was "
            f"{(best.pace_after or 0.0) * 100:.2f} %"
        )
    if not best.setup:
        console.print("[yellow]the setup of that round was not recorded[/]")
        return

    game_file = last_setup_path(paths.setups_root, args.car)
    if game_file is None:
        console.print("[yellow]the game keeps no setup for this car[/]")
        return
    current = read_setup(game_file)
    # The fastest setup is the file the game keeps with that round's values
    # put back into it, so it keeps the shape of the file it came from.
    setup = current.with_values(best.setup)
    target = paths.setups_root / args.car / args.track / f"autotune-{args.car}-best.ini"
    write_setup(target, setup)
    console.print(f"[green]written[/] {target}")
    if args.apply:
        write_setup(game_file, setup)
        console.print("the game is left with that setup")


def _telemetry_folder() -> Path:
    """Where the bridge writes the logs of the sessions."""
    return Path(__file__).resolve().parents[2] / "var" / "telemetry"


def _newest_log(paths: AcPaths) -> Path | None:
    """The newest log the bridge wrote."""
    logs = sorted(_telemetry_folder().glob("*.csv"), key=lambda path: path.stat().st_mtime)
    return logs[-1] if logs else None


def _fitted_setup(paths: AcPaths, car_id: str):
    """The setup the car is running now.

    The file the game keeps is the fallback, and the app's own answer is
    preferred: the file is written when the session ends, so a change made in
    the running session is not in it yet. Measured on this machine: the file
    said the front toe was at five while the car was running with it at two,
    and a prescription made against the file started from a number the car did
    not have.

    The values the app publishes are in the same representation the file
    stores them in, so they replace the file's values one for one and the
    file's own text is kept for writing out.
    """
    from .ac.setups import last_setup_path, read_setup
    from .reference import channel

    path = last_setup_path(paths.setups_root, car_id)
    setup = read_setup(path) if path is not None else None
    current = channel.the_current_setup_for(car_id)
    if not current and setup is not None:
        return setup
    if not current:
        try:
            from .ac.cars import read_car
            from .ac.setups import default_setup

            return default_setup(read_car(paths.install_root, car_id))
        except Exception:
            return None
        return setup
    if setup is None:
        from .ac.setups import SetupValues

        return SetupValues(values=dict(current))
    # Only the adjustments the file knows about are replaced: an adjustment
    # the game offers but the file does not have is not one the car's own
    # setup declares, and writing it into the file would add a section the
    # car never had.
    changes = {
        key: value
        for key, value in current.items()
        if key in setup.values
    }
    if not changes:
        return setup
    return setup.with_values(changes)


def _write_setup(paths, args, spec, setup, change, round_number: int) -> Path:
    """Write the changed setup to the user's own setups folder."""
    from .ac.setups import write_setup

    updated = setup.with_value(change.parameter, change.after_stored)
    if change.sibling is not None:
        key, _before, after = change.sibling
        updated = updated.with_value(key, after)
    name = f"autotune-{args.car}-{round_number}-{change.parameter.lower()}.ini"
    target = paths.setups_root / args.car / args.track / name
    write_setup(target, updated)
    if args.apply:
        from .ac.setups import last_setup_path

        game_file = last_setup_path(paths.setups_root, args.car)
        if game_file is not None:
            write_setup(game_file, updated)
    return target


def _write_the_instruction(
    args: argparse.Namespace,
    change,
    prescription,
    candidate,
    setup,
    log: Path,
    worth_s: float | None,
    track_id: str,
) -> Path:
    """Write the standing instruction for a change the tool is about to make.

    A change to the car is a contract: there is only ever one standing
    instruction, and the check after the session is made against it rather
    than against what the tool remembers. Both places that change the car --
    the loop and the conversation's `apply` -- write it here, so the two cannot
    describe the change differently, and neither leaves an older instruction
    standing.

    The session the prescription came from is required, because it is what the
    change is measured against. An instruction without one cannot be read back
    -- the reader refuses a file that does not say which session it is for --
    so this refuses to write one rather than leaving a file behind that nothing
    can check.
    """
    from .diagnosis.instruction import DEFAULT_PATH as INSTRUCTION_PATH
    from .diagnosis.instruction import Expectation, Instruction
    from .diagnosis.instruction import write as write_instruction

    instruction = Instruction(
        car_id=args.car,
        track_id=track_id,
        rule_id=prescription.rule_id,
        parameter=change.parameter,
        before=change.before_stored,
        after=change.after_stored,
        log=log.name,
        written_at=datetime.now().isoformat(timespec="seconds"),
        expectations=(
            tuple(
                Expectation(measure=item.measure, direction=item.direction)
                for item in candidate.signature
            )
            if candidate is not None
            else ()
        ),
        sibling=change.sibling,
        expected=change.expected,
        counter_effect=change.counter_effect,
        setup=dict(setup.values) if setup is not None else {},
        predicted_s=worth_s,
    )
    return write_instruction(INSTRUCTION_PATH, instruction)


def _grip_of_log(paths: AcPaths, car_id: str, log):
    """The grip the tyres made in one session, or None when it cannot be taken.

    `log` is the session already read, for the same reason `_pricer_for` takes
    one: reading the same file twice in one round costs seconds.

    A change is judged by its measures and by its lap time, and the grip is
    the third reading: it says how much of the tyre was used, which is why a
    change worked rather than only whether it did. It is None when the car does
    not declare its mass or no curve can be read, because a grip that was not
    measured is not a grip of zero.
    """
    from .ac.cars import read_car, read_car_file
    from .ac.tyres import read_tyres
    from .optimization.grip import GripError
    from .optimization.grip import measure as measure_grip

    spec = read_car(paths.install_root, car_id)
    if not spec.mass_kg:
        return None

    tyres = read_tyres(lambda name: read_car_file(paths.install_root, car_id, name))
    curve = None
    if tyres and tyres[0].performance_curve.points:
        curve = tyres[0].performance_curve

    try:
        measured = measure_grip(log, spec.mass_kg, curve)
    except GripError:
        return None
    return measured.mu_corrected if measured.mu_corrected is not None else measured.mu


def _grip_of(paths: AcPaths, car_id: str, before_log, after_log):
    """The grip the tyres made in the session before and the one after."""
    return (
        _grip_of_log(paths, car_id, before_log),
        _grip_of_log(paths, car_id, after_log),
    )


def _say_when_the_stint_was_started_again(report) -> None:
    """Say when a car stopped and the session was started again for it.

    A stint that had to be started again measured a different session from the
    one it began with, so the laps it reports are the laps after the stop. A
    driver reading a lap time needs to know that, and so does anyone comparing
    two runs.
    """
    if not report.restarts:
        return
    times = "once" if report.restarts == 1 else f"{report.restarts} times"
    console.print(
        f"[yellow]the car stopped, so the session was started again {times}; the laps "
        "counted are the ones after that[/]"
    )


def _laps_already_in_the_session(paths: AcPaths) -> int:
    """How many laps the session that is running has already counted.

    This is what tells a session the program has just started from a session
    that was already there. The first has no laps in it and cannot be
    restarted, because the game refuses a restart while the car is still in
    its pit box waiting to be let out. The second is a session the game was
    already running -- a stint before it, or a session the owner started --
    and a round has to restart it, or the round inherits laps it did not
    drive and waits for laps that will never come.

    Measured on this machine: a run that did not make this distinction
    inherited a four-lap session, and stopped with "the game counted 4 lap(s)
    and then nothing for 180 seconds".
    """
    from .telemetry.live import LiveLaps

    return LiveLaps(_telemetry_folder()).read()


def _verify_round(
    paths: AcPaths,
    args: argparse.Namespace,
    atlas,
    before_log: Path,
    after_log: Path,
    parameter: str,
    before_value: float,
    after_value: float,
    rule_id: str,
    zones=(),
) -> RoundVerdict:
    """Check the last round's change against the round before it.

    The change is the one the standing instruction named, and the instruction
    is read back here rather than taken from what the loop remembers. There is
    only ever one standing instruction, so this is also where a mismatch is
    caught: an instruction that names a different change than the one about to
    be checked means the record and the drive disagree, and that is said rather
    than averaged over.
    """
    from .diagnosis.instruction import DEFAULT_PATH as INSTRUCTION_PATH
    from .diagnosis.instruction import InstructionError, says_something_else
    from .diagnosis.instruction import load as load_instruction
    from .diagnosis.rules import default_rules
    from .diagnosis.verify import Verification, verify
    from .telemetry import car_of_log
    from .telemetry.balance import measure
    from .telemetry.features import analyse
    from .telemetry.ingest import read_log

    try:
        written = load_instruction(INSTRUCTION_PATH)
    except InstructionError as error:
        console.print(f"[red]the standing instruction cannot be read: {error}[/]")
        written = None
    if written is None:
        console.print(
            "[yellow]there is no standing instruction for this round, so the check "
            "is made against the change the loop remembers[/]"
        )
    else:
        disagreement = says_something_else(written, parameter, before_value, after_value)
        if disagreement is not None:
            console.print(f"[yellow]{disagreement}[/]")


    before_log_data = read_log(before_log)
    after_log_data = read_log(after_log)

    # The two sessions have to be the same car, or the comparison is between
    # two different cars and says nothing about the change. A log that says
    # whose car it was is checked; a log that does not is silent about it.
    before_car = car_of_log.whose_car(before_log_data, None)
    after_car = car_of_log.whose_car(after_log_data, None)
    if before_car and after_car and before_car != after_car:
        console.print(
            f"[red]the two sessions are of two different cars: {before_car} and "
            f"{after_car}. The comparison is between them and says nothing about "
            f"the change[/]"
        )
        return None

    before_session = analyse(before_log_data)
    after_session = analyse(after_log_data)
    before = measure(before_log_data, before_session, corners=_corners_for(paths, args.track), zones=zones)
    after = measure(after_log_data, after_session, corners=_corners_for(paths, args.track), zones=zones)

    signature = ()
    for rule in default_rules():
        if rule.id != rule_id:
            continue
        for candidate in rule.candidates:
            if candidate.parameter == parameter.upper():
                signature = candidate.signature
                break

    result = verify(before, after, signature)
    console.print(f"[bold]the change[/] {parameter} {before_value:g} -> {after_value:g}")

    # The grip the tyres made, which is what says why a change worked and not
    # only whether it did. It is recorded as a measure beside the rule's own,
    # so the atlas's priors quote it without any knowledge of where it came
    # from.
    grip_before, grip_after = _grip_of(paths, args.car, before_log_data, after_log_data)
    if grip_before is not None and grip_after is not None:
        console.print(
            f"  grip {grip_before:.3f} -> {grip_after:.3f} "
            f"({grip_after - grip_before:+.3f})"
        )

    for measured in result.measurements:
        console.print(
            f"  {measured.measure}: {measured.before:.4f} -> {measured.after:.4f} "
            f"({measured.direction})"
        )
    colour = {"confirmed": "green", "falsified": "red"}.get(result.verdict, "yellow")
    console.print(f"[{colour}]{result.verdict}[/]: {result.reason}")

    # Did the car actually run the change? The game recorded the setup it ran
    # and the log did not. A round that measured a car the change never
    # reached is not a measurement of the change, and saying so is the
    # difference between a result and a guess.
    from .diagnosis.atlas import Measure, Response

    recorded = list(
        Measure(name=item.measure, before=item.before, after=item.after)
        for item in result.measurements
    )
    if grip_before is not None and grip_after is not None:
        recorded.append(Measure(name="grip", before=grip_before, after=grip_after))

    fitted = session_setup(paths.setups_root, args.car, after_log)
    fitted_value = None if fitted is None else fitted.get(parameter)
    if fitted is None:
        # Not being able to tell is not the same as its having reached the car.
        # The round is still measured, but whether it measured the change is
        # unknown, and the driver is told which of the two it is.
        console.print(
            "[yellow]the game did not record which setup this session ran, so "
            f"whether {parameter} {after_value:g} reached the car cannot be checked[/]"
        )
    elif fitted_value is None:
        console.print(
            f"[yellow]the setup the game recorded does not carry {parameter}, so "
            "whether the change reached the car cannot be checked[/]"
        )
    elif abs(fitted_value - after_value) > 1e-9:
        console.print(
            f"[yellow]the session ran {parameter} = {fitted_value:g}, not "
            f"{after_value:g}: the change did not reach the car, so this round "
            f"measures the car as it was[/]"
        )
        result = Verification(
            verdict=result.verdict if result.verdict == "unclear" else "unclear",
            measurements=result.measurements,
            reason=(
                "the change was not fitted to the car, so the measures are about the "
                "car as it was"
            ),
        )

    # What the change was worth in lap time. This is the objective of the
    # search: the measures say whether the mechanism held, and the lap time
    # says whether the car got faster. The best lap says what the car can
    # do and the median says what it does most of the time; a change that
    # moves one and not the other has changed the limit or the consistency.
    # The pace is what says whether the difference can be believed, because
    # a car that went faster because it was driven better is not a
    # confirmed hypothesis.
    lap_before = before_session.best_lap_s
    lap_after = after_session.best_lap_s
    median_before = before_session.median_lap_s
    median_after = after_session.median_lap_s
    if lap_before is not None and lap_after is not None:
        console.print(
            f"  best lap {lap_before:.3f} s -> {lap_after:.3f} s "
            f"({lap_after - lap_before:+.3f} s)"
        )
    if median_before is not None and median_after is not None:
        console.print(
            f"  median lap {median_before:.3f} s -> {median_after:.3f} s "
            f"({median_after - median_before:+.3f} s)"
        )
    console.print(
        f"  {len(before_session.valid_laps)} laps then "
        f"{len(after_session.valid_laps)} laps, pace variation "
        f"{before_session.pace_variation * 100:.2f} % -> "
        f"{after_session.pace_variation * 100:.2f} %"
    )

    # The pace of the two rounds, compared lap for lap over the laps that are
    # the car on the track. The game's autopilot drove both of these rounds,
    # so the pace is the car's and not the driver's, and it is the measure
    # that can see a change the behaviour cannot.
    from .diagnosis.pace import compare as compare_pace

    pace = compare_pace(before_session, after_session)
    if pace is not None:
        console.print(f"  {pace.reason()}")

    # How much of the difference the driving alone could have produced. The
    # best laps of the rounds measured on this car here say how much the
    # number moves on its own, so a difference is called a result only when
    # it is bigger than that.
    scatter = atlas.lap_time_scatter(args.car, args.track)
    if scatter is not None and scatter > 0.0 and lap_before is not None and lap_after is not None:
        difference = abs(lap_after - lap_before)
        console.print(
            f"  the best laps of the rounds measured here move by {scatter:.3f} s on "
            f"their own, so this difference is {difference / scatter:.0f} times that"
        )

    # Did the time layer call it? The model says what a change is worth before
    # the round is spent on it, and a prediction that is never scored is advice
    # that cannot be wrong. The score is kept with the response, so the next
    # round's plan and the atlas's priors are judged against a model that has
    # been held to what it said.
    from .optimization.score import score

    predicted = written.predicted_s if written is not None else None
    measured = (
        None
        if lap_before is None or lap_after is None
        else lap_after - lap_before
    )
    judged = score(predicted, measured, scatter)
    if judged.verdict == "unscored":
        console.print(f"  [dim]the time layer: {judged.reason}[/]")
    else:
        colour = "green" if judged.held else "red"
        console.print(f"  [{colour}]the time layer {judged.verdict}[/]: {judged.reason}")

    # A round the loop drove itself is this car: it restarted the session and
    # drove the laps in it, so the two sessions are the same car by how they
    # were made, and the record is written even from a log whose sidecar says
    # nothing. The manual commands are where a person hands over a log of any
    # car, and there the atlas refuses what cannot be attributed.
    atlas.record(
        Response(
            car_id=args.car,
            track_id=args.track,
            rule_id=rule_id,
            parameter=parameter.upper(),
            before=before_value,
            after=after_value,
            measured_at=datetime.now().isoformat(timespec="seconds"),
            measures=tuple(recorded),
            lap_time_before_s=lap_before,
            lap_time_after_s=lap_after,
            pace_before=before_session.pace_variation,
            pace_after=after_session.pace_variation,
            lap_time_median_before_s=median_before,
            lap_time_median_after_s=median_after,
            laps_before=len(before_session.valid_laps),
            laps_after=len(after_session.valid_laps),
            verdict=result.verdict,
            log=after_log.name,
            setup=dict(fitted.values) if fitted is not None else {},
            predicted_s=predicted,
            prediction_verdict=judged.verdict,
            pace_limit_s=None if pace is None else pace.limit_s,
            pace_difference_s=None if pace is None else pace.difference_s,
        )
    )
    console.print(f"[dim]recorded in {atlas.path}[/]")

    return RoundVerdict(
        verdict=result.verdict,
        lap_time_before_s=lap_before,
        lap_time_after_s=lap_after,
        scatter_s=scatter,
        pace=pace,
    )


def _take_the_change_back(paths, args, last_change, checked: RoundVerdict) -> None:
    """Put the adjustment back where it was, because the change cost time.

    The change reaches the car by two routes, so it goes back by both: the file
    the game keeps, and a request to the app in the running session. A revert
    that only reaches one of them leaves the car and the file disagreeing, which
    is the confusion the two routes exist to prevent.

    The other corner of the same axle comes back with it. A rule that moves both
    corners as one change is one prescription, so undoing half of it would leave
    the car asymmetric, which is worse than the change it undid.
    """
    from .ac.setups import write_setup

    parameter = last_change.parameter
    before_value = last_change.before
    after_value = last_change.after
    cost = checked.cost_s
    scatter = checked.scatter_s
    console.print(
        f"[yellow]the change comes back out:[/] {parameter} "
        f"{before_value:g} -> {after_value:g} made the car "
        f"{cost if cost is not None else 0.0:.3f} s slower, and the lap time moves "
        f"{scatter if scatter is not None else 0.0:.3f} s on its own here, so the "
        "loss is more than twice what the driving could have made it"
    )
    setup = _fitted_setup(paths, args.car)
    if setup is None:
        console.print(
            "[yellow]the setup the car is running cannot be read, so the change is "
            "left where it is[/]"
        )
        return
    restored = setup.with_value(parameter, before_value)
    if last_change.sibling is not None:
        key, sibling_before, sibling_after = last_change.sibling
        restored = restored.with_value(key, sibling_before)
        console.print(
            f"  and {key} {sibling_before:g} -> {sibling_after:g} with it"
        )
    target = paths.setups_root / args.car / args.track / (
        f"autotune-{args.car}-revert-{parameter.lower()}-back-to-{before_value:g}.ini"
    )
    write_setup(target, restored)
    console.print(f"  written {target.name}")

    # The instruction asked the driver for the change that has just been undone,
    # so it is taken back by name. A contract left standing would go on asking
    # for a change the car no longer has, which is the one thing there being
    # only ever one instruction is there to prevent.
    from .diagnosis.instruction import DEFAULT_PATH as INSTRUCTION_PATH
    from .diagnosis.instruction import InstructionError
    from .diagnosis.instruction import retract as retract_instruction

    try:
        withdrawn = retract_instruction(INSTRUCTION_PATH)
    except InstructionError as error:
        console.print(
            f"  [yellow]the standing instruction cannot be read, so it is left "
            f"where it is: {error}[/]"
        )
    else:
        if withdrawn is not None:
            console.print(
                f"  the instruction that asked for {withdrawn.parameter} "
                f"{withdrawn.before:g} -> {withdrawn.after:g} is retracted"
            )

    if not getattr(args, "apply", False):
        console.print(
            "  [yellow]load that setup in the game, or the car keeps the change[/]"
        )
        return
    from .ac.setups import last_setup_path

    game_file = last_setup_path(paths.setups_root, args.car)
    if game_file is not None:
        write_setup(game_file, restored)
    answer = _rig_for(args).ask(parameter, before_value, 0)
    if answer is None:
        console.print(
            "[yellow]the app in the game did not answer the revert; the next round "
            "may measure the car with the change still in it[/]"
        )
    else:
        console.print(f"  the app says: {answer.get('result', '?')}")


@dataclass(frozen=True)
class RoundChange:
    """The change one round made, in the form the next round needs it.

    `sibling` is the other corner of the same axle when the rule moves both.
    It travels with the change because a revert that put back only one of the
    two would leave the car asymmetric, and the pair is one prescription.
    """

    parameter: str
    before: float
    after: float
    rule_id: str
    sibling: tuple[str, float, float] | None = None


@dataclass(frozen=True)
class RoundVerdict:
    """What one round measured, in the form the loop acts on.

    `cost_s` is how much slower the car was after the change, when both
    sessions were timed. It is the number that decides whether the change
    stays in the car: a direction the atlas will refuse to repeat has no
    business left fitted while the next round is driven, because that round
    would then diagnose a car that is worse than the one before it and build
    the next change on top of the loss.

    `pace` is the comparison of the two rounds' own laps. It is what says
    whether the change was worth anything, because the car's behaviour moves
    by more than a one-click adjustment does and the pace does not.
    """

    verdict: str
    lap_time_before_s: float | None = None
    lap_time_after_s: float | None = None
    scatter_s: float | None = None
    pace: object | None = None

    @property
    def cost_s(self) -> float | None:
        """How much slower the car was, when it was slower at all."""
        if self.lap_time_before_s is None or self.lap_time_after_s is None:
            return None
        difference = self.lap_time_after_s - self.lap_time_before_s
        return difference if difference > 0.0 else None

    @property
    def worth_reverting(self) -> bool:
        """Whether the loss is bigger than the driving could have made it.

        The yardstick is the one the two rounds themselves report: how much
        the driving moved the lap time in them. It is the same bar the
        refusal to offer the direction again uses, and it is applied the same
        way: the difference of two rounds carries the scatter of both, so it
        has to clear twice the scatter of a single round. A revert that fired
        on a weaker number than the refusal would undo changes the atlas
        still considers worth offering, and the two would be measuring the
        same thing by two different standards.

        Below three rounds there is no scatter to compare with, and nothing is
        reverted on the strength of a number that is not there.
        """
        from .diagnosis.playbook import LOSS_LIMIT

        pace = self.pace
        if pace is not None:
            # The two rounds' own laps are the best yardstick there is: the
            # same car, the same track, the same driver, measured now.
            return bool(pace.is_a_loss)

        cost = self.cost_s
        if cost is None or self.scatter_s is None or self.scatter_s <= 0.0:
            return False
        return cost > LOSS_LIMIT * self.scatter_s

    @property
    def worth_keeping(self) -> bool:
        """Whether the gain is bigger than the driving could have made it.

        The comparison is between the two rounds' own laps, and the yardstick
        is the scatter of those laps. It is the same bar the revert uses, and
        it is the only one that can see a change as small as a click of toe:
        the car's behaviour scatters by more than the change moves it.

        Without it the loop cannot tell a gain from the driving, and a search
        that cannot tell keeps walking in the same direction whether the car
        got better or worse.
        """
        pace = self.pace
        if pace is None:
            return False
        return bool(pace.is_a_gain)


def _corners_for(paths: AcPaths, track_id: str | None) -> tuple:
    """The named corners of a track, for the balance to split by phase."""
    from .ac.tracks import read_track
    from .telemetry.balance import Corner

    if not track_id:
        return ()
    try:
        track = read_track(paths.install_root, track_id)
    except Exception:
        return ()
    if track.ai_line is None:
        return ()
    return tuple(Corner(section.name, section.start, section.end) for section in track.sections)


def _setup_folder(paths: AcPaths, car_id: str) -> Path:
    """The folder the game keeps the car's setups in."""
    from .ac.setups import last_setup_path

    path = last_setup_path(paths.setups_root, car_id)
    if path is not None:
        return path.parent
    return paths.setups_root / car_id / "generic"


def _apply_the_change(paths: AcPaths, args: argparse.Namespace, plan_result) -> Path | None:
    """Write the change the tool decided on, as a setup file.

    The file is new and its name says what it is, so the driver can load it
    in the game and see what the program decided.

    What is written is the change the *tool* decided on, never a number the
    model said: the model describes the car and the tool chooses the value.

    When the game is running, the change is also asked for in the running
    session, so that it reaches the car without the driver loading the file
    by hand. The answer the app gives is printed, because a change that did
    not take is not a change.

    The standing instruction is written with it, through the same writer the
    loop uses, so that a session driven after this is checked against this
    change and not against whatever was written before it.
    """
    from .ac.setups import write_setup

    if plan_result is None or not plan_result.made:
        return None
    change = plan_result.change
    setup = _fitted_setup(paths, args.car)
    if setup is None:
        return None
    updated = setup.with_value(change.parameter, change.after_stored)
    if change.sibling is not None:
        key, _before, after = change.sibling
        updated = updated.with_value(key, after)
    name = (
        f"{args.car}-{change.parameter.lower()}-{change.before_stored:g}"
        f"-to-{change.after_stored:g}.ini"
    )
    # The track's own folder, where the loop puts its files too, so the driver
    # finds both routes' files in one place. The conversation names the track
    # with `--at` and has no `--track`, so the track is taken from there and
    # from nowhere else.
    track = args.at or ""
    folder = (
        paths.setups_root / args.car / track if track else _setup_folder(paths, args.car)
    )
    target = folder / name
    write_setup(target, updated)
    _write_the_instruction(
        args,
        change,
        plan_result.prescription,
        plan_result.candidate,
        setup,
        Path(args.file),
        plan_result.worth_s,
        track or "unknown",
    )
    _ask_the_game_to_make_the_change(change)
    return target


def _ask_the_game_to_make_the_change(change) -> None:
    """Ask the app in the game to make the change in the running session.

    The app asks the game for it, through the game's own setup API, and the
    game answers. Nothing is said when the game is not running: there is
    then no session for the change to be made in.
    """
    from .reference.csp import published
    from .reference.session import ask_for_the_setup_change

    if not published():
        return
    answer = ask_for_the_setup_change(
        change.parameter, change.after_stored, int(time.time())
    )
    if answer is None:
        console.print(
            "[yellow]the app in the game did not answer the change of the setup[/]"
        )
        return
    console.print(f"  the app says: {answer.get('result', '?')}")


def _the_session_it_was_made_from(log_name: str, beside: Path) -> Path | None:
    """Where the session a change was made from is kept.

    The bridge writes the sessions into the project's own telemetry folder, and
    a session the driver points at is usually in the same place. Both are
    looked in, and the first one that is there is the answer.
    """
    folder = Path(__file__).resolve().parents[2] / "var" / "telemetry"
    for place in (folder, beside.parent):
        candidate = place / log_name
        if candidate.is_file():
            return candidate
    return None


def _check_the_prescribed_change(
    paths: AcPaths, args, spec, atlas, after: Path | None = None
):
    """Check the change that was prescribed against the session now being talked about.

    The standing instruction names the session the change was made from, and
    the conversation is given the session that followed. When they are two
    sessions, the change can be checked, and the answer belongs in the
    conversation: one that can prescribe but not say whether its own
    prescription held is only half a conversation about tuning.

    The check is made on the car's behaviour rather than on the lap time, and
    the result is kept in the atlas, because the next prescription has to be
    able to see what this one was worth.

    `after` is the session the change is checked against. It is the one the
    conversation was given, unless the conversation has driven one since.
    """
    from .diagnosis.atlas import Measure, Response
    from .diagnosis.instruction import DEFAULT_PATH as INSTRUCTION_PATH
    from .diagnosis.instruction import load as load_instruction
    from .diagnosis.rules import default_rules
    from .diagnosis.verify import verify
    from .telemetry import car_of_log
    from .telemetry.balance import measure
    from .telemetry.features import analyse
    from .telemetry.ingest import read_log

    instruction = load_instruction(INSTRUCTION_PATH)
    if instruction is None:
        return None
    after_log_path = Path(after) if after is not None else Path(args.file)
    if instruction.log == after_log_path.name:
        # The same session the change was made from. There is nothing after it
        # to check the change against.
        return None

    before_path = _the_session_it_was_made_from(instruction.log, after_log_path)
    if before_path is None:
        return None

    try:
        before_log = read_log(before_path)
        after_log = read_log(after_log_path)
    except Exception:
        return None

    corners = _corners(paths.install_root, instruction.track_id)
    before = measure(before_log, analyse(before_log), corners, spec.damper_zones)
    after = measure(after_log, analyse(after_log), corners, spec.damper_zones)
    before_session = analyse(before_log)
    after_session = analyse(after_log)

    signature = ()
    for rule in default_rules():
        if rule.id != instruction.rule_id:
            continue
        for candidate in rule.candidates:
            if candidate.parameter == instruction.parameter:
                signature = candidate.signature
                break
    if not signature:
        return None

    # Did the change actually reach the car for this session? The game recorded
    # the setup it ran; the log did not. A session that never had the change in
    # it says nothing about the change, and a verdict read off it would be a
    # statement about a car that was never there.
    fitted_after = session_setup(paths.setups_root, instruction.car_id, after_log_path)
    if fitted_after is not None:
        actual = fitted_after.get(instruction.parameter)
        if actual is not None and abs(actual - instruction.after) > 1e-9:
            return (
                (
                    f"the change that was prescribed: {instruction.parameter} "
                    f"{instruction.before:g} -> {instruction.after:g}. This session ran "
                    f"{instruction.parameter} = {actual:g}, so the change was not in the "
                    "car and the session says nothing about it.",
                ),
                (),
                False,
            )
    else:
        # The setup the session ran is not known, so whether the change reached
        # the car is not known either. A record of that is not a measurement of
        # the change, and the atlas reads its records as measurements -- so
        # nothing is recorded, and the session is said not to say anything.
        return (
            (
                f"the change that was prescribed: {instruction.parameter} "
                f"{instruction.before:g} -> {instruction.after:g}. The setup this "
                "session ran is not known, so whether the change reached the car "
                "cannot be checked, and the session says nothing about it.",
            ),
            (),
            False,
        )

    result = verify(before, after, signature)

    lines = [
        f"the change that was prescribed: {instruction.parameter} "
        f"{instruction.before:g} -> {instruction.after:g}, by the rule "
        f"{instruction.rule_id}."
    ]
    numbers: list[tuple[str, float]] = []
    for measured in result.measurements:
        mark = "as predicted" if measured.moved else "the other way"
        if not measured.significant:
            mark = "not far enough to say"
        lines.append(
            f"the {measured.measure} went {measured.before:.4f} -> "
            f"{measured.after:.4f} ({measured.direction}, {mark})."
        )
        numbers.append((f"{measured.measure}_before", measured.before))
        numbers.append((f"{measured.measure}_after", measured.after))
    lines.append(f"the rule was {result.verdict}: {result.reason}.")

    if (
        before_session.best_lap_s is not None
        and after_session.best_lap_s is not None
    ):
        slower = after_session.best_lap_s - before_session.best_lap_s
        lines.append(
            f"the best lap went {slower:+.3f} seconds, from "
            f"{before_session.best_lap_s:.3f} to {after_session.best_lap_s:.3f}."
        )
        numbers.append(("lap_time_change_s", slower))

    # What the car did is kept, so that the next prescription is judged
    # against what this one was actually worth.
    recorded = [
        Measure(name=item.measure, before=item.before, after=item.after)
        for item in result.measurements
    ]
    grip_before, grip_after = _grip_of(
        paths, instruction.car_id, before_log, after_log
    )
    if grip_before is not None and grip_after is not None:
        recorded.append(Measure(name="grip", before=grip_before, after=grip_after))
        lines.append(
            f"the grip went {grip_before:.3f} -> {grip_after:.3f} "
            f"({grip_after - grip_before:+.3f})."
        )

    fitted_after = session_setup(paths.setups_root, instruction.car_id, after_log_path)

    # A log a person hands over may be of any car. What cannot be attributed
    # is not written into the atlas, because everything the tool says
    # afterwards is read out of it.
    blocked = car_of_log.may_be_recorded(after_log)
    if blocked is not None:
        lines.append(blocked)
        return tuple(lines), tuple(numbers), False

    atlas.record(
        Response(
            car_id=instruction.car_id,
            track_id=instruction.track_id,
            rule_id=instruction.rule_id,
            parameter=instruction.parameter,
            before=instruction.before,
            after=instruction.after,
            measured_at=datetime.now().isoformat(timespec="seconds"),
            measures=tuple(recorded),
            lap_time_before_s=before_session.best_lap_s,
            lap_time_after_s=after_session.best_lap_s,
            pace_before=before.pace_variation,
            pace_after=after.pace_variation,
            verdict=result.verdict,
            log=after_log_path.name,
            setup=dict(fitted_after.values) if fitted_after is not None else {},
        )
    )

    return tuple(lines), tuple(numbers), True


@dataclass
class _Conversation:
    """What the conversation is talking about, and what it has decided.

    The conversation's subject is a session, and everything it says is read
    out of that session: the diagnosis, the plan, the facts the model is
    given, and what came of the last change.

    A conversation that drives the car gets a new session, and everything has
    to be read out of the new one rather than the old. So the state is held
    here and rebuilt, rather than computed once and left.
    """

    log: Path
    session: object
    report: object
    diagnosis: object
    plan_result: object
    facts: object
    check_lines: tuple[str, ...] = ()
    check_numbers: tuple[tuple[str, float], ...] = ()


def _conversation_state(
    paths: AcPaths,
    args: argparse.Namespace,
    spec,
    atlas,
    log_path: Path,
    track_id: str,
) -> _Conversation:
    """Read everything the conversation says out of one session.

    The diagnosis, the plan and the facts are all made from the same session,
    so they cannot disagree about what the car did. The check of the last
    change is made against the session that followed it, and against the one
    the conversation was given when it has not driven one since.
    """
    from .assistant.facts import Material, for_the_driver
    from .diagnosis.classify import diagnose
    from .diagnosis.playbook import plan, refuses_tried
    from .telemetry.balance import measure
    from .telemetry.features import analyse
    from .telemetry.ingest import read_log

    log = read_log(log_path)
    session = analyse(log)
    report = measure(
        log, session, _corners_for(paths, track_id or None), spec.damper_zones
    )

    bias = None
    bias_parameter = spec.find_by_name("brake", "bias")
    if bias_parameter is not None:
        value = read_setup(
            last_setup_path(paths.setups_root, args.car)
            or list_setups(paths.setups_root, args.car, track_id or "generic")[0]
        ).get(bias_parameter.key)
        bias = float(value) if value is not None else None

    diagnosis = diagnose(report, session, declared_brake_bias=bias)

    # What came of the change that was prescribed, when the conversation is
    # given a session that followed it. The answer is part of the conversation
    # and part of what the model is told, so that a driver asking "did it
    # work?" gets the tool's measurement and not an opinion.
    check_lines: tuple[str, ...] = ()
    check_numbers: tuple[tuple[str, float], ...] = ()
    checked = _check_the_prescribed_change(paths, args, spec, atlas, log_path)
    if checked is not None:
        check_lines, check_numbers, _recorded = checked

    plan_result = plan(
        spec,
        _fitted_setup(paths, args.car),
        diagnosis,
        refuses_tried(atlas, args.car, track_id),
        _pricer_for(
            paths,
            spec,
            _fitted_setup(paths, args.car),
            args.car,
            track_id or "unknown",
            log,
        ),
        atlas.swept_values(args.car, track_id),
    )

    change_line = ""
    if plan_result is not None and plan_result.made:
        change = plan_result.change
        change_line = (
            f"{change.parameter} {change.before_stored:g} -> "
            f"{change.after_stored:g}, by the rule {plan_result.prescription.rule_id}"
        )

    grip = _grip_of_log(paths, args.car, log)
    swept = tuple(
        (
            sweep.parameter,
            sweep.measured_at[:10],
            len(sweep.timed),
            float(sweep.best.value),
            float(sweep.best.best_lap_s or 0.0),
        )
        for sweep in atlas.sweeps
        if sweep.best is not None
    )
    history = tuple(
        f"{response.measured_at[:10]}  {response.parameter} "
        f"{response.before:g} -> {response.after:g}  ({response.verdict})"
        + (
            ""
            if response.lap_time_before_s is None or response.lap_time_after_s is None
            else f", the best lap {response.lap_time_before_s:.3f} s -> "
            f"{response.lap_time_after_s:.3f} s"
        )
        for response in atlas.responses
    )
    facts = for_the_driver(
        Material(
            car_id=spec.car_id,
            measurements=diagnosis.measurements,
            evidence=tuple(
                line for symptom in diagnosis.symptoms for line in symptom.evidence
            ),
            laps=len(report.laps),
            change=change_line,
            worth_s=(
                plan_result.worth_s
                if plan_result is not None and plan_result.made
                else None
            ),
            grip=grip,
            sweeps=swept,
            history=history,
            check=check_lines,
            check_numbers=check_numbers,
        )
    )
    return _Conversation(
        log=log_path,
        session=session,
        report=report,
        diagnosis=diagnosis,
        plan_result=plan_result,
        facts=facts,
        check_lines=check_lines,
        check_numbers=check_numbers,
    )


def _say_why_nothing_can_be_applied(plan_result) -> None:
    """Say which adjustments were declined, and why.

    "There is nothing to apply" is an ending, and a driver reading it needs
    to know what was considered. The loop says the same thing the same way.
    """
    if plan_result is None:
        return
    for candidate, reason in getattr(plan_result, "skipped", ()):
        console.print(f"  {candidate.parameter}: {reason}")


def _carry_the_standing_change_into_the_car(paths, args) -> None:
    """Put the standing change back into the car before the car drives.

    A change is made in the running session, and a session that starts again
    takes its setup from the garage -- the file the game keeps -- so a change
    that was made in the session and never written there is gone the moment
    the session is replaced.

    Measured on this machine: a conversation changed the front toe, the car
    drove six laps, and the session after that ran the toe the game had saved
    all along. The check said so plainly -- "this session ran TOE_OUT_LF = 5,
    so the change was not in the car" -- and the change could not be judged at
    all.

    So the change the standing instruction names is asked for again in the
    session that is about to be driven, through the app's own route, which is
    the route the loop uses and the one that works. The file the game keeps is
    left alone: it is the driver's own saved setup, and the app makes the
    change in the running session without touching it.
    """
    from .diagnosis.instruction import DEFAULT_PATH as INSTRUCTION_PATH
    from .diagnosis.instruction import load as load_instruction
    from .diagnosis.prescribe import Change

    instruction = load_instruction(INSTRUCTION_PATH)
    if instruction is None:
        return
    from .reference.csp import published

    if not published():
        return
    for parameter, _before, after in instruction.changes:
        _ask_the_game_to_make_the_change(
            Change(
                parameter=parameter,
                direction="",
                before_stored=_before,
                after_stored=after,
                amount=abs(after - _before),
                expected="",
                counter_effect="",
            )
        )


def _drive_and_measure_again(
    paths: AcPaths,
    args: argparse.Namespace,
    spec,
    atlas,
    talk: _Conversation,
    track_id: str,
) -> _Conversation:
    """Have the car drive, measure it, and carry the conversation on with that.

    The car is handed to the game's own autopilot and drives the laps asked
    for. The session it wrote is then read: the diagnosis is made again from
    what the car did, the plan is made again from that diagnosis, and the
    standing instruction is checked against the session that followed the
    change.

    So the conversation is a closed loop: say what the car is doing, change it,
    have the car drive, and find out whether the change was worth anything.

    The car is handed back when the stint is over, because the conversation is
    a conversation and the car should not go on lapping while nobody is
    watching.
    """
    from .assistant.driving import drive_the_car

    laps = int(getattr(args, "laps", 4) or 4)
    console.print(f"[bold]driving {laps} laps[/]")

    # The game is started by the program when it is asked for, so that a
    # conversation that has the car drive needs nobody at the keyboard.
    if not _start_the_game_if_asked(paths, args):
        return talk

    rig = _rig_for(args)
    try:
        _wait_for_the_session(rig.wait, paths, getattr(args, "wait", 300), 0)
        _carry_the_standing_change_into_the_car(paths, args)

        def restart() -> None:
            rig.restart()
            time.sleep(RESTART_SETTLE_S)

        driven = drive_the_car(
            rig,
            _telemetry_folder(),
            laps,
            previous_log=talk.log,
            on_session_restarted=restart,
        )
    except Exception as error:
        console.print(f"[red]the car could not be driven: {error}[/]")
        return talk

    finally:
        _close_the_game_this_process_started()
        _give_the_session_back()
        _give_the_display_back()

    if driven.log is None:
        console.print(
            f"[red]the car drove no lap: {driven.reason or 'the game counted nothing'}[/]"
        )
        return talk

    console.print(
        f"  {driven.laps} laps, best {driven.best_s:.3f} s" if driven.best_s else "  no lap"
    )
    console.print(f"  measured {driven.log.name}")

    fresh = _conversation_state(paths, args, spec, atlas, driven.log, track_id)
    if fresh.check_lines:
        console.print("[bold]what came of the last change:[/]")
        for line in fresh.check_lines:
            console.print(f"  {line}")
        console.print()
    return fresh


def cmd_agent(args: argparse.Namespace) -> int:
    """The agentic tuning run: a model acts on the car through the tools.

    The model is given the seven tools and nothing else: no file access, no
    shell, no way to reach the car except through the tunnel, which is how
    the rule that it must not touch the program is kept -- the shape of what
    it is given, not a promise it makes.
    """
    from .agent.client import LlmError, NvidiaClient, chain_from_environment
    from .agent.loop import AgentError, run
    from .agent.tools import Toolkit
    from .reference.rig import the_game

    paths = _paths(args)
    try:
        spec = read_car(paths.install_root, args.car)
    except CarDataError as error:
        console.print(f"[red]{error}[/]")
        return 1
    if args.check:
        return _agent_preflight(paths, args)
    rig = the_game(args.car_index)
    client = NvidiaClient(chain=chain_from_environment())
    toolkit = Toolkit(
        paths=paths,
        car_id=args.car,
        track_id=args.track,
        rig=rig,
        spec=spec,
        laps=args.laps,
        car_index=args.car_index,
        wait_s=args.wait,
        auto_launch=getattr(args, "launch", False),
        # Starting a session is the game's own dance -- the program finds the
        # game's window, brings it forward and drives its menu to Drive --
        # so the entry point supplies it and the tunnel asks for it.
        wait_for_session=lambda: _wait_for_the_session(
            rig.wait, paths, args.wait, args.car_index
        ),
    )
    if args.launch and not _start_the_game_if_asked(paths, args):
        rig.close()
        return 1
    transcript = (
        Path(__file__).resolve().parents[2]
        / "var"
        / "agent"
        / f"{args.car}__{args.track}.json"
    )
    goal = args.goal or (
        f"Tune the {args.car} at {args.track}: drive stints of {args.laps} laps, "
        "change one thing at a time in the order a race engineer works, keep what "
        "the measurements support, and leave the car in the best setup you found."
    )

    def watch(step) -> None:
        state = "error" if "error" in step.result else "ok"
        why = f" -> {step.result['error']}" if "error" in step.result else ""
        console.print(
            f"[dim]tool[/] {step.call.name}({json.dumps(step.call.arguments)}) -> {state}{why}"
        )

    if args.once:
        # The single-report flow: the model plans and acts on its own word.
        try:
            report = run(goal, toolkit, client, transcript, args.max_steps, watch)
        except (LlmError, AgentError) as error:
            console.print(f"[red]{error}[/]")
            return 1
        finally:
            toolkit.close()
            if not toolkit.session_opened:
                _close_the_game_this_process_started()
            _give_the_session_back()
            _give_the_display_back()
        console.print()
        console.print(report)
        console.print()
        console.print(f"[dim]the transcript of the run is at {transcript}[/]")
        return 0

    # The automatic flow: the program drives the stints and hands each
    # measurement to the model, which prescribes one change at a time.
    from .agent.autotune import AutotuneError, autotune

    def event(name: str, payload: dict) -> None:
        if name == "stint":
            best = payload["measurement"].get("best_lap_s")
            counted = payload["measurement"].get("counted_laps")
            console.print(
                f"[bold]stint {payload['stint']}[/] counted {counted} laps"
                + (f", best {best:.3f} s" if best else "")
            )
        elif name == "change":
            console.print(
                f"  [dim]change[/] {payload['key']}: {payload['before']} -> {payload['after']}"
            )
        elif name == "verdict":
            mark = "[green]kept[/]" if payload["kept"] else "[yellow]put back[/]"
            console.print(f"  {mark}: {payload['why']}")
        elif name == "restore":
            state = "error" if "error" in payload["result"] else "ok"
            console.print(f"  [dim]restore[/] {payload['key']} -> {state}")
        elif name == "tool":
            state = "error" if "error" in payload["result"] else "ok"
            console.print(
                f"[dim]tool[/] {payload['call']}({json.dumps(payload['arguments'])}) -> {state}"
            )

    try:
        result = autotune(
            toolkit,
            client,
            stints=args.stints,
            goal=args.goal,
            transcript_path=transcript,
            evidence_path=transcript.with_name(
                f"{args.car}__{args.track}-evidence.json"
            ),
            on_event=event,
        )
    except (LlmError, AgentError, AutotuneError) as error:
        console.print(f"[red]{error}[/]")
        return 1
    finally:
        toolkit.close()
        if not toolkit.session_opened:
            _close_the_game_this_process_started()
        _give_the_session_back()
        _give_the_display_back()
    console.print()
    console.print(result.report)
    console.print()
    console.print(f"[green]the setup the car is left in is written to[/] {result.setup_path}")
    console.print(
        f"[dim]{result.stints} stints, {len(result.changes)} changes, handing over "
        f"stint {result.incumbent}; the transcript is at {transcript}[/]"
    )
    if result.evidence_path is not None:
        console.print(f"[dim]what was measured is at {result.evidence_path}[/]")
    return 0


def _agent_preflight(paths: AcPaths, args: argparse.Namespace) -> int:
    """Check what a run needs against the machine, and say what is missing."""
    from .agent.preflight import check, describe

    findings = check(paths, args.car)
    console.print(describe(findings))
    missing = [finding for finding in findings if not finding.ok]
    if missing:
        console.print()
        console.print(
            f"[red]{len(missing)} of {len(findings)} are missing[/]; the run would "
            "fail on the first of them after the game has already started"
        )
        return 1
    console.print()
    console.print(
        "[green]everything the run needs before it starts is there[/]. What only a "
        "session can answer -- that the game is up and the session for this car and "
        "track opened -- is said by the run itself."
    )
    return 0


def cmd_chat(args: argparse.Namespace) -> int:
    paths = _paths(args)
    if getattr(args, "agent", False):
        return _agent_repl(paths, args)
    if not args.file:
        console.print(
            "[red]the assistant talks about a session, so it needs --file[/]; "
            "use --agent to talk with the agent that drives the car itself"
        )
        return 2
    return _assistant_chat(paths, args)


def _agent_repl(paths: AcPaths, args: argparse.Namespace) -> int:
    """The driver in conversation with the agent, which acts through the tools."""
    from .agent.client import LlmError, NvidiaClient, chain_from_environment
    from .agent.conversation import Conversation
    from .agent.loop import AgentError
    from .agent.tools import Toolkit
    from .assistant.client import clean_text
    from .reference.rig import the_game

    try:
        spec = read_car(paths.install_root, args.car)
    except CarDataError as error:
        console.print(f"[red]{error}[/]")
        return 1
    # The session helpers read --track; the conversation names the track --at.
    args.track = args.at
    car_index = getattr(args, "car_index", 0)
    rig = the_game(car_index)
    client = NvidiaClient(chain=chain_from_environment())
    toolkit = Toolkit(
        paths=paths,
        car_id=args.car,
        track_id=args.at,
        rig=rig,
        spec=spec,
        laps=args.laps,
        car_index=car_index,
        wait_s=args.wait,
        auto_launch=getattr(args, "launch", False),
        wait_for_session=lambda: _wait_for_the_session(
            rig.wait, paths, args.wait, car_index
        ),
    )
    if args.launch and not _start_the_game_if_asked(paths, args):
        rig.close()
        return 1
    transcript = (
        Path(__file__).resolve().parents[2] / "var" / "agent" / f"chat__{args.car}.json"
    )
    talk = Conversation(toolkit, client, transcript)

    console.print(
        "[dim]you are talking with the agent: it can read the car, change it, and "
        "drive stints through the program's tools. Type a line to talk; an empty "
        "line to stop. The stints are driven by the program, not by you.[/]"
    )

    def watch(step) -> None:
        state = "error" if "error" in step.result else "ok"
        why = f" -> {step.result['error']}" if "error" in step.result else ""
        console.print(
            f"[dim]tool[/] {step.call.name}({json.dumps(step.call.arguments)}) -> {state}{why}"
        )

    try:
        while True:
            try:
                message = clean_text(input("you: "))
            except (EOFError, KeyboardInterrupt):
                console.print()
                return 0
            if not message:
                return 0
            try:
                reply = talk.say(message, watch)
            except (LlmError, AgentError) as error:
                console.print(f"[red]{error}[/]")
                continue
            console.print(f"[bold]mechanic:[/] {reply}")
    finally:
        toolkit.close()
        if not toolkit.session_opened:
            _close_the_game_this_process_started()
        _give_the_session_back()
        _give_the_display_back()


def _assistant_chat(paths: AcPaths, args: argparse.Namespace) -> int:
    """Talk about the car with the assistant.

    The assistant reads what the driver says and says the tool's own
    measurements back. It decides nothing: the numbers in its answer are the
    numbers the tool computed, and the tool prints them too.
    """
    from .assistant.answer import answer
    from .assistant.client import (
        DEFAULT_CONFIG,
        ENV_API_KEY,
        ENV_BASE_URL,
        ENV_MODEL,
        MIN_KEY_LENGTH,
        LlmError,
        LlmSettings,
        clean_text,
    )
    from .assistant.intake import IntakeError, intake
    from .diagnosis.atlas import Atlas
    from .diagnosis.playbook import Playbook
    from .diagnosis.rules import default_rules
    from .telemetry import car_of_log
    from .telemetry.ingest import read_log

    paths = _paths(args)
    spec = read_car(paths.install_root, args.car)

    candidates = LlmSettings.candidates()
    if not candidates:
        console.print(
            "[red]no model can answer: the machine's provider configuration has no "
            "provider with a real key[/]"
        )
        console.print(
            f"  the configuration is at {DEFAULT_CONFIG}; a provider there needs a "
            f"key of more than {MIN_KEY_LENGTH} characters under options.apiKey"
        )
        for name, base_url, usable in LlmSettings.providers():
            state = "has a key" if usable else "has a placeholder for a key"
            console.print(f"  - {name} at {base_url}: {state}")
        console.print(
            f"  or set {ENV_BASE_URL}, {ENV_API_KEY} and {ENV_MODEL} for this program"
        )
        return 1

    log = read_log(Path(args.file))

    # A conversation about a car is about this car. The measurement, the
    # damper bands and the setup are all read from the car's own files, so a
    # log of another car would be talked about as though it were this one.
    wrong_car = car_of_log.the_car_is_wrong(log, spec)
    if wrong_car is not None:
        console.print(f"[red]{wrong_car}[/]")
        return 1
    if car_of_log.the_car_is_not_sayable(log) is not None:
        console.print(
            "[yellow]the log does not say whose car it was, so this conversation "
            "cannot be checked against the car it is about[/]"
        )

    # The memory is read before the plan is made, because the plan consults it
    # and the facts the conversation is given include what a sweep measured
    # here. Reading it once is also what makes the plan, the facts and the
    # record at the end of the conversation talk about the same history.
    track_id = args.at or "unknown"
    atlas_path = (
        Path(__file__).resolve().parents[2] / "var" / "atlas" / f"{args.car}__{track_id}.json"
    )
    atlas = Atlas.load(atlas_path)

    talk = _conversation_state(paths, args, spec, atlas, Path(args.file), track_id)
    if talk.check_lines:
        console.print("[bold]what came of the last change:[/]")
        for line in talk.check_lines:
            console.print(f"  {line}")
        console.print()

    console.print(
        "[dim]the assistant reads what you say and says the tool's own measurements "
        f"back. Type a line to talk, \"{APPLY_COMMAND}\" to write the change, "
        f"\"{DRIVE_COMMAND}\" to have the car drive and be measured again, or an "
        "empty line to stop.[/]"
    )

    # What has been said in this conversation, so that an answer to a question
    # arrives with the question. A clarification read on its own is a sentence
    # with nothing to attach it to.
    said: list[str] = []

    while True:
        try:
            message = clean_text(input("you: "))
        except (EOFError, KeyboardInterrupt):
            console.print()
            return 0
        if not message:
            return 0

        if message.strip().lower() == APPLY_COMMAND:
            written = _apply_the_change(paths, args, talk.plan_result)
            if written:
                console.print(f"[green]written[/] {written}")
            else:
                console.print("[red]there is nothing to apply[/]")
                _say_why_nothing_can_be_applied(talk.plan_result)
            continue

        if message.strip().lower() == DRIVE_COMMAND:
            talk = _drive_and_measure_again(paths, args, spec, atlas, talk, track_id)
            continue

        try:
            heard = intake(candidates, message, tuple(said))
        except (LlmError, IntakeError) as error:
            console.print(f"[red]{error}[/]")
            continue

        said.append(f"the driver said: {message}")
        if heard.asks_for_something_open:
            console.print(f"[yellow]{heard.question}[/]")
            said.append(f"you asked: {heard.question}")
            continue
        if heard.question:
            # Everything the rule book keys on was stated, so the answer is
            # given now and the question is offered as something that would
            # sharpen it rather than as a condition of answering.
            console.print(f"[dim]one thing that would sharpen this: {heard.question}[/]")

        book = Playbook(default_rules())
        prescription = book.prescribe(heard.complaint)
        if prescription is None:
            console.print(
                f"[yellow]no rule covers {heard.complaint.symptom_class} "
                f"{heard.complaint.phase}[/]"
            )
            continue

        console.print(f"[dim]rule: {prescription.rule_id}[/]")
        console.print(f"  {prescription.mechanism}")

        try:
            reply, used = answer(candidates, message, talk.facts)
        except LlmError as error:
            console.print(f"[red]{error}[/]")
            continue
        console.print(reply)
        for name, value in talk.facts.numbers.items():
            console.print(f"[dim]  {name} = {value:.4f}[/]")
        console.print(f"[dim]said by {used.model}[/]")

        # The model is told that a number which is not among the facts is one
        # it made up. The numbers it did make up are named, so that the
        # driver is not left to find them.
        from .assistant.answer import invented_numbers

        made_up = invented_numbers(reply, talk.facts)
        if made_up:
            listed = ", ".join(f"{number:g}" for number in made_up)
            console.print(
                f"[yellow]the answer says {listed}, which is not among the "
                f"measurements: the numbers above are the ones the tool took[/]"
            )


def _wait_for_the_session(wait, paths: AcPaths, timeout_s: float, index: int = 0):
    """Wait for the session, and start it if the game is waiting at its menu.

    The game waits at its menu for somebody to press Drive, and the program
    does it itself: it finds the game's own window, brings it forward, and
    drives the menu to the Drive button with the pointer and two keys, which is
    the sequence the owner measured.

    The menu is only driven when there is no session and the game is up. When
    neither is true nothing can be started from here, so the reason is given
    and the command stops: a run that waits five minutes for a session nobody
    asked the game for is a run that looks stuck, and that is exactly how it
    was reported.
    """
    from .reference.csp import public_state
    from .reference.screen import ScreenError, press_drive, the_game_window
    from .reference.session import DriveError

    try:
        return wait(PRESS_DRIVE_AFTER_S, _session_hint(paths))
    except Exception:
        # The wait gave up, which means there is no session yet.
        pass

    if the_game_window() is None:
        raise DriveError(
            "the game is not running, so there is no menu to start a session from. "
            "Pass --launch and the program starts the game itself, or start the game "
            "and run this again"
        )

    if public_state(index) is not None:
        # The patch is publishing this car, so a session is running and there
        # is no menu to drive. A key sent now would go to whatever the game
        # has on screen.
        #
        # The car's own state, not the patch's file: the file exists while the
        # game is at its menu too, and asking it was the reason two runs did
        # nothing at all -- the program believed a session was running, waited
        # its whole timeout, and never touched the menu.
        return wait(timeout_s, _session_hint(paths))

    console.print(
        "no session yet, so the program is starting one from the game's menu"
    )

    for attempt in range(1, PRESS_DRIVE_ATTEMPTS + 1):
        try:
            press_drive(
                on_step=lambda step: console.print(f"  [dim]{step}[/]")
            )
        except ScreenError as error:
            raise DriveError(
                f"the session could not be started, so this run is stopped: {error}"
            ) from None
        console.print(
            "  put the pointer in the corner, pressed the down arrow once to select "
            "the first button, and pressed Enter to click it"
            + ("" if attempt == 1 else f" (press {attempt} of {PRESS_DRIVE_ATTEMPTS})")
        )
        try:
            return wait(min(PRESS_DRIVE_WAIT_S, timeout_s), _session_hint(paths))
        except DriveError:
            if attempt == PRESS_DRIVE_ATTEMPTS:
                raise DriveError(
                    f"the session did not start after {attempt} runs of the menu "
                    f"sequence, so this run is stopped. The game is up, and it is not "
                    f"showing the menu whose first button is Drive"
                ) from None
            console.print(
                "[dim]  no session yet; the game may still be loading, so the menu is "
                "driven again[/]"
            )
            if public_state(index) is not None:
                # The session came on its own while the menu was being driven,
                # so there is nothing to drive and nothing to press.
                return wait(timeout_s, _session_hint(paths))

    raise DriveError(
        "the session did not start, so this run is stopped"
    )


def _session_hint(paths: AcPaths) -> str:
    """What the game is waiting for, in the words the game uses.

    The game waits at its main menu for somebody to press Drive, so a
    session that does not start is usually a game that is waiting for that.
    One press is all it takes: the rounds after the first are started by the
    program itself.
    """
    from .ac.session_file import read_session_file

    described = read_session_file(paths.session_file).describe()
    return (
        f"the game may be at its main menu: press Drive to start the {described}. "
        f"That is the only thing a person has to do; the rounds after the first "
        f"one are started by the program."
    )


def cmd_drive_button(args: argparse.Namespace) -> int:
    """Start the session the game is waiting for, from its menu.

    Enter clicks whichever button the menu has selected, and the selection
    depends on where the pointer is, so the menu is driven the way the owner
    drives it: the pointer to the corner where no button is, the down arrow
    once for the first button, and Enter to click it. That is the whole of it:
    no picture of the button is taken, and there is nothing to set up first.
    """
    from .reference.screen import ScreenError, press_drive, the_game_window

    if the_game_window() is None:
        console.print(
            "[red]the game's window is not up, so there is no menu to start a "
            "session from[/]"
        )
        console.print(
            "  start the game and leave it at its menu, then run this again"
        )
        return 1

    try:
        press_drive()
    except ScreenError as error:
        console.print(f"[red]{error}[/]")
        return 1
    console.print(
        "[green]pressed[/] the first button of the game's menu: the pointer to the "
        "corner, the down arrow once, then Enter"
    )
    return 0


def cmd_drive(args: argparse.Namespace) -> int:
    """Drive the car round the track by itself, and say what it did.

    The game's own autopilot drives: it follows the racing line, and the
    game's own counter says which laps count.
    """
    from .ac.tracks import read_track
    from .reference.csp import SessionControl, published
    from .reference.driver import distance_to_line
    from .reference.game import GameError, start_game
    from .reference.readiness import readiness
    from .reference.screen import press_drive
    from .reference.session import (
        TRACK_TOLERANCE_M,
        DriveError,
        drive_the_laps,
    )

    paths = _paths(args)
    track_data = read_track(paths.install_root, args.track, args.layout)
    if track_data.ai_line is None:
        console.print(
            f"[red]{args.track} has no racing line: the driver has nothing to follow[/]"
        )
        return 1

    # The car drives itself through the game's own autopilot, and the app
    # that hands the car over has to be in the game for that. The tool does
    # not put it there, so it says what is missing rather than starting a
    # stint that would stand still.
    state = readiness(
        paths.install_root, paths.documents_root, args.car, _telemetry_folder()
    )
    if not state.ready:
        console.print("[red]the car cannot drive itself yet:[/]")
        for reason in state.reasons:
            console.print(f"  - {reason}")
        return 1
    for note in state.notes():
        console.print(f"[dim]{note}[/]")

    console.print(
        f"[bold]{args.car}[/] at {args.track}: the game's own autopilot drives, "
        f"and the game's own counter says which laps count"
    )

    if args.launch and not published():
        from .reference.screen import the_game_window

        if the_game_window() is None:
            console.print("starting the game")
            try:
                _reduce_the_display(paths)
                _take_the_session_over(paths, args)
                start_game(paths.install_root)
                global _STARTED_THE_GAME
                _STARTED_THE_GAME = True
            except (GameError, Exception) as error:
                _give_the_session_back()
                _give_the_display_back()
                console.print(f"[red]{error}[/]")
                return 1
        else:
            console.print(
                "[dim]the game is already up; the program presses Drive in it[/]"
            )

    # The app hands the car to the game's autopilot and only the game can take
    # it back, so the program says it is driving before it asks for anything,
    # and hands the car back when the stint is over. Without it the car laps
    # until the game is closed.
    from .reference import channel

    channel.write_drive(True)

    session_control = SessionControl()
    try:
        car_state = _wait_for_the_session(
            _rig_for(args).wait,
            paths,
            args.wait,
            getattr(args, "car_index", 0),
        )
        distance = distance_to_line(track_data.ai_line, car_state)
        if distance > TRACK_TOLERANCE_M:
            console.print(
                f"[red]the car is {distance:.0f} m from the racing line it should be "
                f"on, so the session is not on that track[/]"
            )
            return 1

        # The stint runs in a session of its own, so the laps that are
        # counted are the ones this stint drove and not the ones the session
        # already had.
        previous = _newest_log(paths)
        session_control.restart()
        time.sleep(RESTART_SETTLE_S)

        report = drive_the_laps(
            args.laps,
            _telemetry_folder(),
            previous_log=previous,
            on_menu=press_drive,
        )
    except DriveError as error:
        console.print(f"[red]{error}[/]")
        return 1
    finally:
        channel.write_drive(False)
        console.print(
            "[dim]the car is handed back to the game, so it stops lapping[/]"
        )
        session_control.close()
        _close_the_game_this_process_started()
        _give_the_session_back()
        _give_the_display_back()

    if not report.laps:
        console.print("[yellow]the car did not finish a lap[/]")
        return 1

    table = Table("lap", "time")
    for number, lap_ms in enumerate(report.laps, start=1):
        table.add_row(str(number), f"{lap_ms / 1000:.3f} s")
    console.print(table)
    console.print(
        f"[bold]best {min(report.laps) / 1000:.3f} s[/] over {len(report.laps)} laps"
    )
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Check a prescription against the session that followed it.

    The standing instruction says what was asked for, so the check is made
    against that: the same adjustment, the same direction, the same rule
    and the same prediction. Anything the driver names on the command line
    is a departure from it, and the tool says so.
    """
    from .diagnosis.instruction import DEFAULT_PATH as INSTRUCTION_PATH
    from .diagnosis.instruction import load as load_instruction
    from .diagnosis.prescribe import hypotheses
    from .diagnosis.rules import default_rules
    from .diagnosis.verify import verify
    from .telemetry import car_of_log
    from .telemetry.balance import measure
    from .telemetry.features import analyse
    from .telemetry.ingest import read_log

    paths = _paths(args)
    instruction = load_instruction(INSTRUCTION_PATH)

    car = args.car or (instruction.car_id if instruction else None)
    if not car:
        console.print("[red]say which car this is about, with --car[/]")
        return 1
    spec = read_car(paths.install_root, car)
    track = args.at or (instruction.track_id if instruction else None)

    # What is being verified. The standing instruction says, unless the
    # driver names a change of their own.
    named = args.parameter is not None and args.before is not None and args.to is not None
    if named:
        parameter_key = args.parameter
        before_value = args.before
        after_value = args.to
    elif instruction is not None:
        parameter_key = instruction.parameter
        before_value = instruction.before
        after_value = instruction.after
    else:
        console.print(
            "[red]there is no standing instruction to check against: name the change "
            "with --parameter, --before and --to[/]"
        )
        return 1

    if instruction is not None and not instruction.describes(
        parameter_key, before_value, after_value
    ):
        console.print(
            f"[yellow]the standing instruction is {instruction.parameter} "
            f"{instruction.before:g} -> {instruction.after:g}; this check is about "
            f"{parameter_key} {before_value:g} -> {after_value:g}[/]"
        )

    # The session the change was measured against: the one the instruction
    # came from, unless the driver names another.
    if args.against:
        before_path = Path(args.against)
    elif instruction is not None:
        folder = Path(__file__).resolve().parents[2] / "var" / "telemetry"
        before_path = folder / instruction.log
    else:
        console.print("[red]say which session to compare against, with --against[/]")
        return 1

    try:
        before_log = read_log(before_path)
        after_log = read_log(Path(args.file))
    except Exception as error:
        console.print(f"[red]{error}[/]")
        return 1

    corners = _corners(paths.install_root, track)
    before = measure(before_log, analyse(before_log), corners, spec.damper_zones)
    after = measure(after_log, analyse(after_log), corners, spec.damper_zones)
    before_session = analyse(before_log)
    after_session = analyse(after_log)

    parameter = spec.parameters.get(parameter_key.upper())
    if parameter is None:
        console.print(f"[red]{spec.car_id} does not have {parameter_key}[/]")
        return 1

    # Did the car actually run the setups this check assumes? The game
    # recorded them; the logs did not. A prescription checked against a
    # session that never had the change applied proves nothing, and the
    # verdict would be read as a statement about the car.
    for label, path, claimed in (
        ("before", before_path, before_value),
        ("after", Path(args.file), after_value),
    ):
        fitted = session_setup(paths.setups_root, car, path)
        if fitted is None:
            continue
        actual = fitted.get(parameter.key)
        if actual is None:
            continue
        if abs(actual - claimed) > 1e-9:
            console.print(
                f"[yellow]the {label} session ran {parameter.key} = {actual:g}, not "
                f"{claimed:g}: this check assumes a change that was not fitted[/]"
            )

    # And did the session run anything else? The instruction records the
    # setup it expected, and the game records the setup that was run. A
    # session that changed more than the one adjustment is not a
    # measurement of that adjustment, however good the numbers look.
    if instruction is not None and instruction.setup:
        expected_change = {key for key, _before, _after in instruction.changes}
        fitted_after = session_setup(paths.setups_root, car, Path(args.file))
        if fitted_after is not None:
            changes = differences(
                instruction.setup, fitted_after.values, tuple(expected_change)
            )
            if changes:
                listed = ", ".join(
                    f"{key} {expected:g} -> {actual:g}"
                    for key, expected, actual in changes
                    if actual is not None
                )
                console.print(
                    f"[yellow]the session changed more than the "
                    f"{parameter.key}: {listed}. The check below compares the "
                    "sessions, and the effect of the other changes is in it "
                    "too[/]"
                )

    # Which hypothesis is being tested. The same change can be prescribed by
    # several rules, for different symptoms, and the rules predict different
    # things from it -- the front springs made softer are what the
    # understeer rule asks for and what the bottoming rule asks for, and
    # one says the understeer falls while the other says the car stops
    # bottoming out. So the rule is part of the hypothesis, and the tool
    # asks for it rather than taking whichever rule happens to come first.
    rules = default_rules()
    found = hypotheses(parameter, rules, before_value, after_value)

    rule_id = args.rule
    if (
        rule_id is None
        and instruction is not None
        and instruction.describes(parameter_key, before_value, after_value)
    ):
        rule_id = instruction.rule_id

    if rule_id:
        named = [item for item in found if item[0].id == rule_id]
        if not named:
            console.print(
                f"[red]rule {rule_id!r} does not propose {parameter.key} in that "
                "direction[/]"
            )
            if found:
                console.print(
                    "[dim]the rules that do propose it: "
                    + ", ".join(sorted({rule.id for rule, _ in found}))
                    + "[/]"
                )
            return 1
        found = named

    if not found:
        console.print(
            f"[yellow]no rule proposes {parameter.key} in that direction, so there is "
            "no prediction to check[/]"
        )
        return 0

    if len(found) > 1:
        names = ", ".join(sorted({rule.id for rule, _ in found}))
        console.print(
            f"[red]{parameter.key} in that direction is proposed by more than one "
            f"rule: {names}[/]"
        )
        console.print(
            "[yellow]say which one is being tested, with --rule <id>; the rules "
            "predict different things[/]"
        )
        return 1

    rule, candidate = found[0]
    signature = candidate.signature
    console.print(
        f"[bold]the hypothesis:[/] rule {rule.id}, {candidate.parameter} "
        f"{candidate.change}"
    )
    if signature:
        for item in signature:
            console.print(f"  {item.measure} {item.direction}")

    if not signature:
        console.print(
            f"[yellow]rule {rule.id} makes no measurable claim for "
            f"{candidate.parameter} {candidate.change}, so nothing can be checked[/]"
        )
        return 0

    result = verify(before, after, signature)
    console.print(
        f"[bold]{candidate.parameter}[/] {before_value:g} -> {after_value:g} "
        f"({candidate.change})"
    )
    console.print(
        f"  before: {before_path.name}   after: {Path(args.file).name}"
    )
    for measured in result.measurements:
        mark = "as predicted" if measured.moved else "the other way"
        if not measured.significant:
            mark = "not far enough to say"
        console.print(
            f"  {measured.measure}: {measured.before:.4f} -> {measured.after:.4f} "
            f"({measured.direction}, {mark})"
        )
    colour = {"confirmed": "green", "falsified": "red"}.get(result.verdict, "yellow")
    console.print(f"[{colour}]{result.verdict}[/]: {result.reason}")

    # What the pace of the two sessions said. The behaviour cannot see a
    # change this small -- it scatters by twice what a click moves -- so the
    # pace is the measure that decides whether the direction is worth
    # repeating, and the manual check has to judge by the same evidence the
    # loop does. Without it a change that worked is recorded as "unclear" and
    # refused for the next round.
    from .diagnosis.pace import compare as compare_pace

    pace = compare_pace(before_session, after_session)
    if pace is not None:
        console.print(f"  {pace.reason()}")

    # What the car did is kept, because the next prescription has to be able
    # to see it: the same change on the same car has to be judged against
    # what the last time round it actually did. The grip is recorded beside
    # the rule's own measures, because it is what says why the change worked
    # and not only whether it did.
    from .diagnosis.atlas import Atlas, Measure, Response

    recorded = list(
        Measure(name=item.measure, before=item.before, after=item.after)
        for item in result.measurements
    )
    grip_before, grip_after = _grip_of(paths, car, before_log, after_log)
    if grip_before is not None and grip_after is not None:
        console.print(
            f"  grip: {grip_before:.3f} -> {grip_after:.3f} "
            f"({grip_after - grip_before:+.3f})"
        )
        recorded.append(Measure(name="grip", before=grip_before, after=grip_after))

    atlas_path = (
        Path(__file__).resolve().parents[2]
        / "var"
        / "atlas"
        / f"{car}__{track or 'unknown'}.json"
    )
    atlas = Atlas.load(atlas_path)

    # The time layer's prediction is scored before the record is written, so
    # the record carries what became of it. A model that kept no record of its
    # own predictions could not be judged across the rounds that tested them.
    from .optimization.score import score

    measured_s = (
        None
        if before_session.best_lap_s is None or after_session.best_lap_s is None
        else after_session.best_lap_s - before_session.best_lap_s
    )
    judged = score(
        instruction.predicted_s if instruction is not None else None,
        measured_s,
        atlas.lap_time_scatter(car, track or "unknown"),
    )

    # A log a person hands over may be of any car. What cannot be attributed
    # is not written into the atlas, because everything the tool says
    # afterwards is read out of it.
    blocked = car_of_log.may_be_recorded(after_log)
    if blocked is not None:
        console.print(f"[yellow]{blocked}[/]")
    else:
        atlas.record(
            Response(
                car_id=car,
                track_id=track or "unknown",
                rule_id=rule.id,
                parameter=parameter.key,
                before=before_value,
                after=after_value,
                measured_at=datetime.now().isoformat(timespec="seconds"),
                measures=tuple(recorded),
                lap_time_before_s=before_session.best_lap_s,
                lap_time_after_s=after_session.best_lap_s,
                pace_before=before.pace_variation,
                pace_after=after.pace_variation,
                verdict=result.verdict,
                log=Path(args.file).name,
                setup=dict(
                    fitted_after.values
                    if fitted_after is not None
                    else (instruction.setup if instruction is not None else {})
                ),
                predicted_s=instruction.predicted_s if instruction is not None else None,
                prediction_verdict=judged.verdict,
                pace_limit_s=None if pace is None else pace.limit_s,
                pace_difference_s=None if pace is None else pace.difference_s,
            )
        )
        console.print(f"[dim]recorded in {atlas_path}[/]")

    # What the change was worth. The lap time belongs to the driver and the
    # pace belongs to the driver too, so the two are read together: a peak
    # that got slower while the laps got tighter is either a car that got
    # slower or a driver that got more careful, and a reference driver is
    # what would tell the two apart.
    if before_session.best_lap_s is not None and after_session.best_lap_s is not None:
        slower = after_session.best_lap_s - before_session.best_lap_s
        tighter = before.pace_variation - after.pace_variation
        console.print(
            f"  worth: the best lap went {slower:+.3f} s and the laps got "
            f"{'tighter' if tighter > 0 else 'more spread out'} by "
            f"{abs(tighter) * 100:.2f} points of pace variation"
        )
        lost_before = before_session.time_lost_per_lap
        lost_after = after_session.time_lost_per_lap
        if lost_before is not None and lost_after is not None:
            console.print(
                f"  cost:  each lap cost {lost_after:.2f} s against the session's "
                f"best, against {lost_before:.2f} s before; "
                f"{_plural(after_session.contacts, 'contact', 'contacts')} and "
                f"{_plural(after_session.kerb_strikes, 'kerb strike', 'kerb strikes')}"
                f", against {before_session.contacts} and "
                f"{before_session.kerb_strikes}"
            )
        top_before = before_session.mean_top_speed_kmh
        top_after = after_session.mean_top_speed_kmh
        accel_before = before_session.mean_accel_ms2
        accel_after = after_session.mean_accel_ms2
        if None not in (top_before, top_after, accel_before, accel_after):
            console.print(
                f"  straights: the top speed {top_after:.1f} km/h against "
                f"{top_before:.1f}, and the acceleration {accel_after:.2f} m/s² against "
                f"{accel_before:.2f}"
            )
        if slower > 0.05 and tighter > 0:
            console.print(
                "  [yellow]the peak got slower while the laps got tighter: either the "
                "car got slower or the driver got more careful. A reference driver "
                "would tell the two apart[/]"
            )

        # Did the time layer call it? The model says what a change is worth
        # before the car is driven, and a prediction that is never scored is
        # advice that cannot be wrong. The yardstick is how much this car's
        # lap time moves here on its own, so a prediction inside that is not
        # called wrong and not called right either.
        from .optimization.score import score

        predicted = instruction.predicted_s if instruction is not None else None
        judged = score(predicted, slower, atlas.lap_time_scatter(car, track or "unknown"))
        if judged.verdict == "unscored":
            console.print(f"  [dim]the time layer: {judged.reason}[/]")
        else:
            colour = "green" if judged.held else "red"
            console.print(f"  [{colour}]the time layer {judged.verdict}[/]: {judged.reason}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="acautotune",
        description="Read Assetto Corsa's data and work out how a car behaves.",
    )
    parser.add_argument("--install", help="override the Assetto Corsa install path")
    parser.add_argument("--documents", help="override the Assetto Corsa user data path")
    parser.add_argument("--content-manager", help="override the Content Manager path")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("paths", help="show where everything is").set_defaults(func=cmd_paths)

    cars = sub.add_parser("cars", help="list cars, or show one car's adjustments")
    cars.add_argument("--car", help="car id, e.g. bmw_z4_gt3")
    cars.add_argument("--all", action="store_true", help="include DLC stubs")
    cars.set_defaults(func=cmd_cars)

    tracks = sub.add_parser("tracks", help="list tracks, or show one track's data")
    tracks.add_argument("--track", help="track id, e.g. monza")
    tracks.add_argument("--layout", help="layout id, e.g. layout_f1_2026")
    tracks.add_argument("--limit", type=int, default=0, help="how many corners to list")
    tracks.set_defaults(func=cmd_tracks)

    setups = sub.add_parser("setups", help="list or show the setups for a car and track")
    setups.add_argument("--car", required=True)
    setups.add_argument("--track", required=True)
    setups.add_argument("--name", help="setup name, without the .ini")
    setups.set_defaults(func=cmd_setups)

    nudge_cmd = sub.add_parser(
        "nudge", help="propose a one-click change to a setup (never overwrites)"
    )
    nudge_cmd.add_argument("--car", required=True)
    nudge_cmd.add_argument("--track", required=True)
    nudge_cmd.add_argument("--key", required=True, help="parameter key, e.g. ARB_FRONT")
    nudge_cmd.add_argument("--clicks", type=int, required=True, help="positive is stiffer")
    nudge_cmd.add_argument("--save", action="store_true", help="write a new setup file")
    nudge_cmd.set_defaults(func=cmd_nudge)

    bests = sub.add_parser("bests", help="the personal bests the game has recorded")
    bests.set_defaults(func=cmd_bests)

    sessions = sub.add_parser("sessions", help="the session records the game has written")
    sessions.add_argument("--driver", help="show one driver's laps and pace variation")
    sessions.add_argument("--limit", type=int, default=20, help="how many records to show")
    sessions.set_defaults(func=cmd_sessions)

    telemetry = sub.add_parser("telemetry", help="summarise the logs the in-game bridge wrote")
    telemetry.add_argument("--file", help="one log to read instead of the folder")
    telemetry.add_argument("--dir", help="where the logs are")
    telemetry.set_defaults(func=cmd_telemetry)

    laps_cmd = sub.add_parser(
        "laps",
        help="the laps of the last session, from the telemetry the game wrote itself",
    )
    laps_cmd.add_argument("--file", help="one dump to read instead of the game's own")
    laps_cmd.add_argument(
        "--faster-than",
        help="only count laps faster than this, written as 1:14 or as 74 seconds",
    )
    laps_cmd.add_argument(
        "--car", help="the car that was driven, to show the setup the session ran"
    )
    laps_cmd.set_defaults(func=cmd_laps)

    drive_cmd = sub.add_parser(
        "drive",
        help="drive the car round the track by itself, with the game's own autopilot",
    )
    drive_cmd.add_argument("--car", required=True, help="the car to drive")
    drive_cmd.add_argument("--track", required=True, help="the track to drive on")
    drive_cmd.add_argument("--layout", default="", help="the layout, when the track has several")
    drive_cmd.add_argument("--laps", type=int, default=3, help="how many laps to drive")
    drive_cmd.add_argument(
        "--car-index", type=int, default=0, help="the car's index in the session"
    )
    drive_cmd.add_argument(
        "--launch",
        action="store_true",
        help="start the game first, so the session is running when the car is asked for",
    )
    drive_cmd.add_argument(
        "--wait",
        type=float,
        default=300.0,
        help="how long to wait for the session, in seconds",
    )
    drive_cmd.set_defaults(func=cmd_drive)

    button_cmd = sub.add_parser(
        "drive-button",
        help="start the session the game is waiting for, from its own menu",
    )
    button_cmd.set_defaults(func=cmd_drive_button)

    windows_cmd = sub.add_parser(
        "windows",
        help="say what is open on the screen, and which window is in front",
    )
    windows_cmd.set_defaults(func=cmd_windows)

    gui_cmd = sub.add_parser(
        "gui",
        help="open the graphical interface (local desktop window; use --web for browser)",
    )
    gui_cmd.add_argument(
        "--web",
        action="store_true",
        default=False,
        help="run the browser-based web interface instead of the native desktop window",
    )
    gui_cmd.set_defaults(func=cmd_gui)

    chat_cmd = sub.add_parser(
        "chat",
        help="talk about the car with the assistant",
    )
    chat_cmd.add_argument(
        "--file",
        default="",
        help="the session to talk about; the assistant needs one, the agent does not",
    )
    chat_cmd.add_argument("--car", required=True, help="the car that was driven")
    chat_cmd.add_argument("--at", default="", help="the track it was driven on")
    chat_cmd.add_argument(
        "--laps",
        type=int,
        default=8,
        help="how many laps the car drives when the conversation says \"drive\"",
    )
    chat_cmd.add_argument(
        "--wait",
        type=int,
        default=300,
        help="how long to wait for the game, in seconds",
    )
    chat_cmd.add_argument(
        "--launch",
        action="store_true",
        help="start the game if it is not running, so the car can drive",
    )
    chat_cmd.add_argument(
        "--agent",
        action="store_true",
        help="talk with the agent instead of the assistant: it can read the car, "
        "change it, and drive stints through the program's tools, on the NVIDIA "
        "chain",
    )
    chat_cmd.add_argument(
        "--car-index",
        type=int,
        default=0,
        help="the car's index in the session",
    )
    chat_cmd.set_defaults(func=cmd_chat)

    tune_cmd = sub.add_parser(
        "tune",
        help="drive the car, measure it, change one thing, and drive again",
    )
    tune_cmd.add_argument("--car", required=True, help="the car to drive")
    tune_cmd.add_argument("--track", required=True, help="the track to drive on")
    tune_cmd.add_argument("--layout", default="", help="the layout, when the track has several")
    tune_cmd.add_argument(
        "--laps",
        type=int,
        default=8,
        help="how many laps each round; four are the least the diagnosis can use, and "
        "eight is what the standing instruction asks for",
    )
    tune_cmd.add_argument("--rounds", type=int, default=2, help="how many rounds to drive")
    tune_cmd.add_argument(
        "--wait",
        type=float,
        default=300.0,
        help="how long to wait for the session to start, in seconds",
    )
    tune_cmd.add_argument(
        "--apply",
        action="store_true",
        help="also write the setup to the file the game keeps, so the loop needs no "
        "one to load it; this writes to the game's own data folder",
    )
    tune_cmd.add_argument(
        "--car-index", type=int, default=0, help="the car's index in the session"
    )
    tune_cmd.add_argument(
        "--launch",
        action="store_true",
        help="start the game first, so the program can press Drive and drive the "
        "whole search by itself",
    )
    tune_cmd.set_defaults(func=cmd_tune)

    agent_cmd = sub.add_parser(
        "agent",
        help="let an agent tune the car through the program's tools",
    )
    agent_cmd.add_argument("--car", required=True, help="the car to tune")
    agent_cmd.add_argument("--track", required=True, help="the track to tune on")
    agent_cmd.add_argument("--layout", default="", help="the layout, when the track has several")
    agent_cmd.add_argument(
        "--laps",
        type=int,
        default=8,
        help="how many laps each stint drives; four are the least the diagnosis can use",
    )
    agent_cmd.add_argument(
        "--max-steps",
        type=int,
        default=40,
        help="how many turns the agent gets before the run is stopped",
    )
    agent_cmd.add_argument(
        "--check",
        action="store_true",
        help="check what a run needs -- the key, the endpoint, the in-game bridge "
        "and the car's setup -- and start nothing",
    )
    agent_cmd.add_argument(
        "--stints",
        type=int,
        default=6,
        help="how many automatic stints the run drives, the first of them the "
        "baseline; each stint after the first measures one change",
    )
    agent_cmd.add_argument(
        "--once",
        action="store_true",
        help="the single-report flow instead: the model plans and acts on its own "
        "word, and the program does not drive the stints for it",
    )
    agent_cmd.add_argument(
        "--goal",
        default="",
        help="what the agent should achieve, in the driver's own words",
    )
    agent_cmd.add_argument(
        "--wait",
        type=float,
        default=300.0,
        help="how long to wait for the session to start, in seconds",
    )
    agent_cmd.add_argument(
        "--car-index", type=int, default=0, help="the car's index in the session"
    )
    agent_cmd.add_argument(
        "--launch",
        action="store_true",
        help="start the game first, so the agent's session is the one it was asked for",
    )
    agent_cmd.set_defaults(func=cmd_agent)

    optimize_cmd = sub.add_parser(
        "optimize", help="search legal setup changes with the Assetto Corsa autopilot"
    )
    optimize_cmd.add_argument("--car", required=True)
    optimize_cmd.add_argument("--track", required=True)
    optimize_cmd.add_argument("--layout", default="")
    optimize_cmd.add_argument(
        "--parameters",
        default="",
        help="the search domain: comma-separated adjustments the run may move; "
        "the whole car is the default, and a certificate over a named domain is "
        "recorded as an assumption rather than read as a claim about the car",
    )
    optimize_cmd.add_argument("--laps", type=int, default=4)
    optimize_cmd.add_argument("--evaluations", type=int, default=24)
    optimize_cmd.add_argument("--max-stalled", type=int, default=2)
    optimize_cmd.add_argument(
        "--passes",
        type=int,
        default=2,
        help="number of cyclic passes over tuning stages to reconcile cross-parameter couplings (default 2)",
    )
    optimize_cmd.add_argument(
        "--prior-radius",
        type=float,
        default=1.0,
        help="uncertainty in seconds for setup effects the vehicle model cannot price",
    )
    optimize_cmd.add_argument(
        "--model-radius",
        type=float,
        default=0.25,
        help="uncertainty in seconds for setup effects priced by the vehicle model",
    )
    optimize_cmd.add_argument(
        "--epsilon",
        type=float,
        default=None,
        help="lap-time tolerance for a certificate; the default asks the certificate "
        "for the tightest tolerance its evidence supports, and a proof still needs "
        "validated bounds",
    )
    optimize_cmd.add_argument(
        "--sensitivity-file",
        help="JSON envelope with validated=true, matching car_id/track_id/driver, "
        "and sensitivities in seconds per physical unit",
    )
    optimize_cmd.add_argument(
        "--envelope",
        action="store_true",
        help="build the sensitivity envelope from the evidence on disk before driving, "
        "and certify the run with it when it validates; without it the run reports "
        "best_measured",
    )
    optimize_cmd.add_argument(
        "--bound-noise",
        type=float,
        default=0.0,
        help="additional lap-time noise allowance for the sensitivity envelope",
    )
    optimize_cmd.add_argument("--wait", type=float, default=300.0)
    optimize_cmd.add_argument("--car-index", type=int, default=0)
    optimize_cmd.add_argument("--launch", action="store_true")
    optimize_cmd.set_defaults(func=cmd_optimize)

    envelope_cmd = sub.add_parser(
        "envelope",
        help="build a validated sensitivity envelope from measured optimization evidence",
    )
    envelope_cmd.add_argument("--car", required=True)
    envelope_cmd.add_argument("--track", required=True)
    envelope_cmd.add_argument(
        "--parameters",
        default="",
        help="the same search domain the run used; an envelope must be built over "
        "the domain it will be applied to",
    )
    envelope_cmd.add_argument("--driver", default="project_reference_ai")
    envelope_cmd.add_argument(
        "--evidence",
        nargs="+",
        default=(),
        help="optimization evidence JSON files; the run's own evidence file is the default",
    )
    envelope_cmd.add_argument(
        "--out",
        help="where to write the envelope; var/envelopes/<car>__<track>.json is the default",
    )
    envelope_cmd.add_argument(
        "--margin",
        type=float,
        default=1.0,
        help="a safety multiplier on the estimated sensitivities; below 1 is refused",
    )
    envelope_cmd.add_argument(
        "--bound-noise",
        type=float,
        default=0.0,
        help="additional lap-time noise allowance the envelope is validated with",
    )
    envelope_cmd.add_argument(
        "--no-sweeps",
        action="store_true",
        help="use only the optimization evidence; do not rebuild measured setups "
        "from the sweeps this car and track hold in the atlas",
    )
    envelope_cmd.set_defaults(func=cmd_envelope)

    analyse_cmd = sub.add_parser("analyse", help="per-lap features of a telemetry log")
    analyse_cmd.add_argument("--file", required=True, help="the log to read")
    analyse_cmd.add_argument(
        "--faster-than",
        help="only count laps faster than this, written as 1:14 or as 74 seconds",
    )
    analyse_cmd.set_defaults(func=cmd_analyse)

    diagnose_cmd = sub.add_parser(
        "diagnose", help="diagnose a session and prescribe one change"
    )
    diagnose_cmd.add_argument("--file", required=True, help="the telemetry log to read")
    diagnose_cmd.add_argument("--car", required=True, help="the car that was driven")
    diagnose_cmd.add_argument(
        "--track", default="generic", help="the track the setup is filed under"
    )
    diagnose_cmd.add_argument(
        "--setup", help="the setup to prescribe from, by name; the first one otherwise"
    )
    diagnose_cmd.add_argument(
        "--at",
        help="the track to drive on, named in the instruction; a practice log does "
        "not carry the track it was written on",
    )
    diagnose_cmd.add_argument(
        "--save", action="store_true", help="write the change into a new setup file"
    )
    diagnose_cmd.set_defaults(func=cmd_diagnose)

    atlas_cmd = sub.add_parser(
        "atlas",
        help="what this car has been told here, and what one step of a change does",
    )
    atlas_cmd.add_argument("--car", required=True, help="the car")
    atlas_cmd.add_argument("--at", default="", help="the track")
    atlas_cmd.set_defaults(func=cmd_atlas)

    predict_cmd = sub.add_parser(
        "predict",
        help="what the time layer makes of a setup on this track",
    )
    predict_cmd.add_argument("--car", required=True, help="the car")
    predict_cmd.add_argument("--at", default="", help="the track")
    predict_cmd.add_argument("--file", help="the telemetry log to work from")
    predict_cmd.add_argument(
        "--setup",
        help="the setup to work from, by name; the first one otherwise",
    )
    predict_cmd.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="a change to price, written in the car's own units",
    )
    predict_cmd.set_defaults(func=cmd_predict)

    grip_cmd = sub.add_parser(
        "grip",
        help="the grip the tyres made in a session, measured from a log",
    )
    grip_cmd.add_argument("--car", required=True, help="the car that was driven")
    grip_cmd.add_argument("--file", required=True, help="the log to read")
    grip_cmd.set_defaults(func=cmd_grip)

    sweep_cmd = sub.add_parser(
        "sweep",
        help="drive one adjustment at several values and say which was fastest",
    )
    sweep_cmd.add_argument("--car", required=True, help="the car to drive")
    sweep_cmd.add_argument("--track", required=True, help="the track to drive on")
    sweep_cmd.add_argument("--layout", default="", help="the layout, when the track has several")
    sweep_cmd.add_argument(
        "--parameter",
        required=True,
        help="the adjustment to sweep, by the name the car declares",
    )
    sweep_cmd.add_argument(
        "--values",
        required=True,
        help="the values to drive, in the car's own units, separated by commas",
    )
    sweep_cmd.add_argument(
        "--laps", type=int, default=4, help="how many laps at each value"
    )
    sweep_cmd.add_argument(
        "--wait",
        type=float,
        default=300.0,
        help="how long to wait for a session to start, in seconds",
    )
    sweep_cmd.add_argument("--car-index", type=int, default=0, help="the car's index in the session")
    sweep_cmd.add_argument(
        "--launch",
        action="store_true",
        help="start the game first, so the program can press Drive and run the whole "
        "sweep by itself",
    )
    sweep_cmd.set_defaults(func=cmd_sweep)

    verify_cmd = sub.add_parser(
        "verify", help="check a prescription against the session that followed it"
    )
    verify_cmd.add_argument("--file", required=True, help="the log written after")
    verify_cmd.add_argument(
        "--against", help="the log written before; the standing instruction knows it"
    )
    verify_cmd.add_argument(
        "--car", help="the car that was driven; the standing instruction knows it"
    )
    verify_cmd.add_argument(
        "--parameter", help="the adjustment changed; the standing instruction knows it"
    )
    verify_cmd.add_argument(
        "--before", type=float, help="the value before; the standing instruction knows it"
    )
    verify_cmd.add_argument(
        "--to", type=float, help="the value after; the standing instruction knows it"
    )
    verify_cmd.add_argument(
        "--rule",
        help="the rule whose prediction is being tested, by its id; the same "
        "change can be prescribed by several rules and they predict different things",
    )
    verify_cmd.add_argument(
        "--at", help="the track it was driven on, recorded with the response"
    )
    verify_cmd.set_defaults(func=cmd_verify)

    return parser


def _force_utf8() -> None:
    """Make the output stream UTF-8.

    The user's data folder can be under a localised OneDrive directory, and
    a path with characters outside the console's code page makes the whole
    command fail on the way out rather than on the way in.
    """
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    _force_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except PathsError as error:
        console.print(f"[red]{error}[/]")
        return 2
    except Exception as error:  # a CLI should explain itself, not traceback
        console.print(f"[red]{type(error).__name__}: {error}[/]")
        return 1


if __name__ == "__main__":
    sys.exit(main())
