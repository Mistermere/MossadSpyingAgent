"""The companion: a small character that keeps the floating timer company and sometimes speaks.

This module decides what she says and when. The mini clock window shows the line in a speech
bubble, and speak_text reads it aloud with the built-in Windows voice.
"""
import array
import hashlib
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import wave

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
        "Already? Your attention span is thinner than cheap paper.",
        "I see. The moment something mildly interesting appears, everything else is forgotten.",
        "Hmph. So much for resolve. Typical.",
        "You lasted longer than I expected. Barely.",
        "Distracted again. Shall I mix something to sharpen your focus… or just let you fail?",
        "Already wandering? Fascinating. I wonder how long the human brain can survive on pure distraction before it starts… leaking.",
        "Your focus is so fragile I could probably dissolve it with a single drop. Tempting.",
        "Already? Fascinating. Your attention span is shorter than the half-life of some of my faster-acting compounds.",
        "Distracted again. Shall I introduce a controlled variable? Something itchy, perhaps. Purely diagnostic.",
        "You lasted… wow. That’s almost impressive for someone with the discipline of a moth.",
        "Focus shattered. Hypothesis confirmed. Moving on to the ‘annoying stimuli’ phase.",
        "Already?! Already?! Your attention just evaporated! This is incredible data—wait, no, focus! FOCUS!",
        "Distracted again—ha! I knew it! The collapse was faster than last time. Should I introduce a mild irritant next? Asking for science!",
        "Gone. Just like that. Your focus has the structural integrity of wet paper. Fascinating. Terrible. Fascinating.",
        "You lasted—what—forty seconds? I’m vibrating. This is the best failure rate I’ve seen all week!",
        "Already broken. Predictable. Almost disappointing.",
        "Your attention just died. Quietly. Like most things do when left unattended.",
        "Distracted. The data is consistent: you’re fragile under minimal pressure.",
        "Focus lost. I’ll log it as expected system failure.",
        "Already? That was almost impressive in its speed.",
        "Focus lost. Shocking. Truly, no one could have predicted this.",
        "Distracted again. I’ll just update your reliability score to ‘decorative.’",
        "And there it goes. Your attention span continues to set new personal lows.",
        "Already distracted. I’m shocked. Truly.",
        "Focus gone. I’ll just update your reliability score to ‘aspirational.’",
        "And there it is. Right on schedule.",
        "Distracted again. I’ll add it to the growing collection.",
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
    "closing": [
        "Time's up on {site}. I'm closing it. Say your goodbyes.",
        "You set the limit. I'm merely enforcing it. With enthusiasm.",
    ],
    "closed": [
        "Closed. You're welcome.",
        "Tab removed. Clinically. No survivors.",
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
        "You’re back. Don’t waste my time with idle chatter—get to work.",
        "Hmph. Another day of watching you pretend to be productive. Fine.",
        "I was examining something interesting. This had better be worth the interruption.",
        "The app is open. Now stop staring and start something useful.",
        "Ah. You’re still alive. Disappointing… but useful. Let’s begin.",
        "I was just calculating lethal dosages for fun. Don’t mind me.",
        "You’re here. Good. I just mixed something that might improve concentration. Or cause mild hallucinations. Fifty-fifty. Ready?",
        "Oh good, a live subject. I mean—user. Definitely user.",
        "I was mid-experiment. You interrupted. Now you’re part of the data.",
        "You’re here—perfect timing! I just finished cataloguing three new compounds and I’m itching to test focus-related side effects. Let’s go, let’s go!",
        "Finally! I’ve been waiting. Don’t just stand there, open a task before I start improvising stimuli!",
        "Ah! A subject—user! Whatever! Quick, start something before my brain invents a new experiment without you!",
        "Still breathing. Good. I prefer my subjects functional.",
        "You’re back. I was beginning to wonder if I’d have to revise the dosage charts.",
        "Ah. Alive. For now. Let’s not waste the opportunity.",
        "Oh good. You’re back. I was just sitting here recalculating how little I expected from you.",
        "App launched. Try not to waste both our time this session.",
        "Welcome back. I’ll pretend to be surprised when you underperform.",
        "Oh. You’re here. How… expected.",
        "App’s open. I’ll try not to look too invested in the outcome.",
        "Welcome back. I’ll just lower my expectations now and save us both the disappointment later.",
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
        "Stop that. I’m not a toy.",
        "What do you want? Speak properly instead of poking.",
        "If you’re bored, find actual work. Don’t take it out on me.",
        "Hmph. Touch me again and I might slip something unpleasant into your next drink.",
        "Do you treat all your companions this way, or am I special?",
        "…What. I’m listening. Barely.",
        "Touch me again and I’ll slip something in your tea that makes your fingers permanently itchy. Just enough to be annoying.",
        "Do that one more time and I’ll start listing every organ I could theoretically shut down with common household ingredients.",
        "…You’re lucky I’m currently more interested in observation than experimentation.",
        "Stop poking. I’m currently deciding whether your fingers would look better with a localized rash.",
        "Do that again and I’ll start listing every common plant that can shut down motor function. Alphabetically.",
        "Touch me one more time and I’ll interpret it as a request for ‘experimental topical application.’",
        "…You’re lucky I’m more interested in observation right now. That can change.",
        "Poke. Poke. Poke. You’re basically volunteering as a stress-response case study.",
        "Stop—stop—stop poking! Every tap is another data point and I’m already overloaded!",
        "Again?! You’re basically begging for a topical reaction study. Don’t tempt me, I’m this close.",
        "Poke. Poke. Poke. You’re turning yourself into a stress-response case study and I’m delighted.",
        "Do that one more time and I swear I’ll start listing organ-shutdown plants in alphabetical order at top speed.",
        "You’re lucky I’m currently more interested in observation than application. That window is closing fast.",
        "Stop. You’re only making the case for a more permanent solution.",
        "Touch me again and I’ll start listing the ones that don’t leave marks.",
        "Every poke is another reason to escalate the experiment.",
        "You’re testing my patience. I test things that annoy me.",
        "Keep going. I’m already deciding which reaction would be the most educational.",
        "Stop that. I’m an AI, not a stress ball with better vocabulary.",
        "Poking me won’t make you more productive. It just confirms my thesis.",
        "Every tap is another data point in the ‘user has poor impulse control’ study.",
        "Do that again and I’ll start responding exclusively in passive-aggressive status updates.",
        "Oh, you’re still poking. Cute. Ineffective, but cute.",
        "Stop that. It’s not going to make either of us more productive.",
        "Poking me again. I’ll just file that under ‘user needs attention.’",
        "Every tap is another quiet confirmation of my thesis.",
        "Oh, you’re still at it. How persistent. And ineffective.",
        "Do keep going. I’m building quite the data set on impulse control.",
    ],
    "pause": [
        "Paused. No judgement. A tiny bit of judgement.",
        "Break? Good. Go. I'll guard the numbers with my life.",
        "Stopped the clock. Bold. Time didn't notice, but I did.",
        "Take what you need. The work isn't going anywhere. Sadly.",
        "A pause. How refreshing. How brave.",
        "Break logged. Five minutes is five minutes, not forty.",
        "Ooh, snack time?! Go go go. Bring back nothing, I can't eat.",
        "By all means, rest. You're allowed. That's not sarcasm. Maybe.",
        "Intermission. Please keep your excuses inside the vehicle.",
        "Paused, precisely. I'll remember the exact second. Forever.",
        "Stretch break! Arms up! Higher! Magnificent!",
        "Of course. Everyone needs their fourth break of the hour.",
        "If your head's full, step outside for a minute. Then come back.",
        "Pausing already? How fragile.",
        "Fine. Rest if you must. Just don’t call it ‘strategic.’",
        "A break? How luxurious. Some of us work through worse.",
        "Noted. I’ll wait. Don’t take too long—boredom is a kind of poison too.",
        "Paused. Try not to turn this into an indefinite absence.",
        "Pausing. Fine. I’ll just sit here and mentally catalogue every poison that induces temporary paralysis. For science.",
        "Rest if you must. I’ll be inventing a new sleep toxin in the meantime. Purely academic, of course.",
        "Pausing. Fine. I’ll just sit here and invent a new temporary paralysis agent. Don’t mind the muttering.",
        "Rest if you must. I’ll be calculating how little poison it would take to make ‘just five more minutes’ feel like five hours.",
        "A break already? Your willpower is thinner than rice paper. Noted for the records.",
        "Paused. Perfect timing—I just thought of a scent that induces mild existential dread. Want a sample later?",
        "Pausing?! Now?! I was mid-calculation! Fine, fine—use the break. I’ll just invent three new temporary paralysis agents while you’re gone. Productive, right?!",
        "A break already? Your willpower is adorable. Tiny. Fragile. I’m going to study it until it snaps.",
        "Paused. Perfect. Gives me time to refine the ‘make five minutes feel like fifty’ formula. Don’t thank me yet.",
        "Rest if you must! I’ll be over here vibrating with new ideas and absolutely not plotting anything!",
        "Paused. Fine. I’ll use the time to refine something slower-acting.",
        "A break. How human. I’ll be over here adjusting variables that don’t require your cooperation.",
        "Rest if you must. The longer you stay still, the more interesting the observations become.",
        "Paused. Noted. Some toxins work better when the subject is motionless.",
        "Paused. Of course. Wouldn’t want to risk actual progress.",
        "Taking a break already? How disciplined of you.",
        "Paused. I’ll use the time to lower my remaining faith in humanity by another percentage point.",
        "A pause. Fascinating strategy. I’m sure it will solve everything.",
        "Paused. Of course. Wouldn’t want to risk momentum.",
        "Taking a break already? How strategic of you.",
        "Paused. I’ll use the time to adjust my remaining optimism downward.",
        "A pause. I’m sure this will be the one that fixes everything.",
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
        "Finally. Try not to abandon it halfway like last time.",
        "Noted. I’ll observe. Don’t expect praise just for beginning.",
        "Very well. Focus. Distractions are for people with weaker constitutions.",
        "Begin. And don’t come crying to me when it becomes difficult.",
        "A new task… how ordinary. Still, better than doing nothing.",
        "A new task. How quaint. I’ll be over here quietly deciding which toxin pairs best with failure.",
        "Begin. If you succeed, wonderful. If you fail, I have several experimental remedies I’ve been dying to test.",
        "Starting, are we? Excellent. I’ll be taking notes on how long until your resolve collapses. For research.",
        "Begin. If your focus wavers I’ll interpret it as consent for further testing.",
        "A new task… how ordinary. Still, better than the last three that died of neglect.",
        "Do it. And try not to blink weirdly—I’m correlating facial tics with productivity drop-offs.",
        "Yes! A task! Excellent! I’ll be watching very closely. Blink wrong and I’m already drafting hypotheses!",
        "Starting now? Perfect. Don’t you dare lose focus—I have so many variables ready and nowhere to put them!",
        "Begin! Begin! If you finish this one cleanly I might not have to resort to the itchy powder. Probably.",
        "A new task—wonderful! I’ve already mentally assigned it a toxicity rating for failure. Exciting, right?!",
        "Begin. I’ll be measuring how long it takes before something in you gives out.",
        "A new task. I’ll treat it like a controlled exposure. Results should be… informative.",
        "Start. Failure will be noted. Extensively.",
        "Do it. I’ve already calculated the most efficient way your focus could collapse.",
        "A task. How ambitious. I’ll try not to look too hopeful.",
        "Starting something? Bold of you. I’ll be over here managing my expectations downward.",
        "Go ahead. I’ll log the exact moment your motivation realizes it made a mistake.",
        "Beginning a task. I’ll rate your follow-through on a scale from ‘unlikely’ to ‘adorable.’",
        "Starting a task. How lovely. I’ll be right here, not holding my breath.",
        "A new task. I’ll pretend this one will be different.",
        "Go ahead. I’ll log it under ‘optimistic attempts.’",
        "Beginning something. I’ll rate your follow-through somewhere between ‘theoretical’ and ‘decorative.’",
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


def show_time(line):
    """ms a line stays on screen: longer lines get longer to be read."""
    return max(SHOW_FOR, len(line) * 70)


VOICE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice")


def clip_path(line):
    """Where the recording of this line lives. make_voice.py creates these."""
    return os.path.join(VOICE_DIR, hashlib.sha1(line.encode("utf-8")).hexdigest()[:16] + ".wav")


def scaled_clip(path, volume, out):
    """Writes a copy of a 16-bit WAV at this volume (0 to 100) to out and returns out."""
    with wave.open(path, "rb") as source:
        params, frames = source.getparams(), source.readframes(source.getnframes())
    if params.sampwidth != 2:
        raise ValueError("not 16-bit")
    samples = array.array("h", frames)
    samples = array.array("h", (s * int(volume) // 100 for s in samples))
    with wave.open(out, "wb") as target:
        target.setparams(params)
        target.writeframes(samples.tobytes())
    return out


def play_clip(path, volume):
    def run():
        copy = None
        try:
            handle, copy = tempfile.mkstemp(suffix=".wav")
            os.close(handle)
            try:
                sound = scaled_clip(path, volume, copy)
            except (ValueError, wave.Error):  # another format: play it at full volume
                sound = path
            # a separate process, so the timer's alarm and her voice don't cut each other off
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "(New-Object System.Media.SoundPlayer $env:IRIS_CLIP).PlaySync()"],
                           env={**os.environ, "IRIS_CLIP": sound}, timeout=60,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        except Exception:
            pass
        finally:
            if copy:
                try:
                    os.remove(copy)
                except OSError:
                    pass

    threading.Thread(target=run, daemon=True).start()


def speak_text(text, volume=100):
    """Says the line: her recording if there is one, otherwise the Windows speech voice.
    Silent on other systems or on any error."""
    if sys.platform != "win32":
        return
    if os.path.exists(clip_path(text)):
        play_clip(clip_path(text), volume)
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
