# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repository is

`testomatic-runner` is the test-runner software for the
[Testomatic](https://testomatic.io/) PCB test jig system. It's a `testomatic` Python package that
parses a Test Suite Package delivered by Register and executes its Test Steps in order against
real hardware, via `testomatic-io`.

## Terminology

The Testomatic repo's `README.md` **Terminology** section is the controlled vocabulary for this
project (Chassis, Design, Device, Test Module, Test Item, Test Step, Manual Check, Test Suite,
Test Run, Test Result, Register, Test Runner, **Test Suite Definition**, **Test Suite Package**).
Use those terms as defined there rather than looser language like "export."

- **Test Suite Definition** — a JSON document containing a Test Suite's Test Steps and Manual
  Checks. Deliberately not "Test Suite Export": it is delivered as `test-suite-definition.json`
  inside a Test Suite Package (see below), not as a stand-alone download — a future goal is this
  runner discovering and fetching Test Suite Definitions from a Register API instead.
- **Test Suite Package** — a Test Suite Definition plus the additional artifacts it references
  and needs to run (e.g. firmware binaries for an `UPLOAD_FIRMWARE_*` step). Register delivers
  this as a ZIP archive (filename pattern `{sku}-hw{hw_version}-test-suite-v{version}.zip`, its
  contents all inside one top-level folder of that same name, holding `test-suite-definition.json`
  plus any referenced files — so extracting it can never scatter loose files into whatever
  directory it lands in) — see `test-suite-package.md` for the format.

## Ecosystem — four sibling repos, each with its own CLAUDE.md

This runner is one part of a four-repo system. Read the other repos' `CLAUDE.md` files directly
when working on anything that crosses a boundary — don't rely on summaries here going stale:

- **This repo (`testomatic-runner`)** — parses a Test Suite Package and executes its Test Steps.
- **`testomatic-ui`** (`~/Dropbox/src/testomatic-ui`) — the on-device Django web UI, one instance
  per physical Testomatic tester, and this repo's only real-world caller today: it imports
  `testomatic` as an in-process library (`-e ../testomatic-runner` in its `requirements.txt`, not
  a subprocess) from `test_suites.views._run_test_suite()`, which calls `suite.load_suite()` then
  `runner.TestRunner(chassis, test_module, avrdude_path=..., ...).run(suite)`. This repo defines
  4 constructor kwargs (`avrdude_path`/`esptool_path`/`openocd_path`/`stm32cubeprogrammer_path` —
  see `steps/base.py`'s `ExecutionContext` below) as the extension point for overriding each
  `UPLOAD_FIRMWARE_*` tool's location, each defaulting to the bare tool name on `$PATH`.
  testomatic-ui's `core.models.DeviceSettings` singleton (edited at its `/settings/` page)
  populates only 3 of these (`avrdude_path`/`openocd_path`/`stm32cubeprogrammer_path`) per
  device — it deliberately has no `esptool_path` setting, since `esptool` is on PyPI and this
  repo's `pi` extra installs it directly onto `$PATH`, unlike the other three tools, which have
  no PyPI distribution and still need a device-side override for a non-standard install
  location.
- **`testomatic-io`** (`~/Dropbox/src/testomatic-io`) — the Python hardware abstraction layer this
  runner drives the chassis through. Its `Chassis`/`TestModule` facade classes (`chassis.iomod`,
  `chassis.power`, `chassis.button`, `chassis.beeper`, etc.) map onto the GPIO/I2C wiring
  documented in the `Testomatic` repo's `PinAllocation.md` — e.g. `chassis.power.rail_5v()`
  against `IO27`, `chassis.button` against `IO20`. It only imports on real Raspberry Pi hardware
  (Adafruit Blinka does platform detection at import time), which is why it's installed here via
  the `pi` extra rather than as a core dependency.
- **`Testomatic`** (`~/Dropbox/src/Testomatic`) — the physical chassis/PCB/Test Module hardware
  design (Fusion 360, EAGLE/KiCAD, DXF, STL) this runner and `testomatic-io` drive. Also holds
  `PinAllocation.md` and the colour-sensor hardware (`ColourSensor/`, a VEML3328SL) that the
  `LED_SPECTRAL_READING` step type reads via testomatic-io's `chassis.colour_sensor`.
- **Register** (`/Users/jon/Dropbox/src/register`, Django app under `pyproj/`) — the
  central production/test database. Its `testing` app defines `TestSuite`/`TestStep`/
  `ManualCheck` models, staff-edited per PCB `Design`, and currently serves a Test Suite Package
  (a ZIP containing `test-suite-definition.json`) for download, in the format documented in
  `test-suite-package.md` (that file, and the sample fixture `aqs-hw41-test-suite-v1.zip`, both
  originate from Register's `docs/api/test-suite-package.md` and
  `testing.views.test_suite_download`/`_serialize_test_suite` — keep this repo's copy in sync if
  that format changes on the Register side). Register's `testing.TestStep.STEP_TYPE_CHOICES` is
  the authoritative list of step types; it currently has placeholder choice sets
  (`POWER_RAIL_CHOICES`, `IOMOD_CHOICES`) explicitly pending fuller integration with this project.

**The intended pipeline:** a Test Suite is authored/versioned in Register against a `Design` →
conveyed to this repo as a Test Suite Package (today: ZIP download containing
`test-suite-definition.json`; a future goal is this runner discovering and fetching a Test Suite
Definition directly from a Register API) → this repo parses it and executes each `TestStep` in
order → each step's hardware action (drive a rail, read an IOMOD pin, read the colour sensor,
etc.) is carried out via `testomatic-io`'s `Chassis`/`TestModule` API. The staged implementation
plan, including what's done vs. still pending real-hardware verification, lives in
`TEST_RUNNER_PLAN.md` — check it (and its phase checklist) before starting runner work.

## Package layout

- `testomatic/suite.py` — parses/validates a Test Suite Definition (JSON) into dataclasses
  (`load_suite(path)` → `TestSuiteFile`); `path` may be a Test Suite Package `.zip` (its wrapped
  `test-suite-definition.json` is located by filename suffix, since it sits inside a top-level
  folder named after the package) or a bare Test Suite Definition JSON file directly — see
  `test-suite-package.md` below for the format. For a `.zip`, `load_suite()` also extracts every
  file in the package alongside it (`path.parent/<top-level-folder>/...`) and returns that folder
  as `TestSuiteFile.package_dir` — the directory a step's own file references (e.g. an
  `UPLOAD_FIRMWARE_*` step's `firmware_file`/`images`) resolve relative to; for a bare JSON file,
  `package_dir` is just its own parent directory.
- `testomatic/steps/` — one executor module per `step_type` (or closely-related group of
  `step_type`s — `power.py` covers `CONTROL_POWER_RAIL`/`READ_RAIL_VOLTAGE`/`READ_RAIL_CURRENT`,
  `firmware.py` covers the 4 `UPLOAD_FIRMWARE_*` types): `delay.py`, `beep.py`, `power.py`,
  `iomod.py`, `python_step.py`, `operator_intervention.py`, `firmware.py`, `led_spectral.py`.
  Each executor is a plain
  `(config, context) -> StepResult` function registered against its `step_type` string in
  `registry.STEP_EXECUTORS` via `@register_step(...)` (`registry.py`) — dict-of-functions dispatch,
  not a class hierarchy, since (unlike `testomatic-io`'s IOMOD chip drivers) there's no runtime
  probing involved: the `step_type` is already known from the parsed JSON. `firmware.py`'s 4
  executors shell out to avrdude/esptool.py/openocd/STM32CubeProgrammer via `subprocess.Popen()`
  (read line-by-line rather than `subprocess.run()`, so output is available as the tool runs,
  not only after it exits — see `context.verbose` below), resolving firmware files from
  `context.package_dir` and each defaulting its own tool's executable to the bare name on
  `$PATH` unless `context.avrdude_path`/`esptool_path`/`openocd_path`/`stm32cubeprogrammer_path`
  overrides it (set via `TestRunner(...)`/`cli.py`'s `--*-path` options) — see
  `TEST_RUNNER_PLAN.md`'s "`UPLOAD_FIRMWARE_*`" section for the command-line mapping and what's
  still unverified on real hardware. `python_step.py`'s `PYTHON` executor similarly captures
  `exec()`'s stdout/stderr rather than letting it escape uncaptured. Both always capture their
  output into `StepResult.measured["output"]` (issue #1) — for a caller like testomatic-ui,
  getting the `RunReport` back in-process, this needs no separate API — and additionally stream
  it live to the console when `context.verbose` is set (see `base.py`'s `ExecutionContext` and
  `cli.py`'s `--verbose` flag below). `power.py`'s `READ_RAIL_VOLTAGE`/`READ_RAIL_CURRENT` and
  `iomod.py`'s `IOMOD_ANALOG_READ`/`IOMOD_DIGITAL_READ` and `led_spectral.py` also set `StepResult.measured["display"]`
  (testomatic-ui#13) — a short, pre-formatted value string (e.g. `"5.01V"`, `"2048"`) alongside
  the raw numeric/string value already in `measured`, for a caller like testomatic-ui's Test
  Docket to show next to a passing check without needing its own per-step-type formatting logic;
  a step type with nothing to measure just leaves it unset. `firmware.py` also defines
  `FIRMWARE_STEP_TYPES` (the 4 `UPLOAD_FIRMWARE_*` type strings, re-exported from
  `testomatic.steps`) specifically so a caller building a report/docket can pick those steps out
  of a `RunReport` as a special case — see testomatic-ui's `docket.py` (register#124), which
  imports it directly rather than re-duplicating the 4 strings.
- `testomatic/steps/iomod.py` also holds `READ_SENSED_VOLTAGE` (register#173): a signal read
  through a voltage divider (`r_upper_ohms` signal-to-pin, `r_lower_ohms` pin-to-ground) on an IOMOD
  analog input. It first checks `max_v × r_lower / (r_upper + r_lower)` against
  `chassis.iomod.get_adc_full_scale()` and fails with "Cannot measure up to …" without reading if
  the module cannot measure it. Register cannot check this, because it does not know the chip or
  the VDD. Then it reads with `analog_read(..., average=SENSED_VOLTAGE_SAMPLES)` (8, fixed, no config
  field), fails on `is_over_range()`, converts with `adc_code_to_voltage()`, and divides by the
  ratio. `measured` has `voltage` (the signal), `pin_voltage`, `adc_raw` and `display`. A
  testomatic-io without `get_adc_full_scale()` (before testomatic-io#9) gives a plain fail that
  names testomatic-io#9. Jon decided (2026-12-26): an unmeasurable range is a fail, not a new
  Error result, and the sample count is fixed. Not yet run on hardware.
- `testomatic/steps/base.py` — `ExecutionContext` (hardware handles, `package_dir`, the 4
  tool-path overrides above, and `verbose` — issue #1, asks `firmware.py`/`python_step.py` to
  stream their captured output live to the console as well as into `StepResult.measured`) and
  `StepResult`, shared by every executor.
- `testomatic/runner.py` — `TestRunner.run(suite)` copies `suite.package_dir` onto
  `self.context.package_dir`, then executes `test_steps` in order via the registry, stops and
  turns off all three power rails immediately if an `abort_on_fail` step fails (the one case where
  the runner touches rails on its own initiative — see `TEST_RUNNER_PLAN.md`), and returns a
  `RunReport`; `format_report()` renders it plus the suite's `manual_checks`. Each `StepOutcome`
  in `RunReport.outcomes` carries the full parsed `TestStep` (not just its result), so a caller
  inspecting a failed outcome already has `outcome.step.diagnostic_note`/`.diagnostic_images`
  (register#127) available with no separate lookup — this repo does nothing with those two
  fields itself beyond parsing them (see `suite.py` below); testomatic-ui's `test_suite_run`
  reads them straight off `RunReport.outcomes` to show an operator what to check when a step
  fails.
  **IOMOD VDD (testomatic-runner#5):** `TestRunner(..., iomod_vdd={"B": 5.0})` calls
  `chassis.iomod.set_vdd()` for each position at the start of every `run()`, before the first
  step. The Test Pin Carrier Board wiring sets each IOMOD's VDD, testomatic-io cannot read it, and
  at the 2x ADC range it limits what the module can measure (testomatic-io#9). `RunReport.iomod_vdd`
  records what was set; `RunReport.warnings` records a position with no module or with a chip that
  has no VDD setting (both `RuntimeError` in testomatic-io, `NotImplementedError` being a
  subclass), and a testomatic-io too old to have `set_vdd()`. Those warn and the run continues,
  because the driver's default (3.3V) is safe. A VDD the driver rejects (`ValueError`) is raised
  before any step runs. testomatic-ui gives the values from the fitted Test Module
  (testomatic-ui#22), and `cli.py` has `--iomod-vdd`.
  **IOMOD type check (2026-12-30):** `TestRunner(..., iomod_types={"B": "AD5593R"})` compares each
  expected type (from Register's Test Module Type, through testomatic-ui) with
  `chassis.iomod.detect_type()` at the start of every `run()`, before VDD is set.
  `RunReport.iomod_types` records what was found (`None`: no supported chip answered). A
  difference, a chip that is not found, an I2C fault and a testomatic-io with no `detect_type()`
  (0.3.0 and earlier) each give a warning, and the run continues. A Serial Wombat 8B or an
  MCP23S08 always gives "no supported IOMOD was found", because testomatic-io has no driver for
  them. `cli.py` has no option for this.
- `testomatic/cli.py` / `__main__.py` — `python -m testomatic run <suite.zip|suite.json>
  [--avrdude-path ...] [--esptool-path ...] [--openocd-path ...] [--stm32cubeprogrammer-path ...]
  [--verbose] [--iomod-vdd POSITION=VDD ...]` entry point; accepts either a Test Suite Package
  ZIP or a bare Test Suite Definition JSON file, since it just forwards its argument to
  `suite.load_suite()`, and forwards the 4 optional `--*-path` overrides, `--verbose` and
  `--iomod-vdd` (checked while parsing: positions A-H, VDD 3.3 or 5, no position twice) straight
  through to `TestRunner(...)`. `--verbose` (issue #1) streams a firmware/Python step's output live as it
  runs and includes it in `format_report()`'s final text; without it, that output is still
  captured (see `steps/` above) but only shown if a caller reads `StepResult.measured` itself.
  Only importable/runnable on real Raspberry Pi hardware (imports `testomatic_io` at call time)
  — confirmed working on a real chassis for `BEEP`/`READ_RAIL_VOLTAGE`; see `TEST_RUNNER_PLAN.md`
  for what's still unverified.
- `tests/conftest.py` — `FakeChassis`/`FakePower`/`FakeBeeper`/`FakeIomod`/`FakeColourSensor` doubles (as pytest
  fixtures `chassis`/`test_module`/`context`) standing in for real `testomatic-io` hardware, since
  step executors only ever duck-type against whatever `chassis` object they're given.
- `test-suite-package.md` — reference documentation (copied from the Register project) describing
  the Test Suite Package (ZIP) layout and the `test-suite-definition.json` format `suite.py`
  parses.
- `aqs-hw41-test-suite-v1.zip` — a real sample Test Suite Package in that format, used as a test
  fixture.
- `TEST_RUNNER_PLAN.md` — the staged implementation plan: what's done, what's stubbed pending
  design decisions, and the phase checklist. Keep it updated as phases land.

## Working here

```bash
pip install -e ".[dev]"
pytest
```
- To run a single test: `pytest tests/test_steps.py::test_beep_alternates_beep_and_silence`
- `testomatic-io` is on PyPI but lives in the `pi` extra (`pip install -e ".[pi]"`), not core
  dependencies: it pulls in `gpiod`, whose native extension only builds on Linux — a core
  dependency broke `pip install -e ".[dev]"` outright on macOS. Install the `pi` extra on the
  Raspberry Pi itself to actually run `cli.py`; see `TEST_RUNNER_PLAN.md` for detail.

### The Test Suite Definition format (`test-suite-package.md`)

This is the key contract for any test-runner code added here. A Test Suite Definition is one JSON
object with four top-level keys: `design`, `test_suite`, `test_steps` (array, execution order),
and `manual_checks` (array). Each `test_steps` entry has a fixed outer shape
(`order`, `step_type`, `name`, `abort_on_fail`, `config_schema_version`, `config`, plus the
optional `include_on_docket` and `diagnostic` — see below) with a `step_type`-specific `config`
payload. Known step types: `DELAY`, `UPLOAD_FIRMWARE_AVRDUDE`,
`UPLOAD_FIRMWARE_ESPTOOL`, `UPLOAD_FIRMWARE_OPENOCD`, `UPLOAD_FIRMWARE_STM32CUBEPROGRAMMER`,
`BEEP`, `READ_RAIL_VOLTAGE`, `READ_RAIL_CURRENT`, `READ_SENSED_VOLTAGE`, `CONTROL_POWER_RAIL`, `PYTHON`,
`IOMOD_ANALOG_READ`, `IOMOD_DIGITAL_READ`, `IOMOD_DIGITAL_WRITE`, `IOMOD_ANALOG_WRITE`,
`LED_SPECTRAL_READING`, `OPERATOR_INTERVENTION`. Optional `config` fields are omitted rather than
null when unset — a consumer must apply its own default, not expect `null`/empty.
`export_schema_version` versions the envelope shape; each step's `config_schema_version`
independently versions that step type's own config shape — don't conflate the two when adding
parsing logic. A step's optional `diagnostic` key (register#127 — `{'note': ..., 'images': [...]}`,
`images` filenames resolved relative to `package_dir` same as a firmware step's `firmware_file`)
carries operator-facing guidance for when that step fails; `suite.py`'s `TestStep` dataclass
parses it into `diagnostic_note`/`diagnostic_images` (both defaulting to "nothing to show" when
the key is absent), and — like `include_on_docket` — this is purely additive and doesn't bump
`export_schema_version`. Unlike a firmware step's files, diagnostic images sit under a per-step
`diagnostics/{step id}/` subfolder in the package rather than flat alongside
`test-suite-definition.json`.

## Hardware I/O reference

Raspberry Pi GPIO assignments on the Testomatic main board are documented in the `Testomatic`
repo's `PinAllocation.md` — relevant when writing control code here:

- I2C bus 0 (IO0/IO1, header pins 27/28): HAT EEPROM (0x50) on the Testomatic main board, and
  Test Module EEPROM (0x51)
- I2C bus 1 (IO2/IO3): general-purpose, for Test Module peripherals
- SPI: CE0/CE1 = IO8/IO7, MISO/MOSI/SCK = IO9/IO10/IO11
- IO18: tester reset (active low)
- IO20: external button / footswitch input (active low)
- IO23: piezo buzzer (active high)
- IO24/IO25: available on the tester breakout, usable as extra SPI CE lines
- 7 GPIO blocks of 8 pins each (IOMOD A–G) are exposed via I2C I/O-expander modules
  (AD5593R-based), each pin independently configurable as digital in/out or 12-bit ADC/DAC
