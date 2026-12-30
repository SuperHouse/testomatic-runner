"""Tests for TestRunner orchestration, including abort-on-fail power shutoff."""

from __future__ import annotations

import pytest

from testomatic.runner import TestRunner, format_report
from testomatic.suite import Design, TestStep, TestSuiteFile, TestSuiteMeta


def make_suite(steps, package_dir=None):
    return TestSuiteFile(
        export_schema_version=1,
        design=Design(id=1, sku="X", name="X", hw_version="1"),
        test_suite=TestSuiteMeta(version=1, status="DRAFT", notes=None, created_dt="now"),
        test_steps=steps,
        manual_checks=[],
        package_dir=package_dir,
    )


def make_step(order, step_type, config, abort_on_fail=False, name=None):
    return TestStep(
        order=order,
        step_type=step_type,
        name=name or step_type,
        abort_on_fail=abort_on_fail,
        config_schema_version=1,
        config=config,
    )


def test_runs_all_steps_when_nothing_fails(chassis, test_module):
    runner = TestRunner(chassis, test_module)
    suite = make_suite([
        make_step(1, "DELAY", {"delay_ms": 0}),
        make_step(2, "BEEP", {"duration_ms": 1, "count": 1}),
    ])

    report = runner.run(suite)

    assert report.passed
    assert not report.aborted
    assert len(report.outcomes) == 2


def test_abort_on_fail_stops_run_and_turns_off_all_rails(chassis, test_module):
    chassis.power.rails = {"3v3": True, "5v": True, "12v": True}
    runner = TestRunner(chassis, test_module)
    suite = make_suite([
        make_step(
            1, "READ_RAIL_VOLTAGE", {"rail": "5V", "min_v": 100.0, "max_v": 200.0},
            abort_on_fail=True,
        ),
        make_step(2, "DELAY", {"delay_ms": 0}),
    ])

    report = runner.run(suite)

    assert not report.passed
    assert report.aborted
    assert len(report.outcomes) == 1
    assert chassis.power.rails == {"3v3": False, "5v": False, "12v": False}


def test_soft_fail_continues_run(chassis, test_module):
    runner = TestRunner(chassis, test_module)
    suite = make_suite([
        make_step(
            1, "READ_RAIL_VOLTAGE", {"rail": "5V", "min_v": 100.0, "max_v": 200.0},
            abort_on_fail=False,
        ),
        make_step(2, "DELAY", {"delay_ms": 0}),
    ])

    report = runner.run(suite)

    assert not report.passed
    assert not report.aborted
    assert len(report.outcomes) == 2


def test_unknown_step_type_fails_without_crashing(chassis, test_module):
    runner = TestRunner(chassis, test_module)
    suite = make_suite([make_step(1, "NOT_A_REAL_TYPE", {})])

    report = runner.run(suite)

    assert not report.passed
    assert not report.outcomes[0].result.passed


def test_run_exposes_suite_package_dir_to_step_executors(chassis, test_module, tmp_path):
    """A firmware step's executor resolves firmware_file/images relative to context.package_dir
    (see steps/firmware.py), so run() must copy it over from the suite being run before executing
    any steps."""
    runner = TestRunner(chassis, test_module)
    suite = make_suite([make_step(1, "DELAY", {"delay_ms": 0})], package_dir=tmp_path)

    runner.run(suite)

    assert runner.context.package_dir == tmp_path


def test_tool_path_overrides_are_passed_through_to_context(chassis, test_module):
    runner = TestRunner(
        chassis, test_module,
        avrdude_path="/opt/avrdude", esptool_path="/opt/esptool.py",
        openocd_path="/opt/openocd", stm32cubeprogrammer_path="/opt/STM32_Programmer_CLI",
    )

    assert runner.context.avrdude_path == "/opt/avrdude"
    assert runner.context.esptool_path == "/opt/esptool.py"
    assert runner.context.openocd_path == "/opt/openocd"
    assert runner.context.stm32cubeprogrammer_path == "/opt/STM32_Programmer_CLI"


