"""Calm Down! - a side-scrolling biofeedback game.

You're on a peaceful walk. The world has other plans. The character keeps
walking no matter what; your job is to stay calm (or get calm again) while
the street around you gets more and more ridiculous.

Calmness comes from the backend's relative relaxation reading (0-100,
smoothed here to stop it jittering). Staying at or above your own baseline
keeps the walk moving at full speed and earns points fast; dropping below it
only slows things down, it never ends the game or resets progress, and
recovering back to calm is rewarded on its own. Run with --eeg to use the
headset; without it, UP/DOWN simulate the reading.
"""

import array
import math
import random
import sys
import threading

import pygame

import sounds
from controls import (
    EEGArtifactButton,
    EEGClient,
    SpacebarButton,
    StartScreen,
    draw_calibration_popup,
    open_game_window,
    present,
    use_eeg,
    wants_quit,
)

WIDTH, HEIGHT = 900, 560

# ---------------------------------------------------------------------------
# The scene is three stacked bands, like a real street cross-section: sky on
# top (only flying things live here), the sidewalk where the character walks
# (passers-by, a loose dog, a near-miss cyclist), and the street in front of
# them, below the curb, where vehicles and parades pass by.
# ---------------------------------------------------------------------------
FPS = 60
SIDEWALK_Y = 380        # ground level for the character and sidewalk events
CURB_Y = SIDEWALK_Y + 14
STREET_Y = CURB_Y       # the road starts right at the curb
AIR_LANE_Y = (90, 150)                      # two altitudes for things in the sky
SIDEWALK_LANE_Y = (SIDEWALK_Y,)             # a single pedestrian lane
STREET_LANE_Y = (STREET_Y + 62, STREET_Y + 135)   # far/near traffic lane, low enough that nothing reaches the curb
LAYER_LANE_Y = {"air": AIR_LANE_Y, "sidewalk": SIDEWALK_LANE_Y, "street": STREET_LANE_Y}
LANE_COUNTS = {layer: len(lanes) for layer, lanes in LAYER_LANE_Y.items()}
LAYER_SPEED = {"air": 50.0, "sidewalk": 120.0, "street": 200.0}
LAYER_LIFETIME = {"air": 5.0, "sidewalk": 6.5, "street": 4.0}

# ---------------------------------------------------------------------------
# Configurable knobs. Tune these to change pacing/difficulty without touching
# the rest of the logic.
# ---------------------------------------------------------------------------
SMOOTHING_ALPHA = 0.06        # EMA weight for new calmness readings (lower = smoother, slower to react)
DEFAULT_CALM_THRESHOLD = 55.0  # used until the in-game baseline sets a personal one
BASELINE_SECONDS = 6.0         # how long after the first blink is spent measuring the player's resting level
BASELINE_MARGIN = 4.0          # the personal threshold sits this many points below the measured baseline
THRESHOLD_MIN, THRESHOLD_MAX = 25.0, 80.0

WALK_DISTANCE = 7200.0        # world units to cover to finish the walk
BASE_WALK_SPEED = 95.0        # world units/sec while calm
DISTRESSED_SPEED_MULT = 0.22  # the walk still creeps forward while distressed, it never stops
SCORE_RATE_CALM = 16.0        # points/sec while calm
SCORE_RATE_DISTRESSED = 3.0   # points/sec while distressed (small, so recovering still matters most)
RECOVERY_BONUS = 60           # points for each time calm is regained after a dip

RESTART_GUARD_SEC = 2.0
GAME_VOLUME_STEP = 0.1

# distance fractions where each stage begins: Mild, Moderate, Chaotic, Absurd
STAGE_BOUNDARIES = (0.0, 0.25, 0.55, 0.8)
STAGE_NAMES = ("Mild", "Moderate", "Chaotic", "Absurd")
STAGE_SPAWN_GAP = ((3.2, 5.5), (2.0, 3.6), (1.1, 2.2), (0.6, 1.3))   # seconds between event spawns, per stage
STAGE_MULTI_CHANCE = (0.0, 0.08, 0.18, 0.35)   # chance a spawn brings a second, independent event along with it

AMBIENT_LINES = {
    0: ["What a lovely day for a walk.", "Birds are singing. Nice."],
    1: ["This is fine.", "Totally manageable."],
    2: ["Everything is fine.", "Just keep walking."],
    3: ["Uhm...okay.", "Inner peace is a choice, apparently.", "Sure. Why not."],
}

# regulatory signs use their real US shape and colour; "name" signs are the joke street names
SIGN_DEFS = [
    {"kind": "name", "text": "Normal St"},
    {"kind": "name", "text": "Chill Ave"},
    {"kind": "name", "text": "Quiet Ln"},
    {"kind": "name", "text": "Zen Blvd"},
    {"kind": "name", "text": "Peaceful Pkwy"},
    {"kind": "name", "text": "One Way (sort of)"},
    {"kind": "name", "text": "Merge Ahead, good luck"},
    {"kind": "stop", "text": "STOP", "joke": "(or don't)"},
    {"kind": "yield", "text": "YIELD", "joke": "...to chaos"},
]


def _event(name, tier, lines, kind, layer, sound, speed=None, lifetime=None):
    return {
        "name": name, "tier": tier, "lines": lines, "kind": kind, "layer": layer,
        "sound": sound, "speed": speed, "lifetime": lifetime,
    }


# Flying things stay in the sky; everyone and everything else is grounded on the
# sidewalk (where the character walks) or the street in front of them.
EVENT_DEFS = [
    _event("Barking Dog", 0, ["Oh, hello there.", "Just a friendly bark."], "dog", "sidewalk", "dog_bark"),
    _event("Cyclist Bell", 0, ["Ding ding! Lovely.", "On your left. Or right."], "bike", "sidewalk", "bike_bell"),
    _event("Passing Car", 0, ["Vroom. Fine. Whatever."], "car", "street", "car_pass"),
    _event("Noisy Neighbor", 0, ["That's a lot of lawn mowing."], "house", "sidewalk", "lawnmower"),
    _event("Car Horn", 1, ["Was that necessary?", "Okay then."], "horn", "street", "car_horn"),
    _event("Construction Crew", 1, ["Right on schedule, I see."], "hardhat", "street", "jackhammer"),
    _event("People Arguing", 1, ["Not my business. Walking.", "This is fine."], "argue", "sidewalk", "argue"),
    _event("Someone Blasting Music", 1, ["Catchy, actually."], "boombox", "sidewalk", "boombox_beat"),
    _event("Minor Car Accident", 2, ["Everyone seems okay. Moving on."], "crash", "street", "crash"),
    _event("Emergency Vehicle", 2, ["Everything is fine."], "siren", "street", "siren_wail"),
    _event("Marching Band", 2, ["A parade! For me? How nice."], "band", "street", "marching_band"),
    _event("Street Parade", 2, ["So many balloons. So loud."], "parade", "street", "parade_march"),
    _event("People Running Around", 2, ["That seems important. Not stopping."], "runner", "sidewalk", "panic"),
    _event("Escaped Zoo Animal", 3, ["Uhm...okay.", "That is a large animal."], "zoo", "street", "roar"),
    _event("Spontaneous Fireworks", 3, ["Inner peace is a choice, apparently."], "fireworks", "air", "firework",
           speed=20.0, lifetime=3.2),
    _event("Marching Band Collides With Parade", 3, ["That's one way to merge two parades."], "collision",
           "street", "collision_crash"),
    _event("UFO Sighting", 3, ["Huh. Didn't see that coming.", "Sure. Why not."], "ufo", "air", "ufo_hum"),
]
MULTI_EVENT = _event("Everything At Once", 3, ["I just want to finish my walk."], "multi", None, None)

# ---------------------------------------------------------------------------
# Sound effects. There are no recorded files for these events, so each one is
# synthesized to imitate the real thing: oscillators, filtered noise and
# envelopes, mixed on a timeline. Samples are floats in -1..1 until the end.
# ---------------------------------------------------------------------------
TWO_PI = 2 * math.pi


