"""Command line (python -m bsm) and that the UI modules at least import."""

import sys

import pytest

import bsm.__main__ as cli
from bsm.config import load_accounts


def main(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["bsm", *args])
    cli.main()


@pytest.fixture
def calls(monkeypatch):
    """Replace the real runner: record (account, job) instead of touching a device."""
    seen = []
    monkeypatch.setattr(cli, "run", lambda account, job: seen.append((account.name, job)) or True)
    return seen


def test_needs_routine_or_run(monkeypatch, calls, capsys):
    with pytest.raises(SystemExit) as exit:
        main(monkeypatch, "--account", "all")
    assert exit.value.code == 2
    assert "one of --routine, --run, --daily or --login" in capsys.readouterr().err


def test_not_both(monkeypatch, calls):
    with pytest.raises(SystemExit):
        main(monkeypatch, "--account", "all", "--routine", "start_game", "--run", "go_home")


def test_unknown_routine_lists_known_ones(monkeypatch, calls, capsys):
    with pytest.raises(SystemExit):
        main(monkeypatch, "--account", "all", "--routine", "nope")
    assert "start_game" in capsys.readouterr().err


def test_unknown_action_lists_known_ones(monkeypatch, calls, capsys):
    with pytest.raises(SystemExit):
        main(monkeypatch, "--account", "all", "--run", "nope")
    err = capsys.readouterr().err
    assert "enter_game" in err and "whats_on_screen" in err


def test_unknown_account(monkeypatch, calls):
    with pytest.raises(SystemExit) as exit:
        main(monkeypatch, "--account", "nobody", "--run", "go_home")
    assert exit.value.code == 2


def test_routine_for_all_accounts(monkeypatch, calls):
    with pytest.raises(SystemExit) as exit:
        main(monkeypatch, "--account", "all", "--routine", "start_game")
    assert exit.value.code == 0
    assert [name for name, _ in calls] == [a.name for a in load_accounts()]


def test_action_for_one_account_any_case(monkeypatch, calls):
    name = load_accounts()[0].name
    with pytest.raises(SystemExit) as exit:
        main(monkeypatch, "--account", name.upper(), "--run", "enter_game")
    assert exit.value.code == 0
    assert [n for n, _ in calls] == [name]


def test_exit_code_1_when_something_fails(monkeypatch):
    monkeypatch.setattr(cli, "run", lambda account, job: False)
    with pytest.raises(SystemExit) as exit:
        main(monkeypatch, "--account", "all", "--run", "go_home")
    assert exit.value.code == 1


def test_ui_modules_import():
    pytest.importorskip("tkinter", reason="no Tk here; run on Windows to check the UI")
    pytest.importorskip("PIL.ImageTk")
    import bsm.recorder  # noqa: F401
    import bsm.ui  # noqa: F401
