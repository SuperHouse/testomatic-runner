"""READ_SENSED_VOLTAGE (register#173): a voltage read through a divider on an IOMOD input."""

import pytest

from testomatic.steps.registry import get_executor
from testomatic.steps import iomod

CONFIG = {"iomod": "B", "pin": "3", "r_upper_ohms": 20000, "r_lower_ohms": 10000, "min_v": 4.75, "max_v": 5.25}


def code_for_signal(signal, ratio=1 / 3):
    """The ADC code that FakeIomod (0-5V span) gives for this signal through the divider."""
    return round(signal * ratio / 5.0 * 4095)


def test_step_type_is_registered():
    assert get_executor("READ_SENSED_VOLTAGE") is iomod.execute_read_sensed_voltage


def test_passes_and_reports_the_signal_voltage(context):
    context.chassis.iomod.analog[("B", 3)] = code_for_signal(5.0)

    result = iomod.execute_read_sensed_voltage(CONFIG, context)

    assert result.passed, result.message
    assert result.measured["voltage"] == pytest.approx(5.0, abs=0.01)
    assert result.measured["pin_voltage"] == pytest.approx(5.0 / 3, abs=0.005)
    assert result.measured["adc_raw"] == code_for_signal(5.0)
    assert result.measured["display"] == "5.00V"
    assert "through 20k/10k" in result.message


def test_averages_eight_samples(context):
    context.chassis.iomod.analog[("B", 3)] = code_for_signal(5.0)

    iomod.execute_read_sensed_voltage(CONFIG, context)

    assert context.chassis.iomod.last_average == iomod.SENSED_VOLTAGE_SAMPLES == 8


@pytest.mark.parametrize("signal", [4.5, 5.5])
def test_fails_outside_the_window(context, signal):
    context.chassis.iomod.analog[("B", 3)] = code_for_signal(signal)

    result = iomod.execute_read_sensed_voltage(CONFIG, context)

    assert not result.passed
    assert result.measured["voltage"] == pytest.approx(signal, abs=0.01)


def test_fails_without_reading_when_the_module_cannot_measure_max_v(context):
    # 10k/10k puts 2.625V on the pin at 5.25V. A 3.3V module (the default) has a full scale
    # of 3.135V at 2x, so that works; at 6.6V max it is 3.3V at the pin, which does not.
    config = {**CONFIG, "r_upper_ohms": 10000, "max_v": 6.6}

    result = iomod.execute_read_sensed_voltage(config, context)

    assert not result.passed
    assert result.message.startswith("Cannot measure up to 6.6V through 10k/10k on IOMOD B")
    assert "full scale is 3.135V" in result.message
    assert ("analog_read", "B", 3) not in context.chassis.iomod.calls


def test_same_divider_works_on_a_5v_module(context):
    context.chassis.iomod.set_vdd("B", 5.0)
    context.chassis.iomod.analog[("B", 3)] = code_for_signal(6.0, ratio=0.5)
    config = {**CONFIG, "r_upper_ohms": 10000, "min_v": 5.8, "max_v": 6.6}

    result = iomod.execute_read_sensed_voltage(config, context)

    assert result.passed, result.message


def test_fails_over_range_at_the_top_code(context):
    context.chassis.iomod.analog[("B", 3)] = 4095

    result = iomod.execute_read_sensed_voltage(CONFIG, context)

    assert not result.passed
    assert "over range" in result.message
    assert "voltage" not in result.measured


def test_old_testomatic_io_gives_a_clear_failure(context):
    class OldIomod:
        def analog_read(self, module_id, pin, average=1):
            raise AssertionError("must not read")

    context.chassis.iomod = OldIomod()

    result = iomod.execute_read_sensed_voltage(CONFIG, context)

    assert not result.passed
    assert "testomatic-io#9" in result.message


@pytest.mark.parametrize("ohms, text", [(470, "470"), (4700, "4.7k"), (20000, "20k"), (2200000, "2.2M")])
def test_ohms_text(ohms, text):
    assert iomod._ohms(ohms) == text
