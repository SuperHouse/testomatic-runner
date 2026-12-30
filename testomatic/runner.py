"""Executes a parsed Test Suite's steps against real hardware."""

from __future__ import annotations

from dataclasses import dataclass, field

from .steps import ExecutionContext, StepResult, get_executor
from .suite import ManualCheck, TestStep, TestSuiteFile


@dataclass
class StepOutcome:
    step: TestStep
    result: StepResult


@dataclass
class RunReport:
    outcomes: list[StepOutcome] = field(default_factory=list)
    aborted: bool = False
    # testomatic-runner#5: the IOMOD VDD that was set on each position before the first step.
    # A position that is not here was not set, so its driver used its own safe default (3.3V
    # for the AD5593R).
    iomod_vdd: dict[str, float] = field(default_factory=dict)
    # The chip found at each position that has an expected IOMOD type, e.g. {"B": "AD5593R"}. None
    # when no supported chip answered. A position that could not be checked is not here.
    iomod_types: dict[str, str | None] = field(default_factory=dict)
    # Problems that did not stop the run, e.g. a VDD configured for a position with no module.
    warnings: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.aborted and all(outcome.result.passed for outcome in self.outcomes)


class TestRunner:
    def __init__(
        self,
        chassis,
        test_module=None,
        *,
        avrdude_path: str | None = None,
        esptool_path: str | None = None,
        openocd_path: str | None = None,
        stm32cubeprogrammer_path: str | None = None,
        verbose: bool = False,
        iomod_vdd: dict[str, float] | None = None,
        iomod_types: dict[str, str] | None = None,
    ):
        # testomatic-runner#5: the VDD of each IOMOD position, e.g. {"B": 5.0}. The Test Pin
        # Carrier Board wiring sets it and the driver cannot read it, so the caller gives it here
        # (testomatic-ui from the fitted Test Module's type in Register, or cli.py's
        # --iomod-vdd). Applied at the start of each run().
        self.iomod_vdd = {position.upper(): vdd for position, vdd in (iomod_vdd or {}).items()}
        # The type of IOMOD that the Test Module needs at each position, e.g. {"B": "AD5593R"}, as
        # Register's Test Module Type gives it. Compared with the fitted IOMODs at each run().
        self.iomod_types = {position.upper(): name for position, name in (iomod_types or {}).items()}
        self.context = ExecutionContext(
            chassis=chassis,
            test_module=test_module,
            avrdude_path=avrdude_path,
            esptool_path=esptool_path,
            openocd_path=openocd_path,
            stm32cubeprogrammer_path=stm32cubeprogrammer_path,
            verbose=verbose,
        )

    def run(self, suite: TestSuiteFile) -> RunReport:
        self.context.package_dir = suite.package_dir
        report = RunReport()

        self._check_iomod_types(report)
        self._apply_iomod_vdd(report)

        for step in suite.test_steps:
            result = self._run_step(step)
            report.outcomes.append(StepOutcome(step=step, result=result))

            if not result.passed and step.abort_on_fail:
                self._all_rails_off()
                report.aborted = True
                break

        return report

    def _check_iomod_types(self, report: RunReport) -> None:
        """Compare the fitted IOMODs with the expected types before the first step.

        A difference gives a warning and the run continues, the same as a VDD that cannot be set:
        a step that needs the IOMOD fails with its own error. Positions with no expected type are
        not checked.
        """
        if not self.iomod_types:
            return

        detect_type = getattr(self.context.chassis.iomod, "detect_type", None)
        if detect_type is None:  # testomatic-io 0.3.0 and earlier
            report.warnings.append(
                "IOMOD types not checked: the installed testomatic-io has no detect_type()"
            )
            return

        for position, expected in sorted(self.iomod_types.items()):
            try:
                found = detect_type(position)
            except (RuntimeError, OSError) as exc:  # OSError: an I2C bus fault
                report.warnings.append(f"IOMOD {position}: {expected} expected, not checked: {exc}")
                continue
            report.iomod_types[position] = found
            if found is None:
                # Also the result for a chip with no driver, or an SPI module (MCP23S08), so the
                # text must not say that the position is empty.
                report.warnings.append(
                    f"IOMOD {position}: {expected} expected, but no supported IOMOD was found"
                )
            elif found != expected:
                report.warnings.append(f"IOMOD {position}: {expected} expected, but {found} is fitted")

    def _apply_iomod_vdd(self, report: RunReport) -> None:
        """Set the VDD of each configured IOMOD position before the first step.

        A position with no module, or with a chip that has no VDD setting (e.g. the
        digital-only MCP23008), gives a warning and the run continues: a step that uses that
        position fails with its own error. Any other error, such as a VDD value the driver
        rejects (ValueError), is a configuration fault and is raised before any step runs.
        """
        if not self.iomod_vdd:
            return

        # testomatic-io before testomatic-io#9 (0.2.0 and earlier) has no set_vdd(). Its ADC is
        # always 1x, where VDD has no effect, so the run is still correct: warn, do not crash.
        set_vdd = getattr(self.context.chassis.iomod, "set_vdd", None)
        if set_vdd is None:
            report.warnings.append(
                "IOMOD VDD not set: the installed testomatic-io has no set_vdd() "
                "(it needs the version with testomatic-io#9)"
            )
            return

        for position, vdd in sorted(self.iomod_vdd.items()):
            try:
                set_vdd(position, vdd)
            # RuntimeError: testomatic-io found no module on that channel. This also catches
            # NotImplementedError (a RuntimeError subclass): a chip with no VDD setting.
            except RuntimeError as exc:
                report.warnings.append(f"IOMOD {position}: VDD {vdd}V not set: {exc}")
            else:
                report.iomod_vdd[position] = vdd

    def _run_step(self, step: TestStep) -> StepResult:
        try:
            executor = get_executor(step.step_type)
        except KeyError as exc:
            return StepResult(passed=False, message=str(exc))

        try:
            return executor(step.config, self.context)
        except Exception as exc:  # a bug in one step's executor must not crash the whole run
            return StepResult(passed=False, message=f"{step.step_type} raised: {exc}")

    def _all_rails_off(self) -> None:
        """Safety shutdown on abort-on-fail: turn off all three power rails unconditionally,
        regardless of what the runner believes their current state to be.
        """
        power = self.context.chassis.power
        power.rail_3v3(False)
        power.rail_5v(False)
        power.rail_12v(False)


