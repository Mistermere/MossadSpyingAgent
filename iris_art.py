"""Iris's pictures: the idle animation rendered from the 3D model (mao.blend).

The frames are numbered PNGs with a see-through background in assets/iris_idle.
"""
import glob
import os

from PIL import Image

IDLE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "iris_idle")
FRAME_MS = 83  # 12 frames a second: every second frame of the 24 fps animation


def load_frames(height, folder=IDLE_DIR):
    """The idle frames scaled to this height, in order. Empty if there are none."""
    frames = []
    for path in sorted(glob.glob(os.path.join(folder, "*.png"))):
        try:
            frame = Image.open(path).convert("RGBA")
        except OSError:
            continue
        frame.thumbnail((height * 10, height))  # keep her proportions
        frames.append(frame)
    return frames