def _blank(rate, seconds):
    return [0.0] * int(rate * seconds)


def _osc(rate, seconds, f_start=0.0, f_end=None, wave="sine", vib_rate=0.0, vib_depth=0.0, glide="lin",
         freq_fn=None):
    """One oscillator. freq_fn(t) overrides the start/end glide for custom pitch curves."""
    n = int(rate * seconds)
    f_end = f_start if f_end is None else f_end
    out = [0.0] * n
    phase = 0.0
    for i in range(n):
        t = i / rate
        if freq_fn is not None:
            f = freq_fn(t)
        elif glide == "exp":
            f = f_start * (f_end / f_start) ** (i / n)
        else:
            f = f_start + (f_end - f_start) * (i / n)
        if vib_depth:
            f += vib_depth * math.sin(TWO_PI * vib_rate * t)
        phase = (phase + f / rate) % 1.0
        if wave == "sine":
            out[i] = math.sin(TWO_PI * phase)
        elif wave == "saw":
            out[i] = 2.0 * phase - 1.0
        else:
            out[i] = 1.0 if phase < 0.5 else -1.0
    return out


def _noise(rate, seconds):
    return [random.uniform(-1.0, 1.0) for _ in range(int(rate * seconds))]


def _lowpass(xs, rate, cutoff):
    a = 1.0 - math.exp(-TWO_PI * cutoff / rate)
    y = 0.0
    out = [0.0] * len(xs)
    for i, x in enumerate(xs):
        y += a * (x - y)
        out[i] = y
    return out


def _highpass(xs, rate, cutoff):
    return [x - low for x, low in zip(xs, _lowpass(xs, rate, cutoff))]


def _shape(xs, rate, attack=0.005, decay=None, release=0.01):
    """Envelope: linear attack, optional exponential decay, short release at the end."""
    n = len(xs)
    a_n = max(1, int(attack * rate))
    r_n = max(1, int(release * rate))
    out = [0.0] * n
    for i, x in enumerate(xs):
        env = min(1.0, i / a_n, (n - i) / r_n)
        if decay:
            env *= math.exp(-(i / rate) / decay)
        out[i] = x * env
    return out


def _mix(*layers):
    """Sum (samples, gain) layers that all start at time zero."""
    out = [0.0] * max(len(samples) for samples, _ in layers)
    for samples, gain in layers:
        for i, x in enumerate(samples):
            out[i] += x * gain
    return out


def _add(dst, src, at, rate, gain=1.0):
    """Mix src into dst starting at `at` seconds, growing dst if needed."""
    start = int(at * rate)
    if start + len(src) > len(dst):
        dst.extend([0.0] * (start + len(src) - len(dst)))
    for i, x in enumerate(src):
        dst[start + i] += x * gain
    return dst


def _kick(rate):
    return _shape(_osc(rate, 0.25, 150, 42, glide="exp"), rate, attack=0.001, decay=0.09)


def _snare(rate):
    return _mix((_shape(_highpass(_noise(rate, 0.2), rate, 1500), rate, attack=0.001, decay=0.06), 0.7),
                (_shape(_osc(rate, 0.2, 190), rate, attack=0.001, decay=0.04), 0.4))


def _hat(rate):
    return _shape(_highpass(_noise(rate, 0.06), rate, 6000), rate, attack=0.0005, decay=0.015)


def _cymbal(rate):
    return _shape(_highpass(_noise(rate, 1.0), rate, 5000), rate, attack=0.001, decay=0.3)


def _brass(rate, freq, dur):
    """Two slightly detuned saws through a low-pass: a bright, buzzy trumpet-ish note."""
    s = _mix((_osc(rate, dur, freq, wave="saw"), 0.5), (_osc(rate, dur, freq * 1.004, wave="saw"), 0.5))
    return _shape(_lowpass(_lowpass(s, rate, 1600), rate, 2400), rate, attack=0.025, release=0.05)


def _voice(rate, dur, base, rise):
    """A muffled shouted syllable: a saw with a rising-falling pitch contour and vibrato."""
    v = _osc(rate, dur, wave="saw",
             freq_fn=lambda t: base * (1 + rise * math.sin(math.pi * t / dur)) + 5 * math.sin(TWO_PI * 6 * t))
    return _shape(_lowpass(_lowpass(v, rate, 1300), rate, 1300), rate, attack=0.02, release=0.04)


def _snd_dog_bark(rate):
    out = []
    for at, pitch in ((0.0, 340), (0.24, 300)):
        body = _osc(rate, 0.17, pitch, pitch * 0.6, wave="saw", glide="exp")
        woof = _lowpass(_mix((body, 0.75), (_noise(rate, 0.17), 0.35)), rate, 1500)
        _add(out, _shape(woof, rate, attack=0.004, decay=0.06, release=0.02), at, rate)
    return out


def _snd_bike_bell(rate):
    out = []
    for at in (0.0, 0.17):
        strike = _blank(rate, 0.9)
        # a bell's partials aren't harmonic, which is what makes it ring rather than beep
        for freq, gain, decay in ((2350, 1.0, 0.35), (3320, 0.55, 0.22), (5480, 0.3, 0.12)):
            _add(strike, _shape(_osc(rate, 0.9, freq), rate, attack=0.001, decay=decay), 0, rate, gain)
        _add(out, strike, at, rate, 0.6)
    return out


def _snd_car_pass(rate):
    d = 1.5
    # doppler: the engine pitch drops as the car goes by
    engine = _osc(rate, d, wave="saw", freq_fn=lambda t: 80 - 14 * math.tanh((t - 0.75) * 5))
    tires = _lowpass(_noise(rate, d), rate, 700)
    s = _lowpass(_mix((engine, 0.6), (tires, 0.9)), rate, 1000)
    return [x * math.exp(-(((i / rate) - 0.75) / 0.35) ** 2) for i, x in enumerate(s)]


def _snd_lawnmower(rate):
    d = 1.6
    engine = _mix((_osc(rate, d, 42, wave="saw"), 0.7), (_osc(rate, d, 84, wave="square"), 0.25))
    s = _mix((engine, 1.0), (_lowpass(_noise(rate, d), rate, 1800), 0.35))
    s = [x * (0.75 + 0.25 * math.sin(TWO_PI * 11 * i / rate)) for i, x in enumerate(s)]
    return _shape(_lowpass(s, rate, 2200), rate, attack=0.15, release=0.35)


def _snd_car_horn(rate):
    out = []
    # real car horns are two notes sounding together, roughly a major third apart
    for at, length in ((0.0, 0.22), (0.32, 0.5)):
        honk = _mix((_osc(rate, length, 415, wave="square"), 0.5), (_osc(rate, length, 523, wave="square"), 0.5))
        _add(out, _shape(_lowpass(honk, rate, 2200), rate, attack=0.01, release=0.03), at, rate)
    return out


def _snd_jackhammer(rate):
    d = 1.1
    out = _blank(rate, d)
    hit = _mix((_shape(_highpass(_noise(rate, 0.03), rate, 900), rate, attack=0.0005, decay=0.008), 0.8),
               (_shape(_osc(rate, 0.05, 110, 60), rate, attack=0.0005, decay=0.015), 0.7))
    t = 0.0
    while t < d - 0.05:
        _add(out, hit, t, rate, random.uniform(0.8, 1.0))
        t += 1 / 22
    _add(out, _lowpass(_noise(rate, d), rate, 350), 0, rate, 0.25)
    return _shape(out, rate, attack=0.02, release=0.08)


def _snd_argue(rate):
    out = []
    syllables = [(0.0, 0.16, 180, 0.3), (0.19, 0.12, 170, 0.2), (0.33, 0.2, 260, 0.35), (0.5, 0.14, 250, 0.25),
                 (0.62, 0.18, 190, 0.4), (0.78, 0.22, 280, 0.3), (0.95, 0.15, 200, 0.35), (1.08, 0.24, 290, 0.25)]
    for at, dur, base, rise in syllables:
        _add(out, _voice(rate, dur, base, rise), at, rate, 0.8)
    return out


