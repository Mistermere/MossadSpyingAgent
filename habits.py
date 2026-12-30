"""The logic behind Iris's habits: spotting distractions, Pomodoro rounds, the evening recap.

No UI in here. The dashboard asks these objects what to do and shows the result.
"""
import os
import sys
import time

FOCUS_SECONDS = 25 * 60
BREAK_SECONDS = 5 * 60
DISTRACT_AFTER = 5 * 60    # seconds on a distracting site before she says something (and again)
DISTRACT_GRACE = 20        # a shorter look away does not restart the count
REMIND_FIRST = 10 * 60     # first task reminder after opening the app
REMIND_EVERY = 30 * 60
RECAP_HOUR = 20            # the recap comes from this hour on, once a day

SITES = ("YouTube", "Reddit", "TikTok", "Instagram", "Twitch", "Netflix")
BROWSER_MARKS = ("brave", "google chrome", "microsoft edge", "mozilla firefox")
RECAP_FILE = os.path.join(os.path.expanduser("~"), "tabwise_recap.txt")


def foreground_title():
    """Title of the window in front. Empty on other systems or if it cannot be read."""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = wintypes.HWND
        buffer = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(wintypes.HWND(user32.GetForegroundWindow()), buffer, 512)
        return buffer.value
    except Exception:
        return ""


def distracting_site(title):
    """The distracting site open in a browser window with this title, or None."""
    low = title.replace("\u200b", "").lower()
    if not any(mark in low for mark in BROWSER_MARKS) or "youtube music" in low:
        return None
    return next((site for site in SITES if site.lower() in low), None)


class Distraction:
    def __init__(self, now=time.monotonic):
        self.now = now
        self.reset()

    def reset(self):
        self.site, self.since, self.seen = None, 0.0, 0.0

    def update(self, site, watching):
        """Call about once a second. Returns the site name when it is time to call it out."""
        if not watching:
            self.reset()
            return None
        n = self.now()
        if site is None:
            if self.site and n - self.seen > DISTRACT_GRACE:
                self.reset()
            return None
        if self.site is None or n - self.seen > DISTRACT_GRACE:
            self.since = n
        self.site, self.seen = site, n
        if n - self.since >= DISTRACT_AFTER:
            self.since = n
            return site
        return None


class Pomodoro:
    def __init__(self):
        self.active, self.on_break, self.round = False, False, 0

    def start(self):
        """Returns the length of the first focus block."""
        self.active, self.on_break, self.round = True, False, 1
        return FOCUS_SECONDS

    def advance(self):
        """The current block ended. Returns the length of the next one."""
        self.on_break = not self.on_break
        if not self.on_break:
            self.round += 1
        return BREAK_SECONDS if self.on_break else FOCUS_SECONDS

    def stop(self):
        self.active, self.on_break, self.round = False, False, 0

    def label(self):
        return f"{'Break' if self.on_break else 'Focus'}  ·  round {self.round}"


LOG_MARK = "\u23f1"  # starts every journal line written by the task timer


class TaskTimer:
    """Times one task at a time."""

    def __init__(self, now=time.monotonic):
        self.now = now
        self.task_id, self.title, self.began, self.started_at = None, "", 0.0, None

    def start(self, task_id, title, started_at):
        """started_at is the wall-clock datetime, for the journal line."""
        self.task_id, self.title, self.began, self.started_at = task_id, title, self.now(), started_at

    def elapsed(self):
        return int(self.now() - self.began) if self.task_id is not None else 0

    def clear(self):
        self.task_id, self.title, self.started_at = None, "", None


def log_line(title, started_at, ended_at, spent):
    """One journal line for a finished stretch of work; spent is text such as "25m"."""
    return f"{LOG_MARK} {started_at:%H:%M}\u2013{ended_at:%H:%M}  {title}  ({spent})"


def wrote_something(entry):
    """True if the journal entry holds more than the task timer's lines."""
    return any(l.strip() and not l.startswith(LOG_MARK) for l in entry.splitlines())


def recap_due(now, path=RECAP_FILE):
    """True from RECAP_HOUR on, if today's recap has not been shown yet."""
    if now.hour < RECAP_HOUR:
        return False
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip() != now.date().isoformat()
    except OSError:
        return True


def mark_recap(day, path=RECAP_FILE):
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(day)
    except OSError:
        pass


def recap_text(time_text, done, total, top_site, wrote_journal):
    lines = [f"Time tracked today: {time_text}"]
    lines.append(f"Tasks done: {done} of {total}" if total else "Tasks: none set")
    if top_site:
        lines.append(f"Top site: {top_site[0]} ({top_site[1]})")
    lines.append("")
    lines.append("Journal: done. Look at you, documenting things." if wrote_journal
                 else "Your journal is empty. Two lines. I'll wait.")
    return "\n".join(lines)
