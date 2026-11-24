"""Juggling Around! - the clown juggles one more ball each time you hold the attention range for it.

Juggling the next ball needs your attention at or above its threshold for 4 seconds in a row.
The seven thresholds are spread evenly from 0 to 75%, with no upper limit.
Leaving the range starts the 4 seconds again. Blink (or spacebar) starts the game.
"""

import math

import pygame

import sounds
from controls import EEGArtifactButton, EEGClient, SpacebarButton, open_game_window, present, use_eeg, wants_quit

from controls import draw_calibration_popup

pygame.init()
sounds.init()

# -----------------------------
# Window setup
# -----------------------------
WIDTH = 800
HEIGHT = 600

screen = open_game_window(WIDTH, HEIGHT, "Juggling Around!")
pygame.display.set_caption("Juggling Around!")

# With --eeg, the headset's attention decides the juggling. Without it, UP and DOWN set a simulated level.
eeg = EEGClient() if use_eeg() else None
button = EEGArtifactButton(eeg) if eeg is not None else SpacebarButton()

clock = pygame.time.Clock()
font = pygame.font.SysFont(None, 36)
small_font = pygame.font.SysFont(None, 24)
start_font = pygame.font.SysFont(None, 72)   # the big "Blink to start" prompt

# -----------------------------
# Juggling rules
# -----------------------------
MAX_BALLS = 7
JUGGLE_TOP_THRESHOLD = 75   # the threshold for the last ball. The others are spread evenly below it
HOLD_MS = 4000        # how long attention has to stay in range before the next ball

# after the last ball, a blink is ignored for this long, so one artifact burst can't restart the game at once
restart_guard_ms = 2000
ended_at = 0

# how fast the balls go round: cycles per second with no balls, and how much faster each ball makes it
JUGGLE_CYCLES_PER_SEC = 0.8
SPEED_UP_PER_BALL = 0.15   # with 7 balls it goes about twice as fast as with none
PEAK_PER_BEAT = 30    # how high a ball flies per beat of its flight, in pixels. A long throw goes higher than a short one

# colours for the tent and the clown's makeup
GOLD = (224, 180, 60)
CURTAIN = (170, 25, 40)
CURTAIN_FOLD = (120, 15, 30)
TENT = (70, 22, 40)
SPOTLIGHT = (140, 60, 80)
MAKEUP = (60, 110, 230)
HUD = (255, 245, 220)   # text colour, light so it reads over the dark tent and the red curtains

BALL_COLOURS = [(230, 60, 60), (250, 200, 40), (60, 170, 80), (60, 120, 230),
                (160, 80, 200), (255, 140, 40), (240, 110, 180)]

# clown layout
CX = WIDTH // 2
FACE_Y = 300
HANDS_Y = 420
HANDS = [(CX - 110, HANDS_Y), (CX + 110, HANDS_Y)]   # left hand, right hand
STAGE_Y = 500   # the top of the stage floor, where the clown sits
GROUND_Y = STAGE_Y - 13                                  # where a thrown ball comes to rest
GROUND_XS = [CX + (k - 3) * 62 for k in range(MAX_BALLS)]
UP_HANDS = [(CX - 75, 225), (CX + 75, 225)]              # hands raised in victory
THROW_AT_MS = 4000      # the clown juggles this long after the last ball, then throws them
TOSS_MS = 550           # how long a thrown ball takes to reach the ground
TOSS_GAP_MS = 0         # the balls are all thrown together. Set above 0 to throw them one after another
TOSS_PEAK = 110         # how high a thrown ball goes
RAISE_AT_MS = THROW_AT_MS + 6 * TOSS_GAP_MS + TOSS_MS + 200   # the hands go up once the last ball has landed
RAISE_MS = 800
END_AT_MS = RAISE_AT_MS + RAISE_MS  # then clown_end.mp3 plays
END_CLIP_MS = 2420      # how long clown_end.mp3 runs. Restarting waits for it

