import json
import queue
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable
from tkinter import font, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

from . import vision
from .actions import Action, load_actions
from .config import ROOT, Account, load_accounts, load_settings, to_name
from .device import Device
from .recorder import Recorder
from .routines import Routine, load_routines, run, run_routine, save_routine
from .session import Session
from .steps import TOOLS, label

COLUMNS = 3
STATE_FILE = ROOT / ".bsm-ui.json"  # last picked instance; gitignored
STATUS_EVERY = 4000  # ms between instance status checks

# Log line -> tag (first match wins).
LOG_TAGS = [("FAILED", "bad"), ("ERROR", "bad"), ("Action failed", "bad"), ("Done", "good"),
            ("] ==", "head"), ("] --", "head")]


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


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("BlueStacks Manager")
        self.minsize(600, 560)

        self.accounts = load_accounts()
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.buttons: list[ttk.Button] = []

        sys.stdout = QueueWriter(self.events, sys.stdout)

        bold = font.nametofont("TkDefaultFont").copy()
        bold.configure(size=11, weight="bold")
        ttk.Style(self).configure("Primary.TButton", font=bold)

        root = ttk.Frame(self, padding=16)
        root.pack(fill="both", expand=True)

        # Instance: picker + live status
        if not self.accounts:
            messagebox.showerror(
                "No instances",
                "No BlueStacks instances found. Check [bluestacks] conf in config/settings.toml, "
                "or list them in config/accounts.json.",
            )
            self.destroy()
            return
        top = ttk.LabelFrame(root, text="BlueStacks instance", padding=8)
        top.pack(fill="x")
        names = [a.name for a in self.accounts]
        last = load_ui_state().get("account")
        self.account_var = tk.StringVar(value=last if last in names else names[0])
        combo = ttk.Combobox(top, textvariable=self.account_var, values=names, state="readonly", width=16,
                             font=bold)
        combo.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 12))
        combo.bind("<<ComboboxSelected>>", lambda _: self.account_changed())
        self.details = ttk.Label(top, foreground="gray")
        self.details.grid(row=0, column=1, sticky="w")
        lights = ttk.Frame(top)
        lights.grid(row=1, column=1, sticky="w")
        self.lights: dict[str, tk.Label] = {}
        for key in ("ADB", "Android", "Game"):
            dot = tk.Label(lights, text="●", fg="gray")
            dot.pack(side="left")
            ttk.Label(lights, text=key).pack(side="left", padx=(0, 12))
            self.lights[key] = dot
        self.update_details()

        # Routines + actions: rebuilt whenever one is saved
        self.dynamic = ttk.Frame(root)
        self.dynamic.pack(fill="x", pady=(16, 0))

        # Making things + tools
        make = [
            ("● Record action...", self.record),
            ("Routine...", self.edit_routine),
            ("Match strictness...", lambda: StrictnessDialog(self)),
        ]
        tools = [(label(name), lambda n=name, fn=fn: self.start(label(n), fn)) for name, fn in TOOLS.items()]
        self.button_grid(root, "Create & tools", make + tools)

        # Status + log
        bar = ttk.Frame(root)
        bar.pack(fill="x", pady=(12, 4))
        self.status = ttk.Label(bar, text="Idle")
        self.status.pack(side="left")
        ttk.Button(bar, text="Clear log", command=self.clear_log).pack(side="right")
        self.stop_button = ttk.Button(bar, text="Stop", command=self.cancel_run, state="disabled")
        self.stop_button.pack(side="right", padx=8)

        self.log = ScrolledText(root, height=16, font="TkFixedFont", state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True)

        self.log.tag_configure("bad", foreground="#c0392b")
        self.log.tag_configure("good", foreground="#1e8449")
        self.log.tag_configure("head", font=(font.nametofont("TkFixedFont").actual("family"), 10, "bold"))
        self.started = 0.0
        self.running = ""

        self.build_buttons()
        self.after(100, self.poll)
        self.after(200, self.check_status)

    def add(self, button: ttk.Button) -> ttk.Button:
        self.buttons.append(button)
        return button

    def button_grid(self, parent, title: str, items: list[tuple[str, Callable[[], None]]]) -> ttk.LabelFrame:
        frame = ttk.LabelFrame(parent, text=title, padding=8)
        frame.pack(fill="x", pady=(0, 8))
        for i, (text, command) in enumerate(items):
            self.add(ttk.Button(frame, text=text, command=command)).grid(
                row=i // COLUMNS, column=i % COLUMNS, sticky="ew", padx=4, pady=4
            )
        for c in range(COLUMNS):
            frame.columnconfigure(c, weight=1)
        return frame

    def build_buttons(self) -> None:
        """One button per routine and per action, read fresh from config/."""
        for child in self.dynamic.winfo_children():
            child.destroy()
        self.buttons = [b for b in self.buttons if b.winfo_exists()]
        try:
            routines, actions = load_routines(), load_actions()
        except ValueError as error:
            ttk.Label(self.dynamic, text=f"Config error: {error}", foreground="red", wraplength=560).pack(
                anchor="w", pady=(0, 8)
            )
            return

        row = ttk.LabelFrame(self.dynamic, text="Routines", padding=8)
        row.pack(fill="x", pady=(0, 8))
        if not routines:
            ttk.Label(row, text="None yet. Make one with Routine...", foreground="gray").pack(anchor="w")
        for i, r in enumerate(routines.values()):
            self.add(
                ttk.Button(
                    row,
                    text=r.label,
                    style="Primary.TButton" if i == 0 else "TButton",
                    command=lambda n=r.name, t=r.label: self.start(t, lambda s: run_routine(s, load_routines()[n])),
                )
            ).pack(side="left", fill="x", expand=True, ipady=8, padx=(0, 8))

        self.button_grid(
            self.dynamic,
            "Actions (built-in and recorded)",
            [
                (a.label, lambda n=a.name, t=a.label: self.start(t, lambda s: load_actions()[n].run(s)))
                for a in actions.values()
            ],
        )

    def current_account(self) -> Account:
        return next(a for a in self.accounts if a.name == self.account_var.get())

    def update_details(self) -> None:
        a = self.current_account()
        self.details.configure(text=f"{a.instance}  ·  {a.device}")

    def account_changed(self) -> None:
        save_ui_state(account=self.account_var.get())
        self.update_details()
        for dot in self.lights.values():
            dot.configure(fg="gray")
        self.check_status(reschedule=False)

    def check_status(self, reschedule: bool = True) -> None:
        """Ask ADB about the picked instance on a thread; the answer comes back via events."""
        account = self.current_account()

        def probe() -> None:
            try:
                settings = load_settings()
                d = Device(account, settings)
                adb = d.is_connected()
                booted = adb and d.is_booted()
                game = booted and d.is_running(settings.package)
                self.events.put(("status", (account.name, {"ADB": adb, "Android": booted, "Game": game})))
            except Exception:  # missing adb, bad config: leave the lights gray
                pass

        threading.Thread(target=probe, daemon=True).start()
        if reschedule:
            self.after(STATUS_EVERY, self.check_status)

    # -- running ---------------------------------------------------------

    def start(self, title: str, action: Job) -> None:
        account = self.current_account()
        self.cancel = threading.Event()
        self.running = f"{title} ({account.name})"
        self.started = time.monotonic()
        self.set_busy(True, f"Running: {self.running}")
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
        for button in self.buttons:
            button.state(["disabled"] if busy else ["!disabled"])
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
            elif kind == "done":
                took = time.monotonic() - self.started
                self.running = ""
                self.set_busy(False, f"Idle  (last run took {took:.0f}s)")
            elif kind == "status":
                name, lights = payload
                if name == self.account_var.get():
                    for key, on in lights.items():
                        self.lights[key].configure(fg="#27ae60" if on else "#c0392b")
        if self.running and self.status.cget("text").startswith("Running"):
            self.status.configure(text=f"Running: {self.running}  ·  {time.monotonic() - self.started:.0f}s")
        self.after(100, self.poll)

    def clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    # -- creating ----------------------------------------------------------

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
        self.build_buttons()

    def edit_routine(self) -> None:
        try:
            actions, routines = load_actions(), load_routines()
        except ValueError as error:
            messagebox.showerror("Config error", str(error), parent=self)
            return
        if RoutineDialog(self, actions, routines).result:
            self.build_buttons()