def test_verbose_is_passed_through_to_context(chassis, test_module):
    runner = TestRunner(chassis, test_module, verbose=True)

    assert runner.context.verbose is True


def test_format_report_includes_output_only_when_verbose(chassis, test_module):
    runner = TestRunner(chassis, test_module)
    suite = make_suite([
        make_step(1, "PYTHON", {"python_code": "print('probing sensor')"}),
    ])

    report = runner.run(suite)

    assert "probing sensor" not in format_report(report, [])
    assert "probing sensor" in format_report(report, [], verbose=True)


# ---- IOMOD VDD (testomatic-runner#5) ----


def test_iomod_vdd_is_set_before_the_first_step(chassis, test_module):
    runner = TestRunner(chassis, test_module, iomod_vdd={"B": 5.0, "F": 3.3})
    suite = make_suite([make_step(1, "IOMOD_ANALOG_READ", {"iomod": "B", "pin": "3"})])

    report = runner.run(suite)

    assert chassis.iomod.calls == [
        ("set_vdd", "B", 5.0),
        ("set_vdd", "F", 3.3),
        ("analog_read", "B", 3),
    ]
    assert report.iomod_vdd == {"B": 5.0, "F": 3.3}
    assert report.warnings == []


def test_no_iomod_vdd_means_no_set_vdd_calls(chassis, test_module):
    runner = TestRunner(chassis, test_module)

    report = runner.run(make_suite([make_step(1, "DELAY", {"delay_ms": 0})]))

    assert chassis.iomod.calls == []
    assert report.iomod_vdd == {}


def test_iomod_vdd_positions_are_upper_case(chassis, test_module):
    runner = TestRunner(chassis, test_module, iomod_vdd={"b": 5.0})

    runner.run(make_suite([]))

    assert chassis.iomod.vdd == {"B": 5.0}


def test_iomod_vdd_is_set_again_on_every_run(chassis, test_module):
    runner = TestRunner(chassis, test_module, iomod_vdd={"B": 5.0})

    runner.run(make_suite([]))
    runner.run(make_suite([]))

    assert chassis.iomod.calls == [("set_vdd", "B", 5.0), ("set_vdd", "B", 5.0)]


def test_iomod_vdd_for_a_missing_module_warns_and_the_run_continues(chassis, test_module):
    chassis.iomod.missing_positions = {"C"}
    runner = TestRunner(chassis, test_module, iomod_vdd={"B": 5.0, "C": 5.0})

    report = runner.run(make_suite([make_step(1, "DELAY", {"delay_ms": 0})]))

    assert report.passed
    assert len(report.outcomes) == 1
    assert report.iomod_vdd == {"B": 5.0}
    assert len(report.warnings) == 1
    assert report.warnings[0].startswith("IOMOD C: VDD 5.0V not set")


def test_iomod_vdd_for_a_chip_without_vdd_warns_and_the_run_continues(chassis, test_module):
    chassis.iomod.no_vdd_positions = {"D"}
    runner = TestRunner(chassis, test_module, iomod_vdd={"D": 3.3})

    report = runner.run(make_suite([make_step(1, "DELAY", {"delay_ms": 0})]))

    assert report.passed
    assert report.iomod_vdd == {}
    assert "MCP23008" in report.warnings[0]


def test_iomod_vdd_that_the_driver_rejects_stops_before_any_step(chassis, test_module):
    runner = TestRunner(chassis, test_module, iomod_vdd={"B": 12.0})
    suite = make_suite([make_step(1, "IOMOD_ANALOG_READ", {"iomod": "B", "pin": "3"})])

    with pytest.raises(ValueError):
        runner.run(suite)

    assert ("analog_read", "B", 3) not in chassis.iomod.calls


def test_format_report_shows_iomod_vdd_and_warnings(chassis, test_module):
    chassis.iomod.missing_positions = {"C"}
    runner = TestRunner(chassis, test_module, iomod_vdd={"B": 5.0, "C": 3.3})
    suite = make_suite([make_step(1, "DELAY", {"delay_ms": 0})])

    text = format_report(runner.run(suite), [])

    assert "IOMOD VDD: B=5.0V (other positions: driver default)" in text
    assert "WARNING: IOMOD C: VDD 3.3V not set" in text