def throw_height(beat, count):
    """How many beats a throw takes. An odd count throws the same height every time. An even count alternates
    between count + 1 and count - 1, both odd, so every throw still crosses hands."""
    if count % 2 == 1:
        return count
    return count + 1 if beat % 2 == 0 else count - 1


ENTRY_BEATS = 0.5   # how long a new ball takes to arc in from the side, in beats


class Schedule:
    """The juggling as a beat schedule. Time is in beats, and every beat has exactly one catch, in alternating hands.
    Each catch sends its ball on a flight of an odd number of beats, so every throw crosses hands.
    A new ball enters from off-screen into the first free catch slot."""

    def __init__(self, count):
        self.count = count
        self.pending = {}     # beat of the next catch -> ball id
        self.next_beat = 0
        self.next_id = 0
        self.flights = []     # (throw beat, catch beat, ball id, entering from off-screen)
        self.first_catch = None   # the beat of the first catch, when the first ball lands

    def _new_id(self):
        self.next_id += 1
        return self.next_id - 1

    def set_count(self, count):
        self.count = count

    def process(self, upto):
        """Works through every beat up to and including upto."""
        while self.next_beat <= upto:
            b = self.next_beat
            if b in self.pending:
                ball = self.pending.pop(b)
                h = throw_height(b, self.count)
                while (b + h) in self.pending:
                    h += 2
                self.pending[b + h] = ball
                self.flights.append((b, b + h, ball, False))
            while len(self.pending) < self.count:     # a new ball arcs in to fill the first free catch
                lo = b + 1
                hi = max(self.pending) if self.pending else lo
                gap = next((g for g in range(lo, hi + 1) if g not in self.pending), hi + 1)
                ball = self._new_id()
                self.pending[gap] = ball
                self.flights.append((gap - ENTRY_BEATS, gap, ball, True))
                if self.first_catch is None:
                    self.first_catch = gap
            self.next_beat += 1

    def prune(self, beat_now):
        self.flights = [f for f in self.flights if f[1] >= beat_now - 2]


# -----------------------------
# Game values
# -----------------------------
attention_level = 50.0   # 0-100, relative attention from the headset, or the simulated level
balls = 0                # balls being juggled, 0 to MAX_BALLS
hold_ms = 0              # how long attention has been in range for the next ball
beat_now = 0.0           # the juggling clock, in beats
win_at = None           # when the last ball was reached (ms), for the victory sequence
victory_since = 0       # ms since then
tossed = False          # the balls have been thrown onto the ground
toss = []               # where each thrown ball is going
hand_lift = 0.0         # 0 with the hands down, 1 raised in victory
end_played = False      # clown_end.mp3 has been started
schedule = Schedule(0)   # where every ball is and where it's going

started = False          # waits for the first blink (or spacebar)
music_stage = None      # "intro", "circus", "gap" (0.5 s of quiet), "interlude", or None when the show is over
stage_changed_at = 0   # when the gap started (ms)
running = True


def range_for(count):
    """Attention range (low, high) in percent for juggling count balls. The threshold is spread evenly from 0 to 75,
    and there is no upper limit: 1 -> 0 and up, 2 -> 12.5 and up, ... 7 -> 75 and up."""
    low = (count - 1) * JUGGLE_TOP_THRESHOLD / (MAX_BALLS - 1)
    return low, 100


def advance(balls, hold_ms, attention, dt):
    """Moves the juggling on by dt milliseconds. Returns the new (balls, hold_ms).
    The next ball needs attention inside its range for HOLD_MS in a row; leaving the range starts again."""
    if balls >= MAX_BALLS:
        return balls, 0
    low, high = range_for(balls + 1)
    if low <= attention <= high:
        hold_ms += dt
    else:
        hold_ms = 0
    if hold_ms >= HOLD_MS:
        return balls + 1, 0
    return balls, hold_ms


def begin_intro():
    """Plays the clown's introduction. The circus music follows once it has finished."""
    global music_stage
    sounds.play_music("clown_start.mp3", loops=0)
    music_stage = "intro"


