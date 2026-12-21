"""Machine profiles: sensors, normal operating ranges, alarm limits and known faults.

Ranges are representative values for industrial equipment (e.g. ISO 10816 vibration
zones for rotating machines). Adjust them per site from commissioning data.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Sensor:
    name: str
    unit: str
    nominal: float
    noise: float  # standard deviation of normal measurement noise
    low_limit: float | None = None  # hard alarm limits (operator-set)
    high_limit: float | None = None


@dataclass(frozen=True)
class FaultSignature:
    """How a fault shows up in the sensors.

    effects maps sensor -> one of "up", "down", "noisy", "flat".
    "required" sensors must show the effect for the fault to be a candidate.
    """

    code: str
    title: str
    effects: dict[str, str]
    required: tuple[str, ...]
    checks: tuple[str, ...]  # what the operator should check first, in order
    severity: str = "medium"


@dataclass(frozen=True)
class MachineType:
    kind: str
    label: str
    sensors: tuple[Sensor, ...]
    faults: tuple[FaultSignature, ...] = field(default_factory=tuple)

    def sensor(self, name: str) -> Sensor:
        for s in self.sensors:
            if s.name == name:
                return s
        raise KeyError(name)


PUMP = MachineType(
    kind="pump",
    label="Centrifugal water pump",
    sensors=(
        Sensor("bearing_temp_c", "°C", 48.0, 0.6, high_limit=80.0),
        Sensor("vibration_mm_s", "mm/s", 2.2, 0.15, high_limit=7.1),
        Sensor("discharge_pressure_bar", "bar", 6.0, 0.06, low_limit=4.0, high_limit=9.0),
        Sensor("suction_pressure_bar", "bar", 1.2, 0.03, low_limit=0.3),
        Sensor("motor_current_a", "A", 32.0, 0.4, high_limit=45.0),
    ),
    faults=(
        FaultSignature(
            "pump_bearing_wear", "Bearing wear",
            {"vibration_mm_s": "up", "bearing_temp_c": "up"},
            required=("vibration_mm_s",),
            checks=(
                "Feel and listen at the drive-end bearing housing for roughness or grinding.",
                "Check bearing lubrication: grease level, colour, signs of contamination.",
                "Check shaft alignment and coupling for wear.",
            ),
            severity="high",
        ),
        FaultSignature(
            "pump_cavitation", "Cavitation (insufficient suction head)",
            {"suction_pressure_bar": "down", "vibration_mm_s": "noisy", "discharge_pressure_bar": "noisy"},
            required=("suction_pressure_bar",),
            checks=(
                "Check the suction strainer/foot valve for blockage.",
                "Check the supply tank or sump level.",
                "Confirm the suction valve is fully open; listen for a gravel-like noise at the pump.",
            ),
            severity="high",
        ),
        FaultSignature(
            "pump_seal_leak", "Mechanical seal leak / internal recirculation",
            {"discharge_pressure_bar": "down", "motor_current_a": "down"},
            required=("discharge_pressure_bar",),
            checks=(
                "Inspect the mechanical seal area for dripping or spray.",
                "Check the base plate and drain for water accumulation.",
                "Compare flow meter reading against the pump curve.",
            ),
        ),
        FaultSignature(
            "pump_discharge_blockage", "Discharge blockage / closed valve",
            {"discharge_pressure_bar": "up", "motor_current_a": "down"},
            required=("discharge_pressure_bar",),
            checks=(
                "Check discharge valves are open (including any recently operated).",
                "Check for a blocked check valve or line downstream.",
                "Do not run long against a closed head: casing temperature will rise.",
            ),
            severity="high",
        ),
    ),
)

GENERATOR = MachineType(
    kind="generator",
    label="Diesel generator set",
    sensors=(
        Sensor("coolant_temp_c", "°C", 84.0, 0.7, high_limit=102.0),
        Sensor("oil_pressure_bar", "bar", 4.2, 0.05, low_limit=2.0),
        Sensor("vibration_mm_s", "mm/s", 4.0, 0.2, high_limit=11.0),
        Sensor("exhaust_temp_c", "°C", 460.0, 4.0, high_limit=600.0),
        Sensor("load_kw", "kW", 250.0, 3.0),
    ),
    faults=(
        FaultSignature(
            "gen_cooling_failure", "Cooling system failure",
            {"coolant_temp_c": "up", "exhaust_temp_c": "up"},
            required=("coolant_temp_c",),
            checks=(
                "Check coolant level in the expansion tank (only when cool).",
                "Check the radiator fan belt and fan operation.",
                "Check the radiator core for blockage by dust or debris.",
            ),
            severity="high",
        ),
        FaultSignature(
            "gen_low_oil_pressure", "Low lube oil pressure",
            {"oil_pressure_bar": "down"},
            required=("oil_pressure_bar",),
            checks=(
                "Check the engine oil level on the dipstick.",
                "Look for oil leaks around the filter, sump and lines.",
                "Check the oil filter and consider an oil sample for fuel dilution.",
            ),
            severity="critical",
        ),
        FaultSignature(
            "gen_injector_fault", "Injector fault / cylinder misfire",
            {"exhaust_temp_c": "noisy", "vibration_mm_s": "up"},
            required=("exhaust_temp_c",),
            checks=(
                "Check individual cylinder exhaust temperatures for one running cold.",
                "Inspect fuel injector lines for leaks.",
                "Check the fuel filter and water separator.",
            ),
        ),
    ),
)

ASPHALT_DRUM = MachineType(
    kind="asphalt_drum",
    label="Asphalt plant drum dryer",
    sensors=(
        Sensor("trunnion_temp_c", "°C", 62.0, 0.8, high_limit=95.0),
        Sensor("vibration_mm_s", "mm/s", 3.5, 0.2, high_limit=9.0),
        Sensor("exhaust_temp_c", "°C", 150.0, 2.0, low_limit=110.0, high_limit=200.0),
        Sensor("baghouse_dp_mbar", "mbar", 15.0, 0.4, high_limit=25.0),
        Sensor("burner_fuel_lph", "L/h", 400.0, 5.0),
    ),
    faults=(
        FaultSignature(
            "drum_trunnion_wear", "Trunnion roller / bearing wear",
            {"vibration_mm_s": "up", "trunnion_temp_c": "up"},
            required=("vibration_mm_s",),
            checks=(
                "Inspect trunnion rollers and tyres for uneven wear or flat spots.",
                "Check trunnion bearing lubrication.",
                "Check drum alignment and thrust roller contact.",
            ),
            severity="high",
        ),
        FaultSignature(
            "drum_baghouse_clog", "Baghouse filter blinding",
            {"baghouse_dp_mbar": "up"},
            required=("baghouse_dp_mbar",),
            checks=(
                "Check the pulse-jet cleaning system: compressed air pressure and solenoids.",
                "Check aggregate moisture (wet material blinds bags).",
                "Inspect bags for caking at the next stop.",
            ),
        ),
        FaultSignature(
            "drum_burner_fault", "Burner combustion fault",
            {"exhaust_temp_c": "down", "burner_fuel_lph": "noisy"},
            required=("exhaust_temp_c",),
            checks=(
                "Check the flame through the sight glass for colour and stability.",
                "Check fuel pressure at the burner and the fuel filter.",
                "Check the burner nozzle and igniter.",
            ),
            severity="high",
        ),
    ),
)

# A sensor that stops changing is a fault of the instrument, not the machine.
SENSOR_STUCK = FaultSignature(
    "sensor_stuck", "Sensor stuck / signal lost",
    {},  # matched by the "flat" flag on any sensor
    required=(),
    checks=(
        "Check the sensor cable and connector at the transmitter.",
        "Compare against a local gauge or handheld reading.",
        "Check the gateway/PLC input channel for faults.",
    ),
    severity="low",
)

MACHINE_TYPES: dict[str, MachineType] = {m.kind: m for m in (PUMP, GENERATOR, ASPHALT_DRUM)}


def all_fault_codes(kind: str) -> list[str]:
    return [f.code for f in MACHINE_TYPES[kind].faults] + [SENSOR_STUCK.code]