def _snd_boombox(rate):
    step = 0.2
    out = _blank(rate, step * 8 + 0.3)
    kick, snare, hat = _kick(rate), _snare(rate), _hat(rate)
    bass_notes = [55, 55, 0, 65.4, 55, 0, 73.4, 65.4]
    for i, note in enumerate(bass_notes):
        t = i * step
        if i in (0, 3, 4):
            _add(out, kick, t, rate, 0.9)
        if i in (2, 6):
            _add(out, snare, t, rate, 0.7)
        _add(out, hat, t, rate, 0.25)
        if note:
            bass = _lowpass(_osc(rate, step * 0.9, note, wave="saw"), rate, 350)
            _add(out, _shape(bass, rate, attack=0.005, release=0.03), t, rate, 0.5)
    return out


def _snd_crash(rate):
    out = _blank(rate, 1.2)
    _add(out, _shape(_lowpass(_noise(rate, 0.6), rate, 250), rate, attack=0.001, decay=0.12), 0, rate, 1.4)
    _add(out, _shape(_osc(rate, 0.5, 75, 45), rate, attack=0.001, decay=0.12), 0, rate, 0.7)
    crunch = _lowpass(_highpass(_noise(rate, 0.8), rate, 700), rate, 5000)
    _add(out, _shape(crunch, rate, attack=0.001, decay=0.2), 0.01, rate, 0.8)
    for freq in (523, 787, 1130, 1593, 2210):   # bent metal ringing
        _add(out, _shape(_osc(rate, 0.9, freq), rate, attack=0.001, decay=0.3), 0, rate, 0.12)
    for _ in range(12):   # broken glass tinkling
        ping = _shape(_osc(rate, 0.12, random.uniform(3000, 7000)), rate, attack=0.0005, decay=0.03)
        _add(out, ping, random.uniform(0.05, 0.8), rate, 0.15)
    return out


def _snd_siren(rate):
    d = 2.4

    def wail(t):
        return 700 + 650 * (0.5 - 0.5 * math.cos(TWO_PI * t / 1.2))

    s = _mix((_osc(rate, d, freq_fn=wail), 0.75), (_osc(rate, d, wave="square", freq_fn=wail), 0.15))
    return _shape(_lowpass(s, rate, 3500), rate, attack=0.05, release=0.25)


def _snd_marching_band(rate):
    out = []
    beat = 0.2
    t = 0.0
    for freq, beats in ((392, 1), (523, 1), (659, 1), (784, 2), (659, 1), (784, 3)):
        _add(out, _brass(rate, freq, beat * beats * 0.92), t, rate, 0.5)
        _add(out, _brass(rate, freq / 2, beat * beats * 0.92), t, rate, 0.25)
        t += beat * beats
    kick, snare = _kick(rate), _snare(rate)
    for i in range(int(t / beat)):
        _add(out, kick if i % 2 == 0 else snare, i * beat, rate, 0.6 if i % 2 == 0 else 0.4)
    _add(out, _cymbal(rate), t - beat * 3, rate, 0.3)
    return out


def _snd_parade(rate):
    out = []
    roll = _shape(_highpass(_noise(rate, 0.05), rate, 1500), rate, attack=0.0005, decay=0.015)
    t = 0.0
    while t < 0.55:   # snare-drum roll lead-in
        _add(out, roll, t, rate, 0.25 + 0.5 * t)
        t += 0.045
    beat, start = 0.22, 0.6
    melody = [523, 523, 587, 659, 523, 659, 587, 392]
    kick, snare = _kick(rate), _snare(rate)
    for i, freq in enumerate(melody):
        at = start + i * beat
        _add(out, _brass(rate, freq, beat * 0.85), at, rate, 0.45)
        _add(out, kick if i % 2 == 0 else snare, at, rate, 0.55 if i % 2 == 0 else 0.35)
    end = start + len(melody) * beat
    crowd = _lowpass(_highpass(_noise(rate, end), rate, 500), rate, 2500)
    _add(out, _shape(crowd, rate, attack=0.6, release=0.4), 0, rate, 0.25)
    for _ in range(4):   # "woo!" from the crowd
        f = random.uniform(500, 800)
        woo = _lowpass(_osc(rate, 0.3, f, f * 1.4, wave="saw", vib_rate=7, vib_depth=15), rate, 2000)
        _add(out, _shape(woo, rate, attack=0.03, release=0.08), random.uniform(0.4, end - 0.4), rate, 0.18)
    return out


def _snd_panic(rate):
    out = _blank(rate, 1.5)
    for at, base, dur in ((0.0, 520, 0.9), (0.35, 660, 0.8)):   # two people screaming
        scream = _osc(rate, dur, wave="saw",
                      freq_fn=lambda t, b=base, d=dur: b * (1 + 0.3 * math.sin(math.pi * t / d))
                      + 18 * math.sin(TWO_PI * 7 * t))
        scream = _lowpass(_highpass(scream, rate, 300), rate, 2800)
        _add(out, _shape(scream, rate, attack=0.04, release=0.15), at, rate, 0.45)
    step = _shape(_lowpass(_noise(rate, 0.05), rate, 700), rate, attack=0.001, decay=0.015)
    t = 0.0
    while t < 1.4:   # running footsteps
        _add(out, step, t, rate, 0.6)
        t += 0.13
    return out


def _snd_roar(rate):
    d = 1.7
    jitter = [random.uniform(-1, 1) for _ in range(int(d * 200) + 2)]
    growl = _osc(rate, d, wave="saw",
                 freq_fn=lambda t: 75 + 30 * math.sin(math.pi * t / d) + 10 * jitter[int(t * 200)])
    s = _mix((growl, 0.8), (_noise(rate, d), 0.5))
    s = [x * (0.7 + 0.3 * math.sin(TWO_PI * 27 * i / rate)) for i, x in enumerate(s)]   # throat rattle
    return _shape(_lowpass(_lowpass(s, rate, 900), rate, 1200), rate, attack=0.25, release=0.6)


def _snd_firework(rate):
    out = _blank(rate, 2.0)
    whistle = _osc(rate, 0.75, 900, 2600, glide="exp", vib_rate=14, vib_depth=40)
    whistle = [x * (0.2 + 0.8 * i / len(whistle)) for i, x in enumerate(whistle)]
    _add(out, _shape(whistle, rate, attack=0.05, release=0.03), 0, rate, 0.3)
    boom_at = 0.8
    _add(out, _shape(_lowpass(_noise(rate, 0.8), rate, 220), rate, attack=0.001, decay=0.25), boom_at, rate, 1.6)
    _add(out, _shape(_osc(rate, 0.8, 60, 38), rate, attack=0.001, decay=0.3), boom_at, rate, 0.8)
    _add(out, _shape(_noise(rate, 0.1), rate, attack=0.0005, decay=0.02), boom_at, rate, 0.5)
    click = _shape(_highpass(_noise(rate, 0.006), rate, 2500), rate, attack=0.0002, decay=0.002)
    for _ in range(70):   # crackle as the sparks burn out
        _add(out, click, boom_at + 0.15 + random.random() ** 1.5 * 0.95, rate, random.uniform(0.2, 0.6))
    return out


def _snd_collision(rate):
    out = []
    beat = 0.18
    for i, freq in enumerate((523, 659, 784)):
        _add(out, _brass(rate, freq, beat * 0.9), i * beat, rate, 0.45)
    hit_at = 3 * beat
    _add(out, _snd_crash(rate), hit_at, rate, 0.7)
    _add(out, _cymbal(rate), hit_at, rate, 0.5)
    t = hit_at + 0.45
    for freq, dur in ((233, 0.3), (220, 0.3), (208, 0.3), (196, 0.9)):   # sad trombone
        long_note = dur > 0.5
        note = _osc(rate, dur, freq, wave="saw", vib_rate=5 if long_note else 0, vib_depth=4 if long_note else 0)
        _add(out, _shape(_lowpass(note, rate, 900), rate, attack=0.03, release=0.08), t, rate, 0.5)
        t += dur
    return out


