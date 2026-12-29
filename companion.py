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

LINES = {  # Iris: pragmatic, unbothered, quietly compassionate, comically unhinged
    "start": [
        "Fine. Clock's on. Don't make it weird.",
        "Starting now. I'm not emotionally invested. Mostly.",
        "Focus time. I have a knife collection and zero patience, so let's go.",
    ],
    "tick": [
        "Still going. Not bad.",
        "Are you working or doomscrolling? Be honest. I'll know.",
        "Drink some water. I'm not asking nicely twice.",
        "Still here. Still judging. Mostly in a supportive way.",
        "You've got this. I've seen worse. I've also done worse. Keep going.",
    ],
    "done": [
        "Time's up. Good. Now go touch grass, you gremlin.",
        "Bell's ringing. Proud of you, don't let it go to your head.",
        "Done. Take a break before I start narrating your life.",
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
