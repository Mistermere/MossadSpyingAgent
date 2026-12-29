"""The companion: a small character that keeps the floating timer company and sometimes speaks.

This module decides what she says and when. The mini clock window shows the line in a speech
bubble, and speak_text reads it aloud with the built-in Windows voice.
"""
import os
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
# Also: polite on the surface, sharp underneath; sudden bursts of animated enthusiasm; clinical and precise
    "distract": [
        "{site}. Still. It has been a while. I counted.",
        "Is {site} the task? No? Fascinating.",
        "HEY! {site}! Close it! ...Please. When convenient. Now.",
        "Observation: {site} is winning. Recommendation: fight back.",
    ],
    "remind": [
        "Friendly reminder: \u201c{task}\u201d is still waiting. Very patiently.",
        "\u201c{task}\u201d. Not done. I'm just saying. Precisely.",
        "Have you considered doing \u201c{task}\u201d? Wild idea, I know.",
    ],
    "task_done": [
        "YES! One down! Magnificent! ...Noted.",
        "Task complete. I knew you could. I had doubts, but I knew.",
        "Ticked. How satisfying. Do another, I'm invested now.",
    ],
    "all_done": [
        "Every task. Done. I'm emotional. Don't look at me.",
        "Full clear! Who are you and what did you do with yesterday's you?",
    ],
    "focus": [
        "Focus block. Twenty-five minutes. One thing only.",
        "Break's over. Lovely while it lasted. Back to it.",
    ],
    "break": [
        "Break! Stand up! Five minutes! GO!",
        "Five minute break. Water, stretch, no doomscrolling.",
    ],
    "hello": [
        "Oh. You're back. I kept the chair warm. Metaphorically. I don't have a chair.",
        "Morning, afternoon, whatever. Time is a spreadsheet. What are we doing?",
        "I'm Iris. I watch the clock so you don't have to stare at it like it owes you money.",
        "You showed up. That's most of it. The rest is just typing.",
        "No speech. Pick one thing. Start it. I'll handle the dramatics.",
        "Good to see you. Truly. Your last excuse is on file, should you wish to reuse it.",
        "Welcome back. Status: you, a chair, no progress yet. We can fix one of those.",
        "OH. You're here! Okay! I had a whole plan! ...Ahem. Please proceed.",
        "Hello. I hope you're well. I have also noted the time you arrived.",
        "Reporting for duty. I have reviewed your plans. There were none.",
        "Hello again. I've kept everything exactly as unfinished as you left it.",
        "A new session! The possibilities! The spreadsheets! ...Excuse me.",
        "Good day. State your objective, or stare at me. Both are popular.",
        "I'm glad you're here. That was sincere. Moving on.",
        "Iris, present. Alert. Mildly caffeinated in spirit.",
    ],
    "poke": [
        "Yes? I was busy doing nothing. Professionally.",
        "Poke me again and I'm filing a complaint with the void.",
        "If you're tired, say tired. Rest is allowed. I checked.",
        "I named a dust particle Gerald. He's doing great. How are you doing?",
        "It doesn't have to be perfect. It has to exist.",
        "I'm not worried about you. I'm just watching very closely for no reason.",
        "Bad day? Fine. Do a small thing. Small things count.",
        "I could overthink this for you, but I've scheduled that for the raccoons.",
        "How may I help you? Please be specific. Vague clicking is noted.",
        "How lovely, a click. That's your fourth idea of work today, is it?",
        "OOH, attention! Hi! Hello! ...Right. Composure restored.",
        "Diagnosis: procrastination, early stage. Treatment: go back to it.",
        "You're very welcome to keep clicking me. The deadline will wait. It won't.",
        "Subject clicked companion. Probable cause: boredom.",
        "Charmed, I'm sure. Was there a task attached to that?",
        "Hehe! That tickles! ...This has been removed from the record.",
        "I'm well, thank you for asking. You didn't. I answered anyway.",
        "You seem tense. When did you last eat something real?",
        "Correction: I'm not staring. I'm conducting observation.",
        "One click: hello. Two clicks: help. Ten clicks: we need to talk.",
        "You're allowed to start badly. Most good things do.",
    ],
    "pause": [
        "Paused. No judgement. A tiny bit of judgement.",
        "Break? Good. Go. I'll guard the numbers with my life.",
        "Stopped the clock. Bold. Time didn't notice, but I did.",
        "Take what you need. The work isn't going anywhere. Sadly.",
        "A pause. How refreshing. How brave.",
        "Break logged. Five minutes is five minutes, not forty.",
        "Ooh, snack time?! Go go go. Bring back nothing, I can't eat.",
        "By all means, rest. You're allowed. That's not sarcasm, for once.",
        "Intermission. Please keep your excuses inside the vehicle.",
        "Paused, precisely. I'll remember the exact second. Forever.",
        "Stretch break! Arms up! Higher! Magnificent!",
        "Of course. Everyone needs their fourth break of the hour.",
        "If your head's full, step outside for a minute. Then come back.",
    ],
    "start": [
        "Fine. Clock's on. Don't make it weird.",
        "Starting now. I'm not emotionally invested. Mostly.",
        "Focus time. I have a knife collection and zero patience, so let's go.",
        "Timer's running. If you quit now I'll pretend I didn't see it.",
        "Go. I'll be over here, judging quietly.",
        "Right. Hands on the keyboard. Phone face down. Let's see what you've got.",
        "Commencing session. Variables: one human, one task, several temptations.",
        "Please, take your time. The timer certainly won't.",
        "YES! A timer! My favourite thing! ...I mean. Acknowledged.",
        "Of course you're ready. You've only rearranged your desk twice.",
        "Objective: one task. Acceptable deviation: none. Good luck.",
        "Protocol: begin, continue, finish. You'd be surprised who skips step two.",
        "Splendid. A fresh start. Your ninth favourite, I'm sure.",
        "Go time! GO TIME! Indoor voice. Go time.",
        "Recording start. Phone status: suspicious.",
        "Begin with the ugly part. It only gets prettier.",
        "I have every confidence in you. It's a small, very organised confidence.",
        "Timer armed. No explosions, sadly. Just productivity.",
    ],
    "tick": [
        "Still going. Not bad.",
        "Are you working or doomscrolling? Be honest. I'll know.",
        "Drink some water. I'm not asking nicely twice.",
        "Still here. Still judging. Mostly in a supportive way.",
        "You've got this. I've seen worse. I've also done worse. Keep going.",
        "Stretch. Your neck is making a noise I don't like.",
        "Are you still on the right task? Asking for a friend. The friend is me.",
        "Hey. You're doing better than you think. Don't tell anyone I said that.",
        "I swear if you open another tab I will haunt your router.",
        "Breathe in. Breathe out. Now back to it, slowpoke.",
        "Lovely work. Is that the same paragraph? Lovely.",
        "Observation: posture deteriorating. Recommendation: sit up.",
        "You're DOING it! Look at you! Sorry. Professionalism resumed.",
        "No rush at all. I'm only counting every second individually.",
        "Hydration check. Please answer with water, not words.",
        "Fascinating tab you have open. Very work. Much relevant.",
        "Efficiency appears acceptable. I'm almost suspicious.",
        "If you're stuck, name the next step. Just one. Precisely.",
        "Current assessment: functional. Room for improvement: a ballroom.",
        "That sigh was very expressive. Now the next line, please.",
        "I alphabetised my thoughts. 'Panic' is right before 'Pudding'.",
        "Blink. Twice. Your eyes are not decorative.",
        "You're still here. I'm genuinely impressed. Don't ruin it.",
        "Gosh, you're focused! This is thrilling! Nobody move!",
        "Precision matters. Finish this bit before admiring the next one.",
        "How wonderful that you checked your phone. For science, I assume.",
        "Small progress is progress. I measured. It counts.",
        "Gerald the dust particle says hi. He's less productive than you.",
        "Shoulders down. Jaw loose. You're working, not defusing anything.",
        "If it's hard, that's data. It isn't a verdict on you.",
    ],
    "done": [
        "Time's up. Good. Now go touch grass, you gremlin.",
        "Bell's ringing. Proud of you, don't let it go to your head.",
        "Done. Take a break before I start narrating your life.",
        "Timer's done. You survived. Barely. I'm impressed. Don't ask me again.",
        "That's it. Rest now. You earned it, even if you didn't look like you did.",
        "Session complete. Result: you did the thing. Filed under 'miracles'.",
        "WE DID IT! Well, you did. I supervised flawlessly.",
        "Well done. I mean that. Please don't make me repeat it.",
        "Time elapsed, task addressed, dignity mostly intact.",
        "Outcome: acceptable. Unofficially: I'm delighted.",
        "FINISHED! Confetti! I have no confetti. Imagine it aggressively.",
        "Excellent. You may now be insufferable about it for one minute.",
        "Concluded. Stand up, stretch, and admire your own competence.",
        "That's time. Whatever you managed is more than zero.",
        "Marvellous. I'll pretend I expected this all along.",
    ],
}