def format_report(report: RunReport, manual_checks: list[ManualCheck], verbose: bool = False) -> str:
    lines = []

    if report.iomod_vdd:
        settings = ", ".join(f"{position}={vdd}V" for position, vdd in report.iomod_vdd.items())
        lines.append(f"IOMOD VDD: {settings} (other positions: driver default)")
    found = {position: name for position, name in report.iomod_types.items() if name}
    if found:
        lines.append("IOMOD types found: " + ", ".join(f"{p}={name}" for p, name in found.items()))
    for warning in report.warnings:
        lines.append(f"WARNING: {warning}")
    if report.iomod_vdd or found or report.warnings:
        lines.append("")

    for outcome in report.outcomes:
        status = "PASS" if outcome.result.passed else "FAIL"
        lines.append(f"[{status}] {outcome.step.name}: {outcome.result.message}")

        output = outcome.result.measured.get("output") if verbose else None
        if output:
            lines.append("    --- output ---")
            lines.extend(f"    {line}" for line in output.splitlines())
            lines.append("    --------------")

    if report.aborted:
        lines.append("ABORTED: abort-on-fail step failed, all power rails turned off")

    lines.append("")
    lines.append(f"Result: {'PASS' if report.passed else 'FAIL'}")

    if manual_checks:
        lines.append("")
        lines.append("Manual checks (perform by hand):")
        for check in manual_checks:
            lines.append(f"  [ ] {check.text}")

    return "\n".join(lines)
