"""The companion: a small character that keeps the floating timer company and sometimes speaks.

This module decides what she says and when. The mini clock window shows the line in a speech
bubble, and speak_text reads it aloud with the built-in Windows voice.
"""
import random
import subprocess
import sys
import threading
import time

CHARACTER = "🌸"    # the glyph on the mini clock
INTERVAL = 600      # seconds between possible remarks while a timer or stopwatch runs
CHANCE = 0.5        # share of due remarks that actually happen
SHOW_FOR = 7000     # ms a remark stays in its speech bubble

LINES = {
    "start": [
        "Okay, let's focus.",
        "Timer's running. You've got this.",
        "Go on, I'll keep time.",
    ],
    "tick": [
        "Still going. Nice work.",
        "Quick check: still on the right task?",
        "Roll your shoulders. You've been at it a while.",
        "Look how much time has passed.",
        "Water break?",
    ],
    "done": [
        "Time's up. Good work.",
        "That's the bell. Take a break.",
        "Done! Time to stop.",
    ],
}


def speak_text(text):
    """Reads the line aloud with the Windows speech voice. Silent on other systems or on any error."""
    if sys.platform != "win32":
        return
    script = ("Add-Type -AssemblyName System.Speech; "
              "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "$s.Speak([Console]::In.ReadToEnd())")

    def run():
        try:  # the text goes in on stdin, so no quoting problems
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           input=text, text=True, timeout=60,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        except Exception:
            pass

    threading.Thread(target=run, daemon=True).start()


class Companion:
    """Decides what she says while a timer or stopwatch runs. Has no UI of its own."""

    def __init__(self, now=time.monotonic, rng=random, speak=speak_text):
        self.now, self.rng, self.speak_fn = now, rng, speak
        self.muted = False
        self._last = (None, None)  # (mode, state) seen on the previous update
        self._next = 0.0           # when the next remark may come

    def _pick(self, kind, chance):
        if self.rng.random() < chance:
            return self.rng.choice(LINES[kind])
        return None

    def update(self, mode, state):
        """Call on every clock tick with the clock's mode ("Timer", "Stopwatch" or None) and state.
        Returns the line she says now, or None."""
        last_mode, last_state = self._last
        self._last = (mode, state)
        if mode is None:
            return None
        n = self.now()
        if state == "done":
            return self._pick("done", 1.0) if last_state != "done" else None
        if state != "running":
            return None
        if last_mode != mode or last_state != "running":  # just started or resumed
            self._next = n + INTERVAL
            return self._pick("start", CHANCE)
        if n >= self._next:
            self._next = n + INTERVAL
            return self._pick("tick", CHANCE)
        return None

    def speak(self, line):
        if line and not self.muted:
            self.speak_fn(line)
