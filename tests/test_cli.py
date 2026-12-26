"""Tests for cli.py's argument handling (testomatic-runner#5: --iomod-vdd).

_run() imports testomatic_io, which only imports on real hardware, so these tests replace it
and check what main() would pass to it.
"""

from __future__ import annotations

import pytest

from testomatic import cli


@pytest.fixture
def run_calls(monkeypatch):
    calls = []

    def fake_run(suite_path, **kwargs):
        calls.append((suite_path, kwargs))
        return 0

    monkeypatch.setattr(cli, "_run", fake_run)
    return calls


def test_iomod_vdd_values_reach_the_runner(run_calls):
    assert cli.main(["run", "suite.zip", "--iomod-vdd", "B=5", "--iomod-vdd", "f=3.3"]) == 0

    (suite_path, kwargs), = run_calls
    assert suite_path == "suite.zip"
    assert kwargs["iomod_vdd"] == {"B": 5.0, "F": 3.3}


def test_no_iomod_vdd_gives_an_empty_dict(run_calls):
    cli.main(["run", "suite.zip"])

    (_suite_path, kwargs), = run_calls
    assert kwargs["iomod_vdd"] == {}


def test_position_h_is_accepted_for_future_chassis(run_calls):
    cli.main(["run", "suite.zip", "--iomod-vdd", "H=3.3"])

    (_suite_path, kwargs), = run_calls
    assert kwargs["iomod_vdd"] == {"H": 3.3}


@pytest.mark.parametrize("value", ["B=12", "B=3", "B=", "B=five", "I=5", "AB=5", "B", "=5"])
def test_incorrect_iomod_vdd_values_stop_with_a_usage_error(run_calls, value):
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["run", "suite.zip", "--iomod-vdd", value])

    assert exc_info.value.code == 2
    assert run_calls == []


def test_a_position_given_twice_stops_with_a_usage_error(run_calls):
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["run", "suite.zip", "--iomod-vdd", "B=5", "--iomod-vdd", "B=3.3"])

    assert exc_info.value.code == 2
    assert run_calls == []
