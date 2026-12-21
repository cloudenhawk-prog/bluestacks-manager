import json
import os
import queue
import re
import sys
import threading
import time
from datetime import datetime
import tkinter as tk
from collections.abc import Callable
from tkinter import font, messagebox, simpledialog, ttk
from pathlib import Path

from . import login, secrets, vision
from .actions import Action, load_actions
from .config import FAILURES, ROOT, Account, load_accounts, load_settings, read_toml, to_name
from .daily import (DONE, FAILED, NOT_RUN, RUNNING, RUNS, SKIPPED, WAITING, Plan, load_choices, load_plan,
                    run_daily, save_choices)
from .device import Device
from .recorder import Recorder
from .routines import Routine, load_routines, run, run_routine, save_routine
from .session import Session
from .steps import TOOLS, label

STATE_FILE = ROOT / ".bsm-ui.json"  # last picked instance; gitignored
STATUS_EVERY = 5000  # ms between instance status checks

# Log line -> tag (first match wins).
LOG_TAGS = [("FAILED", "bad"), ("ERROR", "bad"), ("Action failed", "bad"), ("Rebooting", "bad"),
            ("] Done", "good"), ("  OK  ", "good"), ("  FAIL", "bad"), ("] ==", "head"), ("] --", "head"),
            ("not visible, skipped", "muted"), ("  sleep", "muted")]


def load_ui_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_ui_state(**values) -> None:
    try:
        STATE_FILE.write_text(json.dumps({**load_ui_state(), **values}))
    except OSError:
        pass

Job = Callable[[Session], object]



def stats_line(account: str) -> str:
    """' · Lv 24 · 62.35K gems · goblets 34/4 (Dec 20 23:22)' from stats/<account>.json, or ''."""
    from bsm import stats
    data = stats.load(account)
    if not data:
        return ""
    parts = []
    if "level" in data:
        parts.append(f"Lv {data['level']['value']}")
    if "gems" in data:
        parts.append(f"{data['gems']['text']} gems")
    if "goblets_premium" in data or "goblets_deluxe" in data:
        purple = data.get("goblets_premium", {}).get("value", "?")
        gold = data.get("goblets_deluxe", {}).get("value", "?")
        parts.append(f"goblets {purple} purple / {gold} gold")
    newest = max(v["at"] for v in data.values())
    when = datetime.fromisoformat(newest).strftime("%b %d %H:%M")
    return " · " + " · ".join(parts) + f"  ({when})"

class RoutineDialog(tk.Toplevel):
    """Put actions in order and save them as config/routines/<name>.toml.
    Picking an existing routine's name loads it for editing."""

    def __init__(self, parent: tk.Misc, actions: dict[str, Action], routines: dict[str, Routine]):
        super().__init__(parent)
        self.title("Routine")
        self.transient(parent)
        self.actions = actions
        self.routines = routines
        self.result: str | None = None
        self.chosen: list[str] = ["launch"]

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Name (e.g. Minimal Check-in). Pick an existing one to edit it:").grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        self.title_var = tk.StringVar()
        combo = ttk.Combobox(frame, textvariable=self.title_var, values=[r.label for r in routines.values()])
        combo.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(4, 10))
        combo.bind("<<ComboboxSelected>>", lambda _: self.load_existing())
        combo.focus_set()

        ttk.Label(frame, text="Actions").grid(row=2, column=0, sticky="w")
        ttk.Label(frame, text="In this routine, in order").grid(row=2, column=2, sticky="w")
        self.available = tk.Listbox(frame, height=14, width=30, exportselection=False)
        self.available.grid(row=3, column=0, sticky="nsew")
        for a in actions.values():
            self.available.insert("end", f"{a.label}  ({a.name})" + ("  [built-in]" if a.builtin else ""))
        self.available.bind("<Double-Button-1>", lambda _: self.add())

        middle = ttk.Frame(frame, padding=8)
        middle.grid(row=3, column=1)
        for text, command in [("Add →", self.add), ("← Remove", self.remove), ("Up", lambda: self.move(-1)),
                              ("Down", lambda: self.move(1))]:
            ttk.Button(middle, text=text, command=command).pack(fill="x", pady=2)

        self.selected = tk.Listbox(frame, height=14, width=30, exportselection=False)
        self.selected.grid(row=3, column=2, sticky="nsew")
        self.selected.bind("<Double-Button-1>", lambda _: self.remove())

        buttons = ttk.Frame(frame)
        buttons.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        ttk.Button(buttons, text="Save", command=self.save).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=8)
        self.bind("<Escape>", lambda _: self.destroy())
        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(2, weight=1)
        frame.rowconfigure(3, weight=1)
        self.refresh()
        self.grab_set()
        self.wait_window()

    def load_existing(self) -> None:
        routine = next((r for r in self.routines.values() if r.label == self.title_var.get()), None)
        if routine:
            self.chosen = list(routine.actions)
            self.refresh()

    def refresh(self, select: int | None = None) -> None:
        self.selected.delete(0, "end")
        for i, name in enumerate(self.chosen, start=1):
            self.selected.insert("end", f"{i}. {self.actions[name].label}")
        if select is not None:
            self.selected.selection_set(select)

    def add(self) -> None:
        for i in self.available.curselection():
            self.chosen.append(list(self.actions)[i])
        self.refresh(len(self.chosen) - 1)

    def remove(self) -> None:
        for i in reversed(self.selected.curselection()):
            del self.chosen[i]
        self.refresh()

    def move(self, offset: int) -> None:
        picked = self.selected.curselection()
        if not picked:
            return
        i, j = picked[0], picked[0] + offset
        if 0 <= j < len(self.chosen):
            self.chosen[i], self.chosen[j] = self.chosen[j], self.chosen[i]
            self.refresh(j)

    def save(self) -> None:
        title = self.title_var.get().strip()
        name = to_name(title)
        if not name:
            messagebox.showerror("Name", "Give the routine a name.", parent=self)
            return
        if not self.chosen:
            messagebox.showerror("Empty", "Add at least one action.", parent=self)
            return
        existing = next((r for r in self.routines.values() if r.label == title), None)
        if name in self.routines and not existing and not messagebox.askyesno(
            "Replace?", f"Routine '{name}' exists. Replace it?", parent=self
        ):
            return
        print(f"Saved routine: {save_routine(name, title, self.chosen)}")
        self.result = name
        self.destroy()