def test_format_report_has_no_iomod_lines_without_iomod_vdd(chassis, test_module):
    runner = TestRunner(chassis, test_module)

    text = format_report(runner.run(make_suite([make_step(1, "DELAY", {"delay_ms": 0})])), [])

    assert "IOMOD" not in text
    assert "WARNING" not in text


def test_iomod_vdd_with_an_old_testomatic_io_warns_and_the_run_continues(chassis, test_module):
    """testomatic-io 0.2.0 has no set_vdd(). The run must not crash on it."""

    class OldIomod:
        pass

    chassis.iomod = OldIomod()
    runner = TestRunner(chassis, test_module, iomod_vdd={"B": 5.0})

    report = runner.run(make_suite([make_step(1, "DELAY", {"delay_ms": 0})]))

    assert report.passed
    assert report.iomod_vdd == {}
    assert "has no set_vdd()" in report.warnings[0]


# ---- IOMOD type check ----


def _run_with_types(chassis, test_module, types, **kwargs):
    runner = TestRunner(chassis, test_module, iomod_types=types, **kwargs)
    return runner.run(make_suite([make_step(1, "DELAY", {"delay_ms": 0})]))


def test_iomod_types_that_match_give_no_warning(chassis, test_module):
    chassis.iomod.fitted = {"B": "AD5593R", "C": "MCP23008"}

    report = _run_with_types(chassis, test_module, {"b": "AD5593R", "C": "MCP23008"})

    assert report.passed
    assert report.warnings == []
    assert report.iomod_types == {"B": "AD5593R", "C": "MCP23008"}
    assert "IOMOD types found: B=AD5593R, C=MCP23008" in format_report(report, [])


def test_wrong_iomod_type_warns_and_the_run_continues(chassis, test_module):
    chassis.iomod.fitted = {"B": "MCP23008"}

    report = _run_with_types(chassis, test_module, {"B": "AD5593R"})

    assert report.passed
    assert len(report.outcomes) == 1
    assert report.warnings == ["IOMOD B: AD5593R expected, but MCP23008 is fitted"]
    assert report.iomod_types == {"B": "MCP23008"}
    assert "WARNING: IOMOD B: AD5593R expected" in format_report(report, [])


def test_iomod_that_is_not_found_warns(chassis, test_module):
    report = _run_with_types(chassis, test_module, {"B": "AD5593R"})

    assert report.passed
    assert report.warnings == ["IOMOD B: AD5593R expected, but no supported IOMOD was found"]
    assert report.iomod_types == {"B": None}


def test_iomod_type_bus_fault_warns_and_other_positions_are_checked(chassis, test_module):
    chassis.iomod.fitted = {"B": OSError("bus fault"), "C": "MCP23008"}

    report = _run_with_types(chassis, test_module, {"B": "AD5593R", "C": "MCP23008"})

    assert report.warnings == ["IOMOD B: AD5593R expected, not checked: bus fault"]
    assert report.iomod_types == {"C": "MCP23008"}


def test_iomod_types_are_checked_before_vdd_is_set(chassis, test_module):
    chassis.iomod.fitted = {"B": "AD5593R"}

    _run_with_types(chassis, test_module, {"B": "AD5593R"}, iomod_vdd={"B": 5.0})

    assert chassis.iomod.calls == [("detect_type", "B"), ("set_vdd", "B", 5.0)]


def test_no_expected_iomod_types_means_no_check(chassis, test_module):
    report = _run_with_types(chassis, test_module, None)

    assert chassis.iomod.calls == []
    assert report.warnings == []


def test_iomod_types_with_an_old_testomatic_io_warns(chassis, test_module):
    """testomatic-io 0.3.0 has no detect_type(). The run must not crash on it."""

    class OldIomod:
        pass

    chassis.iomod = OldIomod()

    report = _run_with_types(chassis, test_module, {"B": "AD5593R"})

    assert report.passed
    assert "has no detect_type()" in report.warnings[0]
