import json
import os
import queue
import sys
import threading
import time
from datetime import datetime
import tkinter as tk
from collections.abc import Callable
from tkinter import font, messagebox, simpledialog, ttk
from pathlib import Path

from . import vision
from .actions import Action, load_actions
from .config import FAILURES, ROOT, Account, load_accounts, load_settings, to_name
from .daily import (DONE, FAILED, NOT_RUN, RUNNING, RUNS, SKIPPED, WAITING, load_choices, load_plan, run_daily,
                    save_choices)
from .device import Device
from .recorder import Recorder
from .routines import Routine, load_routines, run, run_routine, save_routine
from .session import Session
from .steps import TOOLS, label

STATE_FILE = ROOT / ".bsm-ui.json"  # last picked instance; gitignored
STATUS_EVERY = 4000  # ms between instance status checks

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

class QueueWriter:
    """Sends print() output from worker threads to the UI log."""

    def __init__(self, events: queue.Queue, original):
        self.events = events
        self.original = original

    def write(self, text: str) -> None:
        self.events.put(("log", text))
        if self.original:
            self.original.write(text)

    def flush(self) -> None:
        if self.original:
            self.original.flush()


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


class App(tk.Tk):
    """Daily Check-In first: the instance, its checklist of flows (ticks remembered per
    instance) with live status, and the log. Single flows and tools are one click away."""

    def __init__(self):
        super().__init__()
        self.title("BlueStacks Manager")
        self.geometry("1180x800")
        self.minsize(980, 640)
        self.fonts = apply_theme(self)

        self.accounts = load_accounts()
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.busy_widgets: list[tk.Widget] = []
        self.started = 0.0
        self.running = ""
        self.last_run: Path | None = None
        sys.stdout = QueueWriter(self.events, sys.stdout)

        if not self.accounts:
            messagebox.showerror(
                "No instances",
                "No BlueStacks instances found. Check [bluestacks] conf in config/settings.toml, "
                "or list them in config/accounts.json.",
            )
            self.destroy()
            return

        self.build_header()
        body = ttk.Frame(self, style="Bg.TFrame", padding=(16, 0, 16, 16))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=0, minsize=430)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        self.daily_card = ttk.Frame(body, padding=16)
        self.daily_card.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        right = ttk.Frame(body, padding=16)
        right.grid(row=0, column=1, sticky="nsew")
        self.build_daily()
        self.build_right(right)

        self.after(100, self.poll)
        self.after(200, self.check_status)

    # -- layout ----------------------------------------------------------------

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
            menu.add_command(label=label(name), command=lambda n=name, fn=fn: self.start(label(n), fn))
        menu.add_separator()
        menu.add_command(label="Open runs folder", command=lambda: open_folder(RUNS))
        menu.add_command(label="Open failures folder", command=lambda: open_folder(FAILURES))
        tools["menu"] = menu
        tools.pack(side="right")
        self.busy_widgets.append(tools)

        box = ttk.Frame(head, style="Bg.TFrame")
        box.pack(side="right", padx=(0, 24))
        names = [a.name for a in self.accounts]
        last = load_ui_state().get("account")
        self.account_var = tk.StringVar(value=last if last in names else names[0])
        combo = ttk.Combobox(box, textvariable=self.account_var, values=names, state="readonly", width=12,
                             font=self.fonts["head"])
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", lambda _: self.account_changed())
        self.busy_widgets.append(combo)
        self.details = ttk.Label(box, style="BgMuted.TLabel")
        self.details.pack(side="left", padx=(10, 14))
        self.lights: dict[str, tk.Label] = {}
        for key in ("BlueStacks", "ADB", "Android", "Game"):
            dot = tk.Label(box, text="●", fg=LINE, bg=BG, font=self.fonts["icon"])
            dot.pack(side="left")
            ttk.Label(box, text=key, style="BgMuted.TLabel").pack(side="left", padx=(2, 10))
            self.lights[key] = dot
        self.update_details()

    def build_daily(self) -> None:
        card = self.daily_card
        for child in card.winfo_children():
            child.destroy()
        self.rows: dict[str, dict] = {}
        try:
            self.plan = load_plan()
            self.actions = load_actions()
        except ValueError as error:
            ttk.Label(card, text=f"Config error: {error}", foreground=BAD, wraplength=380).pack(anchor="w")
            self.plan = None
            return

        top = ttk.Frame(card)
        top.pack(fill="x")
        ttk.Label(top, text=self.plan.label, style="Head.TLabel").pack(side="left")
        self.daily_summary = ttk.Label(top, style="Muted.TLabel")
        self.daily_summary.pack(side="right")

        run = ttk.Frame(card)
        run.pack(fill="x", pady=(12, 10))
        self.run_daily_button = ttk.Button(run, text="▶  Run Daily Check-In", style="Accent.TButton",
                                           command=self.start_daily)
        self.run_daily_button.pack(side="left", fill="x", expand=True)
        self.busy_widgets.append(self.run_daily_button)

        picks = ttk.Frame(card)
        picks.pack(fill="x", pady=(0, 6))
        for text, how in (("All", "all"), ("None", "none"), ("Defaults", "defaults")):
            b = ttk.Button(picks, text=text, style="Small.TButton", command=lambda h=how: self.set_all(h))
            b.pack(side="left", padx=(0, 6))
            self.busy_widgets.append(b)
        self.open_run = ttk.Button(picks, text="Last run folder", style="Small.TButton",
                                   command=lambda: open_folder(self.last_run or RUNS))
        self.open_run.pack(side="right")

        # scrollable checklist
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

        self.choices = load_choices(self.account_var.get(), self.plan)
        self.add_group(inner, "Start", [("start", "Start game · enter · close popups", None)])
        for group, flows in self.plan.groups:
            self.add_group(inner, group, [(f, self.actions[f].label, f) for f in flows])
        self.refresh_summary()

    def add_group(self, parent: ttk.Frame, title: str, flows: list[tuple[str, str, str | None]]) -> None:
        ttk.Label(parent, text=title.upper(), style="Group.TLabel").pack(anchor="w", pady=(12, 2))
        for key, text, flow in flows:
            row = ttk.Frame(parent)
            row.pack(fill="x", pady=1)
            icon = tk.Label(row, text=ICON[WAITING][0], fg=ICON[WAITING][1], bg=PANEL, font=self.fonts["icon"],
                            width=2)
            icon.pack(side="left")
            if flow is None:  # Start: always runs
                ttk.Label(row, text=text).pack(side="left", padx=(4, 0))
                var = None
            else:
                var = tk.BooleanVar(value=self.choices.get(flow, True))
                check = ttk.Checkbutton(row, text=text, variable=var, command=self.ticks_changed)
                check.pack(side="left")
                self.busy_widgets.append(check)
                note = self.plan.note(flow)
                if note:
                    opt = flow in self.plan.opt_in
                    ttk.Label(row, text=("⚠ " if opt else "") + note,
                              style="Warn.TLabel" if opt else "Muted.TLabel").pack(side="left", padx=(8, 0))
            took = ttk.Label(row, style="Muted.TLabel")
            took.pack(side="right")
            self.rows[key] = {"icon": icon, "var": var, "took": took, "since": 0.0}

    def build_right(self, right: ttk.Frame) -> None:
        one = ttk.Frame(right)
        one.pack(fill="x")
        ttk.Label(one, text="Run one", style="Head.TLabel").pack(side="left")
        self.one_var = tk.StringVar()
        self.one_combo = ttk.Combobox(one, textvariable=self.one_var, state="readonly", width=34)
        self.one_combo.pack(side="left", padx=(12, 8))
        self.one_button = ttk.Button(one, text="Run", command=self.start_one)
        self.one_button.pack(side="left")
        self.busy_widgets += [self.one_combo, self.one_button]
        self.fill_one()

        bar = ttk.Frame(right)
        bar.pack(fill="x", pady=(14, 8))
        self.status = ttk.Label(bar, text="Idle", style="Muted.TLabel")
        self.status.pack(side="left")
        ttk.Button(bar, text="Clear log", style="Small.TButton", command=self.clear_log).pack(side="right")
        self.stop_button = ttk.Button(bar, text="■  Stop", style="Danger.TButton", command=self.cancel_run,
                                      state="disabled")
        self.stop_button.pack(side="right", padx=8)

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

    # -- ticks -----------------------------------------------------------------

    def ticks_changed(self) -> None:
        self.choices = {f: bool(r["var"].get()) for f, r in self.rows.items() if r["var"] is not None}
        save_choices(self.account_var.get(), self.choices)
        self.refresh_summary()

    def set_all(self, how: str) -> None:
        for flow, row in self.rows.items():
            if row["var"] is not None:
                row["var"].set(how == "all" or (how == "defaults" and flow not in self.plan.opt_in))
        self.ticks_changed()

    def refresh_summary(self) -> None:
        on = sum(1 for r in self.rows.values() if r["var"] is not None and r["var"].get())
        total = sum(1 for r in self.rows.values() if r["var"] is not None)
        self.daily_summary.configure(text=f"{on} of {total} flows ticked")

    def set_flow(self, flow: str, status: str) -> None:
        row = self.rows.get(flow)
        if not row:
            return
        text, color = ICON[status]
        row["icon"].configure(text=text, fg=color)
        if status == RUNNING:
            row["since"] = time.monotonic()
            row["took"].configure(text="")
        elif status in (DONE, FAILED) and row["since"]:
            took = time.monotonic() - row["since"]
            row["took"].configure(text=f"{took // 60:.0f}:{took % 60:02.0f}")

    def reset_flows(self) -> None:
        for row in self.rows.values():
            row["icon"].configure(text=ICON[WAITING][0], fg=ICON[WAITING][1])
            row["took"].configure(text="")
            row["since"] = 0.0

    # -- instance --------------------------------------------------------------

    def current_account(self) -> Account:
        return next(a for a in self.accounts if a.name == self.account_var.get())

    def update_details(self) -> None:
        a = self.current_account()
        self.details.configure(text=f"{a.instance} · {a.device}{stats_line(a.name)}")

    def account_changed(self) -> None:
        save_ui_state(account=self.account_var.get())
        self.update_details()
        for dot in self.lights.values():
            dot.configure(fg=LINE)
        self.build_daily()
        self.check_status(reschedule=False)

    def check_status(self, reschedule: bool = True) -> None:
        """Ask BlueStacks/ADB about the picked instance on a thread; answers come back via events."""
        account = self.current_account()

        def probe() -> None:
            try:
                settings = load_settings()
                d = Device(account, settings)
                window = d.is_running_instance()
                adb = window and d.is_connected()
                booted = adb and d.is_booted()
                game = booted and d.is_running(settings.package)
                self.events.put(("status", (account.name, {"BlueStacks": window, "ADB": adb, "Android": booted,
                                                           "Game": game})))
            except Exception:  # missing adb, bad config: leave the lights as they are
                pass

        if not self.probing:
            self.probing = True
            threading.Thread(target=lambda: (probe(), setattr(self, "probing", False)), daemon=True).start()
        if reschedule:
            self.after(STATUS_EVERY, self.check_status)

    probing = False

    # -- running ---------------------------------------------------------------

    def start_daily(self) -> None:
        if not self.plan:
            return
        self.reset_flows()
        for flow, on in self.choices.items():
            if not on:
                self.set_flow(flow, SKIPPED)
        choices, plan = dict(self.choices), self.plan

        def job(s: Session) -> bool:
            results = run_daily(s, choices, progress=lambda f, st: self.events.put(("flow", (f, st))), plan=plan)
            self.events.put(("run_folder", s.account.name))
            return all(r.status in (DONE, SKIPPED) for r in results)

        self.start(plan.label, job)

    def start_one(self) -> None:
        job = getattr(self, "one_items", {}).get(self.one_var.get())
        if job:
            self.start(self.one_var.get(), job)

    def start(self, title: str, action: Job) -> None:
        account = self.current_account()
        self.cancel = threading.Event()
        self.running = f"{title} · {account.name}"
        self.started = time.monotonic()
        self.set_busy(True, f"Running {self.running}")
        threading.Thread(target=self.worker, args=(account, action), daemon=True).start()

    def worker(self, account: Account, action: Job) -> None:
        try:
            run(account, action, self.cancel)
        finally:
            self.events.put(("done", None))

    def cancel_run(self) -> None:
        self.cancel.set()
        self.status.configure(text="Stopping...")

    def set_busy(self, busy: bool, text: str, stoppable: bool = True) -> None:
        self.status.configure(text=text)
        for widget in self.busy_widgets:
            if widget.winfo_exists():
                widget.state(["disabled"] if busy else ["!disabled"])
                if isinstance(widget, ttk.Combobox) and not busy:
                    widget.state(["readonly"])
        self.stop_button.state(["!disabled"] if busy and stoppable else ["disabled"])

    def poll(self) -> None:
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                tag = next((t for text, t in LOG_TAGS if text in payload), ())
                self.log.configure(state="normal")
                self.log.insert("end", payload, tag)
                self.log.see("end")
                self.log.configure(state="disabled")
            elif kind == "flow":
                self.set_flow(*payload)
            elif kind == "run_folder":
                runs = sorted(RUNS.glob(f"*_{payload}"))
                self.last_run = runs[-1] if runs else None
            elif kind == "done":
                self.update_details()  # a run may have recorded new stats
                took = time.monotonic() - self.started
                self.running = ""
                self.set_busy(False, f"Idle · last run took {took // 60:.0f}m {took % 60:02.0f}s")
            elif kind == "status":
                name, lights = payload
                if name == self.account_var.get():
                    for key, on in lights.items():
                        self.lights[key].configure(fg=GOOD if on else BAD)
        if self.running and self.status.cget("text").startswith("Running"):
            took = time.monotonic() - self.started
            self.status.configure(text=f"Running {self.running} · {took // 60:.0f}m {took % 60:02.0f}s")
        self.after(100, self.poll)

    def clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    # -- creating ----------------------------------------------------------------

    def record(self) -> None:
        account = self.current_account()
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
        self.set_busy(True, f"Recording {title.strip()} ({account.name})", stoppable=False)
        Recorder(self, account, name, title.strip(), on_close=self.recording_closed)

    def recording_closed(self, saved: str | None) -> None:
        self.set_busy(False, f"Saved action {saved}" if saved else "Idle")
        self.fill_one()

    def edit_routine(self) -> None:
        try:
            actions, routines = load_actions(), load_routines()
        except ValueError as error:
            messagebox.showerror("Config error", str(error), parent=self)
            return
        if RoutineDialog(self, actions, routines).result:
            self.fill_one()


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.startfile(path)  # noqa: S606 (Windows: open in Explorer)