def _snd_ufo(rate):
    d = 2.2

    def theremin(t):
        return 520 + 170 * math.sin(TWO_PI * 0.55 * t) + 20 * math.sin(TWO_PI * 6.5 * t)

    hum = _osc(rate, d, 110)
    hum = [x * (0.6 + 0.4 * math.sin(TWO_PI * 3 * i / rate)) for i, x in enumerate(hum)]
    s = _mix((_osc(rate, d, freq_fn=theremin), 0.6), (_osc(rate, d, freq_fn=lambda t: 1.5 * theremin(t)), 0.12),
             (hum, 0.3))
    return _shape(s, rate, attack=0.25, release=0.45)


# name -> (builder, playback volume before the player's volume setting)
SOUND_BUILDERS = {
    "dog_bark": (_snd_dog_bark, 0.5),
    "bike_bell": (_snd_bike_bell, 0.4),
    "car_pass": (_snd_car_pass, 0.45),
    "lawnmower": (_snd_lawnmower, 0.35),
    "car_horn": (_snd_car_horn, 0.45),
    "jackhammer": (_snd_jackhammer, 0.4),
    "argue": (_snd_argue, 0.45),
    "boombox_beat": (_snd_boombox, 0.4),
    "crash": (_snd_crash, 0.5),
    "siren_wail": (_snd_siren, 0.35),
    "marching_band": (_snd_marching_band, 0.45),
    "parade_march": (_snd_parade, 0.45),
    "panic": (_snd_panic, 0.4),
    "roar": (_snd_roar, 0.5),
    "firework": (_snd_firework, 0.5),
    "collision_crash": (_snd_collision, 0.5),
    "ufo_hum": (_snd_ufo, 0.4),
}
_sound_cache = {}
_sound_lock = threading.Lock()


def _to_sound(samples, channels):
    peak = max(1e-6, max(abs(x) for x in samples))
    scale = 0.9 * 32767 / peak
    frames = array.array("h", (int(x * scale) for x in samples for _ in range(channels)))
    return pygame.mixer.Sound(buffer=frames.tobytes())


def _build_sound(name):
    """The synthesized Sound for one event, built once and cached. None without an audio device."""
    with _sound_lock:
        if name not in _sound_cache:
            info = pygame.mixer.get_init()
            sound = None
            if info:
                rate, _size, channels = info
                sound = _to_sound(SOUND_BUILDERS[name][0](rate), channels)
            _sound_cache[name] = sound
        return _sound_cache[name]


def prebuild_sounds():
    """Synthesizing every effect takes a few seconds in pure Python, so it runs in the background
    while the start screen and baseline are up, instead of stalling a frame mid-game."""
    threading.Thread(target=lambda: [_build_sound(name) for name in SOUND_BUILDERS], daemon=True).start()


def play_event_sound(name, volume_scale=1.0):
    if name is None:
        return
    sound = _build_sound(name)
    if sound is None:
        return
    sound.set_volume(max(0.0, min(1.0, SOUND_BUILDERS[name][1] * volume_scale)))
    sound.play()


SKY = (158, 202, 234)
SIDEWALK_COLOR = (196, 196, 200)
CURB_COLOR = (150, 150, 155)
ROAD_COLOR = (62, 64, 70)
ROAD_LINE = (235, 205, 70)
BUILDING_SHADES = [(150, 170, 190), (130, 155, 178), (170, 185, 200)]
TEXT = (30, 30, 35)
POST_COLOR = (120, 120, 125)


def _fit_width(surface, max_width):
    """Shrinks rendered text (keeping its shape) so it is no wider than max_width."""
    if surface.get_width() <= max_width:
        return surface
    scale = max_width / surface.get_width()
    return pygame.transform.smoothscale(surface, (int(max_width), max(1, int(surface.get_height() * scale))))


class StreetSign:
    """A sign planted at the curb. Regulatory signs (stop/yield) use their real US shape
    and colour; everything else is a joke green street-name board. All text is kept inside
    the sign's outline."""

    NAME_H = 36
    NAME_PAD = 12
    STOP_R = 38
    YIELD_SIZE = 96
    TEXT_MARGIN = 6   # clearance between text and the sign's border on each side

    def __init__(self, x, spec):
        self.x = x
        self.spec = spec

    def update(self, dx):
        self.x -= dx

    def draw(self, screen, font, caption_font):
        x = int(self.x)
        kind = self.spec["kind"]
        if kind == "stop":
            shape_bottom = SIDEWALK_Y - 62
            pygame.draw.rect(screen, POST_COLOR, (x - 3, shape_bottom, 6, SIDEWALK_Y - shape_bottom))
            self._draw_octagon(screen, x, shape_bottom - self.STOP_R, font, caption_font)
        elif kind == "yield":
            shape_bottom = SIDEWALK_Y - 60
            pygame.draw.rect(screen, POST_COLOR, (x - 3, shape_bottom, 6, SIDEWALK_Y - shape_bottom))
            self._draw_yield(screen, x, shape_bottom, font, caption_font)
        else:
            label = font.render(self.spec["text"], True, (255, 255, 255))
            board = pygame.Rect(0, 0, max(110, label.get_width() + 2 * self.NAME_PAD), self.NAME_H)
            board.midbottom = (x, SIDEWALK_Y - 62)
            pygame.draw.rect(screen, POST_COLOR, (x - 3, board.bottom, 6, SIDEWALK_Y - board.bottom))
            pygame.draw.rect(screen, (40, 110, 70), board, border_radius=6)
            pygame.draw.rect(screen, (230, 230, 230), board, 2, border_radius=6)
            screen.blit(label, label.get_rect(center=board.center))

    def _octagon_width(self, dy):
        """Inside width of the stop octagon at a vertical offset dy from its centre."""
        r = self.STOP_R
        flat = r * math.sin(math.pi / 8)     # half-length of each flat edge
        apothem = r * math.cos(math.pi / 8)  # centre to flat edge
        dy = abs(dy)
        half = apothem if dy <= flat else apothem - (dy - flat)
        return max(0.0, 2 * half - 2 * self.TEXT_MARGIN)

    def _blit_in_octagon(self, screen, surface, cx, cy, centre_y):
        h = surface.get_height()
        widest_dy = max(abs(centre_y - h / 2 - cy), abs(centre_y + h / 2 - cy))
        surface = _fit_width(surface, self._octagon_width(widest_dy))
        screen.blit(surface, surface.get_rect(center=(cx, centre_y)))

    def _draw_octagon(self, screen, cx, cy, font, caption_font):
        r = self.STOP_R
        points = [
            (cx + r * math.sin(math.pi / 8 + i * math.pi / 4), cy - r * math.cos(math.pi / 8 + i * math.pi / 4))
            for i in range(8)
        ]
        pygame.draw.polygon(screen, (200, 30, 30), points)
        pygame.draw.polygon(screen, (255, 255, 255), points, 3)
        joke = self.spec.get("joke")
        self._blit_in_octagon(screen, font.render("STOP", True, (255, 255, 255)), cx, cy, cy - 8 if joke else cy)
        if joke:
            self._blit_in_octagon(screen, caption_font.render(joke, True, (255, 255, 255)), cx, cy, cy + 10)

    def _draw_yield(self, screen, cx, bottom_y, font, caption_font):
        # point-down triangle, the real US orientation for a yield sign
        size = self.YIELD_SIZE
        top_y = bottom_y - size
        half_top = size * 0.58
        points = [(cx - half_top, top_y), (cx + half_top, top_y), (cx, bottom_y)]
        pygame.draw.polygon(screen, (255, 210, 40), points)
        pygame.draw.polygon(screen, (200, 30, 30), points, 3)

        def blit_inside(surface, centre_depth):
            # the triangle narrows toward its point, so the text's lower edge sets the limit
            lowest = centre_depth + surface.get_height() / 2
            width = 2 * half_top * (1 - lowest / size) - 2 * self.TEXT_MARGIN
            surface = _fit_width(surface, max(1.0, width))
            screen.blit(surface, surface.get_rect(center=(cx, top_y + centre_depth)))

        blit_inside(font.render("YIELD", True, (160, 20, 20)), 18)
        joke = self.spec.get("joke")
        if joke:
            blit_inside(caption_font.render(joke, True, (160, 20, 20)), 36)


