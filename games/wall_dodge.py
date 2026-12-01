"""Wall Dodge - a single-button game.

You race forward down a neon grid tunnel while walls rush toward you. Press
the button (spacebar for now, a blink later) and the game picks the right
dodge (left, right, over or under) for the nearest wall. Your only job is the
timing: press too early and the dodge runs out before the wall arrives.
"""

import math
import random
import sys

import pygame

import sounds

from controls import single_button, open_game_window, present, wants_quit, StartScreen 

WIDTH, HEIGHT = 800, 600
FPS = 60

# ---- camera / world (lanes are 2 wide, the tunnel is 3 high) ----
FOCAL = 420
CX, CY = WIDTH // 2, int(HEIGHT * 0.45)
NEAR, FAR = 0.5, 70.0
HIT_Z = 0.8  # an obstacle is resolved when it reaches this depth
LANE_W = 2.0
TUNNEL_HALF_W = 1.5 * LANE_W
TUNNEL_H = 3.0
EYE_STAND, EYE_OVER, EYE_UNDER = 1.5, 2.4, 0.6
GRID = 4.0  # spacing between the cross-section rings

# ---- gameplay ----
# speed (units/sec) only goes up when a wall is cleared, up to a cap
BASE_SPEED, MAX_SPEED = 12.0, 50.0
SCORE_BOOST = 1.2  # +units/sec per wall cleared
# Random seconds between walls (the distance scales with speed). Most gaps are
# roomy, but some walls arrive in tight clusters.
GAP_MIN, GAP_MAX = 1.8, 3.8
CLOSE_CHANCE = 0.3  # chance a wall spawns right behind the previous one
CLOSE_MIN, CLOSE_MAX = 1.1, 1.5
SPAWN_Z = 60.0
DODGE_TIME = 0.9  # seconds a dodge stays active
RESTART_DELAY = 2.0  # ignore the button for 2 seconds after a crash
# Pressing when the nearest wall is more than DODGE_TIME away is a misfire:
# the button locks for MISFIRE_LOCK seconds, plus MISFIRE_STEP for each
# consecutive misfire. Clearing a wall resets the streak.
MISFIRE_LOCK, MISFIRE_STEP = 1.0, 0.4
SHAKE_TIME = 0.25

# dodge name -> (lane offset, vertical offset)
MOVES = {"LEFT": (-1, 0), "OVER": (0, 1), "RIGHT": (1, 0), "UNDER": (0, -1)}

# kind -> (lanes blocked, height band, dodges that clear it)
OBSTACLES = {
    "center": ((0,), "full", ("LEFT", "RIGHT")),
    "left": ((-1, 0), "full", ("RIGHT",)),
    "right": ((0, 1), "full", ("LEFT",)),
    "low": ((-1, 0, 1), "low", ("OVER",)),
    "high": ((-1, 0, 1), "high", ("UNDER",)),
}
BANDS = {"full": (0.0, TUNNEL_H), "low": (0.0, 1.8), "high": (1.2, TUNNEL_H)}

BG = (4, 8, 14)
CYAN = (0, 230, 255)
ORANGE = (255, 120, 20)
WHITE = (230, 250, 255)


def shade(color, f):
    return tuple(int(c * f) for c in color)


class Obstacle:
    def __init__(self, z, kind):
        self.z = z
        self.kind = kind
        self.lanes, self.band, self.answers = OBSTACLES[kind]
        self.resolved = False

    def hits(self, lane, vert):
        """True if a player dodging to (lane, vert) collides with this wall."""
        if lane not in self.lanes:
            return False
        if self.band == "low":
            return vert != 1
        if self.band == "high":
            return vert != -1
        return True


INSTRUCTIONS = [
    'Walls come rushing down the tunnel towards you.',
    'Blink to dodge the next wall. Time it right.',
    'Blinking too early locks you out for a moment.',
    'Hit a wall and the run ends.',
]


