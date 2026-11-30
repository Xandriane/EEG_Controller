import math

import pygame

import sounds

from controls import EEGArtifactButton, EEGClient, SpacebarButton, open_game_window, present, use_eeg, wants_quit

from controls import draw_calibration_popup
from controls import StartScreen

pygame.init()
sounds.init()

# -----------------------------
# Window setup
# -----------------------------
WIDTH = 800
HEIGHT = 600

INSTRUCTIONS = [
    'Focus to blow the balloon up. Low attention lets it leak out.',
    'Pop it at full size to score. Keep going for more pops.',
    'Blink (or press R) to start again after a pop.',
]


screen = open_game_window(WIDTH, HEIGHT, "Balloon Pop!")
intro = StartScreen("Balloon Pop!", INSTRUCTIONS)
pygame.display.set_caption("Balloon Pop!")

# With --eeg, the headset's attention fills the balloon and an artifact (blink) starts and restarts the game.
# The UP and DOWN arrow keys always set the attention level, for testing without the headset. While one is held,
# it overrides the headset reading. The spacebar always works as the blink.
eeg = EEGClient() if use_eeg() else None
button = EEGArtifactButton(eeg) if eeg is not None else SpacebarButton()

clock = pygame.time.Clock()
font = pygame.font.SysFont(None, 36)
small_font = pygame.font.SysFont(None, 24)

center_x = WIDTH // 2
balloon_center_y = 300


# -----------------------------
# Balloon setup
# -----------------------------
# size runs from 0 to 100; the balloon pops when it reaches pop_size
min_size = 10
start_size = 20
pop_size = 100

# size units per second. Above dead_zone, the balloon inflates: the rate rises linearly from 0 at dead_zone
# to inflate_rate at full attention. At or below dead_zone, it deflates: slowest just under dead_zone,
# and fastest (leak_rate) at zero attention. Max deflation is much slower than max inflation.
dead_zone = 0.15
inflate_rate = 25.0
leak_rate = 4.0
# the inflate sound plays only while the balloon grows faster than this (size units per second),
# so a balloon that is barely moving stays quiet
inflate_sound_min_rate = 1.0

# attention above this inflates no faster than this value. The headset levels are already scaled so that a raw
# focus of 70 (GAME_LEVEL_PEAK in the backend) reads as 100, so the cap is 100 on the game's scale.
# Lower it to make the balloon stop inflating sooner.
attention_cap = 100

# after a pop, a blink is ignored for this long, so one artifact burst can't restart the game at once
restart_guard_ms = 2000
popped_at = 0
pop_burst_ms = 800

# how fast the arrow keys change attention, in attention units per frame (about 30 per second at 60 FPS)
arrow_step = 0.5


# -----------------------------
# Game values
# -----------------------------
# attention_level: 0 = not focused (leaks), 100 = very focused (inflates fast)
attention_level = 60
size = start_size
popped_count = 0

started = False     # the game waits for the first blink (or spacebar) before the balloon moves
game_over = False
running = True

# Function to restart the game in the case of a death or win
def restart_game():
    """Puts the balloon back to its starting size. The popped count is kept."""
    global size, game_over
    size = start_size
    game_over = False

# Function to modify the display level based on concentration and size
def balloon_colour(t):
    """Blue when the balloon is small, shifting to red as it nears popping. t runs from 0 to 1."""
    return (int(80 + 175 * t), int(160 - 90 * t), int(255 - 185 * t))