class Event:
    """One scrolling distraction, grounded in its layer's lane. Purely visual/audio:
    it never touches the calmness reading itself."""

    def __init__(self, definition, x, lane):
        self.definition = definition
        self.x = x
        self.lane = lane
        self.age = 0.0
        self.speed = definition["speed"] or LAYER_SPEED[definition["layer"]]
        self.lifetime = definition["lifetime"] or LAYER_LIFETIME[definition["layer"]]

    @property
    def done(self):
        return self.age >= self.lifetime or self.x < -140

    def update(self, dt):
        self.age += dt
        self.x -= self.speed * dt

    def y(self):
        return LAYER_LANE_Y[self.definition["layer"]][self.lane]

    def draw(self, screen):
        cx, cy = int(self.x), self.y()
        draw_icon = ICON_DRAWERS.get(self.definition["kind"])
        if draw_icon:
            draw_icon(screen, cx, cy, self.age)


def _bounce(t, speed=8.0, amount=8.0):
    return math.sin(t * speed) * amount


def _hop(t, speed=8.0, amount=8.0):
    """An upward-only bob, so grounded creatures hop above their baseline instead of sinking into it."""
    return max(0.0, math.sin(t * speed)) * amount


# ---------------------------------------------------------------------------
# Sidewalk/street icons take cx, cy where cy is the ground contact point
# (feet, wheels, post) they stand on. Air icons take cx, cy as a free centre
# point, since nothing in the sky touches the ground.
# ---------------------------------------------------------------------------
def draw_dog(screen, cx, cy, t):
    bob = _hop(t, 9, 3)
    body_top = cy - 22
    body_bottom = cy - 6
    leg_lift = _hop(t + 0.3, 9, 3)   # legs alternate slightly so the dog looks like it's trotting
    pygame.draw.line(screen, (120, 85, 55), (cx - 14, body_bottom), (cx - 14, cy - leg_lift), 4)
    pygame.draw.line(screen, (120, 85, 55), (cx - 4, body_bottom), (cx - 4, cy), 4)
    pygame.draw.line(screen, (120, 85, 55), (cx + 6, body_bottom), (cx + 6, cy), 4)
    pygame.draw.line(screen, (120, 85, 55), (cx + 14, body_bottom), (cx + 14, cy - leg_lift), 4)
    pygame.draw.line(screen, (150, 110, 70), (cx - 22, body_top + 6), (cx - 30, body_top - 4), 4)   # tail
    pygame.draw.ellipse(screen, (150, 110, 70), (cx - 22, body_top, 44, body_bottom - body_top))
    pygame.draw.circle(screen, (150, 110, 70), (cx + 24, body_top + 6 - bob), 12)
    pygame.draw.circle(screen, (30, 30, 30), (cx + 29, body_top + 2 - bob), 2)


def draw_bike(screen, cx, cy, t):
    wheel_y = cy - 14
    apex = (cx, wheel_y - 20)
    pygame.draw.circle(screen, (40, 40, 40), (cx - 16, wheel_y), 14, 3)
    pygame.draw.circle(screen, (40, 40, 40), (cx + 16, wheel_y), 14, 3)
    pygame.draw.line(screen, (60, 90, 200), (cx - 16, wheel_y), apex, 3)
    pygame.draw.line(screen, (60, 90, 200), (cx + 16, wheel_y), apex, 3)
    n = int(t * 4) % 3
    for i in range(n + 1):
        pygame.draw.circle(screen, (255, 210, 60), (cx + 20 + i * 8, apex[1] - i * 4), 2)


def draw_car(screen, cx, cy, t):
    wheel_cy = cy - 7
    body_top = wheel_cy - 20
    pygame.draw.rect(screen, (200, 70, 70), (cx - 30, body_top, 60, 20), border_radius=6)
    pygame.draw.rect(screen, (200, 70, 70), (cx - 16, body_top - 14, 32, 14), border_radius=4)
    pygame.draw.circle(screen, (30, 30, 30), (cx - 18, wheel_cy), 7)
    pygame.draw.circle(screen, (30, 30, 30), (cx + 18, wheel_cy), 7)


def draw_house(screen, cx, cy, t):
    h = 34
    top = cy - h
    pygame.draw.rect(screen, (210, 190, 150), (cx - 26, top, 52, h))
    pygame.draw.polygon(screen, (150, 90, 70), [(cx - 32, top), (cx + 32, top), (cx, top - 26)])
    if int(t * 2) % 2 == 0:
        pygame.draw.rect(screen, (255, 240, 150), (cx - 10, top + 8, 20, 16))


def draw_horn(screen, cx, cy, t):
    # an abstract "honk" burst standing in for the unseen car making the noise
    base_y = cy - 14
    shake = _bounce(t, 30, 3)
    pygame.draw.polygon(screen, (230, 200, 40),
                         [(cx - 20 + shake, base_y + 10), (cx + 20 + shake, base_y), (cx - 20 + shake, base_y - 10)])
    for r in (14, 22, 30):
        pygame.draw.circle(screen, (230, 200, 40), (cx - 30, base_y), r, 1)


def draw_hardhat(screen, cx, cy, t):
    pygame.draw.polygon(screen, (255, 170, 20), [(cx - 24, cy), (cx + 24, cy), (cx, cy - 30)])
    pygame.draw.rect(screen, (255, 170, 20), (cx - 28, cy - 6, 56, 8))
    for i in range(3):
        dust_y = cy + 2 - int(_hop(t + i, 10, 4))
        pygame.draw.circle(screen, (170, 150, 120), (cx - 20 + i * 10, dust_y), 3)


def draw_argue(screen, cx, cy, t):
    wob = _bounce(t, 12, 4)
    head_y = cy - 34
    pygame.draw.line(screen, (230, 190, 150), (cx - 18, head_y + 10), (cx - 18, cy), 4)
    pygame.draw.line(screen, (230, 190, 150), (cx + 18, head_y + 10), (cx + 18, cy), 4)
    pygame.draw.circle(screen, (230, 190, 150), (cx - 18, head_y + wob), 10)
    pygame.draw.circle(screen, (230, 190, 150), (cx + 18, head_y - wob), 10)
    pygame.draw.polygon(screen, (250, 60, 60), [(cx - 6, head_y - 18), (cx + 6, head_y - 18), (cx, head_y - 30)])


def draw_boombox(screen, cx, cy, t):
    h = 30
    top = cy - h
    pygame.draw.rect(screen, (50, 50, 60), (cx - 26, top, 52, h), border_radius=6)
    r = 9 + int(_bounce(t, 10, 3))
    pygame.draw.circle(screen, (90, 90, 100), (cx - 12, top + 14), max(4, r))
    pygame.draw.circle(screen, (90, 90, 100), (cx + 12, top + 14), max(4, r))


def draw_crash(screen, cx, cy, t):
    h = 18
    top = cy - h
    pygame.draw.rect(screen, (200, 70, 70), (cx - 34, top, 30, h), border_radius=4)
    pygame.draw.rect(screen, (70, 110, 200), (cx + 6, top, 30, h), border_radius=4)
    pygame.draw.circle(screen, (170, 170, 170), (cx, top - 6 + int(_bounce(t, 6, 3))), 10, 1)


