"""The multi-instance panel's logic, without a window: presets, log routing, progress."""

import queue
import threading

import pytest

from bsm import daily
from bsm.config import Account
from bsm.daily import DONE, FAILED, RUNNING, SKIPPED, WAITING, load_plan

ui = pytest.importorskip("bsm.ui")


def test_presets_tick_their_flows_and_are_recognised(monkeypatch, tmp_path):
    plan = load_plan()
    assert list(plan.presets) == ["Quick Check-In", "Full Check-In"]
    quick = plan.preset_choices("Quick Check-In")
    assert quick["inn"] and quick["banquet"] and not quick["union_hall"] and not quick["mails"]
    full = plan.preset_choices("Full Check-In")
    assert full["union_hall"] and full["mails"] and not any(full[f] for f in plan.opt_in)
    assert plan.preset_of(quick) == "Quick Check-In"
    assert plan.preset_of({**quick, "mails": True}) == ""  # Quick + Mails = custom
    # an instance with no ticks saved yet starts on the first preset
    monkeypatch.setattr(daily, "CHOICES_FILE", tmp_path / "ticks.json")
    assert daily.load_choices("New", plan) == quick


def test_log_lines_go_to_the_instance_that_printed_them():
    events: queue.Queue = queue.Queue()
    owners: dict[int, str] = {}
    w = ui.QueueWriter(events, None, owners)

    def worker():
        owners[threading.get_ident()] = "Beta"
        w.write("no prefix from Beta's worker")
        w.write("\n")

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    w.write("01:02:03 [Gamma] Found inn/serve (1.00)\n01:02:04 [Alpha] Home\n")
    got = [events.get_nowait()[1] for _ in range(events.qsize())]
    assert got == [("Beta", "no prefix from Beta's worker\n"), ("Gamma", "01:02:03 [Gamma] Found inn/serve (1.00)\n"),
                   ("Alpha", "01:02:04 [Alpha] Home\n")]


def test_progress_counts_the_ticked_flows_only():
    inst = ui.Instance(Account("Beta", "Pie64_1", "127.0.0.1:5565"), None)
    inst.status = {"start": DONE, "guild": FAILED, "inn": RUNNING, "mails": SKIPPED, "tasks": WAITING}
    assert inst.queue() == ["start", "guild", "inn", "tasks"]
    assert inst.progress() == (2, 4, "inn")
