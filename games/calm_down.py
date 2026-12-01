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
STREET_LANE_Y = (STREET_Y + 45, STREET_Y + 112)   # near/far traffic lane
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
    _event("Marching Band", 2, ["A parade! For me? How nice."], "band", "street", "fanfare"),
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

# Each event gets its own small procedurally synthesized noise (no recorded audio files
# exist for them), built from short tone and noise-burst segments rather than one generic
# beep per category, so a bark sounds different from a honk or a siren wail.
SOUND_RECIPES = {
    "dog_bark": {"volume": 0.4, "segments": [
        ("tone", 480, 620, 0.09, "sine", 0), ("gap", 0.05), ("tone", 430, 580, 0.09, "sine", 0),
    ]},
    "bike_bell": {"volume": 0.35, "segments": [
        ("tone", 1050, 1050, 0.06, "sine", 0), ("gap", 0.06), ("tone", 1050, 1050, 0.06, "sine", 0),
    ]},
    "car_pass": {"volume": 0.3, "segments": [("tone", 260, 150, 0.35, "sine", 0)]},
    "lawnmower": {"volume": 0.3, "segments": [("noise", 0.35, 3, False)]},
    "car_horn": {"volume": 0.4, "segments": [
        ("tone", 300, 300, 0.18, "square", 0), ("gap", 0.06), ("tone", 300, 300, 0.18, "square", 0),
    ]},
    "jackhammer": {"volume": 0.35, "segments": [
        ("noise", 0.05, 1, True), ("gap", 0.04), ("noise", 0.05, 1, True), ("gap", 0.04), ("noise", 0.05, 1, True),
    ]},
    "argue": {"volume": 0.3, "segments": [("tone", 260, 310, 0.5, "sine", 90)]},
    "boombox_beat": {"volume": 0.35, "segments": [
        ("tone", 110, 110, 0.08, "square", 0), ("gap", 0.1),
        ("tone", 110, 110, 0.08, "square", 0), ("gap", 0.1),
        ("tone", 110, 110, 0.08, "square", 0),
    ]},
    "crash": {"volume": 0.45, "segments": [("noise", 0.35, 1, True)]},
    "siren_wail": {"volume": 0.4, "segments": [("tone", 500, 950, 0.7, "sine", 0)]},
    "fanfare": {"volume": 0.4, "segments": [
        ("tone", 440, 440, 0.12, "sine", 0), ("tone", 550, 550, 0.12, "sine", 0), ("tone", 660, 660, 0.22, "sine", 0),
    ]},
    "parade_march": {"volume": 0.4, "segments": [
        ("tone", 440, 440, 0.1, "sine", 0), ("tone", 90, 90, 0.1, "square", 0),
        ("tone", 550, 550, 0.1, "sine", 0), ("tone", 90, 90, 0.1, "square", 0),
    ]},
    "panic": {"volume": 0.3, "segments": [("tone", 700, 480, 0.12, "sine", 0)]},
    "roar": {"volume": 0.4, "segments": [("noise", 0.55, 26, True)]},
    "firework": {"volume": 0.4, "segments": [("tone", 500, 1300, 0.3, "sine", 0), ("noise", 0.3, 1, True)]},
    "collision_crash": {"volume": 0.42, "segments": [
        ("tone", 440, 440, 0.1, "sine", 0), ("tone", 550, 550, 0.1, "sine", 0), ("noise", 0.3, 1, True),
    ]},
    "ufo_hum": {"volume": 0.35, "segments": [("tone", 300, 900, 0.55, "sine", 60)]},
}
_sound_cache = {}


def _build_sound(name):
    """A short procedurally synthesized sound effect for one event, cached after the first use.

    Separate from sounds.py's fixed FILES: these events have no recorded audio, so each
    noise is built here from tone, gap and white-noise-burst segments, the same technique
    sounds.py uses to build its own white noise.
    """
    if name in _sound_cache:
        return _sound_cache[name]
    info = pygame.mixer.get_init()
    if not info:
        _sound_cache[name] = None
        return None
    rate, _size, channels = info
    buf = array.array("h")
    amp = 9000
    for segment in SOUND_RECIPES[name]["segments"]:
        kind = segment[0]
        if kind == "gap":
            n = int(rate * segment[1])
            buf.extend([0] * (n * channels))
        elif kind == "tone":
            _, freq0, freq1, duration, wave, warble = segment
            n = int(rate * duration)
            fade_n = max(1, int(rate * 0.008))
            square = wave == "square"
            for i in range(n):
                t = i / rate
                freq = freq0 + (freq1 - freq0) * (t / duration) + (warble * math.sin(2 * math.pi * 8 * t) if warble else 0)
                phase = 2 * math.pi * freq * t
                sample = (1.0 if math.sin(phase) >= 0 else -1.0) if square else math.sin(phase)
                fade = min(1.0, i / fade_n, (n - i) / fade_n)
                value = int(amp * sample * fade)
                buf.extend([value] * channels)
        elif kind == "noise":
            _, duration, hold, decay = segment
            n = int(rate * duration)
            value = 0
            for i in range(n):
                if i % hold == 0:
                    value = random.randint(-amp, amp)
                env = (1 - i / n) if decay else 1.0
                buf.extend([int(value * env)] * channels)
    sound = pygame.mixer.Sound(buffer=buf.tobytes())
    _sound_cache[name] = sound
    return sound


