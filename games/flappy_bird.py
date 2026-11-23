"""Flappy Bird - a single-button game.

Press the button (spacebar for now) to flap. Avoid the pipes.
"""
# Import necessary packages
import random
import sys
import pygame

# Import Controls
from controls import single_button, open_game_window, present, wants_quit

# Define game resolution and framerate
WIDTH, HEIGHT = 800, 600
FPS = 60

# Modify the values for the game to
 # require less precise, frequent input
GRAVITY = 0.333   # Decrease gravity of player, more 'floaty' controls and reduce fall speed
FLAP_SPEED = -8
PIPE_SPEED = 4  # Increase speed of the pipes traveling across the screen 
PIPE_GAP = 200 # Increase gap to pass through pipes
PIPE_WIDTH = 70
PIPE_SPACING = 300  # Decrease frequency of pipe spawning

# Add a variable 'lives' to allow for errors 
LIVES = 3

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


class Game:
    # Initialize the game session with display of chosen resolution
    # initial values, controls, and tools
    def __init__(self):
        pygame.init()
        self.screen = open_game_window(WIDTH, HEIGHT, "Flappy Bird")
        pygame.display.set_caption("Flappy Bird (single button)")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont(None, 48)
        self.small_font = pygame.font.SysFont(None, 28)
        self.button = single_button()  # spacebar, or EEG artifacts when run with --eeg
        self.best = 0
        self.lives = LIVES
        self.reset()

    # Method to reset game
    def reset(self):
        self.bird = Bird()
        self.pipes = [Pipe(WIDTH + 100)]
        self.score = 0
        self.state = "ready"  # ready -> playing -> over

    # Method to update the game state as it's running
    def update(self, button_pressed):
        # Idle screen
        if self.state == "ready":
            if button_pressed:
                self.state = "playing"
                self.bird.flap()
            return

        # Event for player to restart game
        if self.state == "over":
            if button_pressed:
                self.reset()
            return

        # Event if player flaps/inputs
        if button_pressed:
            self.bird.flap()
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
        self.pipes = [p for p in self.pipes if p.x + PIPE_WIDTH > 0]

        # Event for when player hits an obstacle
        if self.collided():
            #self.lives -= 1
            #if self.lives == 0:
            self.best = max(self.best, self.score)
            self.lives = LIVES  # Reset lives to starting value
            self.state = "over"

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
        self.bird.draw(self.screen)

        self.draw_text(str(self.score), 40)
        if self.state == "ready":
            self.draw_text("Press SPACE to flap", HEIGHT // 2 - 80)
        elif self.state == "over":
            self.draw_text("Game over", HEIGHT // 2 - 60)
            self.draw_text(f"Score {self.score}   Best {self.best}", HEIGHT // 2 - 15, self.small_font)
            self.draw_text("Press SPACE to restart", HEIGHT // 2 + 25, self.small_font)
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
