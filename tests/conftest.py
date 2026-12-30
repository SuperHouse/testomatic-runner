"""Shared pytest fixtures: fake hardware doubles standing in for real testomatic-io hardware.

testomatic-io only imports on real Raspberry Pi hardware (Adafruit Blinka does platform
detection at import time), so these are hand-rolled objects matching its public API shape
(`Chassis.power`/`.beeper`/`.iomod`) rather than an import of the real package.
"""

from __future__ import annotations

from collections import namedtuple

import pytest

from testomatic.steps.base import ExecutionContext

PowerReading = namedtuple("PowerReading", ["voltage", "current", "power"])


class FakePower:
    def __init__(self):
        self.rails = {"3v3": False, "5v": False, "12v": False}
        self.readings = {
            "3v3": PowerReading(3.3, 100.0, 330.0),
            "5v": PowerReading(5.0, 200.0, 1000.0),
            "12v": PowerReading(12.0, 50.0, 600.0),
        }

    def rail_3v3(self, on):
        self.rails["3v3"] = on

    def rail_5v(self, on):
        self.rails["5v"] = on

    def rail_12v(self, on):
        self.rails["12v"] = on

    def read_3v3(self):
        return self.readings["3v3"]

    def read_5v(self):
        return self.readings["5v"]

    def read_12v(self):
        return self.readings["12v"]


class FakeBeeper:
    def __init__(self):
        self.beeps = []

    def beep(self, duration_s):
        self.beeps.append(duration_s)


class FakeIomod:
    def __init__(self):
        self.digital = {}
        self.analog = {}
        # testomatic-runner#5: set_vdd() calls, and every call in order (so a test can check
        # that VDD is set before the first step reads a pin).
        self.vdd = {}
        self.calls = []
        # Positions that act like testomatic-io with no module fitted (RuntimeError) or with a
        # chip that has no VDD setting, e.g. the MCP23008 (NotImplementedError).
        self.missing_positions = set()
        self.no_vdd_positions = set()
        # What detect_type() finds: a chip name, or an exception to raise. Not here: None.
        self.fitted = {}

    def detect_type(self, module_id):
        self.calls.append(("detect_type", module_id))
        found = self.fitted.get(module_id)
        if isinstance(found, Exception):
            raise found
        return found

    def set_vdd(self, module_id, vdd):
        self.calls.append(("set_vdd", module_id, vdd))
        if module_id in self.missing_positions:
            raise RuntimeError(f"No supported I/O expander found on module {module_id}")
        if module_id in self.no_vdd_positions:
            raise NotImplementedError("MCP23008 does not support a VDD setting")
        if vdd not in (3.3, 5.0):
            raise ValueError(f"Invalid VDD {vdd}. Use one of (3.3, 5.0).")
        self.vdd[module_id] = vdd

    def digital_read(self, module_id, pin):
        return self.digital.get((module_id, pin), False)

    def digital_write(self, module_id, pin, value):
        self.digital[(module_id, pin)] = value

    def analog_read(self, module_id, pin, average=1):
        self.calls.append(("analog_read", module_id, pin))
        self.last_average = average
        return self.analog.get((module_id, pin), 0)

    # Like testomatic-io's AD5593R driver at its default 2x ADC range (testomatic-io#9): a 0-5V
    # span, a full scale capped at VDD less 5%, and the top code always over range.
    ADC_SPAN = 5.0
    VDD_TOLERANCE = 0.05

    def get_adc_full_scale(self, module_id):
        return min(self.ADC_SPAN, self.vdd.get(module_id, 3.3) * (1 - self.VDD_TOLERANCE))

    def adc_code_to_voltage(self, module_id, value):
        return value * self.ADC_SPAN / 4095

    def is_over_range(self, module_id, value):
        return value >= 4095 or self.adc_code_to_voltage(module_id, value) >= self.get_adc_full_scale(module_id)

    def analog_write(self, module_id, pin, value):
        self.analog[(module_id, pin)] = value


ColourReading = namedtuple("ColourReading", ["clear", "red", "green", "blue", "ir", "lux"])


class FakeColourSensor:
    """Mirrors testomatic_io.colour_sensor.ColourSensor.read(); records each call's arguments."""

    def __init__(self):
        self.reading = ColourReading(clear=5000, red=1200, green=3000, blue=800, ir=150, lux=9.0)
        self.calls = []
        self.error = None

    def read(self, i2c_addr=0x10, mux_addr=None, mux_chan=None, integration_ms=100):
        self.calls.append((i2c_addr, mux_addr, mux_chan))
        if self.error is not None:
            raise self.error
        return self.reading


class FakeChassis:
    def __init__(self):
        self.power = FakePower()
        self.beeper = FakeBeeper()
        self.iomod = FakeIomod()
        self.colour_sensor = FakeColourSensor()


class FakeTestModule:
    pass


@pytest.fixture
def chassis():
    return FakeChassis()


@pytest.fixture
def test_module():
    return FakeTestModule()


@pytest.fixture
def context(chassis, test_module):
    return ExecutionContext(chassis=chassis, test_module=test_module)
