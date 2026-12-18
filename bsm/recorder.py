"""Record action: a live view of the device. First pick what the next step is,
then do it on the view. Only the steps you pick are recorded. Done saves them as
config/actions/<name>.toml; images go to images/<name>/<image>/.

  Play (not recorded)  click = tap, drag = swipe. To get the game where you want it
  Recognize screen     drag a box around something fixed  -> wait ID [SECONDS]
  Tap / swipe          click = tap, drag = swipe          -> tap X Y / swipe DIR X Y
  Tap image            drag a box around a button         -> tap ID [SECONDS] / tap? ID
  Save image only      drag a box                         -> no step (e.g. go_home/close)
  buttons              Back, Go home, Wait... (always recorded), Undo last

After each recorded step the mode goes back to Play. Each step runs through the
same interpreter as playback, so what gets recorded is what will run. A step
that fails isn't added.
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
from .actions import parse, save_action
from .config import Account, load_settings
from .session import Cancelled, Session, StepFailed

DRAG = 6  # canvas pixels of movement before a press counts as a drag

HELP = (
    "Pick what the next step is, then do it on the picture. Only picked steps are "
    "recorded; afterwards it goes back to Play.\n\n"
    "Usual pattern: Recognize screen (box the title), then Tap image or Tap / swipe."
)

# mode -> radio button text. Box modes take a dragged box; the others a click or drag.
MODES = {
    "play": "Play, not recorded (click = tap, drag = swipe)",
    "wait": "Recognize screen (drag a box around something fixed)",
    "tap": "Tap / swipe (click = tap, drag = swipe)",
    "tap_image": "Tap image (drag a box around a button)",
    "save": "Save image only (drag a box)",
}
BOX_MODES = ("wait", "tap_image", "save")
DEFAULT_NAMES = {"wait": "screen", "tap_image": "button", "save": "image"}


def next_free(action: str, base: str) -> str:
    """screen_1, screen_2, ...: the first name not used in images/<action>/ yet."""
    n = 1
    while vision.exists(f"{action}/{base}_{n}"):
        n += 1
    return f"{base}_{n}"


class ImageDialog(tk.Toplevel):
    """Name the boxed image (and how strict / how long to wait for it)."""

    TITLES = {"wait": "Recognize screen", "tap_image": "Tap image", "save": "Save image only"}

    def __init__(
        self, parent: tk.Misc, mode: str, action: str, choices: dict[str, str],
        default_threshold: float, default_timeout: float,
    ):
        super().__init__(parent)
        self.title(self.TITLES[mode])
        self.transient(parent)
        self.action = action
        self.choices = choices
        self.default_threshold = default_threshold
        self.result: tuple[str, float | None, float | None, bool] | None = None

        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)

        ttk.Label(
            frame, wraplength=420, justify="left",
            text="Name (optional). To add another image to an existing one, pick it from the list, "
            "e.g. go_home/close for a popup's close button:",
        ).pack(anchor="w")
        self.name_var = tk.StringVar(value=next_free(action, DEFAULT_NAMES[mode]))
        combo = ttk.Combobox(frame, textvariable=self.name_var, values=list(choices), width=40)
        combo.pack(fill="x", pady=4)
        combo.focus_set()
        combo.select_range(0, "end")
        self.hint = ttk.Label(frame, foreground="gray", wraplength=420, justify="left")
        self.hint.pack(anchor="w")
        self.name_var.trace_add("write", lambda *_: self.update_hint())

        grid = ttk.Frame(frame)
        grid.pack(fill="x", pady=(10, 0))
        ttk.Label(grid, text="How closely it must match (0-1):").grid(row=0, column=0, sticky="w")
        self.threshold = tk.StringVar()
        ttk.Entry(grid, textvariable=self.threshold, width=8).grid(row=0, column=1, padx=6)
        self.threshold_note = ttk.Label(grid, foreground="gray")
        self.threshold_note.grid(row=0, column=2, sticky="w")

        self.timeout = tk.StringVar()
        self.optional = tk.BooleanVar(value=False)
        if mode != "save":
            ttk.Label(grid, text="Give up after (seconds):").grid(row=1, column=0, sticky="w", pady=(4, 0))
            ttk.Entry(grid, textvariable=self.timeout, width=8).grid(row=1, column=1, padx=6, pady=(4, 0))
            ttk.Label(grid, text=f"empty = {default_timeout:g}. Raise it for loading screens", foreground="gray").grid(
                row=1, column=2, sticky="w", pady=(4, 0)
            )
        if mode == "tap_image":
            ttk.Checkbutton(
                frame, variable=self.optional,
                text="Skip if it's not there (e.g. a reward that's already claimed)",
            ).pack(anchor="w", pady=(8, 0))

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="OK", command=self.ok).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=8)
        self.bind("<Return>", lambda _: self.ok())
        self.bind("<Escape>", lambda _: self.destroy())
        self.update_hint()
        self.grab_set()
        self.wait_window()

    def template_id(self) -> str:
        """A plain name goes into this action's folder; 'other/name' is used as is."""
        name = self.name_var.get().strip()
        return name if "/" in name else f"{self.action}/{name}"

    def update_hint(self) -> None:
        template_id = self.template_id()
        if not vision.ID_PATTERN.fullmatch(template_id):
            self.hint.configure(text="Use lowercase letters, digits and _")
            return
        n = vision.count(template_id)
        saved = f"adds image {n + 1} to images/{template_id}/" if n else f"saved as images/{template_id}/"
        about = self.choices.get(template_id, "")
        self.hint.configure(text=f"Id {template_id}: {saved}" + (f"\n{about}" if about else ""))
        own = vision.match_settings(template_id)
        self.threshold_note.configure(
            text=f"empty = {own['threshold']:g} (its own)" if "threshold" in own
            else f"empty = {self.default_threshold:g} (default)"
        )

    def ok(self) -> None:
        template_id = self.template_id()
        try:
            vision.check_id(template_id)
            text = self.threshold.get().strip()
            threshold = float(text) if text else None
            if threshold is not None and not 0 < threshold <= 1:
                raise ValueError("The match value must be between 0 and 1")
            text = self.timeout.get().strip()
            timeout = float(text) if text else None
            if timeout is not None and timeout <= 0:
                raise ValueError("Seconds must be more than 0")
        except ValueError as error:
            messagebox.showerror("Invalid", str(error), parent=self)
            return
        self.result = (template_id, threshold, timeout, self.optional.get())
        self.destroy()


