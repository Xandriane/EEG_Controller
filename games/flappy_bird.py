"""Flappy Bird - a single-button game.

Press the button (spacebar for now) to flap. Avoid the pipes.
"""
# Import necessary packages
import math
import random
import sys
import pygame

import sounds

# Import Controls
from controls import single_button, open_game_window, present, wants_quit
from controls import StartScreen

# Define game resolution and framerate
WIDTH, HEIGHT = 800, 600
FPS = 60

# Modify the values for the game to
 # require less precise, frequent input
GRAVITY = 0.1   # Decrease gravity of player, more 'floaty' controls and reduce fall speed 
                    # Higher gravity makes the player sprite feel heavier
                    # Lower gravity makes the player sprite feel lighter
# Reduce gravity from 0.333 to 0.1 to make player lighter and easier to manuever
FLAP_SPEED = -4 # Modify velocity of player
                    # Higher flap speed requires more inputs
                    # Lower flap speed requires less inputs
# Increase flap speed from -8 to -4 to account for player velocity
PIPE_SPEED = 2  # Increase speed of the pipes traveling across the screen 
# Reduce pipe speed from 4 to 2 to allow for slower gameplay
PIPE_GAP = 225 # Increase gap to pass through pipes
# Increase pipe gap from 200 to 225 to allow for more lenient precision
PIPE_WIDTH = 70
PIPE_SPACING = 300  # Decrease frequency of pipe spawning
# after a crash, a blink is ignored for this long, so one artifact burst can't restart the game at once
RESTART_GUARD_MS = 2000
STAR_CHANCE = 0.33  # chance that a new pipe brings a star with it, halfway to the next pipe
# Lower star spawn chance from 0.5 to 0.33 to make event more rare
STAR = (255, 240, 60)

# Define vector positions for background, player, pipes, and text
BG = (135, 206, 235)
BIRD = (255, 213, 0)
PIPE = (60, 170, 60)
TEXT = (20, 20, 20)

# Define player class as bird
class Bird:
    RADIUS = 14 # Define size for player sprite

    # Initialization with starting position, velocity
    def __init__(self):
        self.x = 150
        self.y = HEIGHT / 2
        self.vy = 0

    # flap method which sets velocity as flap speed
    def flap(self):
        self.vy = FLAP_SPEED

    # Update method to increase velocity and height
    def update(self):
        self.vy += GRAVITY
        self.y += self.vy

    def rect(self):
        r = self.RADIUS
        return pygame.Rect(self.x - r, self.y - r, 2 * r, 2 * r)

    # Draw player sprite
    def draw(self, screen):
        pygame.draw.circle(screen, BIRD, (int(self.x), int(self.y)), self.RADIUS)

# Define obstacle class as pipe
class Pipe:
    
    # Initialization with starting lateral position, spawn rate, and success check
    def __init__(self, x):
        self.x = x
        self.gap_y = random.randint(150, HEIGHT - 150)
        self.scored = False

    def update(self):
        self.x -= PIPE_SPEED

    def rects(self):
        top = pygame.Rect(self.x, 0, PIPE_WIDTH, self.gap_y - PIPE_GAP / 2)
        bottom_y = self.gap_y + PIPE_GAP / 2
        bottom = pygame.Rect(self.x, bottom_y, PIPE_WIDTH, HEIGHT - bottom_y)
        return top, bottom

    def draw(self, screen):
        for r in self.rects():
            pygame.draw.rect(screen, PIPE, r)


def star_points(cx, cy, outer, inner):
    """The ten corners of a five-pointed star, with one point up."""
    points = []
    for i in range(10):
        radius = outer if i % 2 == 0 else inner
        angle = math.pi / 2 + i * math.pi / 5
        points.append((cx + radius * math.cos(angle), cy - radius * math.sin(angle)))
    return points


# A small yellow star between the pipes. It drifts left with the pipes, and flying through it collects it.
class Star:
    RADIUS = 10

    def __init__(self, x):
        self.x = x
        self.y = random.randint(90, HEIGHT - 90)
        #self.y = random.randint(50, HEIGHT - 50)    