# Main loop for when the game runs
while running:
    waiting_for_calibration = False

    # -----------------------------
    # Event handling
    # -----------------------------
    events = pygame.event.get()

    # checked every frame, so an artifact is never missed
    pressed = button.pressed(events)

    # Idle screen before player starts
    if not started:
        # the first blink (or spacebar) starts the game
        if intro.accept(pressed):
            started = True
            sounds.play("start")

    # Idle game over screen
    elif game_over:
        # a blink restarts after a pop, once the guard time has passed
        if pressed and pygame.time.get_ticks() - popped_at > restart_guard_ms:
            restart_game()
            sounds.play("start")

    # Checks for events during the games running state
    for event in events:

        # Checks if the player has closed out of the game and terminates
        if wants_quit([event]):   # window closed, or Escape
            running = False

        # Checks for events in the form of a keyboard or EEG input
        if event.type == pygame.KEYDOWN:

            # R restarts after a pop too, as a backup to the blink
            if event.key == pygame.K_r and game_over and pygame.time.get_ticks() - popped_at > restart_guard_ms:
                restart_game()
                sounds.play("start")

    # -----------------------------
    # Attention level: arrow keys when held, otherwise from the headset with --eeg
    # -----------------------------
    keys = pygame.key.get_pressed()
    live = True         # False when there is no usable reading, so the balloon holds still

    # Debugging tools that allow for game levels to be modified via the keyboard
    if keys[pygame.K_UP] or keys[pygame.K_DOWN]:
        if not game_over:
            # Raise the concentration level
            if keys[pygame.K_UP]:
                attention_level += arrow_step
            # Lower the concentration level
            if keys[pygame.K_DOWN]:
                attention_level -= arrow_step
        status = "Arrow keys: simulated attention"

    # Checks for EEG device to be plugged in 
    elif eeg is not None:
        # Assigns the game levels from the EEG's recorded levels
        levels = eeg.levels()
        # Ensures that the device is calibrated 
        if levels is not None and levels["calibrated"] and levels["attention"] is not None:
            # during an artifact the library holds its last value, so the balloon keeps it
            attention_level = levels["attention"]
            status = "Live: relative attention from your headset"
        # Situation in which the headset is NOT calibrated and prompts the user to do so
        else:
            live = False
            status = "Calibrate on the dashboard to fill the balloon"
            waiting_for_calibration = True

    # Idle state
    else:
        status = "Keyboard test: UP/DOWN sets attention"

    # Keep attention between 0 and 100
    attention_level = max(0, min(100, attention_level))

    # -----------------------------
    # Balloon size: attention blows it up, low attention lets it leak out slowly
    # -----------------------------
    # seconds since the last frame, capped so a stall doesn't make a big jump
    dt = min(clock.get_time(), 100) / 1000

    loop_sound = None   # the balloon sound to loop this frame: inflating, deflating, or silence
    # Main gameplay loop
    if started and not game_over and live:
        attention = min(attention_level, attention_cap) / 100
        # Set the rate of the balloon to grow if attention is above the set value
        if attention > dead_zone:
            rate = inflate_rate * (attention - dead_zone) / (1 - dead_zone)
        # Set the rate of the balloon to shrink if attention is below the set value
        else:
            rate = -leak_rate * (dead_zone - attention) / dead_zone
        # Adjust the size respectively
        size += rate * dt
        size = max(min_size, size)

        # Sound effects for inflating, deflating, and neutral
        if rate > inflate_sound_min_rate:
            loop_sound = "balloon_inflate"
        elif rate < 0:
            loop_sound = "balloon_deflate"
        else:
            loop_sound = None
        # at its smallest the balloon can't deflate any more, so the deflate sound stops
        if size <= min_size and rate < 0:
            loop_sound = None

        # Conditional for when the player wins and pops the balloon
        if size >= pop_size:
            # Set size back to max and reset game
            size = pop_size
            game_over = True
            popped_at = pygame.time.get_ticks()
            popped_count += 1
            sounds.play("pop")
            loop_sound = None

    sounds.set_loop(loop_sound)

    # -----------------------------
    # Draw background
    # -----------------------------
    screen.fill((135, 206, 235))

    t = size / pop_size
    radius = 25 + size * 1.5

    # Graphics for the main gameplay loop
    if not game_over:

        # Draw knot and string first, so the balloon sprite is overlayed
        knot_y = balloon_center_y + radius
        pygame.draw.line(screen, (40, 40, 40), (center_x, knot_y + 12), (center_x, knot_y + 90), 2)
        pygame.draw.polygon(screen, balloon_colour(t),
                            [(center_x - 8, knot_y), (center_x + 8, knot_y), (center_x, knot_y + 12)])

        # Draw balloon as an elipse, taller than it is wide
        balloon_rect = pygame.Rect(0, 0, int(radius * 1.7), int(radius * 2))
        balloon_rect.center = (center_x, balloon_center_y)
        pygame.draw.ellipse(screen, balloon_colour(t), balloon_rect)

    else:

        # Draw explosion as a short burst of lines where the balloon was
        elapsed = min(pygame.time.get_ticks() - popped_at, pop_burst_ms)
        burst_length = 40 + 220 * (elapsed / pop_burst_ms)
        for i in range(12):
            angle = i * 2 * math.pi / 12
            end = (center_x + math.cos(angle) * burst_length, balloon_center_y + math.sin(angle) * burst_length)
            pygame.draw.line(screen, (255, 220, 80), (center_x, balloon_center_y), end, 4)

    # -----------------------------
    # Size gauge on the right, filled from the bottom
    # -----------------------------
    gauge_rect = pygame.Rect(WIDTH - 70, 120, 30, 360)
    fill_height = int(gauge_rect.height * (size / pop_size))
    pygame.draw.rect(screen, (255, 255, 255), gauge_rect, 2)
    pygame.draw.rect(screen, balloon_colour(t),
                     (gauge_rect.x + 3, gauge_rect.bottom - fill_height, gauge_rect.width - 6, fill_height))

    # -----------------------------
    # Text
    # -----------------------------
    popped_text = font.render(f"Popped: {popped_count}", True, (255, 255, 255))
    screen.blit(popped_text, (20, 20))

    attention_text = font.render(f"Attention: {int(attention_level)}", True, (255, 255, 255))
    screen.blit(attention_text, (20, 60))

    size_text = font.render(f"Size: {int(size)}", True, (255, 255, 255))
    screen.blit(size_text, (20, 100))

    instruction_text = small_font.render(
        "High attention fills the balloon. Low attention lets it leak.",
        True,
        (255, 255, 255)
    )
    screen.blit(instruction_text, (20, 140))

    # Write starting text in all white
    status_text = small_font.render(status, True, (255, 255, 255))
    screen.blit(status_text, (20, 170))

    # Starting screen
    if not started:
        intro.draw(screen)

    # Game over text which displays when game is won and balloon explodes
    elif game_over:
        pop_text = font.render("POP!", True, (255, 255, 255))
        screen.blit(pop_text, (center_x - pop_text.get_width() // 2, 250))
        # the prompt appears once the restart guard has passed
        if pygame.time.get_ticks() - popped_at > restart_guard_ms:
            restart_text = small_font.render("Blink or press R to start again", True, (255, 255, 255))
            screen.blit(restart_text, (center_x - restart_text.get_width() // 2, 290))

    # Idle screen during calibration process
    if waiting_for_calibration:
        draw_calibration_popup(screen, "Attention calibration needed", font, small_font)
    present()
    clock.tick(60)


pygame.quit()