class StrictnessDialog(tk.Toplevel):
    """Set how closely one image has to match (images/<id>/match.toml)."""

    def __init__(self, parent: tk.Misc):
        super().__init__(parent)
        self.title("Match strictness")
        self.transient(parent)
        settings = load_settings()
        self.defaults = {"threshold": settings.threshold, "color_tolerance": settings.color_tolerance}

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(
            frame,
            justify="left",
            wraplength=440,
            text="Empty = use the default from settings.toml. Run What's on screen while the template "
            "is visible: set the threshold a little below the confidence it gets there, and the color "
            "tolerance a little above its color diff.",
        ).grid(row=0, column=0, columnspan=3, sticky="w")

        ttk.Label(frame, text="Template").grid(row=1, column=0, sticky="w", pady=(10, 0))
        self.id = tk.StringVar()
        combo = ttk.Combobox(frame, textvariable=self.id, values=vision.all_ids(), state="readonly", width=32)
        combo.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(10, 0))
        combo.bind("<<ComboboxSelected>>", lambda _: self.load())

        self.vars = {}
        for row, (key, text) in enumerate(
            [("threshold", "Threshold (0-1, higher = stricter)"), ("color_tolerance", "Color tolerance (0-255)")],
            start=2,
        ):
            ttk.Label(frame, text=text).grid(row=row, column=0, sticky="w", pady=4)
            self.vars[key] = tk.StringVar()
            ttk.Entry(frame, textvariable=self.vars[key], width=8).grid(row=row, column=1, sticky="w")
            ttk.Label(frame, text=f"default {self.defaults[key]:g}", foreground="gray").grid(
                row=row, column=2, sticky="w"
            )

        buttons = ttk.Frame(frame)
        buttons.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        ttk.Button(buttons, text="Save", command=self.save).pack(side="right")
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="right", padx=8)
        self.bind("<Escape>", lambda _: self.destroy())
        self.grab_set()
        self.wait_window()

    def load(self) -> None:
        own = vision.match_settings(self.id.get())
        for key, var in self.vars.items():
            var.set(f"{own[key]:g}" if key in own else "")

    def save(self) -> None:
        template_id = self.id.get()
        if not template_id:
            return
        values: dict[str, float | None] = {}
        try:
            for key, var in self.vars.items():
                text = var.get().strip()
                values[key] = float(text) if text else None
        except ValueError:
            messagebox.showerror("Invalid", "Use numbers, or leave empty for the default.", parent=self)
            return
        if values["threshold"] is not None and not 0 < values["threshold"] <= 1:
            messagebox.showerror("Invalid", "Threshold must be between 0 and 1.", parent=self)
            return
        vision.save_match_settings(template_id, values)
        shown = ", ".join(f"{k} {v:g}" for k, v in values.items() if v is not None) or "defaults"
        print(f"{template_id}: {shown}")


# -- look -----------------------------------------------------------------------

BG, PANEL, CARD, LINE = "#14161b", "#1b1e25", "#232731", "#2e3340"
TEXT, MUTED, ACCENT, ACCENT_HI = "#e7e9ee", "#8a93a3", "#4f8cff", "#6ea0ff"
GOOD, BAD, WARN = "#3ecf8e", "#ff6b6b", "#f5a524"

ICON = {WAITING: ("○", MUTED), RUNNING: ("●", ACCENT), DONE: ("✓", GOOD), FAILED: ("✗", BAD),
        SKIPPED: ("–", LINE), NOT_RUN: ("·", MUTED)}