def restart_game():
    """Back to juggling nothing."""
    global balls, hold_ms, beat_now, schedule, win_at, tossed, toss, hand_lift, end_played
    balls = 0
    hold_ms = 0
    beat_now = 0.0
    schedule = Schedule(0)
    win_at = None
    tossed = False
    toss = []
    hand_lift = 0.0
    end_played = False


CATCH_BEATS = 0.2   # how long a catch takes, in beats


def hand_pulse(hand_index, beat_now):
    """0 to 1 while a catch has just happened in this hand. Catches are one per beat and alternate hands."""
    best = 0.0
    last = math.floor(beat_now)
    for b in (last, last - 1):
        if b % 2 != hand_index:   # a catch on beat b happens in hand b % 2
            continue
        age = beat_now - b
        if 0 <= age < CATCH_BEATS:
            best = max(best, math.sin(math.pi * age / CATCH_BEATS))
    return best


def juggle_speed(count):
    """Cycles per second for count balls. More balls, faster juggling (and the music follows the same rule)."""
    return JUGGLE_CYCLES_PER_SEC * (1 + SPEED_UP_PER_BALL * count)


def draw_fringe(points, length):
    """Gold fringe hanging from each point along an edge."""
    for x, y in points:
        pygame.draw.line(screen, GOLD, (x, y), (x, y + length), 3)
        pygame.draw.circle(screen, GOLD, (x, y + length), 3)


def draw_background():
    """The inside of a circus tent: a lit centre stage, red curtains pulled back at the sides, a gold valance."""
    screen.fill(TENT)
    # spotlight on the centre stage, brightest in the middle
    for radius, colour in ((330, TENT), (260, (95, 35, 55)), (190, SPOTLIGHT)):
        pygame.draw.ellipse(screen, colour, (CX - radius, 300 - radius * 0.6, radius * 2, radius * 1.2))
    # stage floor
    pygame.draw.rect(screen, (90, 50, 30), (0, 500, WIDTH, HEIGHT - 500))
    pygame.draw.line(screen, GOLD, (0, 500), (WIDTH, 500), 3)

    # the curtains: left and right panels, pulled back from the centre
    for side in (0, 1):
        def mirror(x):
            return x if side == 0 else WIDTH - x
        panel = [(mirror(0), 40), (mirror(230), 40), (mirror(170), HEIGHT - 60), (mirror(0), HEIGHT - 60)]
        pygame.draw.polygon(screen, CURTAIN, panel)
        for fold_x in range(30, 230, 40):
            pygame.draw.line(screen, CURTAIN_FOLD, (mirror(fold_x), 40), (mirror(fold_x - 15), HEIGHT - 60), 4)
        # gold fringe down the inner edge of each curtain
        inner = [(mirror(230 - 60 * t_), 40 + (HEIGHT - 100) * t_) for t_ in [i / 14 for i in range(15)]]
        draw_fringe([(x, y) for x, y in inner], 10)

    # gold valance across the top, with fringe hanging from it
    pygame.draw.rect(screen, CURTAIN, (0, 0, WIDTH, 40))
    pygame.draw.rect(screen, GOLD, (0, 36, WIDTH, 6))
    draw_fringe([(x, 42) for x in range(8, WIDTH, 16)], 14)


def draw_outlined_text(surface, text, text_font, center_x, top_y, colour):
    """Text with a dark border and a drop shadow, so it reads over any background."""
    body = text_font.render(text, True, colour)
    border = text_font.render(text, True, (20, 12, 30))
    x = center_x - body.get_width() // 2
    # the border: the dark copy drawn around the text, then the shadow down and to the right, then the text on top
    for dx, dy in ((-3, 0), (3, 0), (0, -3), (0, 3), (-2, -2), (2, -2), (-2, 2), (2, 2)):
        surface.blit(border, (x + dx, top_y + dy))
    surface.blit(border, (x + 5, top_y + 5))
    surface.blit(body, (x, top_y))