def draw_siren(screen, cx, cy, t):
    h = 22
    top = cy - h
    pygame.draw.rect(screen, (240, 240, 240), (cx - 30, top, 60, h), border_radius=4)
    on = int(t * 2.5) % 2 == 0
    pygame.draw.circle(screen, (230, 40, 40) if on else (120, 20, 20), (cx - 12, top + 6), 6)
    pygame.draw.circle(screen, (40, 90, 230) if not on else (20, 40, 120), (cx + 12, top + 6), 6)


def _marcher(screen, x, cy, t, uniform, instrument):
    """A uniformed band member marching in step, feet on the road at cy."""
    stride = _bounce(t, 10, 5)
    hip_y, head_y = cy - 16, cy - 32
    pygame.draw.line(screen, (240, 240, 240), (x, hip_y), (x - stride, cy), 3)
    pygame.draw.line(screen, (240, 240, 240), (x, hip_y), (x + stride, cy), 3)
    pygame.draw.line(screen, uniform, (x, hip_y), (x, head_y + 6), 6)
    pygame.draw.circle(screen, (230, 190, 150), (x, head_y), 6)
    pygame.draw.rect(screen, uniform, (x - 5, head_y - 15, 10, 10))   # tall band hat
    pygame.draw.circle(screen, (255, 215, 60), (x, head_y - 16), 2)   # plume
    if instrument == "drum":
        pygame.draw.circle(screen, (240, 240, 240), (x + 6, hip_y - 2), 7)
        pygame.draw.circle(screen, uniform, (x + 6, hip_y - 2), 7, 2)
    else:
        pygame.draw.line(screen, (255, 215, 60), (x + 3, head_y + 2), (x + 15, head_y + 2), 3)
        pygame.draw.polygon(screen, (255, 215, 60), [(x + 15, head_y - 3), (x + 15, head_y + 7), (x + 20, head_y + 2)])


def draw_band(screen, cx, cy, t):
    for i, instrument in enumerate(("horn", "drum", "horn")):
        _marcher(screen, cx - 26 + i * 26, cy, t + i * 0.3, (170, 30, 40), instrument)
    note_y = cy - 52 - _hop(t, 4, 4)   # a note drifting just above the hats
    pygame.draw.circle(screen, (40, 40, 40), (cx + 34, int(note_y)), 4)
    pygame.draw.line(screen, (40, 40, 40), (cx + 37, int(note_y)), (cx + 37, int(note_y) - 10), 2)


def draw_parade(screen, cx, cy, t):
    """A decorated float rolling down the road, with a flag-waving marcher out front."""
    wheel_cy = cy - 6
    deck = pygame.Rect(cx - 44, wheel_cy - 20, 76, 16)
    pygame.draw.rect(screen, (220, 80, 140), deck, border_radius=4)
    colours = [(255, 210, 60), (90, 180, 230), (120, 200, 110)]
    for i in range(6):   # bunting along the skirt of the float
        bx = deck.x + 3 + i * 12
        pygame.draw.polygon(screen, colours[i % 3], [(bx, deck.bottom), (bx + 10, deck.bottom), (bx + 5, deck.bottom + 6)])
    pygame.draw.circle(screen, (30, 30, 30), (cx - 30, wheel_cy), 6)
    pygame.draw.circle(screen, (30, 30, 30), (cx + 18, wheel_cy), 6)
    for i, (dx, height) in enumerate(((-30, 22), (-12, 28), (6, 24), (22, 20))):   # balloons tied to the deck
        sway = math.sin(t * 3 + i) * 3
        top = (cx + dx + sway, deck.top - height)
        pygame.draw.line(screen, (90, 90, 90), (cx + dx, deck.top), top, 1)
        pygame.draw.circle(screen, colours[i % 3], (int(top[0]), int(top[1]) - 5), 6)

    mx = cx + 50   # flag bearer marching ahead of the float
    stride = _bounce(t, 10, 5)
    pygame.draw.line(screen, (60, 60, 120), (mx, cy - 16), (mx - stride, cy), 3)
    pygame.draw.line(screen, (60, 60, 120), (mx, cy - 16), (mx + stride, cy), 3)
    pygame.draw.line(screen, (60, 60, 120), (mx, cy - 16), (mx, cy - 26), 5)
    pygame.draw.circle(screen, (230, 190, 150), (mx, cy - 32), 6)
    pole_top = (mx + 6, cy - 50)
    pygame.draw.line(screen, (120, 90, 60), (mx + 4, cy - 20), pole_top, 2)
    wave = math.sin(t * 6) * 3
    pygame.draw.polygon(screen, (230, 60, 60),
                        [pole_top, (pole_top[0] + 16, pole_top[1] + 4 + wave), (pole_top[0], pole_top[1] + 10)])


def draw_runner(screen, cx, cy, t):
    lean = _bounce(t, 16, 6)
    head_y = cy - 46
    pygame.draw.circle(screen, (230, 190, 150), (cx + lean, head_y), 8)
    pygame.draw.line(screen, (230, 190, 150), (cx + lean, head_y + 8), (cx - lean, cy - 18), 4)
    pygame.draw.line(screen, (230, 190, 150), (cx - lean, cy - 18), (cx - lean - 10, cy), 3)
    pygame.draw.line(screen, (230, 190, 150), (cx - lean, cy - 18), (cx + lean + 10, cy - 4), 3)


def draw_zoo(screen, cx, cy, t):
    h = 34
    top = cy - h
    pygame.draw.ellipse(screen, (140, 140, 145), (cx - 36, top, 70, h))
    pygame.draw.circle(screen, (140, 140, 145), (cx + 32, top + 6), 16)
    pygame.draw.circle(screen, (140, 140, 145), (cx + 24, top - 10), 12)
    pygame.draw.line(screen, (140, 140, 145), (cx + 44, top + 12), (cx + 50, top + 28 + int(_bounce(t, 6, 4))), 5)


def draw_collision(screen, cx, cy, t):
    draw_band(screen, cx - 40, cy, t)
    draw_parade(screen, cx + 30, cy, t)


def draw_fireworks(screen, cx, cy, t):
    radius = 12 + (t * 40) % 50
    pulse = 0.5 + 0.5 * math.sin(t * 3)
    colour = (255, int(180 * pulse) + 40, int(90 * pulse))
    for i in range(8):
        a = i * math.pi / 4
        pygame.draw.line(screen, colour, (cx, cy), (cx + radius * math.cos(a), cy + radius * math.sin(a)), 2)


def draw_ufo(screen, cx, cy, t):
    bob = int(_bounce(t, 4, 10))
    beam = pygame.Surface((70, 60), pygame.SRCALPHA)
    pygame.draw.polygon(beam, (255, 255, 180, 60), [(20, 0), (50, 0), (70, 60), (0, 60)])
    screen.blit(beam, (cx - 35, cy + 10 + bob))
    pygame.draw.ellipse(screen, (120, 200, 140), (cx - 34, cy + bob, 68, 20))
    pygame.draw.ellipse(screen, (180, 230, 190), (cx - 16, cy - 10 + bob, 32, 20))


ICON_DRAWERS = {
    "dog": draw_dog, "bike": draw_bike, "car": draw_car, "house": draw_house,
    "horn": draw_horn, "hardhat": draw_hardhat, "argue": draw_argue, "boombox": draw_boombox,
    "crash": draw_crash, "siren": draw_siren, "band": draw_band, "parade": draw_parade,
    "runner": draw_runner, "zoo": draw_zoo, "fireworks": draw_fireworks,
    "collision": draw_collision, "ufo": draw_ufo,
}

INSTRUCTIONS = [
    "Stay calm (or get calm again) to keep your walk moving and score points.",
    "Losing your calm only slows you down, it never ends the walk.",
    "The world gets sillier the further you go. Keep walking anyway.",
    "A short baseline check runs after you start, to learn your resting calm.",
]


