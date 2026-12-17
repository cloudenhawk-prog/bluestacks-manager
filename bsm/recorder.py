"""Record action: a live view of the device. What you do on it happens in the
game and is written down as a step; Done saves them as config/actions/<name>.toml.

  click        tap there                                      -> tap X Y
  drag a box   save the box as a template, then choose:
                 wait for it / tap it / tap it if it's there  -> wait ID / tap ID / tap? ID
                 or only save the image (e.g. another buttons/close variant)
  right-drag   swipe that way until the list ends             -> swipe DIR X Y
  buttons      Back, Go home, Wait..., Undo last

Each step runs through the same interpreter as playback, so what gets recorded
is what will run. A step that fails isn't added.
"""

import queue
import threading
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, simpledialog, ttk

import cv2
import numpy as np
from PIL import Image, ImageTk

from . import checklist, vision
from .actions import load_actions, parse, save_action
from .config import Account, load_settings, to_name
from .session import Cancelled, Session, StepFailed

DRAG = 6  # canvas pixels of movement before a press counts as a drag

HELP = (
    "Everything you do here happens in the game.\n\n"
    "Click: tap there\n"
    "Drag a box: make a template, then wait for it or tap it\n"
    "Right-drag: swipe that way until the list ends\n\n"
    "Usual pattern: box the screen's title (Wait for it), then click or box the button."
)


class BoxDialog(tk.Toplevel):
    """What a dragged box becomes: template id, what the step does, and strictness."""

    MODES = {
        "wait": ("Wait for it (recognize this screen)", "screens/"),
        "tap": ("Tap it (wait for it, then tap its center)", "buttons/"),
        "tap?": ("Tap it if it's there (skip if not)", "buttons/"),
        "save": ("Only save the image (no step)", ""),
    }

    def __init__(self, parent: tk.Misc, choices: dict[str, str], default_threshold: float):
        super().__init__(parent)
        self.title("Template from box")
        self.transient(parent)
        self.choices = choices
        self.default_threshold = default_threshold
        self.result: tuple[str, str, float | None] | None = None

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)

        self.mode = tk.StringVar(value="wait")
        for mode, (text, _) in self.MODES.items():
            ttk.Radiobutton(frame, text=text, value=mode, variable=self.mode, command=self.on_mode).pack(anchor="w")

        ttk.Label(frame, text="Template id (kind/name). Pick one to add a variant, or type a new one:").pack(
            anchor="w", pady=(10, 0)
        )
        self.id = tk.StringVar(value="screens/")
        combo = ttk.Combobox(frame, textvariable=self.id, values=list(choices), width=40)
        combo.pack(fill="x", pady=4)
        combo.focus_set()
        combo.icursor("end")
        self.hint = ttk.Label(frame, foreground="gray", wraplength=420, justify="left")
        self.hint.pack(anchor="w")
        self.id.trace_add("write", lambda *_: self.update_hint())

        row = ttk.Frame(frame)
        row.pack(fill="x", pady=(10, 0))
        ttk.Label(row, text="Threshold (0-1):").pack(side="left")
        self.threshold = tk.StringVar()
        ttk.Entry(row, textvariable=self.threshold, width=8).pack(side="left", padx=6)
        ttk.Label(row, text="empty = leave as is", foreground="gray").pack(side="left")

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="OK", command=self.ok).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=8)
        self.bind("<Return>", lambda _: self.ok())
        self.bind("<Escape>", lambda _: self.destroy())
        self.update_hint()
        self.grab_set()
        self.wait_window()

    def on_mode(self) -> None:
        current = self.id.get().strip()
        if current in ("", *(prefix for _, prefix in self.MODES.values())):
            self.id.set(self.MODES[self.mode.get()][1])

    def update_hint(self) -> None:
        template_id = self.id.get().strip()
        own = vision.match_settings(template_id) if vision.ID_PATTERN.fullmatch(template_id) else {}
        strict = f"threshold {own['threshold']:g} (own)" if "threshold" in own else f"threshold {self.default_threshold:g} (default)"
        self.hint.configure(text=f"{self.choices.get(template_id, 'New id')}\nNow: {strict}")

    def ok(self) -> None:
        template_id = self.id.get().strip()
        try:
            vision.check_id(template_id)
            text = self.threshold.get().strip()
            threshold = float(text) if text else None
            if threshold is not None and not 0 < threshold <= 1:
                raise ValueError("Threshold must be between 0 and 1")
        except ValueError as error:
            messagebox.showerror("Invalid", str(error), parent=self)
            return
        self.result = (self.mode.get(), template_id, threshold)
        self.destroy()


