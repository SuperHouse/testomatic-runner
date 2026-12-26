"""Command-line entry point: `python -m testomatic run <suite.zip|suite.json>`.

Verified against real Testomatic hardware for BEEP and READ_RAIL_VOLTAGE — see
TEST_RUNNER_PLAN.md for what's still unverified.
"""

from __future__ import annotations

import argparse

from .runner import TestRunner, format_report
from .suite import load_suite

# testomatic-runner#5: every TCA9548A channel testomatic-io supports (A-H), not only the 7
# positions (A-G) on the current chassis, so a future chassis design needs no change here.
IOMOD_POSITIONS = "ABCDEFGH"
# The VDD values the Test Pin Carrier Board wiring can select.
IOMOD_VDD_CHOICES = (3.3, 5.0)


def _iomod_vdd_arg(text: str) -> tuple[str, float]:
    """Parse one --iomod-vdd value, e.g. 'B=5' or 'f=3.3', into ('B', 5.0)."""
    position, separator, vdd_text = text.partition("=")
    position = position.strip().upper()
    if not separator or len(position) != 1 or position not in IOMOD_POSITIONS:
        raise argparse.ArgumentTypeError(
            f"{text!r}: use POSITION=VDD, with a position from A to H, e.g. B=5"
        )
    try:
        vdd = float(vdd_text)
    except ValueError:
        vdd = None
    if vdd not in IOMOD_VDD_CHOICES:
        raise argparse.ArgumentTypeError(f"{text!r}: VDD must be 3.3 or 5")
    return position, vdd


def _iomod_vdd_dict(pairs: list[tuple[str, float]] | None) -> dict[str, float]:
    result: dict[str, float] = {}
    for position, vdd in pairs or []:
        if position in result:
            raise ValueError(f"--iomod-vdd gives position {position} more than once")
        result[position] = vdd
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="testomatic")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Execute a Test Suite")
    run_parser.add_argument(
        "suite_path",
        help="Path to a Test Suite Package (.zip) or a Test Suite Definition JSON file",
    )
    run_parser.add_argument(
        "--avrdude-path", help="Override the avrdude executable (default: 'avrdude' on $PATH)"
    )
    run_parser.add_argument(
        "--esptool-path", help="Override the esptool.py executable (default: 'esptool.py' on $PATH)"
    )
    run_parser.add_argument(
        "--openocd-path", help="Override the openocd executable (default: 'openocd' on $PATH)"
    )
    run_parser.add_argument(
        "--stm32cubeprogrammer-path",
        help="Override the STM32_Programmer_CLI executable (default: 'STM32_Programmer_CLI' on $PATH)",
    )
    run_parser.add_argument(
        "--verbose", action="store_true",
        help="Stream firmware-tool/Python-step output live as steps run, and include it in the final report",
    )
    run_parser.add_argument(
        "--iomod-vdd", action="append", type=_iomod_vdd_arg, metavar="POSITION=VDD",
        help="The VDD (3.3 or 5) of an IOMOD position, e.g. B=5. Give it once for each position. "
             "A position without a value uses the driver's safe default (3.3V)",
    )

    args = parser.parse_args(argv)

    if args.command == "run":
        try:
            iomod_vdd = _iomod_vdd_dict(args.iomod_vdd)
        except ValueError as exc:
            parser.error(str(exc))
        return _run(
            args.suite_path,
            avrdude_path=args.avrdude_path,
            esptool_path=args.esptool_path,
            openocd_path=args.openocd_path,
            stm32cubeprogrammer_path=args.stm32cubeprogrammer_path,
            verbose=args.verbose,
            iomod_vdd=iomod_vdd,
        )

    return 1


def _run(
    suite_path: str,
    *,
    avrdude_path: str | None = None,
    esptool_path: str | None = None,
    openocd_path: str | None = None,
    stm32cubeprogrammer_path: str | None = None,
    verbose: bool = False,
    iomod_vdd: dict[str, float] | None = None,
) -> int:
    from testomatic_io import Chassis, TestModule  # imported here: only importable on real hardware

    suite = load_suite(suite_path)

    chassis = Chassis()
    chassis.init()
    test_module = TestModule()
    test_module.init()

    runner = TestRunner(
        chassis,
        test_module,
        avrdude_path=avrdude_path,
        esptool_path=esptool_path,
        openocd_path=openocd_path,
        stm32cubeprogrammer_path=stm32cubeprogrammer_path,
        verbose=verbose,
        iomod_vdd=iomod_vdd,
    )
    report = runner.run(suite)

    print(format_report(report, suite.manual_checks, verbose=verbose))

    return 0 if report.passed else 1