def draw_clown():
    skin = (255, 235, 210)
    # body, with a bit of a costume
    pygame.draw.rect(screen, (80, 150, 230), (CX - 45, FACE_Y + 60, 90, STAGE_Y - (FACE_Y + 60)), border_radius=14)
    # arms and hands
    # the arms move only once the balls are coming in, and are raised in victory
    catching = schedule.first_catch is not None and beat_now >= schedule.first_catch and win_at is None
    for hand_index in (0, 1):
        # a ball landing in the hand makes it give (catch), then spring back (release).
        # The elbow bends more during the catch.
        pulse = hand_pulse(hand_index, beat_now) if catching else 0.0
        side = 1 if hand_index == 0 else -1     # the left arm moves right to catch, the right arm moves left
        rest_x, rest_y = HANDS[hand_index]
        up_x, up_y = UP_HANDS[hand_index]
        hand_x = rest_x + (up_x - rest_x) * hand_lift + side * 10 * pulse
        hand_y = rest_y + (up_y - rest_y) * hand_lift + 8 * pulse
        shoulder = (CX - 40 if hand_index == 0 else CX + 40, FACE_Y + 80)
        mid_x = (shoulder[0] + hand_x) / 2
        mid_y = (shoulder[1] + hand_y) / 2
        # the elbow rises on the catch and drops back on the release. Raised, it points out to the side
        elbow = (mid_x - side * 30 * hand_lift, mid_y + (16 - 22 * pulse) * (1 - hand_lift))
        pygame.draw.line(screen, skin, shoulder, elbow, 10)
        pygame.draw.line(screen, skin, elbow, (hand_x, hand_y), 10)
        pygame.draw.circle(screen, skin, (int(elbow[0]), int(elbow[1])), 5)
        pygame.draw.circle(screen, skin, (int(hand_x), int(hand_y)), 12)
        pygame.draw.circle(screen, skin, (int(hand_x), int(hand_y)), 12)
    # hair
    for dx, dy in ((-60, -30), (60, -30), (0, -50), (-40, -10), (40, -10)):
        pygame.draw.circle(screen, (255, 140, 30), (CX + dx, FACE_Y + dy), 22)
    # head and face
    pygame.draw.circle(screen, skin, (CX, FACE_Y), 55)
    for eye_x in (CX - 18, CX + 18):
        eye_y = FACE_Y - 15
        pygame.draw.polygon(screen, MAKEUP, [(eye_x - 13, eye_y - 7), (eye_x + 13, eye_y - 7), (eye_x, eye_y - 22)])
        pygame.draw.polygon(screen, MAKEUP, [(eye_x - 13, eye_y + 7), (eye_x + 13, eye_y + 7), (eye_x, eye_y + 22)])
    pygame.draw.circle(screen, (40, 40, 40), (CX - 18, FACE_Y - 15), 6)
    pygame.draw.circle(screen, (40, 40, 40), (CX + 18, FACE_Y - 15), 6)
    pygame.draw.circle(screen, (220, 30, 30), (CX, FACE_Y + 10), 9)   # red nose
    pygame.draw.arc(screen, (200, 30, 30), (CX - 22, FACE_Y + 20, 44, 24), math.pi, 2 * math.pi, 3)
    # hat
    pygame.draw.polygon(screen, (60, 140, 220), [(CX - 35, FACE_Y - 50), (CX + 35, FACE_Y - 50), (CX, FACE_Y - 100)])


def flight_xy(t0, t1, entering, beat):
    """Where a ball is along its flight at this beat. A new ball arcs in from the side of the screen."""
    p = (beat - t0) / (t1 - t0)
    end = HANDS[t1 % 2]
    if entering:
        start = (-60 if t1 % 2 == 0 else WIDTH + 60, 140)
        ctrl = ((start[0] + end[0]) / 2, min(start[1], end[1]) - 120)
        x = (1 - p) ** 2 * start[0] + 2 * (1 - p) * p * ctrl[0] + p * p * end[0]
        y = (1 - p) ** 2 * start[1] + 2 * (1 - p) * p * ctrl[1] + p * p * end[1]
        return x, y
    start = HANDS[t0 % 2]
    x = start[0] + (end[0] - start[0]) * p
    y = HANDS_Y - PEAK_PER_BEAT * (t1 - t0) * 4 * p * (1 - p)
    return x, y