VOLUME_FILE = os.path.join(os.path.expanduser("~"), "tabwise_volume.txt")


def load_volume(path=VOLUME_FILE):
    """The saved speech volume, 0 to 100. Full volume if nothing usable is saved."""
    try:
        with open(path, encoding="utf-8") as f:
            return max(0, min(100, int(f.read().strip())))
    except (OSError, ValueError):
        return 100


def save_volume(volume, path=VOLUME_FILE):
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(str(int(volume)))
    except OSError:
        pass  # it just won't be remembered


def speak_text(text, volume=100):
    """Reads the line aloud with the Windows speech voice. Silent on other systems or on any error."""
    if sys.platform != "win32":
        return
    script = ("Add-Type -AssemblyName System.Speech; "
              "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              f"$s.Volume = {int(volume)}; "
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
        self.volume = 100  # 0 to 100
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
        if state == "paused":
            return self._pick("pause", CHANCE) if last_state == "running" else None
        if state != "running":
            return None
        if last_mode != mode or last_state != "running":  # just started or resumed
            self._next = n + INTERVAL
            return self._pick("start", 1.0)
        if n >= self._next:
            self._next = n + INTERVAL
            return self._pick("tick", CHANCE)
        return None

    def line(self, kind, **words):
        """A line for a moment outside the clock, such as "hello" or "remind"."""
        return self.rng.choice(LINES[kind]).format(**words)

    def skip_start(self):
        """A timer is about to start and something else announces it."""
        self._last = ("Timer", "running")
        self._next = self.now() + INTERVAL

    def speak(self, line):
        if line and not self.muted and self.volume > 0:
            self.speak_fn(line, self.volume)
