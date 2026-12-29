"""The companion sitting on top of the mini clock window.

For now she is a placeholder (a blossom). To give her real artwork, change make_sprite.
"""
import sys
import tkinter as tk

from PIL import Image, ImageDraw, ImageFont, ImageTk

KEY = "#010203"  # this colour is see-through on Windows


def make_sprite(size):
    """The placeholder, trimmed so its bottom edge is where she sits."""
    art = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
    draw = ImageDraw.Draw(art)
    try:
        font = ImageFont.truetype("seguiemj.ttf", 72)
        draw.text((48, 48), "🌸", font=font, anchor="mm", embedded_color=True)
    except (OSError, ValueError):  # no colour emoji font: draw a simple blossom
        for x, y in ((48, 24), (71, 41), (62, 68), (34, 68), (25, 41)):
            draw.ellipse((x - 18, y - 18, x + 18, y + 18), fill="#ec4899")
        draw.ellipse((35, 36, 61, 62), fill="#fde68a")
    art = art.crop(art.getbbox())
    art.thumbnail((size, size))
    art.putalpha(art.getchannel("A").point(lambda a: 255 if a > 127 else 0))  # hard edge, no dark fringe
    flat = Image.new("RGB", art.size, KEY)
    flat.paste(art, mask=art)
    return flat


class Perch(tk.Toplevel):
    """A borderless see-through window that stays on the top edge of its host window."""

    def __init__(self, host, scale=1.0):
        super().__init__(host)
        self.withdraw()
        self.host = host
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=KEY)
        if sys.platform == "win32":
            self.attributes("-transparentcolor", KEY)
        sprite = make_sprite(int(56 * scale))
        self.image = ImageTk.PhotoImage(sprite, master=self)
        self.width, self.height = sprite.size
        self.inset = int(20 * scale)  # distance from the window's left edge
        tk.Label(self, image=self.image, bg=KEY, borderwidth=0).pack()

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