def apply_theme(root: tk.Tk) -> dict[str, font.Font]:
    base = font.nametofont("TkDefaultFont")
    base.configure(family="Segoe UI", size=10)
    fonts = {
        "title": font.Font(family="Segoe UI Semibold", size=15),
        "head": font.Font(family="Segoe UI Semibold", size=11),
        "group": font.Font(family="Segoe UI Semibold", size=9),
        "big": font.Font(family="Segoe UI Semibold", size=12),
        "icon": font.Font(family="Segoe UI Symbol", size=11),
        "mono": font.Font(family="Cascadia Mono", size=9),
    }
    root.configure(bg=BG)
    root.option_add("*Background", PANEL)
    root.option_add("*Foreground", TEXT)
    root.option_add("*selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.background", CARD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*Menu.background", CARD)
    root.option_add("*Menu.foreground", TEXT)
    root.option_add("*Menu.activeBackground", ACCENT)
    root.option_add("*Menu.relief", "flat")

    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=PANEL, foreground=TEXT, fieldbackground=CARD, bordercolor=LINE,
                 lightcolor=PANEL, darkcolor=PANEL, troughcolor=BG, focuscolor=ACCENT, insertcolor=TEXT)
    st.configure("TFrame", background=PANEL)
    st.configure("Bg.TFrame", background=BG)
    st.configure("Card.TFrame", background=CARD)
    st.configure("TLabel", background=PANEL, foreground=TEXT)
    st.configure("Bg.TLabel", background=BG)
    st.configure("Title.TLabel", background=BG, font=fonts["title"])
    st.configure("Muted.TLabel", background=PANEL, foreground=MUTED)
    st.configure("BgMuted.TLabel", background=BG, foreground=MUTED)
    st.configure("Head.TLabel", background=PANEL, font=fonts["head"])
    st.configure("Group.TLabel", background=PANEL, foreground=MUTED, font=fonts["group"])
    st.configure("Warn.TLabel", background=PANEL, foreground=WARN)
    st.configure("TLabelframe", background=PANEL, bordercolor=LINE)
    st.configure("TLabelframe.Label", background=PANEL, foreground=MUTED)
    st.configure("TButton", background=CARD, foreground=TEXT, bordercolor=LINE, padding=(12, 6), relief="flat")
    st.map("TButton", background=[("disabled", PANEL), ("active", LINE)], foreground=[("disabled", MUTED)])
    st.configure("Accent.TButton", background=ACCENT, foreground="white", bordercolor=ACCENT, font=fonts["big"],
                 padding=(18, 10))
    st.map("Accent.TButton", background=[("disabled", LINE), ("active", ACCENT_HI)],
           foreground=[("disabled", MUTED)])
    st.configure("Small.TButton", padding=(8, 2))
    st.configure("Card.Horizontal.TProgressbar", background=ACCENT, troughcolor=BG, bordercolor=CARD,
                 lightcolor=ACCENT, darkcolor=ACCENT, thickness=6)
    st.configure("Danger.TButton", background=CARD, foreground=BAD)
    st.map("Danger.TButton", background=[("disabled", PANEL), ("active", LINE)], foreground=[("disabled", MUTED)])
    st.configure("TMenubutton", background=CARD, foreground=TEXT, bordercolor=LINE, padding=(12, 6), arrowcolor=TEXT)
    st.map("TMenubutton", background=[("active", LINE)])
    st.configure("TCombobox", fieldbackground=CARD, background=CARD, foreground=TEXT, arrowcolor=TEXT,
                 bordercolor=LINE, padding=4)
    st.map("TCombobox", fieldbackground=[("readonly", CARD)], foreground=[("readonly", TEXT)],
           selectbackground=[("readonly", CARD)], selectforeground=[("readonly", TEXT)])
    st.configure("TCheckbutton", background=PANEL, foreground=TEXT, indicatorbackground=CARD,
                 indicatorforeground="white", indicatorrelief="flat", indicatormargin=(0, 0, 8, 0))
    st.map("TCheckbutton", background=[("active", PANEL)],
           indicatorbackground=[("disabled", PANEL), ("selected", ACCENT), ("active", LINE)],
           foreground=[("disabled", MUTED)])
    st.configure("TEntry", fieldbackground=CARD, foreground=TEXT, bordercolor=LINE)
    st.configure("Vertical.TScrollbar", background=CARD, troughcolor=BG, bordercolor=BG, arrowcolor=MUTED,
                 lightcolor=CARD, darkcolor=CARD, gripcount=0, arrowsize=12)
    st.map("Vertical.TScrollbar", background=[("active", LINE)], lightcolor=[("active", LINE)],
           darkcolor=[("active", LINE)])
    return fonts


# -- panel ----------------------------------------------------------------------

LOG_LINES = 4000  # per instance, kept for when it's selected again
LINE_START = re.compile(r"^\d\d:\d\d:\d\d \[([^\]]+)\] ")


def shown_accounts() -> list[Account]:
    """The instances in [panel] instances (settings.toml), in that order; empty: all."""
    accounts = load_accounts()
    wanted = read_toml("settings.toml").get("panel", {}).get("instances", [])
    if not wanted:
        return accounts
    by_name = {a.name.casefold(): a for a in accounts}
    return [by_name[n.casefold()] for n in wanted if n.casefold() in by_name] or accounts


def duration(seconds: float) -> str:
    return f"{seconds // 60:.0f}:{seconds % 60:02.0f}"


class Instance:
    """One BlueStacks instance in the panel: what runs on it, its check-in progress and log."""

    def __init__(self, account: Account, plan: Plan | None):
        self.account = account
        self.name = account.name
        self.cancel = threading.Event()
        self.job = ""  # what runs now; "" = idle
        self.started = 0.0
        self.took = 0.0  # length of the last job
        self.stopping = False
        self.daily = False  # the job is a check-in
        self.choices = load_choices(self.name, plan) if plan else {}
        self.status: dict[str, str] = {}  # flow -> check-in state of the current / last run
        self.since: dict[str, float] = {}  # flow -> when it started
        self.seconds: dict[str, float] = {}  # flow -> how long it took
        self.log: list[tuple[str, str | tuple]] = []
        self.lights: dict[str, bool] = {}
        self.last_run: Path | None = None
        self.result = ""  # one line about the last job

    @property
    def busy(self) -> bool:
        return bool(self.job)

    def online(self) -> str:
        if not self.lights:
            return "checking…"
        if self.lights.get("Game"):
            return "game running"
        if self.lights.get("Android"):
            return "online, game closed"
        if self.lights.get("BlueStacks"):
            return "starting"
        return "offline"

    def queue(self) -> list[str]:
        """The ticked flows in run order (the check-in's queue), Start first."""
        return [f for f in self.status if self.status[f] != SKIPPED]

    def progress(self) -> tuple[int, int, str]:
        """(finished, total, the flow running now) of the current / last check-in."""
        queue = self.queue()
        finished = sum(self.status[f] in (DONE, FAILED) for f in queue)
        running = next((f for f in queue if self.status[f] == RUNNING), "")
        return finished, len(queue), running