def toss_xy(item, since):
    """Where a thrown ball is: from where it was when thrown, over an arc, down to its place on the stage."""
    p = min(1.0, max(0.0, (since - item["at"]) / TOSS_MS))
    x = item["sx"] + (item["gx"] - item["sx"]) * p
    y = item["sy"] + (item["gy"] - item["sy"]) * p - 4 * TOSS_PEAK * p * (1 - p)
    return x, y


def draw_balls():
    """Each ball in the air. After the throw, the balls are on the stage."""
    if tossed:
        for item in toss:
            x, y = toss_xy(item, victory_since)
            pygame.draw.circle(screen, BALL_COLOURS[item["ball"] % len(BALL_COLOURS)], (int(x), int(y)), 13)
            pygame.draw.circle(screen, (40, 40, 40), (int(x), int(y)), 13, 2)
        return
    for t0, t1, ball, entering in schedule.flights:
        if not (t0 <= beat_now < t1):
            continue
        x, y = flight_xy(t0, t1, entering, beat_now)
        colour = BALL_COLOURS[ball % len(BALL_COLOURS)]
        pygame.draw.circle(screen, colour, (int(x), int(y)), 13)
        pygame.draw.circle(screen, (40, 40, 40), (int(x), int(y)), 13, 2)


def draw_attention_bar(low, high):
    """A 0-100% bar: the range for the next ball is shaded, and a marker shows the current attention."""
    bar_x, bar_y, bar_w, bar_h = 150, 540, 500, 22
    pygame.draw.rect(screen, (200, 200, 200), (bar_x, bar_y, bar_w, bar_h))
    pygame.draw.rect(screen, (120, 200, 130), (bar_x + int(bar_w * low / 100), bar_y, int(bar_w * (high - low) / 100), bar_h))
    marker_x = bar_x + int(bar_w * attention_level / 100)
    pygame.draw.line(screen, (30, 30, 30), (marker_x, bar_y - 6), (marker_x, bar_y + bar_h + 6), 3)
    pygame.draw.rect(screen, (60, 60, 60), (bar_x, bar_y, bar_w, bar_h), 2)
    label = small_font.render(f"Attention {int(attention_level)}%", True, HUD)
    screen.blit(label, (bar_x + bar_w // 2 - label.get_width() // 2, bar_y - 30))


# -----------------------------
# Main loop
# -----------------------------
while running:
    waiting_for_calibration = False
    dt = min(clock.get_time(), 100)   # ms since the last frame, capped so a stall doesn't jump

    events = pygame.event.get()
    # checked every frame, so an artifact is never missed
    pressed = button.pressed(events)

    # the first blink (or spacebar) starts the game
    if not started and pressed:
        started = True
        begin_intro()

    # after the last ball, a blink starts again, once the guard time has passed
    if started and balls >= MAX_BALLS and pressed and pygame.time.get_ticks() - ended_at > restart_guard_ms:
        restart_game()
        begin_intro()

    for event in events:
        if wants_quit([event]):   # window closed, or Escape
            running = False
        if event.type == pygame.KEYDOWN and event.key == pygame.K_r and balls >= MAX_BALLS \
                and pygame.time.get_ticks() - ended_at > restart_guard_ms:
            restart_game()
            begin_intro()

    # -----------------------------
    # Attention: arrow keys when held, otherwise the headset with --eeg
    # -----------------------------
    keys = pygame.key.get_pressed()
    known = False
    if keys[pygame.K_UP] or keys[pygame.K_DOWN]:
        if keys[pygame.K_UP]:
            attention_level += 0.5
        if keys[pygame.K_DOWN]:
            attention_level -= 0.5
        known = True
        status = "Arrow keys: simulated attention"
    elif eeg is not None:
        levels = eeg.levels()
        if levels is not None and levels["calibrated"] and levels["attention"] is not None:
            # during an artifact the library holds its last value, and the juggling keeps going from it
            attention_level = levels["attention"]
            known = True
            status = "Live: relative attention from your headset"
        else:
            status = "Calibrate on the dashboard to start juggling"
            waiting_for_calibration = True
    else:
        known = True
        status = "Keyboard test: UP/DOWN sets attention"
    attention_level = max(0.0, min(100.0, attention_level))

    # -----------------------------
    # Progress: hold the range for the next ball, for HOLD_MS
    # -----------------------------
    if started and known:
        before = balls
        balls, hold_ms = advance(balls, hold_ms, attention_level, dt)
        if balls == MAX_BALLS and before < MAX_BALLS:
            win_at = pygame.time.get_ticks()
            ended_at = win_at + END_AT_MS + END_CLIP_MS
            music_stage = None   # the circus keeps playing as it is through the victory

    # the victory: juggle for a moment, throw the balls onto the stage, raise the hands, then the clown's end
    if win_at is not None:
        victory_since = pygame.time.get_ticks() - win_at
        if not tossed and victory_since >= THROW_AT_MS:
            tossed = True
            toss = []
            for t0, t1, ball, entering in schedule.flights:
                if t0 <= beat_now < t1 and len(toss) < MAX_BALLS:
                    sx, sy = flight_xy(t0, t1, entering, beat_now)
                    toss.append({"sx": sx, "sy": sy, "gx": GROUND_XS[len(toss)], "gy": GROUND_Y,
                                 "at": victory_since + len(toss) * TOSS_GAP_MS, "ball": ball})
        hand_lift = min(1.0, max(0.0, (victory_since - RAISE_AT_MS) / RAISE_MS))
        if not end_played and victory_since >= END_AT_MS:
            end_played = True
            sounds.play_music("clown_end.mp3", loops=0)

    if started and not tossed:
        beat_now += dt / 1000.0 * juggle_speed(balls) * max(balls, 1)
        schedule.set_count(balls)
        schedule.process(math.floor(beat_now))
        schedule.prune(beat_now)

    # -----------------------------
    # Draw
    # -----------------------------
    # the music: intro, then the circus once, then 0.5 s of quiet, the interlude, and the circus again
    now = pygame.time.get_ticks()
    if music_stage == "intro" and not sounds.music_busy():
        music_stage = "circus"
        sounds.play_music("circus.mp3", loops=0)
    elif music_stage == "circus" and not sounds.music_busy():
        music_stage = "gap"
        stage_changed_at = now
    elif music_stage == "gap" and now - stage_changed_at >= 500:
        music_stage = "interlude"
        sounds.play_music("clown_interlude.mp3", loops=0)
    elif music_stage == "interlude" and not sounds.music_busy():
        music_stage = "circus"
        sounds.play_music("circus.mp3", loops=0)

    draw_background()
    draw_clown()
    draw_balls()

    balls_text = font.render(f"Balls: {balls} / {MAX_BALLS}", True, HUD)
    screen.blit(balls_text, (30, 25))

    if balls >= MAX_BALLS:
        # the restart prompt appears once the restart guard has passed, so it isn't shown during the victory
        prompt = " Blink or press R to start again." if pygame.time.get_ticks() - ended_at > restart_guard_ms else ""
        target_text = small_font.render("You are juggling all 7 balls!" + prompt, True, HUD)
    else:
        low, high = range_for(balls + 1)
        target_text = small_font.render(
            f"Next ball: keep attention at least {round(low)}% for 4 s", True, HUD)
        # progress toward the next ball
        pygame.draw.rect(screen, (200, 200, 200), (30, 100, 300, 14))
        pygame.draw.rect(screen, (70, 160, 90), (30, 100, int(300 * hold_ms / HOLD_MS), 14))
    screen.blit(target_text, (30, 70))
    screen.blit(small_font.render(status, True, HUD), (30, 125))

    if balls < MAX_BALLS:
        low, high = range_for(balls + 1)
        draw_attention_bar(low, high)

    if not started:
        draw_outlined_text(screen, "Blink to start", start_font, WIDTH // 2, 200, HUD)

    if waiting_for_calibration:
        draw_calibration_popup(screen, "Attention calibration needed", font, small_font)
    present()
    clock.tick(60)


pygame.quit()
