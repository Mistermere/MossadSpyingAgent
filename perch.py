"""The companion sitting on top of the mini clock window.

Iris is drawn from assets/iris_front_cut.png. If that file is missing, a blossom is drawn instead.
"""
import os
import sys
import tkinter as tk

from PIL import Image, ImageDraw, ImageFont, ImageTk

KEY = "#010203"  # this colour is see-through on Windows


ARTWORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "iris_front_cut.png")


def _blossom():
    art = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
    draw = ImageDraw.Draw(art)
    try:
        font = ImageFont.truetype("seguiemj.ttf", 72)
        draw.text((48, 48), "🌸", font=font, anchor="mm", embedded_color=True)
    except (OSError, ValueError):
        for x, y in ((48, 24), (71, 41), (62, 68), (34, 68), (25, 41)):
            draw.ellipse((x - 18, y - 18, x + 18, y + 18), fill="#ec4899")
        draw.ellipse((35, 36, 61, 62), fill="#fde68a")
    return art.crop(art.getbbox())


def make_sprite(height):
    """Iris, scaled to the given height in pixels, with her bottom edge at the window's bottom."""
    try:
        art = Image.open(ARTWORK).convert("RGBA")
    except OSError:
        art = _blossom()
    art.thumbnail((height * 10, height))  # keep her proportions
    art.putalpha(art.getchannel("A").point(lambda a: 255 if a > 127 else 0))  # hard edge, no dark fringe
    flat = Image.new("RGB", art.size, KEY)
    flat.paste(art, mask=art)
    return flat


class Perch(tk.Toplevel):
    """A borderless see-through window that stays on the top edge of its host window."""

    def __init__(self, host, scale=1.0, on_poke=None):
        super().__init__(host)
        self.withdraw()
        self.host = host
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=KEY)
        if sys.platform == "win32":
            self.attributes("-transparentcolor", KEY)
        sprite = make_sprite(int(90 * scale))
        self.image = ImageTk.PhotoImage(sprite, master=self)
        self.width, self.height = sprite.size
        self.inset = int(16 * scale)  # distance from the window's left edge
        figure = tk.Label(self, image=self.image, bg=KEY, borderwidth=0)
        figure.pack()
        if on_poke:
            figure.bind("<Button-1>", lambda e: on_poke())

    def place(self):
        x = self.host.winfo_x() + self.inset
        y = max(0, self.host.winfo_y() - self.height + 2)
        self.geometry(f"{self.width}x{self.height}+{x}+{y}")

    def show(self):
        self.place()
        if not self.winfo_viewable():
            self.deiconify()
        self.lift()

    def hide(self):
        if self.winfo_viewable():
            self.withdraw()