class Game:
    def __init__(self):
        pygame.init()
        sounds.init()
        prebuild_sounds()
        self.screen = open_game_window(WIDTH, HEIGHT, "Calm Down!")
        pygame.display.set_caption("Calm Down!")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont(None, 34)
        self.small_font = pygame.font.SysFont(None, 22)
        self.sign_font = pygame.font.SysFont(None, 20, bold=True)
        self.sign_caption_font = pygame.font.SysFont(None, 16)

        self.eeg = EEGClient() if use_eeg() else None
        self.button = EEGArtifactButton(self.eeg) if self.eeg is not None else SpacebarButton()
        self.simulated_level = 50.0
        self.intro = StartScreen("Calm Down!", INSTRUCTIONS)

        self.volume = 0.6
        self.best_score = 0

        scenery = random.Random(11)
        self.buildings = []
        x = -40
        while x < WIDTH + 400:
            w = scenery.randint(70, 140)
            h = scenery.randint(90, 220)
            self.buildings.append([x, w, h, scenery.randint(0, len(BUILDING_SHADES) - 1)])
            x += w + scenery.randint(10, 40)

        self.reset()

    def reset(self):
        self.state = "ready"   # ready -> baseline -> playing -> finished
        self.world_scroll = 0.0
        self.smoothed_calm = None
        self.calm_threshold = DEFAULT_CALM_THRESHOLD
        self.baseline_timer = 0.0
        self.baseline_sum = 0.0
        self.baseline_frames = 0
        self.is_calm = False

        self.score = 0.0
        self.calm_sum = 0.0
        self.known_frames = 0
        self.current_streak = 0.0
        self.longest_streak = 0.0
        self.distressed_time = 0.0
        self.recoveries = []

        self.events = []
        self.signs = []
        self.next_event_in = random.uniform(*STAGE_SPAWN_GAP[0])
        self.next_sign_in = 4.0
        self.speech = ""
        self.speech_timer = 0.0
        self.finished_timer = 0.0

    # ---------------- calmness input ----------------
    def read_calm(self):
        """Raw calmness (0-100), or None if nothing current is available.

        Missing/uncalibrated data must never penalize the player, so callers freeze
        on the last smoothed value instead of treating None as zero.
        """
        if self.eeg is not None:
            levels = self.eeg.levels()
            if levels is None or not levels.get("calibrated") or levels.get("relaxation") is None:
                return None
            return levels["relaxation"]
        return self.simulated_level

    def stage_index(self):
        frac = min(1.0, self.world_scroll / WALK_DISTANCE)
        idx = 0
        for i, boundary in enumerate(STAGE_BOUNDARIES):
            if frac >= boundary:
                idx = i
        return idx

    # ---------------- update ----------------
    def update(self, dt, events, pressed):
        keys = pygame.key.get_pressed()
        if self.eeg is None:
            if keys[pygame.K_UP]:
                self.simulated_level = min(100.0, self.simulated_level + 40 * dt)
            if keys[pygame.K_DOWN]:
                self.simulated_level = max(0.0, self.simulated_level - 40 * dt)

        for event in events:
            if event.type == pygame.KEYDOWN and event.key == pygame.K_MINUS:
                self.volume = max(0.0, self.volume - GAME_VOLUME_STEP)
            if event.type == pygame.KEYDOWN and event.key == pygame.K_EQUALS:
                self.volume = min(1.0, self.volume + GAME_VOLUME_STEP)
            if event.type == pygame.KEYDOWN and event.key == pygame.K_r and self.state != "ready":
                self.reset()

        raw = self.read_calm()
        waiting_for_calibration = raw is None and self.eeg is not None
        if raw is not None:
            if self.smoothed_calm is None:
                self.smoothed_calm = raw
            else:
                self.smoothed_calm += SMOOTHING_ALPHA * (raw - self.smoothed_calm)

        if self.state == "ready":
            if self.intro.accept(pressed):
                self.state = "baseline"
                self.speech = "What a lovely day for a walk."
                self.speech_timer = 3.0
            return waiting_for_calibration

        if self.state == "finished":
            self.finished_timer += dt
            if pressed and self.finished_timer > RESTART_GUARD_SEC:
                self.best_score = max(self.best_score, int(self.score))
                self.reset()
            return waiting_for_calibration

        if self.speech_timer > 0:
            self.speech_timer -= dt

        if self.state == "baseline":
            if self.smoothed_calm is not None:
                self.baseline_timer += dt
                self.baseline_sum += self.smoothed_calm
                self.baseline_frames += 1
            if self.baseline_timer >= BASELINE_SECONDS:
                if self.baseline_frames:
                    baseline_avg = self.baseline_sum / self.baseline_frames
                    self.calm_threshold = max(THRESHOLD_MIN, min(THRESHOLD_MAX, baseline_avg - BASELINE_MARGIN))
                self.state = "playing"
            return waiting_for_calibration

        # playing
        if self.smoothed_calm is not None:
            self.known_frames += 1
            self.calm_sum += self.smoothed_calm
            was_calm = self.is_calm
            self.is_calm = self.smoothed_calm >= self.calm_threshold
            if self.is_calm:
                if not was_calm and self.distressed_time > 0:
                    self.recoveries.append(self.distressed_time)
                    self.score += RECOVERY_BONUS
                self.distressed_time = 0.0
                self.current_streak += dt
                self.longest_streak = max(self.longest_streak, self.current_streak)
                self.score += SCORE_RATE_CALM * dt
                speed_mult = 1.0
            else:
                self.current_streak = 0.0
                self.distressed_time += dt
                self.score += SCORE_RATE_DISTRESSED * dt
                speed_mult = DISTRESSED_SPEED_MULT
        else:
            # no reading right now: carry on at the slow pace, but nothing counts for or against the player
            speed_mult = DISTRESSED_SPEED_MULT

        step = BASE_WALK_SPEED * speed_mult * dt
        self.world_scroll += step
        for b in self.buildings:
            b[0] -= step * 0.35
        if self.buildings[0][0] + self.buildings[0][1] < -200:
            right_edge = max(b[0] + b[1] for b in self.buildings)
            b = self.buildings.pop(0)
            b[0] = right_edge + random.randint(10, 40)
            b[2] = random.randint(90, 220)
            self.buildings.append(b)

        for sign in self.signs:
            sign.update(step)
        self.signs = [s for s in self.signs if s.x > -100]
        self.next_sign_in -= dt
        if self.next_sign_in <= 0:
            self.signs.append(StreetSign(WIDTH + 80, random.choice(SIGN_DEFS)))
            self.next_sign_in = random.uniform(5.0, 9.0)

        if self.world_scroll >= WALK_DISTANCE:
            self.state = "finished"
            self.finished_timer = 0.0
            return waiting_for_calibration

        stage = self.stage_index()
        self.next_event_in -= dt
        if self.next_event_in <= 0:
            self.spawn_event(stage)
            self.next_event_in = random.uniform(*STAGE_SPAWN_GAP[stage])

        for ev in self.events:
            ev.update(dt)
        self.events = [ev for ev in self.events if not ev.done]

        return waiting_for_calibration

    def spawn_event(self, stage):
        pool = [d for d in EVENT_DEFS if d["tier"] <= stage]
        if stage == 3 and random.random() < STAGE_MULTI_CHANCE[stage] / 2:
            definition = MULTI_EVENT
        else:
            definition = random.choice(pool)

        if definition["kind"] == "multi":
            # several unrelated things happen in different places at once, not stacked on top of each other
            for _ in range(random.randint(2, 3)):
                self.spawn_event(stage)
            return

        layer = definition["layer"]
        lane_count = LANE_COUNTS[layer]
        used_lanes = {ev.lane for ev in self.events if ev.definition["layer"] == layer}
        free_lanes = [l for l in range(lane_count) if l not in used_lanes] or list(range(lane_count))
        lane = random.choice(free_lanes)

        self.events.append(Event(definition, WIDTH + 60 + random.randint(-20, 20), lane))
        play_event_sound(definition["sound"], self.volume)
        self.speech = random.choice(definition["lines"] + AMBIENT_LINES[definition["tier"]])
        self.speech_timer = 3.0

        if stage >= 1 and random.random() < STAGE_MULTI_CHANCE[stage]:
            self.spawn_event(stage)

    # ---------------- drawing ----------------
    def draw_protagonist(self):
        cx, cy = 150, SIDEWALK_Y
        swing = math.sin(self.world_scroll / 14.0) * 16
        pygame.draw.line(self.screen, (60, 60, 70), (cx, cy - 36), (cx - swing * 0.4, cy + 10), 5)
        pygame.draw.line(self.screen, (60, 60, 70), (cx, cy - 36), (cx + swing * 0.4, cy + 10), 5)
        pygame.draw.line(self.screen, (40, 40, 90), (cx, cy - 36), (cx - swing, cy + 6), 6)
        pygame.draw.line(self.screen, (40, 40, 90), (cx, cy - 36), (cx + swing, cy + 6), 6)
        pygame.draw.circle(self.screen, (235, 195, 160), (cx, cy - 56), 16)
        pygame.draw.arc(self.screen, (60, 40, 30), (cx - 12, cy - 56, 24, 16), math.pi, 2 * math.pi, 3)

    def draw_road(self):
        pygame.draw.rect(self.screen, ROAD_COLOR, (0, STREET_Y, WIDTH, HEIGHT - STREET_Y))
        dash_w, dash_gap = 40, 30
        period = dash_w + dash_gap
        y = (STREET_LANE_Y[0] + STREET_LANE_Y[1]) // 2
        x = -(int(self.world_scroll) % period)
        while x < WIDTH:
            pygame.draw.rect(self.screen, ROAD_LINE, (x, y - 3, dash_w, 6))
            x += period

    def draw_calm_meter(self):
        bar = pygame.Rect(20, 20, 260, 26)
        pygame.draw.rect(self.screen, (210, 210, 215), bar, border_radius=8)
        if self.smoothed_calm is not None:
            fill_w = int(bar.width * max(0.0, min(1.0, self.smoothed_calm / 100.0)))
            colour = (70, 170, 100) if self.is_calm else (210, 120, 60)
            pygame.draw.rect(self.screen, colour, (bar.x, bar.y, fill_w, bar.height), border_radius=8)
            threshold_x = bar.x + int(bar.width * self.calm_threshold / 100.0)
            pygame.draw.line(self.screen, (40, 40, 40), (threshold_x, bar.y - 4), (threshold_x, bar.bottom + 4), 2)
        pygame.draw.rect(self.screen, (90, 90, 95), bar, 2, border_radius=8)
        label = self.small_font.render("Calmness", True, TEXT)
        self.screen.blit(label, (bar.x, bar.y - 20))

    def draw_progress(self):
        bar = pygame.Rect(20, 60, 260, 12)
        pygame.draw.rect(self.screen, (210, 210, 215), bar, border_radius=6)
        frac = min(1.0, self.world_scroll / WALK_DISTANCE)
        pygame.draw.rect(self.screen, (80, 120, 210), (bar.x, bar.y, int(bar.width * frac), bar.height), border_radius=6)
        pygame.draw.rect(self.screen, (90, 90, 95), bar, 1, border_radius=6)

    def draw_hud(self):
        self.draw_calm_meter()
        self.draw_progress()
        stage = STAGE_NAMES[self.stage_index()]
        stage_label = self.small_font.render(f"Stage: {stage}", True, TEXT)
        self.screen.blit(stage_label, (300, 24))
        score_label = self.font.render(f"Score: {int(self.score)}", True, TEXT)
        self.screen.blit(score_label, (WIDTH - score_label.get_width() - 20, 18))
        volume_label = self.small_font.render(f"Volume: {int(self.volume * 100)}%  (-/+)", True, TEXT)
        self.screen.blit(volume_label, (WIDTH - volume_label.get_width() - 20, 56))

        if self.speech_timer > 0 and self.speech:
            bubble = pygame.Rect(0, 0, 280, 44)
            bubble.midbottom = (150, SIDEWALK_Y - 78)
            pygame.draw.rect(self.screen, (255, 255, 255), bubble, border_radius=10)
            pygame.draw.rect(self.screen, (90, 90, 95), bubble, 2, border_radius=10)
            text = self.small_font.render(self.speech, True, TEXT)
            self.screen.blit(text, text.get_rect(center=bubble.center))

    def draw(self):
        self.screen.fill(SKY)
        for x, w, h, shade_i in self.buildings:
            pygame.draw.rect(self.screen, BUILDING_SHADES[shade_i], (x, SIDEWALK_Y - h, w, h))

        # flying things pass over the rooftops, never down at street level
        for ev in self.events:
            if ev.definition["layer"] == "air":
                ev.draw(self.screen)

        self.draw_road()
        # far lane first, so traffic in the near lane passes in front of it
        for ev in sorted((e for e in self.events if e.definition["layer"] == "street"), key=lambda e: e.lane):
            ev.draw(self.screen)

        pygame.draw.rect(self.screen, CURB_COLOR, (0, CURB_Y - 4, WIDTH, 4))
        pygame.draw.rect(self.screen, SIDEWALK_COLOR, (0, SIDEWALK_Y, WIDTH, CURB_Y - 4 - SIDEWALK_Y))

        for sign in self.signs:
            sign.draw(self.screen, self.sign_font, self.sign_caption_font)
        for ev in self.events:
            if ev.definition["layer"] == "sidewalk":
                ev.draw(self.screen)

        self.draw_protagonist()

        if self.state == "ready":
            self.intro.draw(self.screen)
        elif self.state == "baseline":
            self.draw_hud()
            msg = self.font.render("Finding your calm baseline... just breathe.", True, TEXT)
            self.screen.blit(msg, msg.get_rect(center=(WIDTH // 2, 110)))
        elif self.state == "playing":
            self.draw_hud()
        elif self.state == "finished":
            self.draw_hud()
            self.draw_finish_stats()

    def draw_finish_stats(self):
        panel = pygame.Rect(0, 0, 520, 260)
        panel.center = (WIDTH // 2, HEIGHT // 2)
        pygame.draw.rect(self.screen, (255, 255, 255), panel, border_radius=12)
        pygame.draw.rect(self.screen, (90, 90, 95), panel, 2, border_radius=12)

        title = self.font.render("Walk complete!", True, TEXT)
        self.screen.blit(title, title.get_rect(center=(panel.centerx, panel.top + 34)))

        average_calm = self.calm_sum / self.known_frames if self.known_frames else 0.0
        recovery_text = (
            f"{sum(self.recoveries) / len(self.recoveries):.1f}s" if self.recoveries else "n/a"
        )
        lines = [
            f"Final score: {int(self.score)}   Best: {max(self.best_score, int(self.score))}",
            f"Average calmness: {average_calm:.0f}%",
            f"Longest calm streak: {self.longest_streak:.1f}s",
            f"Average recovery time: {recovery_text}",
        ]
        for i, line in enumerate(lines):
            text = self.small_font.render(line, True, TEXT)
            self.screen.blit(text, text.get_rect(center=(panel.centerx, panel.top + 80 + i * 34)))

        if self.finished_timer > RESTART_GUARD_SEC:
            prompt = self.small_font.render("Blink (or press R) to walk again", True, (90, 90, 95))
            self.screen.blit(prompt, prompt.get_rect(center=(panel.centerx, panel.bottom - 26)))

    def run(self):
        while True:
            events = pygame.event.get()
            if wants_quit(events):
                break
            dt = min(self.clock.tick(FPS) / 1000, 0.05)
            pressed = self.button.pressed(events)
            waiting_for_calibration = self.update(dt, events, pressed)
            self.draw()
            if waiting_for_calibration:
                draw_calibration_popup(self.screen, "Relaxation calibration needed", self.font, self.small_font)
            present()
        pygame.quit()
        sys.exit()


if __name__ == "__main__":
    Game().run()
