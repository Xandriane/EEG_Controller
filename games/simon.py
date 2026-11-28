"""Simon's Music School - a rhythm game.

Each round starts with a count of four beats. Simon then plays a bar of notes on a staff while a playhead sweeps
across it once, and each note shows as Simon plays it. Then another count of four, and it's your turn: the same
staff and sweep, with Simon's notes still showing, and you blink where they were. Each note you blink in time scores
points, by how close they were. Nothing repeats: the next round is a new pattern, and the bar grows as rounds go on.
A quiet metronome runs through the round. Simon's notes ring out with a ding.
"""

import math
import random
import sys

import pygame

import sounds
from controls import single_button, open_game_window, present, wants_quit
from controls import StartScreen

WIDTH, HEIGHT, FPS = 800, 600, 60

MEASURE_MS = 2000        # one bar, at 120 BPM in 4/4
BEAT_MS = 500            # one beat: the metronome, and the count-in
COUNT_IN_MS = 4 * BEAT_MS  # the count of four before Simon, and before you
SLOT_MS = 250            # the smallest slot a note can sit on (an eighth note)
MIN_NOTE_GAP_MS = 500   # notes are at least this far apart, so each one can be blinked on its own
TOLERANCE_MS = 150       # how close a blink has to be to its note to count at all
PRE_BLINK_MS = 75       # a blink up to this much before the measure begins still counts (half the valid window)
POPUP_MS = 600          # how long a timing label stays above the notes before it fades
DING_WINDOW_MS = 100    # a counted blink within this much of its note rings the ding (up to okay)
# points by how close a counted blink is to its note: (within this many ms, points)
POINT_TIERS = [(25, 50), (75, 40), (100, 30), (150, 20)]   # perfect, good, okay, bad
TIER_NAMES = ["perfect", "good", "okay", "bad"]
MAX_MISSES = 5          # notes missed (no counted blink) before the game ends
BAD_MISS_WEIGHT = 0.5   # a blink that counts but is 'bad' (100-150 ms) adds this much to the misses
RESTART_GUARD_MS = 2000 # after a game over, a blink is ignored for this long
METRONOME_VOLUME = 0.2   # the metronome is quiet
HIT_VOLUME = 1.0         # Simon's notes ring out loudest

STAFF_Y = 300
DEMO_LEFT, DEMO_RIGHT = 40, 760   # the staff, the same for Simon and for you

BG = (20, 20, 30)
STAFF = (90, 90, 110)
NOTE = (120, 130, 150)
NOTE_LIT = (255, 210, 60)
PLAYHEAD = (240, 240, 240)
HIT = (240, 240, 240)
HIT_GOOD = (80, 220, 120)
HIT_MISS = (240, 100, 100)
MISS = (240, 100, 100)     # the red for a miss
TEXT = (240, 240, 240)


def label_for(gap):
    """The timing label for a counted blink this many ms from its note."""
    for (within, _points), name in zip(POINT_TIERS, TIER_NAMES):
        if gap <= within:
            return name
    return "bad"


def points_for(gap):
    """Points for a blink this many ms from its note, from the tiers. 0 if it's too far to count."""
    for within, points in POINT_TIERS:
        if gap <= within:
            return points
    return 0


