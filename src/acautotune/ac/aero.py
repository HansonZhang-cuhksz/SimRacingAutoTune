"""What the car declares about its aerodynamics.

Every car says how much lift and drag each of its wings makes at each angle
of attack, and how much of that the ride height takes away. The tables are
the car's own, so the downforce a wing makes is a fact about the car and
not an estimate by this project.

The lift and the drag of a wing at a given angle come from the car's own
table of the angle against the coefficient. The angle is the adjustment the
car declares: the setup's own value for the wing is the angle of attack in
degrees, which is what the table is written against.

The force follows from the usual shape of it: the pressure of the air at a
given speed, times the area of the wing, times the coefficient. The area is
the chord times the span, both of which the car declares.

Nothing here is used to decide anything yet. It is the measured part of the
time layer: what a wing change does to the load on the car, which is what
the rest of the physics of a corner is built on.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .ini import read_ini
from .tables import Table, read_table

#: The density of the air, in kilograms per cubic metre, at the temperature
#: the game runs in.
AIR_DENSITY = 1.225


@dataclass(frozen=True)
class Wing:
    """One wing the car declares."""

    name: str
    section: str
    angle_deg: float
    chord_m: float
    span_m: float
    position_m: tuple[float, float, float]
    cl_gain: float
    cd_gain: float
    lift: Table = field(default_factory=Table)
    drag: Table = field(default_factory=Table)
    height_lift: Table = field(default_factory=Table)
    height_drag: Table = field(default_factory=Table)

    @property
    def area_m2(self) -> float:
        """The area the wing presents to the air."""
        return self.chord_m * self.span_m

    @property
    def height_m(self) -> float:
        """How high the wing sits above the centre of the car."""
        return self.position_m[1]

    def lift_coefficient(self, angle_deg: float) -> float:
        """The lift the wing makes at an angle of attack."""
        return self.lift.at(angle_deg) * self.cl_gain

    def drag_coefficient(self, angle_deg: float) -> float:
        """The drag the wing makes at an angle of attack."""
        return self.drag.at(angle_deg) * self.cd_gain

    def downforce_n(self, speed_ms: float, angle_deg: float) -> float:
        """The force the wing pushes down on the car at a speed.

        A negative lift coefficient is a wing that pushes the car down.
        """
        pressure = 0.5 * AIR_DENSITY * speed_ms * speed_ms
        return pressure * self.area_m2 * self.lift_coefficient(angle_deg)

    def drag_n(self, speed_ms: float, angle_deg: float) -> float:
        """The force the wing pushes back on the car at a speed."""
        pressure = 0.5 * AIR_DENSITY * speed_ms * speed_ms
        return pressure * self.area_m2 * self.drag_coefficient(angle_deg)


@dataclass(frozen=True)
class Aero:
    """The aerodynamics of one car, as the car declares them."""

    car_id: str
    wings: tuple[Wing, ...] = ()

    def wing(self, section: str) -> Wing | None:
        """The wing with that section name."""
        for wing in self.wings:
            if wing.section.upper() == section.upper():
                return wing
        return None

    def _lift_at(self, wing: Wing, angle_deg: float, height_m: float) -> float:
        """The lift coefficient at an angle, with the height the wing sits at."""
        coefficient = wing.lift_coefficient(angle_deg)
        if wing.height_lift.points and wing.position_m[2] < 0.0:
            # A wing that sits behind the centre of the car reads its height
            # table against the rear ride height: the height of the ground
            # under it is the height of the axle it hangs off.
            coefficient *= wing.height_lift.at(height_m)
        return coefficient

    def _drag_at(self, wing: Wing, angle_deg: float, height_m: float) -> float:
        coefficient = wing.drag_coefficient(angle_deg)
        if wing.height_drag.points and wing.position_m[2] < 0.0:
            coefficient *= wing.height_drag.at(height_m)
        return coefficient

    def downforce_n(
        self,
        speed_ms: float,
        angles: dict[str, float],
        heights: dict[str, float] | None = None,
    ) -> float:
        """The total force the car is pushed down by, at a speed.

        `angles` gives the angle of attack of each wing by its section name,
        and `heights` gives how far each wing sits from the ground, when the
        ride height it ran at is known. A wing the car does not declare at
        that angle is left out.
        """
        total = 0.0
        for wing in self.wings:
            angle = angles.get(wing.section.upper())
            if angle is None:
                continue
            height = 0.0
            if heights is not None:
                height = heights.get(wing.section.upper(), 0.0)
            pressure = 0.5 * AIR_DENSITY * speed_ms * speed_ms
            total += pressure * wing.area_m2 * self._lift_at(wing, angle, height)
        return total

    def drag_n(
        self,
        speed_ms: float,
        angles: dict[str, float],
        heights: dict[str, float] | None = None,
    ) -> float:
        """The total force the car is pushed back by, at a speed."""
        total = 0.0
        for wing in self.wings:
            angle = angles.get(wing.section.upper())
            if angle is None:
                continue
            height = 0.0
            if heights is not None:
                height = heights.get(wing.section.upper(), 0.0)
            pressure = 0.5 * AIR_DENSITY * speed_ms * speed_ms
            total += pressure * wing.area_m2 * self._drag_at(wing, angle, height)
        return total


def _table(text: str | None) -> Table:
    """A lookup table the car declares, in its own `key|value` form."""
    return read_table(text)


def read_aero(read_file, car_id: str) -> Aero:
    """The aerodynamics of one car, read from the car's own files.

    `read_file` is given the name of a data file and returns its text, or
    None when the car does not have it.
    """
    text = read_file("aero.ini")
    if not text:
        return Aero(car_id=car_id)

    wings: list[Wing] = []
    for section in read_ini(text):
        name = section.name.upper()
        if not name.startswith("WING_"):
            continue
        position = _three_numbers(section.get("POSITION", "0,0,0"))
        lift = _table(read_file(section.get("LUT_AOA_CL", "") or ""))
        drag = _table(read_file(section.get("LUT_AOA_CD", "") or ""))
        height_lift = _table(read_file(section.get("LUT_GH_CL", "") or ""))
        height_drag = _table(read_file(section.get("LUT_GH_CD", "") or ""))
        wings.append(
            Wing(
                name=section.get("NAME", name) or name,
                section=name,
                angle_deg=section.get_float("ANGLE", 0.0) or 0.0,
                chord_m=section.get_float("CHORD", 0.0) or 0.0,
                span_m=section.get_float("SPAN", 0.0) or 0.0,
                position_m=position,
                cl_gain=section.get_float("CL_GAIN", 1.0) if section.get_float("CL_GAIN") is not None else 1.0,
                cd_gain=section.get_float("CD_GAIN", 1.0) if section.get_float("CD_GAIN") is not None else 1.0,
                lift=lift,
                drag=drag,
                height_lift=height_lift,
                height_drag=height_drag,
            )
        )
    return Aero(car_id=car_id, wings=tuple(wings))


def _three_numbers(text: str) -> tuple[float, float, float]:
    """Three numbers out of a comma-separated line."""
    parts = [part.strip() for part in text.split(",") if part.strip()]
    numbers: list[float] = []
    for part in parts[:3]:
        try:
            numbers.append(float(part))
        except ValueError:
            numbers.append(0.0)
    while len(numbers) < 3:
        numbers.append(0.0)
    return (numbers[0], numbers[1], numbers[2])


def angle_of_the_speed(speed_kmh: float) -> float:
    """The angle of attack of a wing at a speed, in degrees.

    A wing that is set to a given angle of attack makes that angle at every
    speed, so this is the angle itself; the function is here so that the
    callers say what they mean.
    """
    return float(speed_kmh)


def downforce_difference_n(
    aero: Aero,
    speed_kmh: float,
    before: dict[str, float],
    after: dict[str, float],
) -> float:
    """How much more the car is pushed down after a change, in newtons."""
    speed_ms = speed_kmh / 3.6
    return aero.downforce_n(speed_ms, after) - aero.downforce_n(speed_ms, before)


def drag_difference_n(
    aero: Aero,
    speed_kmh: float,
    before: dict[str, float],
    after: dict[str, float],
) -> float:
    """How much more the car is pushed back after a change, in newtons."""
    speed_ms = speed_kmh / 3.6
    return aero.drag_n(speed_ms, after) - aero.drag_n(speed_ms, before)