class Recorder(tk.Toplevel):
    def __init__(
        self, parent: tk.Misc, account: Account, name: str, label: str, on_close: Callable[[str | None], None]
    ):
        super().__init__(parent)
        self.title(f"Record action: {label} ({account.name})")
        self.action = name  # file name, and the folder its images go to
        self.action_label = label
        self.on_close = on_close
        settings = load_settings()
        self.default_threshold = settings.threshold
        self.default_timeout = settings.timeouts["screen"]
        self.steps: list[str] = []
        self.frame: np.ndarray | None = None
        self.photo: ImageTk.PhotoImage | None = None
        self.press: tuple[int, int, np.ndarray] | None = None  # x, y, frame while dragging
        self.busy = True
        self.jobs: queue.Queue[tuple[str, bool]] = queue.Queue()  # (step line, record it?)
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
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<Leave>", lambda _: self.coords.configure(text="x -  y -"))

        side = ttk.Frame(self, padding=12)
        side.pack(side="left", fill="both", expand=True)
        ttk.Label(side, text=HELP, justify="left", wraplength=300).pack(anchor="w")
        self.coords = ttk.Label(side, text="x -  y -", font=("Courier", 14))
        self.coords.pack(anchor="w", pady=(10, 0))
        self.status = ttk.Label(side, text="Connecting...", foreground="gray", wraplength=300)
        self.status.pack(anchor="w", pady=(4, 8))

        modes = ttk.LabelFrame(side, text="Next step (keys 1-5)", padding=6)
        modes.pack(fill="x", pady=(0, 8))
        self.mode = tk.StringVar(value="play")
        for i, (mode, text) in enumerate(MODES.items(), start=1):
            ttk.Radiobutton(modes, text=f"{i}  {text}", value=mode, variable=self.mode).pack(anchor="w")
            self.bind(f"<Key-{i}>", lambda _, m=mode: self.mode.set(m))

        ttk.Label(side, text="Steps").pack(anchor="w")
        self.list = tk.Listbox(side, width=40, height=12, font="TkFixedFont")
        self.list.pack(fill="both", expand=True)

        self.controls: list[ttk.Button] = []
        grid = ttk.Frame(side)
        grid.pack(fill="x", pady=8)
        for i, (text, command) in enumerate(
            [
                ("Back", lambda: self.run("back", record=True)),
                ("Go home", lambda: self.run("home", record=True)),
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
        done = ttk.Button(bottom, text="Done (save)", command=self.done)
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
                    job = self.jobs.get(timeout=s.settings.poll_interval)
                except queue.Empty:
                    job = None
                ok = False
                if job is not None:
                    line, record = job
                    s.log(f"Record: {line}" if record else f"Play: {line}")
                    try:
                        parse(line)(s)
                        ok = True
                    except StepFailed as error:
                        s.log(f"Failed: {error}")
                s.capture()
                self.events.put(("frame", s.frame))
                if job is not None:
                    self.events.put(("step", (line, ok, record)))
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
                line, ok, record = payload
                if ok and record:
                    self.add_step(line)
                    self.mode.set("play")
                    text = f"Recorded: {line}. Pick the next step."
                elif ok:
                    text = "Ready"
                else:
                    text = "That step failed" + (" and wasn't recorded" if record else "") + " (see log)"
                self.set_busy(False, text)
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

    def on_press(self, event: tk.Event) -> None:
        if not self.busy and self.frame is not None:
            self.press = (event.x, event.y, self.frame)

    def on_drag(self, event: tk.Event) -> None:
        self.on_motion(event)
        if not self.press:
            return
        x0, y0, _ = self.press
        self.canvas.delete("overlay")
        if self.mode.get() in BOX_MODES:
            self.canvas.create_rectangle(x0, y0, event.x, event.y, outline="yellow", width=2, tags="overlay")
        else:
            self.canvas.create_line(x0, y0, event.x, event.y, fill="cyan", width=3, arrow="last", tags="overlay")

    def on_release(self, event: tk.Event) -> None:
        if not self.press:
            return
        x0, y0, frame = self.press
        self.press = None
        self.canvas.delete("overlay")
        mode = self.mode.get()
        dx, dy = event.x - x0, event.y - y0
        moved = abs(dx) > DRAG or abs(dy) > DRAG
        if mode in BOX_MODES:
            if moved:
                self.box(mode, frame, (x0, y0), (event.x, event.y))
            else:
                self.status.configure(text="Drag a box around it")
            return
        record = mode == "tap"
        if not moved:
            self.run("tap {} {}".format(*self.to_device(x0, y0)), record)
        else:
            direction = ("right" if dx > 0 else "left") if abs(dx) > abs(dy) else ("down" if dy > 0 else "up")
            self.run("swipe {} {} {}".format(direction, *self.to_device(x0, y0)), record)

    def box(self, mode: str, frame: np.ndarray, a: tuple[int, int], b: tuple[int, int]) -> None:
        x1, y1 = self.to_device(min(a[0], b[0]), min(a[1], b[1]))
        x2, y2 = self.to_device(max(a[0], b[0]), max(a[1], b[1]))
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return
        dialog = ImageDialog(
            self, mode, self.action, checklist.template_choices(), self.default_threshold, self.default_timeout
        )
        if not dialog.result:
            return
        template_id, threshold, timeout, optional = dialog.result
        path = vision.save_template(template_id, crop)
        print(f"Image saved: {path}  box [{x1}, {y1}, {x2 - x1}, {y2 - y1}]  center [{(x1 + x2) // 2}, {(y1 + y2) // 2}]")
        if threshold is not None:
            print(f"Match value {threshold:g} saved: {vision.save_match_settings(template_id, {'threshold': threshold})}")
        if mode == "save":
            self.mode.set("play")
            self.status.configure(text=f"Saved image {template_id}. Pick the next step.")
            return
        seconds = f" {timeout:g}" if timeout else ""
        if mode == "wait":
            self.run(f"wait {template_id}{seconds}", record=True)
        elif optional:
            self.run(f"tap? {template_id}", record=True)
        else:
            self.run(f"tap {template_id}{seconds}", record=True)

    # -- steps ---------------------------------------------------------------

    def run(self, line: str, record: bool) -> None:
        if self.busy:
            return
        parse(line)  # a bad line here is a bug, not a user error
        self.set_busy(True, f"Running: {line}")
        self.jobs.put((line, record))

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
        print(f"Saved action: {save_action(self.action, self.action_label, self.steps)}")
        self.close(self.action)

    def cancel(self) -> None:
        if self.steps and not messagebox.askyesno(
            "Discard?", f"Discard the recorded steps? Images already saved stay in images/{self.action}/.",
            parent=self,
        ):
            return
        self.close(None)

    def close(self, saved: str | None) -> None:
        self.stop.set()
        self.destroy()
        self.on_close(saved)