def make_pattern(level):
    """The notes for a round: 1 note in round 1, 2 in round 2, then one more every two rounds, up to 12.
    Notes are at least MIN_NOTE_GAP_MS apart. The bar grows to fit the notes: one bar holds up to four."""
    notes = min(1 + (level + 1) // 2, 12)
    gap = MIN_NOTE_GAP_MS // SLOT_MS
    measures = math.ceil(notes * gap / 8)
    slots = 8 * measures
    picks = sorted(random.sample(range(slots - (notes - 1) * (gap - 1)), notes))
    onsets = [(pick + i * (gap - 1)) * SLOT_MS for i, pick in enumerate(picks)]
    return onsets, measures * MEASURE_MS


INSTRUCTIONS = [
    'Simon plays a rhythm on the staff. Watch it closely.',
    'Then copy it: blink on each note as the playhead passes it.',
    'Blink within 150 ms of a note to count it. Closer scores more.',
    'Five misses end the game. A bad timing counts as half a miss.',
]


class Game:
    def __init__(self):
        pygame.init()
        sounds.init()
        self.screen = open_game_window(WIDTH, HEIGHT, "Simon's Music School")
        pygame.display.set_caption("Simon's Music School")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont(None, 40)
        self.big_font = pygame.font.SysFont(None, 120)
        self.small_font = pygame.font.SysFont(None, 26)
        self.button = single_button()    # spacebar, or blinks with --eeg
        self.intro = StartScreen("Simon's Music School", INSTRUCTIONS)
        self.reset()

    def reset(self):
        self.level = 0               # rounds played
        self.score = 0               # running score, from the points for each counted blink
        self.pass_points = 0         # points scored in the current pass
        self.strays = []             # blinks this pass that didn't count (the red misses)
        self.misses = 0              # notes missed so far (no counted blink within 150 ms)
        self.over_at = 0
        self.popups = []             # timing labels above the notes, fading out
        self.state = "ready"         # ready -> count -> demo -> count -> play -> count ...
        self.verdict = None          # the result of the last pass
        self.notes, self.length = make_pattern(self.level)
        self.hits = []               # your blinks in this pass
        self.hit_ok = {}             # blink time -> True if it matched a note

    def begin_round(self, now):
        """A new round: a new pattern, and a count of four before Simon plays it. The beat grid starts here."""
        self.notes, self.length = make_pattern(self.level)
        self.clock_origin = now
        self.last_click = -1
        self.start_count(now, "demo")

    def start_count(self, now, next_state):
        self.state = "count"
        self.count_start = now
        self.count_next = next_state
        if next_state == "demo":     # a new round starts with no notes showing; the second count keeps them
            self.fired = set()       # notes Simon has played so far
        if next_state == "play":     # the pass starts when this count ends, so blinks in the count can already count
            self.loop_start = now + COUNT_IN_MS
            self.matched = set()
            self.pass_points = 0
            self.strays = []
        self.hits = []
        self.hit_ok = {}

    def tick_metronome(self, now):
        beat = math.floor((now - self.clock_origin) / BEAT_MS)
        if beat > self.last_click:
            self.last_click = beat
            sounds.play("metronome", METRONOME_VOLUME)

    def register_blink(self, now):
        """A blink during your turn. If it's within the tolerance of a note not yet matched, it counts and dings."""
        self.hits.append(now)
        best = None
        for i, onset in enumerate(self.notes):
            if i in self.matched:
                continue
            gap = abs(now - (self.loop_start + onset))
            if gap <= TOLERANCE_MS and (best is None or gap < best[0]):
                best = (gap, i)
        if best is None:
            self.hit_ok[now] = False
            self.strays.append(now)
            self.misses += 1       # a red miss counts at once
            self.popups.append({"text": "miss", "x": self.x_at(now - self.loop_start), "born": now, "colour": MISS})
        else:
            gap, index = best
            self.matched.add(index)
            points = points_for(gap)
            self.pass_points += points
            self.score += points
            self.hit_ok[now] = True
            label = label_for(gap)
            if label == "bad":
                self.misses += BAD_MISS_WEIGHT   # a counted but bad timing counts as half a miss
            colour = MISS if label == "bad" else (TEXT if label == "okay" else HIT_GOOD)
            self.popups.append({"text": label, "x": self.x_at(now - self.loop_start), "born": now, "colour": colour})
            if gap <= DING_WINDOW_MS:
                sounds.play("ding", HIT_VOLUME)

    def judge(self, now):
        """One pass ends. Each red miss cancels the unmatched note closest to it. The notes left over are misses.
        Five misses end the game."""
        unmatched = [i for i in range(len(self.notes)) if i not in self.matched]
        for stray in self.strays:
            if not unmatched:
                break
            nearest = min(unmatched, key=lambda i: abs(stray - (self.loop_start + self.notes[i])))
            unmatched.remove(nearest)
        for i in unmatched:
            self.popups.append({"text": "miss", "x": self.x_at(self.notes[i]), "born": now, "colour": MISS})
        correct = len(self.matched)
        self.misses += len(unmatched)   # the notes left over (the red misses were counted when they happened)
        self.verdict = f"{correct} of {len(self.notes)} notes   +{self.pass_points}"
        if self.misses >= MAX_MISSES:
            self.state = "over"
            self.over_at = now
            return
        self.level += 1
        self.begin_round(now)

    def update(self, now, tapped):
        if self.state == "ready":
            if self.intro.accept(tapped):
                self.verdict = None
                self.begin_round(now)
        elif self.state == "count":
            self.tick_metronome(now)
            if tapped and self.count_next == "play" and now >= self.loop_start - PRE_BLINK_MS:
                self.register_blink(now)
            if now - self.count_start >= COUNT_IN_MS:
                if self.count_next == "demo":
                    self.state = "demo"
                    self.demo_start = self.count_start + COUNT_IN_MS
                else:
                    self.state = "play"
        elif self.state == "demo":
            self.tick_metronome(now)
            elapsed = now - self.demo_start
            for i, onset in enumerate(self.notes):
                if i not in self.fired and elapsed >= onset:
                    self.fired.add(i)
                    sounds.play("ding", HIT_VOLUME)
            if elapsed >= self.length:
                self.start_count(self.demo_start + self.length, "play")
        elif self.state == "play":
            self.tick_metronome(now)
            if self.misses >= MAX_MISSES:
                self.state = "over"
                self.over_at = now
                return
            if tapped and now <= self.loop_start + self.length + TOLERANCE_MS:
                self.register_blink(now)
            if now >= self.loop_start + self.length + TOLERANCE_MS:
                self.judge(now)
        elif self.state == "over":
            if tapped and now - self.over_at > RESTART_GUARD_MS:
                self.reset()
                self.begin_round(now)

    def x_at(self, time_ms):
        """Where a moment in the pass sits on the staff: the sweep runs from the left end to the right end."""
        fraction = min(1.0, max(0.0, time_ms / self.length))
        return DEMO_LEFT + fraction * (DEMO_RIGHT - DEMO_LEFT)

    def draw_staff(self):
        pygame.draw.line(self.screen, STAFF, (DEMO_LEFT, STAFF_Y), (DEMO_RIGHT, STAFF_Y), 3)
        for boundary in range(0, self.length, MEASURE_MS):
            x = self.x_at(boundary)
            pygame.draw.line(self.screen, STAFF, (x, STAFF_Y - 50), (x, STAFF_Y + 50), 3)

    def draw_text(self, text, y, font=None, colour=TEXT, x=WIDTH // 2):
        surf = (font or self.font).render(text, True, colour)
        self.screen.blit(surf, surf.get_rect(center=(x, y)))

    def draw_popups(self, now):
        """Timing labels above the notes. They fade out. A miss is red and shakes, less as it fades."""
        self.popups = [p for p in self.popups if 0 <= now - p["born"] <= POPUP_MS]
        for p in self.popups:
            age = now - p["born"]
            surf = self.small_font.render(p["text"], True, p["colour"])
            surf.set_alpha(int(255 * (1 - age / POPUP_MS)))
            shake = 0
            if p["text"] == "miss":
                shake = int(4 * (1 - age / POPUP_MS) * math.sin(age / 15))
            self.screen.blit(surf, surf.get_rect(center=(int(p["x"]) + shake, STAFF_Y - 50)))

    def draw_count(self, now):
        for i, onset in enumerate(self.notes):
            if i in self.fired:
                pygame.draw.circle(self.screen, NOTE, (int(self.x_at(onset)), STAFF_Y), 14)
        beat = min(4, math.floor((now - self.count_start) / BEAT_MS) + 1)
        self.draw_text(str(beat), 420, self.big_font, NOTE_LIT)

    def draw_demo(self, now):
        elapsed = now - self.demo_start
        for i, onset in enumerate(self.notes):
            if i in self.fired:
                lit = elapsed < onset + SLOT_MS
                pygame.draw.circle(self.screen, NOTE_LIT if lit else NOTE, (int(self.x_at(onset)), STAFF_Y), 14)
        playhead = self.x_at(elapsed)
        pygame.draw.line(self.screen, PLAYHEAD, (playhead, STAFF_Y - 70), (playhead, STAFF_Y + 70), 2)

    def draw_play(self, now):
        for onset in self.notes:
            pygame.draw.circle(self.screen, NOTE, (int(self.x_at(onset)), STAFF_Y), 14)
        playhead = self.x_at(now - self.loop_start)
        pygame.draw.line(self.screen, PLAYHEAD, (playhead, STAFF_Y - 70), (playhead, STAFF_Y + 70), 2)
        for hit in self.hits:
            colour = HIT
            if hit in self.hit_ok:
                colour = HIT_GOOD if self.hit_ok[hit] else HIT_MISS
            pygame.draw.circle(self.screen, colour, (int(self.x_at(hit - self.loop_start)), STAFF_Y), 10)

    def draw(self, now):
        self.screen.fill(BG)
        if self.state == "over":
            self.draw_text("Game over", HEIGHT // 2 - 60)
            self.draw_text(f"Score {self.score}   Rounds {self.level}", HEIGHT // 2 - 10, self.small_font)
            # the prompt appears once the restart guard has passed
            if pygame.time.get_ticks() - self.over_at > RESTART_GUARD_MS:
                self.draw_text("Blink to restart", HEIGHT // 2 + 30, self.small_font)
            present()
            return
        if self.state == "ready":
            self.intro.draw(self.screen)
        else:
            self.draw_staff()
        if self.state == "count":
            self.draw_count(now)
        elif self.state == "demo":
            self.draw_demo(now)
        elif self.state == "play":
            self.draw_play(now)
        self.draw_text(f"Round {self.level + 1}", 30, self.small_font, x=90)
        self.draw_text(f"Score {self.score}", 30, self.small_font, x=WIDTH - 110)
        self.draw_text(f"Misses {self.misses:g}/{MAX_MISSES}", 30, self.small_font)
        self.draw_popups(now)
        present()

    def run(self):
        while True:
            events = pygame.event.get()
            if wants_quit(events):   # window closed, or Escape
                break
            now = pygame.time.get_ticks()
            self.update(now, self.button.pressed(events))
            self.draw(now)
            self.clock.tick(FPS)
        pygame.quit()
        sys.exit()


if __name__ == "__main__":
    Game().run()
