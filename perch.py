"""The companion sitting on top of the mini clock window.

Iris sits on the edge, playing her idle animation (see iris_art.py). Without the sitting frames she
stands there, and without any frames a blossom is drawn instead.
"""
import sys
import tkinter as tk

from PIL import Image, ImageDraw, ImageFont, ImageTk

from iris_art import FRAME_MS, load_frames, load_sitting

KEY = "#010203"  # this colour is see-through on Windows
SEAT = 0.13      # how far her legs hang below the edge when sitting, as a share of her standing height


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


def make_sprites(frames):
    """These frames made ready for the see-through window."""
    sprites = []
    for art in frames:
        art.putalpha(art.getchannel("A").point(lambda a: 255 if a > 127 else 0))  # hard edge, no dark fringe
        flat = Image.new("RGB", art.size, KEY)
        flat.paste(art, mask=art)
        sprites.append(flat)
    return sprites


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
        tall = int(90 * scale)
        sitting = load_sitting(tall)
        sprites = make_sprites(sitting or load_frames(tall) or [_blossom().resize((tall, tall))])
        self.overlap = int(SEAT * tall) if sitting else 2  # how far she covers the host's top edge
        self.images = [ImageTk.PhotoImage(sprite, master=self) for sprite in sprites]
        self.width, self.height = sprites[0].size
        self.frame = 0
        self.inset = int(16 * scale)  # distance from the window's left edge
        figure = self.figure = tk.Label(self, image=self.images[0], bg=KEY, borderwidth=0)
        figure.pack()
        if on_poke:
            figure.bind("<Button-1>", lambda e: on_poke())
        if len(self.images) > 1:
            self.after(FRAME_MS, self._animate)

    def _animate(self):
        if self.winfo_viewable():
            self.frame = (self.frame + 1) % len(self.images)
            self.figure.configure(image=self.images[self.frame])
        self.after(FRAME_MS, self._animate)

    def place(self):
        x = self.host.winfo_x() + self.inset
        y = max(0, self.host.winfo_y() - self.height + self.overlap)
        self.geometry(f"{self.width}x{self.height}+{x}+{y}")

    def show(self):
        self.place()
        if not self.winfo_viewable():
            self.deiconify()
        self.lift()

    def hide(self):
        if self.winfo_viewable():
            self.withdraw()
