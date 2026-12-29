"""The companion as a figure that walks along the bottom of the desktop.

For now she is a placeholder (a blossom). To give her real artwork, change make_sprites.
"""
import random
import sys
import tkinter as tk

from PIL import Image, ImageDraw, ImageFont, ImageTk

SIZE = 96        # px, width and height of the figure
SPEED = 2        # px per frame
FRAME_MS = 40    # time between frames
KEY = "#010203"  # this colour is see-through on Windows


class Stroll:
    """Where she is along the screen: she walks to a spot, rests, then picks another. No UI."""

    def __init__(self, left, right, rng=random):
        self.rng = rng
        self.left, self.right = left, max(left, right)
        self.x = self.target = self.right
        self.rest = 25    # frames left to stand still
        self.steps = 0    # frames walked, drives the bobbing
        self.facing = -1  # -1 left, 1 right

    @property
    def walking(self):
        return self.rest == 0

    def step(self):
        if self.rest > 0:
            self.rest -= 1
            if self.rest == 0:
                self.target = self.rng.randint(self.left, self.right)
                self.facing = 1 if self.target > self.x else -1
            return
        gap = self.target - self.x
        if abs(gap) <= SPEED:
            self.x = self.target
            self.rest = self.rng.randint(50, 200)  # 2 to 8 seconds
            self.steps = 0
        else:
            self.x += SPEED if gap > 0 else -SPEED
            self.steps += 1

    def move_to(self, x):
        """She was dragged: stay there for a moment."""
        self.x = self.target = min(max(x, self.left), self.right)
        self.rest, self.steps = 75, 0


def make_sprites():
    """The placeholder, facing left and right, with a hard edge so no dark fringe shows."""
    art = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(art)
    try:
        font = ImageFont.truetype("seguiemj.ttf", 72)
        draw.text((SIZE // 2, SIZE // 2), "🌸", font=font, anchor="mm", embedded_color=True)
    except (OSError, ValueError):  # no colour emoji font: draw a simple blossom
        for x, y in ((48, 24), (71, 41), (62, 68), (34, 68), (25, 41)):
            draw.ellipse((x - 18, y - 18, x + 18, y + 18), fill="#ec4899")
        draw.ellipse((35, 36, 61, 62), fill="#fde68a")
    art.putalpha(art.getchannel("A").point(lambda a: 255 if a > 127 else 0))
    flat = Image.new("RGB", art.size, KEY)
    flat.paste(art, mask=art)
    return {-1: flat, 1: flat.transpose(Image.FLIP_LEFT_RIGHT)}


def work_area(window):
    """(left, right, bottom) of the screen, leaving out the taskbar."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0):
            return rect.left, rect.right, rect.bottom
    return 0, window.winfo_screenwidth(), window.winfo_screenheight()


class DesktopWalker(tk.Toplevel):
    """Borderless see-through window holding the figure, plus her speech bubble.

    Drag her to move her, double-click to open the app, right-click for the menu.
    """

    def __init__(self, master, on_open, on_mute, on_dismiss, show_for):
        super().__init__(master)
        self.withdraw()
        self.show_for = show_for
        self.on_open = on_open
        self._borderless(self)
        self.configure(bg=KEY)
        if sys.platform == "win32":
            self.attributes("-transparentcolor", KEY)

        self.images = {side: ImageTk.PhotoImage(img, master=self) for side, img in make_sprites().items()}
        self.canvas = tk.Canvas(self, width=SIZE, height=SIZE + 8, bg=KEY, highlightthickness=0)
        self.canvas.pack()
        self.sprite = self.canvas.create_image(0, 8, anchor="nw", image=self.images[-1])

        self.bubble = tk.Toplevel(self)
        self.bubble.withdraw()
        self._borderless(self.bubble)
        self.bubble.configure(bg="#3b2a73")
        self.text = tk.Label(self.bubble, bg="#13131a", fg="white", font=("Segoe UI", 11),
                             wraplength=260, justify="left", padx=12, pady=8)
        self.text.pack(padx=1, pady=1)

        self.menu = tk.Menu(self, tearoff=False)
        self.menu.add_command(label="Open Tabwise", command=on_open)
        self.menu.add_command(label="Mute / unmute", command=on_mute)
        self.menu.add_command(label="Send her away", command=on_dismiss)

        left, right, bottom = work_area(self)
        self.stroll = Stroll(left, right - SIZE)
        self.y = bottom - SIZE - 8
        self._loop_id = self._hide_id = self._drag_from = None

        self.canvas.bind("<ButtonPress-1>", self._grab)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._drop)
        self.canvas.bind("<Double-Button-1>", lambda e: self.on_open())
        self.canvas.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))

    @staticmethod
    def _borderless(window):
        window.overrideredirect(True)
        window.attributes("-topmost", True)

    def owns(self, widget):
        return widget.winfo_toplevel() in (self, self.bubble)

    def show(self):
        if self._loop_id is None:
            self._place()
            self.deiconify()
            self._animate()

    def hide(self):
        if self._loop_id is not None:
            self.after_cancel(self._loop_id)
            self._loop_id = None
            self._hide_bubble()
            self.withdraw()

    def say(self, line):
        self.text.configure(text=line)
        if self._hide_id is not None:
            self.after_cancel(self._hide_id)
        self.bubble.deiconify()
        self._place()
        self._hide_id = self.after(self.show_for, self._hide_bubble)

    def _hide_bubble(self):
        if self._hide_id is not None:
            self.after_cancel(self._hide_id)
            self._hide_id = None
        self.bubble.withdraw()

    def _animate(self):
        # she stands still while talking or being dragged
        if self._drag_from is None and self._hide_id is None:
            self.stroll.step()
        self._place()
        self._loop_id = self.after(FRAME_MS, self._animate)

    def _place(self):
        walk = self.stroll
        bob = 8 if walk.walking and (walk.steps // 6) % 2 else 0
        self.canvas.itemconfigure(self.sprite, image=self.images[walk.facing])
        self.canvas.coords(self.sprite, 0, 8 - bob)
        self.geometry(f"+{int(walk.x)}+{int(self.y)}")
        if self._hide_id is not None or self.bubble.winfo_viewable():
            self.bubble.update_idletasks()
            width, height = self.bubble.winfo_reqwidth(), self.bubble.winfo_reqheight()
            x = min(max(walk.x + SIZE // 2 - width // 2, walk.left), walk.right + SIZE - width)
            self.bubble.geometry(f"+{int(x)}+{int(self.y - height - 4)}")

    def _grab(self, event):
        self._drag_from = event.x_root - self.winfo_x()

    def _drag(self, event):
        if self._drag_from is not None:
            self.stroll.move_to(event.x_root - self._drag_from)
            self._place()

    def _drop(self, _event):
        self._drag_from = None
