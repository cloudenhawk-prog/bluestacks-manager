import queue
import sys
import threading
import tkinter as tk
from collections.abc import Callable
from tkinter import filedialog, font, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import cv2
import numpy as np

from . import checklist, vision
from .config import SCREENSHOTS, Account, load_accounts
from .routines import load_routines, run, run_routine, run_task
from .session import Session
from .steps import STEPS, TOOLS, label
from .tasks import load_tasks

COLUMNS = 3

Action = Callable[[Session], object]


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


def select_region(image: np.ndarray, max_height: int) -> tuple[np.ndarray, tuple[int, int, int, int]] | None:
    """Let the user drag a rectangle on a (downscaled) image; return the full-res crop and its box."""
    scale = min(1.0, max_height / image.shape[0])
    preview = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    title = "Drag a box, then press Enter (Esc/c to cancel)"
    x, y, w, h = cv2.selectROI(title, preview, showCrosshair=True)
    cv2.destroyWindow(title)
    if w == 0 or h == 0:
        return None
    x, y, w, h = (round(v / scale) for v in (x, y, w, h))
    return image[y:y + h, x:x + w], (x, y, w, h)


class TemplateIdDialog(tk.Toplevel):
    """Pick a template id from the checklist (missing first) or type a new one."""

    def __init__(self, parent: tk.Misc, choices: dict[str, str]):
        super().__init__(parent)
        self.title("Save as template")
        self.transient(parent)
        self.result: str | None = None

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(
            frame,
            text="Template id (kind/name). Pick one from the checklist or type a new one.\n"
            "Cancel = don't save (the box coordinates are already in the log).",
            justify="left",
        ).pack(anchor="w")
        self.var = tk.StringVar()
        combo = ttk.Combobox(frame, textvariable=self.var, values=list(choices), width=40)
        combo.pack(fill="x", pady=8)
        combo.focus_set()
        hint = ttk.Label(frame, foreground="gray", wraplength=420, justify="left")
        hint.pack(anchor="w")
        self.var.trace_add("write", lambda *_: hint.configure(text=choices.get(self.var.get().strip(), "New id")))

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Save", command=self.ok).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=8)
        self.bind("<Return>", lambda _: self.ok())
        self.bind("<Escape>", lambda _: self.destroy())
        self.grab_set()
        self.wait_window()

    def ok(self) -> None:
        value = self.var.get().strip()
        try:
            vision.check_id(value)
        except ValueError as error:
            messagebox.showerror("Invalid id", str(error), parent=self)
            return
        self.result = value
        self.destroy()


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

        # Account
        top = ttk.Frame(root)
        top.pack(fill="x")
        ttk.Label(top, text="Account").pack(side="left")
        self.account_var = tk.StringVar(value=self.accounts[0].name)
        combo = ttk.Combobox(
            top,
            textvariable=self.account_var,
            values=[a.name for a in self.accounts],
            state="readonly",
            width=16,
        )
        combo.pack(side="left", padx=8)
        combo.bind("<<ComboboxSelected>>", lambda _: self.update_details())
        self.details = ttk.Label(top, foreground="gray")
        self.details.pack(side="left")
        self.update_details()

        # Routines + stop
        main = ttk.Frame(root)
        main.pack(fill="x", pady=(16, 12))
        for i, routine in enumerate(load_routines().values()):
            self.add(
                ttk.Button(
                    main,
                    text=routine.label,
                    style="Primary.TButton" if i == 0 else "TButton",
                    command=lambda n=routine.name, t=routine.label: self.start(
                        t, lambda s: run_routine(s, load_routines()[n])
                    ),
                )
            ).pack(side="left", fill="x", expand=True, ipady=8, padx=(0, 8))
        self.stop_button = ttk.Button(main, text="Stop", command=self.cancel_run, state="disabled")
        self.stop_button.pack(side="left", ipady=8)

        # Steps, tasks and tools
        self.button_grid(root, "Steps", STEPS)
        self.button_grid(
            root, "Tasks (home → task → home)",
            {name: (lambda s, n=name: run_task(s, load_tasks()[n])) for name in load_tasks()},
        )
        tools = self.button_grid(root, "Capture & tools", TOOLS)
        for i, (text, command) in enumerate(
            [("Capture template...", self.capture_template), ("Template from file...", self.template_from_file)],
            start=len(TOOLS),
        ):
            self.add(ttk.Button(tools, text=text, command=command)).grid(
                row=i // COLUMNS, column=i % COLUMNS, sticky="ew", padx=4, pady=4
            )

        # Status + log
        bar = ttk.Frame(root)
        bar.pack(fill="x", pady=(12, 4))
        self.status = ttk.Label(bar, text="Idle")
        self.status.pack(side="left")
        ttk.Button(bar, text="Clear log", command=self.clear_log).pack(side="right")

        self.log = ScrolledText(root, height=16, font="TkFixedFont", state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True)

        self.after(100, self.poll)

    def add(self, button: ttk.Button) -> ttk.Button:
        self.buttons.append(button)
        return button

    def button_grid(self, parent, title: str, actions: dict[str, Action]) -> ttk.LabelFrame:
        frame = ttk.LabelFrame(parent, text=title, padding=8)
        frame.pack(fill="x", pady=(0, 8))
        for i, (name, action) in enumerate(actions.items()):
            self.add(
                ttk.Button(
                    frame,
                    text=label(name),
                    command=lambda n=name, a=action: self.start(label(n), a),
                )
            ).grid(row=i // COLUMNS, column=i % COLUMNS, sticky="ew", padx=4, pady=4)
        for c in range(COLUMNS):
            frame.columnconfigure(c, weight=1)
        return frame

    def current_account(self) -> Account:
        return next(a for a in self.accounts if a.name == self.account_var.get())

    def update_details(self) -> None:
        a = self.current_account()
        self.details.configure(text=f"{a.instance}  ·  {a.device}")

    # -- running ---------------------------------------------------------

    def start(self, title: str, action: Action) -> None:
        account = self.current_account()
        self.cancel = threading.Event()
        self.set_busy(True, f"Running: {title} ({account.name})")
        threading.Thread(target=self.worker, args=(account, action), daemon=True).start()

    def worker(self, account: Account, action: Action) -> None:
        try:
            run(account, action, self.cancel)
        finally:
            self.events.put(("done", None))

    def cancel_run(self) -> None:
        self.cancel.set()
        self.status.configure(text="Stopping...")

    def set_busy(self, busy: bool, text: str) -> None:
        self.status.configure(text=text)
        for button in self.buttons:
            button.state(["disabled"] if busy else ["!disabled"])
        self.stop_button.state(["!disabled"] if busy else ["disabled"])

    def poll(self) -> None:
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                self.log.configure(state="normal")
                self.log.insert("end", payload)
                self.log.see("end")
                self.log.configure(state="disabled")
            elif kind == "crop":
                self.save_crop(payload)
            elif kind == "done":
                self.set_busy(False, "Idle")
        self.after(100, self.poll)

    def clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    # -- templates -------------------------------------------------------

    def capture_template(self) -> None:
        """Live screenshot of the selected account, then crop and name it."""

        def grab(s: Session) -> None:
            s.connect()
            s.capture()
            s.log(f"Screenshot saved: {s.save_frame('capture')}")
            self.events.put(("crop", s.frame))

        self.start("Capture template", grab)

    def template_from_file(self) -> None:
        folder = SCREENSHOTS / self.current_account().name
        path = filedialog.askopenfilename(
            parent=self,
            title="Pick a screenshot to crop from",
            initialdir=folder if folder.is_dir() else SCREENSHOTS,
            filetypes=[("PNG", "*.png")],
        )
        if not path:
            return
        image = cv2.imread(path)
        if image is None:
            messagebox.showerror("Error", f"Could not read {path}", parent=self)
            return
        self.save_crop(image)

    def save_crop(self, image: np.ndarray) -> None:
        picked = select_region(image, self.winfo_screenheight() - 150)
        if picked is None:
            return
        crop, (x, y, w, h) = picked
        cx, cy = x + w // 2, y + h // 2
        print(f"Box [{x}, {y}, {w}, {h}]  center [{cx}, {cy}]")

        template_id = TemplateIdDialog(self, checklist.template_choices()).result
        if not template_id:
            print("Not saved as template")
            return
        print(f"Template saved: {vision.save_template(template_id, crop)}")
        if template_id.startswith("nav/"):
            print(f"  -> config/layout.toml [nav]: {template_id.removeprefix('nav/')} = [{cx}, {cy}]")