def play_event_sound(name, volume_scale=1.0):
    if name is None:
        return
    sound = _build_sound(name)
    if sound is None:
        return
    sound.set_volume(max(0.0, min(1.0, SOUND_RECIPES[name]["volume"] * volume_scale)))
    sound.play()


SKY = (158, 202, 234)
SIDEWALK_COLOR = (196, 196, 200)
CURB_COLOR = (150, 150, 155)
ROAD_COLOR = (62, 64, 70)
ROAD_LINE = (235, 205, 70)
BUILDING_SHADES = [(150, 170, 190), (130, 155, 178), (170, 185, 200)]
TEXT = (30, 30, 35)
POST_COLOR = (120, 120, 125)


class StreetSign:
    """A sign planted at the curb. Regulatory signs (stop/yield) use their real US shape
    and colour; everything else is a joke green street-name board."""

    NAME_W, NAME_H = 150, 36
    STOP_R = 30
    YIELD_SIZE = 60

    def __init__(self, x, spec):
        self.x = x
        self.spec = spec

    def update(self, dx):
        self.x -= dx

    def draw(self, screen, font, caption_font):
        x = int(self.x)
        kind = self.spec["kind"]
        if kind == "stop":
            shape_bottom = SIDEWALK_Y - 70
            pygame.draw.rect(screen, POST_COLOR, (x - 3, shape_bottom, 6, SIDEWALK_Y - shape_bottom))
            self._draw_octagon(screen, x, shape_bottom - self.STOP_R, self.STOP_R, font, caption_font,
                               self.spec.get("joke"))
        elif kind == "yield":
            shape_bottom = SIDEWALK_Y - 66
            pygame.draw.rect(screen, POST_COLOR, (x - 3, shape_bottom, 6, SIDEWALK_Y - shape_bottom))
            self._draw_yield(screen, x, shape_bottom, self.YIELD_SIZE, font, caption_font, self.spec.get("joke"))
        else:
            board = pygame.Rect(0, 0, self.NAME_W, self.NAME_H)
            board.midbottom = (x, SIDEWALK_Y - 62)
            pygame.draw.rect(screen, POST_COLOR, (x - 3, board.bottom, 6, SIDEWALK_Y - board.bottom))
            pygame.draw.rect(screen, (40, 110, 70), board, border_radius=6)
            pygame.draw.rect(screen, (230, 230, 230), board, 2, border_radius=6)
            label = font.render(self.spec["text"], True, (255, 255, 255))
            screen.blit(label, label.get_rect(center=board.center))

    @staticmethod
    def _draw_octagon(screen, cx, cy, r, font, caption_font, joke):
        points = [
            (cx + r * math.sin(math.pi / 8 + i * math.pi / 4), cy - r * math.cos(math.pi / 8 + i * math.pi / 4))
            for i in range(8)
        ]
        pygame.draw.polygon(screen, (200, 30, 30), points)
        pygame.draw.polygon(screen, (255, 255, 255), points, 3)
        label = font.render("STOP", True, (255, 255, 255))
        label_y = cy - 6 if joke else cy
        screen.blit(label, label.get_rect(center=(cx, label_y)))
        if joke:
            caption = caption_font.render(joke, True, (255, 255, 255))
            screen.blit(caption, caption.get_rect(center=(cx, cy + 12)))

    @staticmethod
    def _draw_yield(screen, cx, bottom_y, size, font, caption_font, joke):
        # point-down triangle, the real US orientation for a yield sign
        top_y = bottom_y - size
        points = [(cx - size * 0.58, top_y), (cx + size * 0.58, top_y), (cx, bottom_y)]
        pygame.draw.polygon(screen, (255, 210, 40), points)
        pygame.draw.polygon(screen, (200, 30, 30), points, 3)
        label = font.render("YIELD", True, (160, 20, 20))
        label_y = top_y + size * 0.33
        screen.blit(label, label.get_rect(center=(cx, label_y)))
        if joke:
            caption = caption_font.render(joke, True, (160, 20, 20))
            screen.blit(caption, caption.get_rect(center=(cx, label_y + 16)))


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


def draw_band(screen, cx, cy, t):
    for i in range(3):
        nx = cx - 24 + i * 24
        ny = cy - 16 - _hop(t + i * 0.6, 9, 10)
        pygame.draw.circle(screen, (90, 60, 160), (nx, ny), 6)
        pygame.draw.line(screen, (90, 60, 160), (nx + 5, ny), (nx + 5, ny - 16), 3)


def draw_parade(screen, cx, cy, t):
    for i in range(4):
        nx = cx - 36 + i * 24
        sway = math.sin(t * 6 + i) * 6
        fx, fy = nx + sway, cy - 40
        pygame.draw.line(screen, (120, 90, 60), (nx, cy), (fx, fy), 2)
        pygame.draw.polygon(screen, (230, 150 + (i * 20) % 80, 60), [(fx, fy), (fx + 14, fy + 5), (fx, fy + 10)])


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
    draw_band(screen, cx - 14, cy, t)
    draw_parade(screen, cx + 14, cy, t)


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
        self.screen = open_game_window(WIDTH, HEIGHT, "Calm Down!")
        pygame.display.set_caption("Calm Down!")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont(None, 34)
        self.small_font = pygame.font.SysFont(None, 22)
        self.sign_font = pygame.font.SysFont(None, 20, bold=True)
        self.sign_caption_font = pygame.font.SysFont(None, 14)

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
        for ev in self.events:
            if ev.definition["layer"] == "street":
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