class Recorder(tk.Toplevel):
    def __init__(self, parent: tk.Misc, account: Account, on_close: Callable[[str | None], None]):
        super().__init__(parent)
        self.title(f"Record action ({account.name})")
        self.on_close = on_close
        self.default_threshold = load_settings().threshold
        self.steps: list[str] = []
        self.frame: np.ndarray | None = None
        self.photo: ImageTk.PhotoImage | None = None
        self.press: tuple[int, int, int, np.ndarray] | None = None  # button, x, y, frame while dragging
        self.busy = True
        self.jobs: queue.Queue[str] = queue.Queue()
        self.events: queue.Queue = queue.Queue()
        self.stop = threading.Event()

        self.view_h = max(400, self.winfo_screenheight() - 200)
        self.scale = self.view_h / 1920

        self.canvas = tk.Canvas(
            self, width=round(1080 * self.scale), height=self.view_h, bg="black", cursor="crosshair",
            highlightthickness=0,
        )
        self.canvas.pack(side="left")
        self.image_item = self.canvas.create_image(0, 0, anchor="nw")
        self.text_item = self.canvas.create_text(
            round(540 * self.scale), self.view_h // 2, text="Connecting...", fill="white"
        )
        for button in (1, 3):
            self.canvas.bind(f"<ButtonPress-{button}>", lambda e, b=button: self.on_press(e, b))
            self.canvas.bind(f"<B{button}-Motion>", self.on_drag)
            self.canvas.bind(f"<ButtonRelease-{button}>", self.on_release)
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<Leave>", lambda _: self.coords.configure(text="x -  y -"))

        side = ttk.Frame(self, padding=12)
        side.pack(side="left", fill="both", expand=True)
        ttk.Label(side, text=HELP, justify="left", wraplength=280).pack(anchor="w")
        self.coords = ttk.Label(side, text="x -  y -", font=("Courier", 14))
        self.coords.pack(anchor="w", pady=(10, 0))
        self.status = ttk.Label(side, text="Connecting...", foreground="gray", wraplength=280)
        self.status.pack(anchor="w", pady=(4, 8))

        ttk.Label(side, text="Steps").pack(anchor="w")
        self.list = tk.Listbox(side, width=36, height=14, font="TkFixedFont")
        self.list.pack(fill="both", expand=True)

        self.controls: list[ttk.Button] = []
        grid = ttk.Frame(side)
        grid.pack(fill="x", pady=8)
        for i, (text, command) in enumerate(
            [
                ("Back", lambda: self.run("back")),
                ("Go home", lambda: self.run("home")),
                ("Wait...", self.add_sleep),
                ("Undo last", self.undo),
            ]
        ):
            button = ttk.Button(grid, text=text, command=command)
            button.grid(row=i // 2, column=i % 2, sticky="ew", padx=2, pady=2)
            self.controls.append(button)
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        bottom = ttk.Frame(side)
        bottom.pack(fill="x")
        done = ttk.Button(bottom, text="Done...", command=self.done)
        done.pack(side="right")
        self.controls.append(done)
        ttk.Button(bottom, text="Cancel", command=self.cancel).pack(side="right", padx=8)

        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.set_busy(True, "Connecting...")
        threading.Thread(target=self.worker, args=(account,), daemon=True).start()
        self.after(100, self.poll)

    # -- worker thread: runs steps and keeps the view fresh ---------------

    def worker(self, account: Account) -> None:
        try:
            s = Session(account, self.stop)
            s.connect()
            while not self.stop.is_set():
                try:
                    line = self.jobs.get(timeout=s.settings.poll_interval)
                except queue.Empty:
                    line = None
                ok = False
                if line is not None:
                    s.log(f"Record: {line}")
                    try:
                        parse(line)(s)
                        ok = True
                    except StepFailed as error:
                        s.log(f"Not recorded: {error}")
                s.capture()
                self.events.put(("frame", s.frame))
                if line is not None:
                    self.events.put(("step", line if ok else None))
        except Cancelled:
            pass
        except Exception as error:
            print(f"Recorder stopped: {error!r}", flush=True)
            self.events.put(("error", repr(error)))

    # -- UI thread ---------------------------------------------------------

    def poll(self) -> None:
        if not self.winfo_exists():
            return
        frame = None
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "frame":
                frame = payload
            elif kind == "step":
                if payload:
                    self.add_step(payload)
                self.set_busy(False, "Ready" if payload else "That step failed and wasn't recorded (see log)")
            elif kind == "error":
                messagebox.showerror("Recorder stopped", payload, parent=self)
                self.close(None)
                return
        if frame is not None and self.press is None:  # don't swap the picture under a drag
            if self.frame is None:
                self.set_busy(False, "Ready")
            self.show(frame)
        self.after(100, self.poll)

    def show(self, frame: np.ndarray) -> None:
        self.frame = frame
        self.scale = self.view_h / frame.shape[0]
        small = cv2.resize(frame, None, fx=self.scale, fy=self.scale, interpolation=cv2.INTER_AREA)
        self.photo = ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB)), master=self)
        self.canvas.configure(width=small.shape[1])
        self.canvas.itemconfigure(self.image_item, image=self.photo)
        self.canvas.itemconfigure(self.text_item, text="")

    def set_busy(self, busy: bool, text: str) -> None:
        self.busy = busy
        self.status.configure(text=text)
        for button in self.controls:
            button.state(["disabled"] if busy else ["!disabled"])

    def to_device(self, x: int, y: int) -> tuple[int, int]:
        height, width = self.frame.shape[:2]
        return min(max(round(x / self.scale), 0), width - 1), min(max(round(y / self.scale), 0), height - 1)

    # -- mouse ---------------------------------------------------------------

    def on_motion(self, event: tk.Event) -> None:
        if self.frame is not None:
            x, y = self.to_device(event.x, event.y)
            self.coords.configure(text=f"x {x}  y {y}")

    def on_press(self, event: tk.Event, button: int) -> None:
        if not self.busy and self.frame is not None:
            self.press = (button, event.x, event.y, self.frame)

    def on_drag(self, event: tk.Event) -> None:
        self.on_motion(event)
        if not self.press:
            return
        button, x0, y0, _ = self.press
        self.canvas.delete("overlay")
        if button == 1:
            self.canvas.create_rectangle(x0, y0, event.x, event.y, outline="yellow", width=2, tags="overlay")
        else:
            self.canvas.create_line(x0, y0, event.x, event.y, fill="cyan", width=3, arrow="last", tags="overlay")

    def on_release(self, event: tk.Event) -> None:
        if not self.press:
            return
        button, x0, y0, frame = self.press
        self.press = None
        self.canvas.delete("overlay")
        dx, dy = event.x - x0, event.y - y0
        moved = abs(dx) > DRAG or abs(dy) > DRAG
        if button == 1 and not moved:
            self.run("tap {} {}".format(*self.to_device(x0, y0)))
        elif button == 1:
            self.box(frame, (x0, y0), (event.x, event.y))
        elif moved:
            direction = ("right" if dx > 0 else "left") if abs(dx) > abs(dy) else ("down" if dy > 0 else "up")
            self.run("swipe {} {} {}".format(direction, *self.to_device(x0, y0)))

    def box(self, frame: np.ndarray, a: tuple[int, int], b: tuple[int, int]) -> None:
        x1, y1 = self.to_device(min(a[0], b[0]), min(a[1], b[1]))
        x2, y2 = self.to_device(max(a[0], b[0]), max(a[1], b[1]))
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return
        dialog = BoxDialog(self, checklist.template_choices(), self.default_threshold)
        if not dialog.result:
            return
        mode, template_id, threshold = dialog.result
        path = vision.save_template(template_id, crop)
        print(f"Template saved: {path}  box [{x1}, {y1}, {x2 - x1}, {y2 - y1}]  center [{(x1 + x2) // 2}, {(y1 + y2) // 2}]")
        if threshold is not None:
            print(f"Threshold {threshold:g} saved: {vision.save_match_settings(template_id, {'threshold': threshold})}")
        if mode != "save":
            self.run(f"{mode} {template_id}")

    # -- steps ---------------------------------------------------------------

    def run(self, line: str) -> None:
        if self.busy:
            return
        parse(line)  # a bad line here is a bug, not a user error
        self.set_busy(True, f"Running: {line}")
        self.jobs.put(line)

    def add_step(self, line: str) -> None:
        self.steps.append(line)
        self.list.insert("end", f"{len(self.steps):2}. {line}")
        self.list.see("end")

    def add_sleep(self) -> None:
        seconds = simpledialog.askfloat(
            "Wait", "Seconds to wait (only when there's nothing to recognize):", parent=self, minvalue=0.1
        )
        if seconds:
            self.add_step(f"sleep {seconds:g}")

    def undo(self) -> None:
        if self.steps:
            line = self.steps.pop()
            self.list.delete("end")
            self.status.configure(text=f"Removed '{line}'. The game itself isn't undone.")

    def done(self) -> None:
        if not self.steps:
            messagebox.showinfo("Nothing recorded", "Record at least one step first.", parent=self)
            return
        title = simpledialog.askstring(
            "Save action", "Name this action (e.g. Enter Game, Daily Quest A):", parent=self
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
            messagebox.showerror("Name taken", f"'{name}' is a built-in step. Pick another name.", parent=self)
            return
        if name in existing and not messagebox.askyesno(
            "Replace?", f"Action '{name}' exists. Replace it?", parent=self
        ):
            return
        print(f"Saved action: {save_action(name, title.strip(), self.steps)}")
        self.close(name)

    def cancel(self) -> None:
        if self.steps and not messagebox.askyesno("Discard?", "Discard the recorded steps?", parent=self):
            return
        self.close(None)

    def close(self, saved: str | None) -> None:
        self.stop.set()
        self.destroy()
        self.on_close(saved)
