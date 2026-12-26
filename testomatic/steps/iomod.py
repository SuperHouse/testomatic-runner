"""IOMOD_* steps: digital/analog I/O on IOMOD expander module pins via `chassis.iomod`, and
READ_SENSED_VOLTAGE (register#173): a voltage read through a divider on an IOMOD analog input."""

from __future__ import annotations

from .base import ExecutionContext, StepResult
from .registry import register_step


@register_step("IOMOD_DIGITAL_READ")
def execute_digital_read(config: dict, context: ExecutionContext) -> StepResult:
    iomod = config["iomod"]
    pin = int(config["pin"])
    expect = config["expect"]

    value = context.chassis.iomod.digital_read(iomod, pin)
    actual = "1" if value else "0"
    passed = actual == expect

    return StepResult(
        passed=passed,
        message=f"IOMOD {iomod} pin {pin}: read {actual}, expected {expect}",
        # "display" (issue testomatic-ui#13): the short value a caller like testomatic-ui's Test
        # Docket shows next to PASS.
        measured={"value": actual, "display": actual},
    )


@register_step("IOMOD_DIGITAL_WRITE")
def execute_digital_write(config: dict, context: ExecutionContext) -> StepResult:
    iomod = config["iomod"]
    pin = int(config["pin"])
    value = config["digital_write"]

    context.chassis.iomod.digital_write(iomod, pin, value == "1")

    return StepResult(passed=True, message=f"IOMOD {iomod} pin {pin}: wrote {value}")


@register_step("IOMOD_ANALOG_READ")
def execute_analog_read(config: dict, context: ExecutionContext) -> StepResult:
    iomod = config["iomod"]
    pin = int(config["pin"])
    expect_min = config.get("expect_min")
    expect_max = config.get("expect_max")

    value = context.chassis.iomod.analog_read(iomod, pin)

    passed = True
    if expect_min is not None:
        passed = passed and value >= expect_min
    if expect_max is not None:
        passed = passed and value <= expect_max

    return StepResult(
        passed=passed,
        message=f"IOMOD {iomod} pin {pin}: read {value}",
        measured={"value": value, "display": str(value)},
    )


@register_step("IOMOD_ANALOG_WRITE")
def execute_analog_write(config: dict, context: ExecutionContext) -> StepResult:
    iomod = config["iomod"]
    pin = int(config["pin"])
    value = config["analog_write"]

    context.chassis.iomod.analog_write(iomod, pin, value)

    return StepResult(passed=True, message=f"IOMOD {iomod} pin {pin}: wrote {value}")


# register#173: the number of ADC samples READ_SENSED_VOLTAGE averages. Fixed here, not a config
# field (Jon, 2026-12-26).
SENSED_VOLTAGE_SAMPLES = 8


def _ohms(value: float) -> str:
    """A resistor value in short form for a message, e.g. 20000 -> "20k" (same as Register's
    TestStep._ohms_summary)."""
    for divisor, suffix in ((1_000_000, "M"), (1_000, "k")):
        if value >= divisor:
            return f"{value / divisor:g}{suffix}"
    return f"{value:g}"


@register_step("READ_SENSED_VOLTAGE")
def execute_read_sensed_voltage(config: dict, context: ExecutionContext) -> StepResult:
    """Reads a signal through a voltage divider on an IOMOD analog input (register#173).

    r_upper_ohms is between the signal and the pin, r_lower_ohms between the pin and ground, so
    the pin sees signal x r_lower / (r_upper + r_lower). min_v and max_v are signal limits.

    Before it reads, the step checks that the module can measure max_v through this divider at
    its configured ADC range and VDD (testomatic-io#9, testomatic-runner#5). If it cannot, the
    step fails without a reading: a capped reading could pass a board with a signal that is too
    high. This is a fault in the suite or the fixture, so the message says what to change. A
    reading at the top of the range also fails ("over range"), for the same reason.
    """
    iomod = config["iomod"]
    pin = int(config["pin"])
    r_upper = config["r_upper_ohms"]
    r_lower = config["r_lower_ohms"]
    min_v = config["min_v"]
    max_v = config["max_v"]

    io = context.chassis.iomod
    if getattr(io, "get_adc_full_scale", None) is None:
        return StepResult(
            passed=False,
            message="READ_SENSED_VOLTAGE needs a testomatic-io with get_adc_full_scale() (testomatic-io#9)",
        )

    ratio = r_lower / (r_upper + r_lower)
    divider = f"{_ohms(r_upper)}/{_ohms(r_lower)}"
    full_scale = io.get_adc_full_scale(iomod)

    if max_v * ratio > full_scale:
        return StepResult(
            passed=False,
            message=(
                f"Cannot measure up to {max_v}V through {divider} on IOMOD {iomod}: that is "
                f"{max_v * ratio:.3f}V at the pin, and the module full scale is {full_scale:.3f}V. "
                "Use a larger divider ratio, or check the IOMOD VDD of the Test Module."
            ),
        )

    code = io.analog_read(iomod, pin, average=SENSED_VOLTAGE_SAMPLES)
    if io.is_over_range(iomod, code):
        return StepResult(
            passed=False,
            message=f"IOMOD {iomod} pin {pin}: over range, more than {full_scale / ratio:.2f}V through {divider}",
            measured={"adc_raw": code},
        )

    pin_voltage = io.adc_code_to_voltage(iomod, code)
    voltage = pin_voltage / ratio
    passed = min_v <= voltage <= max_v
    return StepResult(
        passed=passed,
        message=f"IOMOD {iomod} pin {pin}: {voltage:.3f}V through {divider} (expected {min_v}-{max_v}V)",
        # Same keys as READ_RAIL_VOLTAGE, plus the pin voltage and the raw ADC code for
        # diagnosis. "display" (testomatic-ui#13) is what the Test Docket shows.
        measured={
            "voltage": voltage,
            "pin_voltage": pin_voltage,
            "adc_raw": code,
            "display": f"{voltage:.2f}V",
        },
    )