class Game:
    def __init__(self):
        pygame.init()
        sounds.init()
        self.screen = open_game_window(WIDTH, HEIGHT, "Wall Dodge")
        pygame.display.set_caption("Wall Dodge (single button)")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont("consolas,couriernew,monospace", 48, bold=True)
        self.small_font = pygame.font.SysFont("consolas,couriernew,monospace", 22, bold=True)
        self.button = single_button()  # spacebar, or EEG artifacts when run with --eeg
        self.intro = StartScreen("Wall Dodge", INSTRUCTIONS)
        self.best = 0
        self.reset()

    def reset(self):
        self.state = "ready"  # ready -> playing -> over
        self.obstacles = [Obstacle(SPAWN_Z, random.choice(list(OBSTACLES)))]
        self.time = 0.0
        self.passed = 0
        self.scroll = 0.0
        self.dodge = None  # [dodge name, seconds remaining]
        self.lockout = 0.0  # seconds the button stays locked after a misfire
        self.misfires = 0  # consecutive misfires
        self.shake = 0.0
        self.jolt = (0.0, 0.0)
        self.next_gap = self.random_gap()
        self.over_timer = 0.0
        self.cam_x = 0.0
        self.cam_y = EYE_STAND

    # ---------------- logic ----------------
    @property
    def speed(self):
        return min(MAX_SPEED, BASE_SPEED + SCORE_BOOST * self.passed)

    def current_move(self):
        return MOVES[self.dodge[0]] if self.dodge else (0, 0)

    @staticmethod
    def random_gap():
        if random.random() < CLOSE_CHANCE:
            return random.uniform(CLOSE_MIN, CLOSE_MAX)
        return random.uniform(GAP_MIN, GAP_MAX)

    def spawn(self):
        kinds = [k for k in OBSTACLES if k != self.obstacles[-1].kind] if self.obstacles else list(OBSTACLES)
        self.obstacles.append(Obstacle(SPAWN_Z, random.choice(kinds)))

    def animate_camera(self, dt):
        lane, vert = self.current_move()
        target_x = lane * LANE_W
        target_y = {1: EYE_OVER, 0: EYE_STAND, -1: EYE_UNDER}[vert]
        k = 1 - math.exp(-14 * dt)
        self.cam_x += (target_x - self.cam_x) * k
        self.cam_y += (target_y - self.cam_y) * k

    def press(self):
        """Pick the right dodge for the nearest wall, or misfire if it is too far."""
        wall = next((o for o in self.obstacles if not o.resolved), None)
        if wall is None:
            return
        if (wall.z - HIT_Z) / self.speed > DODGE_TIME:
            self.lockout = MISFIRE_LOCK + MISFIRE_STEP * self.misfires
            self.misfires += 1
            self.shake = SHAKE_TIME
        else:
            self.dodge = [random.choice(wall.answers), DODGE_TIME]

    # Update with parameters of player class, dodge time, and input
    def update(self, dt, pressed):
        self.animate_camera(dt)
        if self.shake > 0:
            self.shake = max(0.0, self.shake - dt)
            amp = 14 * self.shake / SHAKE_TIME
            self.jolt = (random.uniform(-amp, amp), random.uniform(-amp, amp))
        else:
            self.jolt = (0.0, 0.0)

        if self.state == "over":
            self.over_timer += dt
            if pressed and self.over_timer >= RESTART_DELAY:
                self.reset()
                sounds.play_music("synthwave.mp3")
                self.state = "playing"
            return

        if self.state == "ready":
            self.scroll += BASE_SPEED * 0.4 * dt  # idle drift
            if self.intro.accept(pressed):
                self.state = "playing"
                sounds.play_music("synthwave.mp3")
            return

        # playing
        self.time += dt
        step = self.speed * dt
        self.scroll += step

        # Event for when player dodges
        if self.dodge:
            self.dodge[1] -= dt
            if self.dodge[1] <= 0:
                self.dodge = None
        # Lockout to prevent spamming and locks player out of inputs
        self.lockout = max(0.0, self.lockout - dt)
        if pressed and self.dodge is None and self.lockout == 0:
            self.press()

        # Collission for if player does not avoid obstacles
        for o in self.obstacles:
            o.z -= step
            if not o.resolved and o.z <= HIT_Z:
                if o.hits(*self.current_move()):
                    o.z = HIT_Z
                    self.best = max(self.best, self.passed)
                    self.state = "over"
                    sounds.stop_music()
                    sounds.play("pop")
                    return
                o.resolved = True
                self.passed += 1
                self.misfires = 0

        self.obstacles = [o for o in self.obstacles if o.z > -1.0]
        if not self.obstacles or self.obstacles[-1].z < SPAWN_Z - self.speed * self.next_gap:
            self.spawn()
            self.next_gap = self.random_gap()

    # ---------------- drawing ----------------
    def project(self, x, y, z):
        s = FOCAL / z
        return (CX + self.jolt[0] + (x - self.cam_x) * s, CY + self.jolt[1] - (y - self.cam_y) * s)

    def glow_line(self, color, a, b):
        pygame.draw.line(self.screen, shade(color, 0.3), a, b, 3)
        pygame.draw.line(self.screen, color, a, b, 1)

    def draw_tunnel(self):
        w = TUNNEL_HALF_W
        # lines running away from the player
        for x in (-w, -LANE_W / 2, LANE_W / 2, w):
            edge = abs(x) == w
            floor = shade(CYAN, 0.8 if edge else 0.4)
            self.glow_line(floor, self.project(x, 0, NEAR), self.project(x, 0, FAR))
            self.glow_line(shade(CYAN, 0.5 if edge else 0.25),
                           self.project(x, TUNNEL_H, NEAR), self.project(x, TUNNEL_H, FAR))
        # rings that stream toward the player
        z = GRID - (self.scroll % GRID)
        while z < FAR:
            if z > NEAR:
                f = max(0.12, 1 - z / FAR)
                pts = [self.project(-w, 0, z), self.project(w, 0, z),
                       self.project(w, TUNNEL_H, z), self.project(-w, TUNNEL_H, z)]
                pygame.draw.lines(self.screen, shade(CYAN, 0.3 * f), True, pts, 3)
                pygame.draw.lines(self.screen, shade(CYAN, f), True, pts, 1)
            z += GRID

    def draw_obstacle(self, o):
        lmin, lmax = min(o.lanes), max(o.lanes)
        x0 = lmin * LANE_W - LANE_W / 2
        x1 = lmax * LANE_W + LANE_W / 2
        y0, y1 = BANDS[o.band]
        a = self.project(x0, y1, o.z)
        b = self.project(x1, y0, o.z)
        rect = pygame.Rect(round(a[0]), round(a[1]), round(b[0] - a[0]), round(b[1] - a[1]))
        f = max(0.25, 1 - o.z / FAR)
        crashed = self.state == "over" and o.z <= HIT_Z
        color = (255, 50, 50) if crashed else ORANGE
        pygame.draw.rect(self.screen, shade(color, 0.12 + 0.1 * f), rect)
        pygame.draw.line(self.screen, shade(color, 0.3 * f), rect.topleft, rect.bottomright, 1)
        pygame.draw.line(self.screen, shade(color, 0.3 * f), rect.topright, rect.bottomleft, 1)
        pygame.draw.rect(self.screen, shade(color, 0.35 * f), rect, 5)
        pygame.draw.rect(self.screen, shade(color, f), rect, 2)

    def draw_text(self, text, y, font=None, color=WHITE):
        surf = (font or self.font).render(text, True, color)
        self.screen.blit(surf, surf.get_rect(center=(WIDTH // 2, y)))

    def draw(self):
        self.screen.fill(BG)
        self.draw_tunnel()
        for o in sorted(self.obstacles, key=lambda o: -o.z):
            if o.z > NEAR:
                self.draw_obstacle(o)

        if self.state == "over":
            flash = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            flash.fill((255, 40, 40, 70))
            self.screen.blit(flash, (0, 0))

        if self.lockout > 0 and self.state == "playing":
            self.draw_text(f"MISFIRE  locked {self.lockout:.1f}s", HEIGHT - 60, self.small_font, (255, 80, 80))
        elif self.dodge:
            self.draw_text(self.dodge[0], HEIGHT - 60, self.small_font, ORANGE)

        self.draw_text(str(self.passed), 36, color=CYAN)
        speed_text = self.small_font.render(f"SPEED {self.speed:.0f}", True, shade(CYAN, 0.7))
        self.screen.blit(speed_text, (16, 14))
        if self.state == "ready":
            self.intro.draw(self.screen)
        elif self.state == "over":
            self.draw_text("DEREZZED", HEIGHT // 2 - 130, color=(255, 80, 80))
            self.draw_text(f"Walls cleared {self.passed}   Best {self.best}", HEIGHT // 2 - 85, self.small_font)
            # the prompt appears once the restart delay has passed
            if self.over_timer >= RESTART_DELAY:
                self.draw_text("Blink to restart", HEIGHT // 2 - 55, self.small_font, ORANGE)
        present()

    def run(self):
        while True:
            events = pygame.event.get()
            if wants_quit(events):   # window closed, or Escape
                break
            dt = min(self.clock.tick(FPS) / 1000, 0.05)
            self.update(dt, self.button.pressed(events))
            self.draw()
        pygame.quit()
        sys.exit()


if __name__ == "__main__":
    Game().run()
