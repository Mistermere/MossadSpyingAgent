"""Closing the tab when a website limit is used up.

TabCloser decides when, with no UI. The rest talks to Windows.
"""
import os
import sys
import time

from habits import BROWSER_MARKS

WARNING = 10        # seconds of warning before the tab is closed
SNOOZE = 5 * 60     # what "5 more minutes" buys
OFF_FILE = os.path.join(os.path.expanduser("~"), "tabwise_autoclose_off.txt")


def on_site(title, name):
    """True if the title belongs to a browser window showing this site."""
    low, want = title.replace("\u200b", "").lower(), name.strip().lower()
    if want == "youtube" and "youtube music" in low:
        return False
    return bool(want) and want in low and any(mark in low for mark in BROWSER_MARKS)


class TabCloser:
    def __init__(self, now=time.monotonic):
        self.now = now
        self.deadline = None      # when the warned tab gets closed
        self.snoozed_until = 0.0

    def update(self, over_limit):
        """Call often. over_limit: the tab in front is on a site that is past its limit.
        Returns "warn", "close", "cancel" or None."""
        n = self.now()
        if not over_limit or n < self.snoozed_until:
            if self.deadline is None:
                return None
            self.deadline = None
            return "cancel"
        if self.deadline is None:
            self.deadline = n + WARNING
            return "warn"
        if n >= self.deadline:
            self.deadline = None
            return "close"
        return None

    def snooze(self):
        self.snoozed_until = self.now() + SNOOZE
        self.deadline = None

    def seconds_left(self):
        return 0 if self.deadline is None else max(0, round(self.deadline - self.now()))


def enabled(path=OFF_FILE):
    return not os.path.exists(path)


def set_enabled(on, path=OFF_FILE):
    try:
        if not on:
            open(path, "w").close()
        elif os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def tab_bar_point():
    """(start, end) for the mouse: where it is now, and a spot on the front window's tab bar."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    mouse, box = wintypes.POINT(), wintypes.RECT()
    user32.GetCursorPos(ctypes.byref(mouse))
    if not user32.GetWindowRect(wintypes.HWND(user32.GetForegroundWindow()), ctypes.byref(box)):
        return None
    return (mouse.x, mouse.y), (box.left + min(220, (box.right - box.left) // 2), max(box.top, 0) + 20)


def move_mouse(x, y):
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.SetCursorPos(int(x), int(y))


def press_close_tab():
    """Ctrl+W, sent to whatever window is in front."""
    if sys.platform == "win32":
        import ctypes
        key = ctypes.windll.user32.keybd_event
        key(0x11, 0, 0, 0)  # Ctrl down
        key(0x57, 0, 0, 0)  # W down
        key(0x57, 0, 2, 0)  # W up
        key(0x11, 0, 2, 0)  # Ctrl up
