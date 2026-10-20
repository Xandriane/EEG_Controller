"""Flappy Bird - a single-button game.

Press the button (spacebar for now) to flap. Avoid the pipes.

TEST BRANCH
"""

import random
import sys

import pygame

from controls import SpacebarButton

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

BG = (135, 206, 235)
BIRD = (255, 213, 0)
PIPE = (60, 170, 60)
TEXT = (20, 20, 20)


class Bird:
    RADIUS = 14

    def __init__(self):
        self.x = 150
        self.y = HEIGHT / 2
        self.vy = 0

    def flap(self):
        self.vy = FLAP_SPEED

    def update(self):
        self.vy += GRAVITY
        self.y += self.vy

    def rect(self):
        r = self.RADIUS
        return pygame.Rect(self.x - r, self.y - r, 2 * r, 2 * r)

    def draw(self, screen):
        pygame.draw.circle(screen, BIRD, (int(self.x), int(self.y)), self.RADIUS)


class Pipe:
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
    def __init__(self):
        pygame.init()
        self.screen = pygame.display.set_mode((WIDTH, HEIGHT))
        pygame.display.set_caption("Flappy Bird (single button)")
        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont(None, 48)
        self.small_font = pygame.font.SysFont(None, 28)
        self.button = SpacebarButton()
        self.best = 0
        self.reset()

    def reset(self):
        self.bird = Bird()
        self.pipes = [Pipe(WIDTH + 100)]
        self.score = 0
        self.state = "ready"  # ready -> playing -> over

    def update(self, button_pressed):
        if self.state == "ready":
            if button_pressed:
                self.state = "playing"
                self.bird.flap()
            return

        if self.state == "over":
            if button_pressed:
                self.reset()
            return

        if button_pressed:
            self.bird.flap()
        self.bird.update()

        for pipe in self.pipes:
            pipe.update()
            if not pipe.scored and pipe.x + PIPE_WIDTH < self.bird.x:
                pipe.scored = True
                self.score += 1

        if self.pipes[-1].x < WIDTH - PIPE_SPACING:
            self.pipes.append(Pipe(WIDTH))
        self.pipes = [p for p in self.pipes if p.x + PIPE_WIDTH > 0]

        if self.collided():
            self.best = max(self.best, self.score)
            self.state = "over"

    def collided(self):
        if self.bird.y - Bird.RADIUS < 0 or self.bird.y + Bird.RADIUS > HEIGHT:
            return True
        bird_rect = self.bird.rect()
        return any(bird_rect.colliderect(r) for p in self.pipes for r in p.rects())

    def draw_text(self, text, y, font=None):
        surf = (font or self.font).render(text, True, TEXT)
        self.screen.blit(surf, surf.get_rect(center=(WIDTH // 2, y)))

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
        pygame.display.flip()

    def run(self):
        while True:
            events = pygame.event.get()
            if any(e.type == pygame.QUIT for e in events):
                break
            self.update(self.button.pressed(events))
            self.draw()
            self.clock.tick(FPS)
        pygame.quit()
        sys.exit()


if __name__ == "__main__":
    Game().run()