class QueueWriter:
    """print() from any thread -> whole lines into the UI queue, tagged with the instance whose
    worker printed them (or whose name starts the line)."""

    def __init__(self, events: queue.Queue, original, owners: dict[int, str]):
        self.events = events
        self.original = original
        self.owners = owners  # thread id -> instance name
        self.partial: dict[int, str] = {}

    def write(self, text: str) -> None:
        if self.original:
            self.original.write(text)
        me = threading.get_ident()
        text = self.partial.pop(me, "") + text
        *lines, rest = text.split("\n")
        if rest:
            self.partial[me] = rest
        for line in lines:
            m = LINE_START.match(line)
            owner = m.group(1) if m else self.owners.get(me, "")
            self.events.put(("log", (owner, line + "\n")))

    def flush(self) -> None:
        if self.original:
            self.original.flush()


class App(tk.Tk):
    """Every instance at once: a card each (online?, account, check-in progress, Run / Abort),
    and for the picked one its account switch, check-in checklist (preset + ticks, the queue
    with live status) and log. Each instance runs on its own worker; any number at once."""

    def __init__(self):
        super().__init__()
        self.title("BlueStacks Manager")
        self.geometry("1480x880")
        self.minsize(1180, 680)
        self.fonts = apply_theme(self)
        self.events: queue.Queue = queue.Queue()
        self.owners: dict[int, str] = {}
        sys.stdout = QueueWriter(self.events, sys.stdout, self.owners)

        accounts = shown_accounts()
        if not accounts:
            messagebox.showerror(
                "No instances",
                "No BlueStacks instances found. Check [bluestacks] conf in config/settings.toml, "
                "or list them in config/accounts.json.",
            )
            self.destroy()
            return
        try:
            self.plan: Plan | None = load_plan()
            self.actions = load_actions()
            self.plan_error = ""
        except ValueError as error:
            self.plan, self.actions, self.plan_error = None, {}, str(error)
        self.instances = {a.name: Instance(a, self.plan) for a in accounts}
        last = load_ui_state().get("account")
        self.selected = last if last in self.instances else next(iter(self.instances))
        self.cards: dict[str, dict] = {}
        self.rows: dict[str, dict] = {}
        self.probing = False

        self.build_header()
        body = ttk.Frame(self, style="Bg.TFrame", padding=(16, 0, 16, 16))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, minsize=330)
        body.columnconfigure(1, minsize=420)
        body.columnconfigure(2, weight=1)
        body.rowconfigure(0, weight=1)
        self.cards_box = ttk.Frame(body, style="Bg.TFrame")
        self.cards_box.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        self.daily_card = ttk.Frame(body, padding=16)
        self.daily_card.grid(row=0, column=1, sticky="nsew", padx=(0, 14))
        right = ttk.Frame(body, padding=16)
        right.grid(row=0, column=2, sticky="nsew")
        for inst in self.instances.values():
            self.build_card(inst)
        self.build_daily()
        self.build_right(right)
        self.select(self.selected)

        self.after(150, self.poll)
        self.after(300, self.check_status)

    # -- header ----------------------------------------------------------------

    def build_header(self) -> None:
        head = ttk.Frame(self, style="Bg.TFrame", padding=(16, 14))
        head.pack(fill="x")
        ttk.Label(head, text="BlueStacks Manager", style="Title.TLabel").pack(side="left")

        tools = ttk.Menubutton(head, text="Tools")
        menu = tk.Menu(tools, tearoff=False)
        menu.add_command(label="Record action...", command=self.record)
        menu.add_command(label="Routine editor...", command=self.edit_routine)
        menu.add_command(label="Match strictness...", command=lambda: StrictnessDialog(self))
        menu.add_separator()
        for name, fn in TOOLS.items():
            menu.add_command(label=label(name), command=lambda n=name, fn=fn: self.start(self.current(), label(n), fn))
        menu.add_separator()
        menu.add_command(label="Open runs folder", command=lambda: open_folder(RUNS))
        menu.add_command(label="Open failures folder", command=lambda: open_folder(FAILURES))
        tools["menu"] = menu
        tools.pack(side="right")
        ttk.Button(head, text="■  Abort all", style="Danger.TButton", command=self.abort_all).pack(
            side="right", padx=(0, 12))
        ttk.Button(head, text="▶  Check-In on all idle", command=self.daily_all).pack(side="right", padx=(0, 8))

    # -- instance cards --------------------------------------------------------

    def build_card(self, inst: Instance) -> None:
        card = tk.Frame(self.cards_box, bg=CARD, highlightthickness=2, highlightbackground=CARD, padx=12, pady=10,
                        cursor="hand2")
        card.pack(fill="x", pady=(0, 10))
        top = tk.Frame(card, bg=CARD)
        top.pack(fill="x")
        dot = tk.Label(top, text="●", fg=LINE, bg=CARD, font=self.fonts["icon"])
        dot.pack(side="left")
        tk.Label(top, text=inst.name, bg=CARD, fg=TEXT, font=self.fonts["big"]).pack(side="left", padx=(4, 0))
        state = tk.Label(top, text="checking…", bg=CARD, fg=MUTED)
        state.pack(side="right")
        account = tk.Label(card, bg=CARD, fg=TEXT, anchor="w", justify="left")
        account.pack(fill="x", pady=(6, 0))
        job = tk.Label(card, bg=CARD, fg=MUTED, anchor="w", justify="left", wraplength=290)
        job.pack(fill="x", pady=(2, 4))
        bar = ttk.Progressbar(card, style="Card.Horizontal.TProgressbar", maximum=1, value=0)
        buttons = tk.Frame(card, bg=CARD)
        buttons.pack(fill="x", pady=(4, 0))
        run = ttk.Button(buttons, text="▶  Check-In", style="Small.TButton", command=lambda: self.start_daily(inst))
        run.pack(side="left")
        abort = ttk.Button(buttons, text="■  Abort", style="Danger.TButton", command=lambda: self.abort(inst))
        abort.pack(side="right")
        for widget in (card, top, dot, state, account, job):
            widget.bind("<Button-1>", lambda _, n=inst.name: self.select(n))
        self.cards[inst.name] = {"frame": card, "dot": dot, "state": state, "account": account, "job": job,
                                 "bar": bar, "run": run, "abort": abort}
        self.refresh_card(inst)

    def refresh_card(self, inst: Instance) -> None:
        c = self.cards[inst.name]
        c["frame"].configure(highlightbackground=ACCENT if inst.name == self.selected else CARD)
        online = inst.online()
        color = GOOD if inst.lights.get("Game") else WARN if inst.lights.get("BlueStacks") else (
            BAD if inst.lights else LINE)
        c["dot"].configure(fg=ACCENT if inst.busy else color)
        if inst.busy:
            c["state"].configure(text="stopping…" if inst.stopping else "running", fg=ACCENT)
        else:
            c["state"].configure(text=online, fg=MUTED)
        c["account"].configure(text=account_line(inst.name))
        finished, total, running = inst.progress()
        if inst.busy:
            took = duration(time.monotonic() - inst.started)
            if inst.daily and total:
                now = f" · {self.flow_label(running)} {duration(time.monotonic() - inst.since.get(running, 0))}" \
                    if running else ""
                text = f"{inst.job}: {finished}/{total}{now} · {took}"
            else:
                text = f"{inst.job} · {took}"
            c["job"].configure(text=text, fg=ACCENT_HI)
        else:
            c["job"].configure(text=inst.result or "Idle", fg=MUTED)
        if inst.daily and total:  # a check-in running or just finished: its progress
            c["bar"].configure(maximum=total, value=finished)
            if not c["bar"].winfo_ismapped():
                c["bar"].pack(fill="x", pady=(0, 4), before=c["run"].master)
        elif c["bar"].winfo_ismapped():
            c["bar"].pack_forget()
        c["run"].state(["disabled"] if inst.busy or not self.plan else ["!disabled"])
        c["abort"].state(["!disabled"] if inst.busy and not inst.stopping else ["disabled"])

    def flow_label(self, flow: str) -> str:
        return "Start" if flow == "start" else self.actions[flow].label if flow in self.actions else flow

    def current(self) -> Instance:
        return self.instances[self.selected]

    def select(self, name: str) -> None:
        self.selected = name
        save_ui_state(account=name)
        for inst in self.instances.values():
            self.refresh_card(inst)
        inst = self.current()
        self.detail_title.configure(text=inst.name)
        self.detail_info.configure(text=f"{inst.account.instance} · {inst.account.device}")
        self.show_lights(inst)
        self.fill_logins()
        self.show_checklist(inst)
        self.show_log(inst)
        self.refresh_controls()

    # -- check-in checklist (the picked instance) ------------------------------

    def build_daily(self) -> None:
        card = self.daily_card
        if not self.plan:
            ttk.Label(card, text=f"Config error: {self.plan_error}", foreground=BAD, wraplength=380).pack(anchor="w")
            return
        top = ttk.Frame(card)
        top.pack(fill="x")
        ttk.Label(top, text=self.plan.label, style="Head.TLabel").pack(side="left")
        self.daily_summary = ttk.Label(top, style="Muted.TLabel")
        self.daily_summary.pack(side="right")

        pick = ttk.Frame(card)
        pick.pack(fill="x", pady=(12, 8))
        ttk.Label(pick, text="Preset").pack(side="left")
        self.preset_var = tk.StringVar()
        self.preset_combo = ttk.Combobox(pick, textvariable=self.preset_var, state="readonly", width=18,
                                         values=[*self.plan.presets, "Custom"])
        self.preset_combo.pack(side="left", padx=(8, 0))
        self.preset_combo.bind("<<ComboboxSelected>>", lambda _: self.preset_picked())
        self.open_run = ttk.Button(pick, text="Last run folder", style="Small.TButton",
                                   command=lambda: open_folder(self.current().last_run or RUNS))
        self.open_run.pack(side="right")

        run = ttk.Frame(card)
        run.pack(fill="x", pady=(0, 10))
        self.run_daily_button = ttk.Button(run, text="▶  Run Check-In", style="Accent.TButton",
                                           command=lambda: self.start_daily(self.current()))
        self.run_daily_button.pack(side="left", fill="x", expand=True)
        self.abort_button = ttk.Button(run, text="■  Abort", style="Danger.TButton",
                                       command=lambda: self.abort(self.current()))
        self.abort_button.pack(side="left", padx=(8, 0), ipady=4)

        holder = ttk.Frame(card)
        holder.pack(fill="both", expand=True)
        canvas = tk.Canvas(holder, bg=PANEL, highlightthickness=0, bd=0)
        bar = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        wheel = lambda e: canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")  # noqa: E731
        canvas.bind("<Enter>", lambda _: canvas.bind_all("<MouseWheel>", wheel))
        canvas.bind("<Leave>", lambda _: canvas.unbind_all("<MouseWheel>"))
        self.add_group(inner, "Start", [("start", "Start game · enter · close popups", None)])
        for group, flows in self.plan.groups:
            self.add_group(inner, group, [(f, self.actions[f].label, f) for f in flows])

    def add_group(self, parent: ttk.Frame, title: str, flows: list[tuple[str, str, str | None]]) -> None:
        ttk.Label(parent, text=title.upper(), style="Group.TLabel").pack(anchor="w", pady=(12, 2))
        for key, text, flow in flows:
            row = ttk.Frame(parent)
            row.pack(fill="x", pady=1)
            icon = tk.Label(row, text=ICON[WAITING][0], fg=ICON[WAITING][1], bg=PANEL, font=self.fonts["icon"],
                            width=2)
            icon.pack(side="left")
            check = None
            if flow is None:  # Start: always runs
                ttk.Label(row, text=text).pack(side="left", padx=(4, 0))
                var = None
            else:
                var = tk.BooleanVar()
                check = ttk.Checkbutton(row, text=text, variable=var, command=self.ticks_changed)
                check.pack(side="left")
                note = self.plan.note(flow)
                if note:
                    opt = flow in self.plan.opt_in
                    ttk.Label(row, text=("⚠ " if opt else "") + note,
                              style="Warn.TLabel" if opt else "Muted.TLabel").pack(side="left", padx=(8, 0))
            took = ttk.Label(row, style="Muted.TLabel")
            took.pack(side="right")
            self.rows[key] = {"icon": icon, "var": var, "check": check, "took": took}

    def show_checklist(self, inst: Instance) -> None:
        if not self.plan:
            return
        for flow, row in self.rows.items():
            if row["var"] is not None:
                row["var"].set(inst.choices.get(flow, False))
            self.show_flow(inst, flow)
        self.preset_var.set(self.plan.preset_of(inst.choices) or "Custom")
        self.refresh_summary()

    def show_flow(self, inst: Instance, flow: str) -> None:
        row = self.rows.get(flow)
        if not row:
            return
        status = inst.status.get(flow)
        if status is None:  # no run yet: show the ticks as the queue to come
            status = WAITING if flow == "start" or inst.choices.get(flow) else SKIPPED
        text, color = ICON[status]
        row["icon"].configure(text=text, fg=color)
        if status == RUNNING:
            row["took"].configure(text=duration(time.monotonic() - inst.since.get(flow, time.monotonic())),
                                  foreground=ACCENT_HI)
        elif flow in inst.seconds and status in (DONE, FAILED):
            row["took"].configure(text=("failed · " if status == FAILED else "") + duration(inst.seconds[flow]),
                                  foreground=BAD if status == FAILED else MUTED)
        else:
            row["took"].configure(text="")

    def ticks_changed(self) -> None:
        inst = self.current()
        inst.choices = {f: bool(r["var"].get()) for f, r in self.rows.items() if r["var"] is not None}
        save_choices(inst.name, inst.choices)
        if not inst.busy:
            inst.status.clear()
            inst.seconds.clear()
            inst.result = ""
        self.show_checklist(inst)
        self.refresh_card(inst)

    def preset_picked(self) -> None:
        name = self.preset_var.get()
        if name in self.plan.presets:
            for flow, on in self.plan.preset_choices(name).items():
                self.rows[flow]["var"].set(on)
            self.ticks_changed()
        else:  # Custom: keep the ticks
            self.preset_var.set(self.plan.preset_of(self.current().choices) or "Custom")

    def refresh_summary(self) -> None:
        inst = self.current()
        on = sum(inst.choices.values())
        finished, total, _ = inst.progress()
        if inst.status:
            failed = sum(s == FAILED for s in inst.status.values())
            self.daily_summary.configure(
                text=f"{finished} of {total} finished" + (f" · {failed} failed" if failed else ""))
        else:
            self.daily_summary.configure(text=f"{on} of {len(inst.choices)} flows ticked")

    # -- right: account, run one, log ------------------------------------------

    def build_right(self, right: ttk.Frame) -> None:
        top = ttk.Frame(right)
        top.pack(fill="x")
        self.detail_title = ttk.Label(top, style="Head.TLabel")
        self.detail_title.pack(side="left")
        self.detail_info = ttk.Label(top, style="Muted.TLabel")
        self.detail_info.pack(side="left", padx=(10, 0))
        self.lights: dict[str, tk.Label] = {}
        for key in ("Game", "Android", "ADB", "BlueStacks"):
            ttk.Label(top, text=key, style="Muted.TLabel").pack(side="right", padx=(2, 10))
            dot = tk.Label(top, text="●", fg=LINE, bg=PANEL, font=self.fonts["icon"])
            dot.pack(side="right")
            self.lights[key] = dot

        acc = ttk.Frame(right)
        acc.pack(fill="x", pady=(14, 0))
        ttk.Label(acc, text="Account").pack(side="left")
        self.login_var = tk.StringVar()
        self.login_combo = ttk.Combobox(acc, textvariable=self.login_var, state="readonly", width=24)
        self.login_combo.pack(side="left", padx=(8, 8))
        self.login_button = ttk.Button(acc, text="Log in", command=self.start_login)
        self.login_button.pack(side="left")
        self.account_now = ttk.Label(right, style="Muted.TLabel")
        self.account_now.pack(fill="x", pady=(4, 0))

        one = ttk.Frame(right)
        one.pack(fill="x", pady=(14, 0))
        ttk.Label(one, text="Run one").pack(side="left")
        self.one_var = tk.StringVar()
        self.one_combo = ttk.Combobox(one, textvariable=self.one_var, state="readonly", width=30)
        self.one_combo.pack(side="left", padx=(8, 8))
        self.one_button = ttk.Button(one, text="Run", command=self.start_one)
        self.one_button.pack(side="left")
        self.fill_one()

        bar = ttk.Frame(right)
        bar.pack(fill="x", pady=(14, 6))
        ttk.Label(bar, text="Log", style="Muted.TLabel").pack(side="left")
        ttk.Button(bar, text="Clear log", style="Small.TButton", command=self.clear_log).pack(side="right")

        frame = tk.Frame(right, bg=BG, highlightthickness=1, highlightbackground=LINE)
        frame.pack(fill="both", expand=True)
        self.log = tk.Text(frame, bg=BG, fg=TEXT, insertbackground=TEXT, relief="flat", bd=0, padx=10, pady=8,
                           font=self.fonts["mono"], state="disabled", wrap="word")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.tag_configure("bad", foreground=BAD)
        self.log.tag_configure("good", foreground=GOOD)
        self.log.tag_configure("head", foreground=ACCENT_HI, font=(self.fonts["mono"].actual("family"), 9, "bold"))
        self.log.tag_configure("muted", foreground=MUTED)

    def fill_logins(self) -> None:
        """The account labels in .env (never their email or password)."""
        names = secrets.names()
        self.login_combo.configure(values=names or ["(no accounts in .env: see .env.example)"])
        last = login.last_accounts().get(self.selected, {})
        if last.get("label") in names:
            self.login_var.set(last["label"])
        elif self.login_var.get() not in names:
            self.login_var.set(names[0] if names else "")
        if last:
            game = f" (in game: {last['game_name']})" if last.get("game_name") else ""
            self.account_now.configure(text=f"Logged in: {last['label']}{game} · since {last['at']}")
        else:
            self.account_now.configure(text="Logged in: not known yet (log in once from here)")

    def fill_one(self) -> None:
        """Every action, then every routine, by label."""
        try:
            actions, routines = load_actions(), load_routines()
        except ValueError as error:
            self.one_combo.configure(values=[f"Config error: {error}"])
            return
        self.one_items: dict[str, Job] = {}
        for a in sorted(actions.values(), key=lambda a: a.label.lower()):
            self.one_items[a.label] = lambda s, n=a.name: load_actions()[n].run(s)
        for r in routines.values():
            self.one_items[f"Routine: {r.label}"] = lambda s, n=r.name: run_routine(s, load_routines()[n])
        self.one_combo.configure(values=list(self.one_items), height=24)
        if self.one_var.get() not in self.one_items:
            self.one_var.set(next(iter(self.one_items), ""))

    def show_lights(self, inst: Instance) -> None:
        for key, dot in self.lights.items():
            on = inst.lights.get(key)
            dot.configure(fg=LINE if on is None else GOOD if on else BAD)

    def show_log(self, inst: Instance) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        for text, tag in inst.log:
            self.log.insert("end", text, tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def add_log(self, name: str, text: str) -> None:
        inst = self.instances.get(name) or self.current()
        tag = next((t for key, t in LOG_TAGS if key in text), ())
        inst.log.append((text, tag))
        if len(inst.log) > LOG_LINES:
            del inst.log[: len(inst.log) - LOG_LINES]
        if inst.name == self.selected:
            self.log.configure(state="normal")
            self.log.insert("end", text, tag)
            self.log.see("end")
            self.log.configure(state="disabled")

    def clear_log(self) -> None:
        self.current().log.clear()
        self.show_log(self.current())

    def refresh_controls(self) -> None:
        """Enable what the picked instance can do now."""
        inst = self.current()
        idle = ["!disabled"] if not inst.busy else ["disabled"]
        for widget in (self.login_button, self.one_button):
            widget.state(idle)
        for combo in (self.login_combo, self.one_combo):
            combo.state(["readonly", "!disabled"] if not inst.busy else ["disabled"])
        if self.plan:
            self.run_daily_button.state(idle)
            self.preset_combo.state(["readonly", "!disabled"] if not inst.busy else ["disabled"])
            for row in self.rows.values():
                if row["check"] is not None:
                    row["check"].state(idle)
            self.abort_button.state(["!disabled"] if inst.busy and not inst.stopping else ["disabled"])
        self.login_button.state(idle if secrets.names() else ["disabled"])

    # -- running ---------------------------------------------------------------

    def start_daily(self, inst: Instance) -> None:
        if not self.plan or inst.busy:
            return
        plan, choices = self.plan, dict(inst.choices)
        inst.status = {"start": WAITING, **{f: WAITING if choices.get(f) else SKIPPED for f in plan.flows}}
        inst.since.clear()
        inst.seconds.clear()
        title = plan.preset_of(choices) or "Custom Check-In"

        def job(s: Session) -> bool:
            results = run_daily(s, choices, progress=lambda f, st: self.events.put(("flow", (inst.name, f, st))),
                                plan=plan)
            self.events.put(("run_folder", inst.name))
            return all(r.status in (DONE, SKIPPED) for r in results)

        self.start(inst, title, job, daily=True)

    def daily_all(self) -> None:
        for inst in self.instances.values():
            if not inst.busy and inst.choices:
                self.start_daily(inst)

    def start_one(self) -> None:
        job = getattr(self, "one_items", {}).get(self.one_var.get())
        if job:
            self.start(self.current(), self.one_var.get(), job)

    def start_login(self) -> None:
        name = self.login_var.get()
        if name not in secrets.names():
            return
        self.start(self.current(), f"Log in {name}", lambda s: login.switch_account(s, name))

    def start(self, inst: Instance, title: str, action: Job, daily: bool = False) -> None:
        if inst.busy:
            return
        inst.cancel = threading.Event()
        inst.job, inst.daily, inst.stopping, inst.result = title, daily, False, ""
        inst.started = time.monotonic()
        if not daily:
            inst.status.clear()
        self.add_log(inst.name, f"{datetime.now():%H:%M:%S} [{inst.name}] == {title}\n")
        threading.Thread(target=self.worker, args=(inst, action), daemon=True).start()
        self.refresh_card(inst)
        if inst.name == self.selected:
            self.show_checklist(inst)
            self.refresh_controls()

    def worker(self, inst: Instance, action: Job) -> None:
        self.owners[threading.get_ident()] = inst.name
        ok = False
        try:
            ok = run(inst.account, action, inst.cancel)
        finally:
            self.owners.pop(threading.get_ident(), None)
            self.events.put(("done", (inst.name, ok)))

    def abort(self, inst: Instance) -> None:
        """Stop what runs on this instance at its next wait or tap. BlueStacks and the game stay
        open; the other instances keep going."""
        if inst.busy:
            inst.cancel.set()
            inst.stopping = True
            self.refresh_card(inst)
            if inst.name == self.selected:
                self.refresh_controls()

    def abort_all(self) -> None:
        for inst in self.instances.values():
            self.abort(inst)

    def finished(self, inst: Instance, ok: bool) -> None:
        inst.took = time.monotonic() - inst.started
        finished, total, _ = inst.progress()
        failed = sum(s == FAILED for s in inst.status.values())
        if inst.stopping:
            what = "Aborted"
        else:
            what = "Done" if ok else "Finished with problems"
        detail = f" · {finished}/{total} flows" + (f", {failed} failed" if failed else "") if inst.daily else ""
        inst.result = f"{what}: {inst.job}{detail} · took {duration(inst.took)}"
        inst.job, inst.stopping = "", False
        self.refresh_card(inst)
        if inst.name == self.selected:
            self.fill_logins()  # a login may have changed the account
            self.show_checklist(inst)
            self.refresh_controls()

    def poll(self) -> None:
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self.add_log(*payload)
            elif kind == "flow":
                name, flow, status = payload
                inst = self.instances[name]
                if status == RUNNING:
                    inst.since[flow] = time.monotonic()
                elif status in (DONE, FAILED) and flow in inst.since:
                    inst.seconds[flow] = time.monotonic() - inst.since[flow]
                inst.status[flow] = status
                if name == self.selected:
                    self.show_flow(inst, flow)
                    self.refresh_summary()
            elif kind == "run_folder":
                runs = sorted(RUNS.glob(f"*_{payload}"))
                self.instances[payload].last_run = runs[-1] if runs else None
            elif kind == "done":
                name, ok = payload
                self.finished(self.instances[name], ok)
            elif kind == "status":
                name, lights = payload
                inst = self.instances[name]
                inst.lights = lights
                self.refresh_card(inst)
                if name == self.selected:
                    self.show_lights(inst)
        for inst in self.instances.values():  # running timers
            if inst.busy:
                self.refresh_card(inst)
                if inst.name == self.selected:
                    _, _, running = inst.progress()
                    if running:
                        self.show_flow(inst, running)
        self.after(500, self.poll)

    def check_status(self) -> None:
        """Ask BlueStacks/ADB about every shown instance, one after another, on a thread."""
        targets = list(self.instances.values())

        def probe() -> None:
            try:
                settings = load_settings()
                for inst in targets:
                    try:
                        d = Device(inst.account, settings)
                        window = d.is_running_instance()
                        adb = window and d.is_connected()
                        booted = adb and d.is_booted()
                        game = booted and d.is_running(settings.package)
                        self.events.put(("status", (inst.name, {"BlueStacks": window, "ADB": adb,
                                                                "Android": booted, "Game": game})))
                    except Exception:  # adb missing / timing out: leave that instance as it was
                        pass
            finally:
                self.probing = False

        if not self.probing:
            self.probing = True
            threading.Thread(target=probe, daemon=True).start()
        self.after(STATUS_EVERY, self.check_status)

    # -- creating ----------------------------------------------------------------

    def record(self) -> None:
        inst = self.current()
        if inst.busy:
            messagebox.showinfo("Busy", f"{inst.name} is running {inst.job}.", parent=self)
            return
        title = simpledialog.askstring(
            "Record action", "Name of the action (e.g. Claim Museum Earnings).\nIts images go in images/<name>/.",
            parent=self,
        )
        if not title or not title.strip():
            return
        name = to_name(title)
        if not name:
            messagebox.showerror("Invalid name", "Use letters or digits in the name.", parent=self)
            return
        try:
            existing = load_actions()
        except ValueError as error:
            messagebox.showerror("Config error", str(error), parent=self)
            return
        if name in existing and existing[name].builtin:
            messagebox.showerror("Name taken", f"'{name}' is a built-in action. Pick another name.", parent=self)
            return
        if name in existing and not messagebox.askyesno(
            "Replace?", f"Action '{name}' exists. Done will replace its steps. Continue?", parent=self
        ):
            return
        inst.job = f"Recording {title.strip()}"
        inst.started = time.monotonic()
        self.refresh_card(inst)
        self.refresh_controls()
        Recorder(self, inst.account, name, title.strip(), on_close=lambda saved: self.recording_closed(inst, saved))

    def recording_closed(self, inst: Instance, saved: str | None) -> None:
        inst.job, inst.result = "", f"Saved action {saved}" if saved else ""
        self.refresh_card(inst)
        self.refresh_controls()
        self.fill_one()

    def edit_routine(self) -> None:
        try:
            actions, routines = load_actions(), load_routines()
        except ValueError as error:
            messagebox.showerror("Config error", str(error), parent=self)
            return
        if RoutineDialog(self, actions, routines).result:
            self.fill_one()


def account_line(instance: str) -> str:
    """'xXAngelXx · Lv 26 · 25.1K gems' for the account last logged in on the instance."""
    last = login.last_accounts().get(instance, {})
    who = last.get("game_name") or last.get("label") or "account not known yet"
    return who + stats_line(instance).split("  (")[0]


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.startfile(path)  # noqa: S606 (Windows: open in Explorer)