# TODO: Modify star height spawn to always be collectible 
        self.collected = False

    def update(self):
        self.x -= PIPE_SPEED

    def rect(self):
        r = self.RADIUS
        return pygame.Rect(self.x - r, self.y - r, 2 * r, 2 * r)

    def draw(self, screen):
        pygame.draw.polygon(screen, STAR, star_points(self.x, self.y, self.RADIUS, self.RADIUS // 2 + 1))


INSTRUCTIONS = [
    'Blink to flap and keep the bird in the air.',
    'Fly through the gaps between the pipes to score.',
    'Touch a pipe, the ground or the ceiling and the game ends.',
    'Fly through a yellow star to collect it.',
]


class Game:
    # Initialize the game session with display of chosen resolution
    # initial values, controls, and tools
    def __init__(self):
        pygame.init()
        sounds.init()
        self.screen = open_game_window(WIDTH, HEIGHT, "Flappy Bird")
        pygame.display.set_caption("Flappy Bird (single button)")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont(None, 48)
        self.small_font = pygame.font.SysFont(None, 28)
        self.button = single_button()  # spacebar, or EEG artifacts when run with --eeg
        self.intro = StartScreen("Flappy Bird", INSTRUCTIONS)
        self.best = 0          # best pipes passed this session
        self.best_stars = 0    # best stars collected this session
        #self.lives = LIVES
        self.reset()

    # Method to reset game
    def reset(self):
        self.bird = Bird()
        self.pipes = [Pipe(WIDTH + 100)]
        self.score = 0
        self.stars = []
        self.stars_collected = 0
        self.state = "ready"  # ready -> playing -> over
        self.crashed_at = 0  # when the bird last crashed (ms), for the restart guard

    # Method to update the game state as it's running
    def update(self, button_pressed):
        # Idle screen
        if self.state == "ready":
            if self.intro.accept(button_pressed):
                self.state = "playing"
                self.bird.flap()
                sounds.play("jump")
            return

        # Event for player to restart game
        if self.state == "over":
            if button_pressed and pygame.time.get_ticks() - self.crashed_at > RESTART_GUARD_MS:
                self.reset()
                self.state = "playing"
                self.bird.flap()
                sounds.play("jump")
            return

        # Event if player flaps/inputs
        if button_pressed:
            self.bird.flap()
            sounds.play("jump")
        self.bird.update()

        # Raise score as player moves through gap
         # Check if player is in hitbox
        for pipe in self.pipes:
            pipe.update()
            if not pipe.scored and pipe.x + PIPE_WIDTH < self.bird.x:
                pipe.scored = True
                self.score += 1

        # Check to spawn new pipe
        if self.pipes[-1].x < WIDTH - PIPE_SPACING:
            self.pipes.append(Pipe(WIDTH))
            if random.random() < STAR_CHANCE:
                self.stars.append(Star(WIDTH - PIPE_SPACING // 2))
        self.pipes = [p for p in self.pipes if p.x + PIPE_WIDTH > 0]

        # Stars drift with the pipes. Flying through one collects it and plays the start sound.
        for star in self.stars:
            star.update()
        bird_rect = self.bird.rect()
        for star in self.stars:
            if bird_rect.colliderect(star.rect()):
                star.collected = True
                self.stars_collected += 1
                sounds.play("start")
        self.stars = [s for s in self.stars if not s.collected and s.x + Star.RADIUS > 0]

        # Event for when player hits an obstacle
        if self.collided():
            self.best = max(self.best, self.score)
            self.best_stars = max(self.best_stars, self.stars_collected)
            self.state = "over"
            self.crashed_at = pygame.time.get_ticks()
            sounds.play("flappy_crash")

    # Method for when player collides with obstacle
    def collided(self):
        if self.bird.y - Bird.RADIUS < 0 or self.bird.y + Bird.RADIUS > HEIGHT:
            return True
        bird_rect = self.bird.rect()
        return any(bird_rect.colliderect(r) for p in self.pipes for r in p.rects())

    # Method to display text
     # Takes self, text, and height as input, with optional font
    def draw_text(self, text, y, font=None):
        surf = (font or self.font).render(text, True, TEXT)
        self.screen.blit(surf, surf.get_rect(center=(WIDTH // 2, y)))

    # Method to display game onto screen
     # Display screen, sprite, text,
    def draw(self):
        self.screen.fill(BG)
        for pipe in self.pipes:
            pipe.draw(self.screen)
        for star in self.stars:
            star.draw(self.screen)
        self.bird.draw(self.screen)

        self.draw_text(str(self.score), 40)
        counter = self.small_font.render(f"Stars: {self.stars_collected}", True, TEXT)
        self.screen.blit(counter, (WIDTH - counter.get_width() - 16, 16))
        if self.state == "ready":
            self.intro.draw(self.screen)
        elif self.state == "over":
            self.draw_text("Game over", HEIGHT // 2 - 70)
            self.draw_text(f"Score {self.score}   Best {self.best}", HEIGHT // 2 - 35, self.small_font)
            self.draw_text(f"Stars {self.stars_collected}   Best stars {self.best_stars}", HEIGHT // 2 - 5, self.small_font)
            # the prompt appears once the restart guard has passed
            if pygame.time.get_ticks() - self.crashed_at > RESTART_GUARD_MS:
                self.draw_text("Blink to restart", HEIGHT // 2 + 30, self.small_font)
        present()

    # Method to run game 
     # Runs infinitely until player exits
    def run(self):
        while True:
            events = pygame.event.get()
            if wants_quit(events):   # window closed, or Escape
                break
            self.update(self.button.pressed(events))
            self.draw()
            self.clock.tick(FPS)
        pygame.quit()
        sys.exit()


if __name__ == "__main__":
    Game().run()
