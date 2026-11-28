import random

import pygame

import sounds

from controls import EEGArtifactButton, EEGClient, SpacebarButton, open_game_window, present, use_eeg, wants_quit

from controls import draw_calibration_popup
from controls import StartScreen

pygame.init()
sounds.init()

WIDTH = 800
HEIGHT = 600

INSTRUCTIONS = [
    'Relax to grow the tree. The calmer you are, the faster it grows.',
    'A session ends after 60 seconds, or when the tree is fully grown.',
    'White noise at low relaxation, nature sounds as you relax.',
    'Blink (or press R) to start a new session after one ends.',
]


screen = open_game_window(WIDTH, HEIGHT, "Relaxation Tree")
intro = StartScreen("Relaxation Tree", INSTRUCTIONS)
pygame.display.set_caption("Relaxation Tree")

clock = pygame.time.Clock()

font = pygame.font.SysFont(None, 36)
small_font = pygame.font.SysFont(None, 24)

# With --eeg, the tree's height is the relative relaxation from the dashboard (0-100%), right now.
# Without it, Up and Down set a simulated level, so the game can be tried without the headset.
eeg = EEGClient() if use_eeg() else None
button = EEGArtifactButton(eeg) if eeg is not None else SpacebarButton()
simulated_level = 50.0
started = False           # the session waits for the first blink (or spacebar)

MAX_GROWTH_PER_SEC = 3.0   # growth rate at 100% relaxation (full height, 100, takes about 33 s)
session_ms = 60 * 1000     # the session counts only the time the level is known
growth = 0.0               # tree height, 0 (ground) to 100 (fully grown). It only ever goes up
won = False
active_ms = 0
level_total = 0.0          # sum of the level over the active frames, for the average at the end
level_frames = 0
game_over = False
ended_at = 0               # when the session ended (ms), so a blink right after it doesn't restart the game

# after a session ends, a blink is ignored for this long, so one artifact burst can't restart it at once
restart_guard_ms = 2000

# background trees, placed once so they stay put. They fill the empty space either side of the main tree.
FOREST_QUIET_DB = -30     # how far below full volume the music sits at 0% relaxation
NOISE_LOUDEST = 0.3       # white noise volume at 0% relaxation
NOISE_GONE_AT = 30       # the white noise fades out linearly and is silent by this relaxation level
SHADES = [(46, 120, 66), (58, 140, 78), (36, 98, 56)]
_scenery = random.Random(7)
BACKGROUND_TREES = []      # (x, base_y, height, shade index)
while len(BACKGROUND_TREES) < 12:
    x = _scenery.randint(10, WIDTH - 10)
    if abs(x - WIDTH // 2) < 120:   # keep the middle clear for the main tree
        continue
    BACKGROUND_TREES.append((x, 520 + _scenery.randint(0, 18), _scenery.randint(70, 170), _scenery.randint(0, 2)))

# taller trees, up to 50% taller than the tallest one above. They stand further back, so they are drawn first
BACK_TREES = []           # (x, base_y, height, shade index)
while len(BACK_TREES) < 8:
    x = _scenery.randint(10, WIDTH - 10)
    if abs(x - WIDTH // 2) < 120:
        continue
    BACK_TREES.append((x, 512 + _scenery.randint(0, 8), _scenery.randint(190, 255), _scenery.randint(0, 2)))


def forest_volume(level):
    """Music volume for a relaxation level, on a decibel scale, so each step up sounds about as big as the last.
    0% is FOREST_QUIET_DB below full volume and 100% is full volume."""
    decibels = FOREST_QUIET_DB * (1 - level / 100.0)
    return 10 ** (decibels / 20.0)


def noise_volume(level):
    """White noise volume for a relaxation level: loudest at 0%, silent from NOISE_GONE_AT on."""
    return NOISE_LOUDEST * max(0.0, 1 - level / NOISE_GONE_AT)


def draw_background_tree(x, base_y, height, shade):
    trunk_width = max(6, height // 10)
    trunk_top = base_y - int(height * 0.45)
    pygame.draw.rect(screen, (110, 80, 55), (x - trunk_width // 2, trunk_top, trunk_width, base_y - trunk_top))
    radius = int(height * 0.28)
    canopy_y = base_y - int(height * 0.62)
    for dx, dy, r in ((0, 0, radius), (-radius // 2, radius // 2, int(radius * 0.8)), (radius // 2, radius // 2, int(radius * 0.8))):
        pygame.draw.circle(screen, SHADES[shade], (x + dx, canopy_y + dy), r)


def restart_game():
    """Puts the session back to its start: tree at the ground, timer at zero."""
    global active_ms, level_total, level_frames, simulated_level, game_over, growth, won
    active_ms = 0
    level_total = 0.0
    level_frames = 0
    simulated_level = 50.0
    game_over = False
    growth = 0.0
    won = False

if eeg is not None:
    instructions_text = "The tree grows with your relative relaxation: 0% stays at the ground, 100% is full height."
else:
    instructions_text = "Keyboard test: Up and Down set the level. Run with --eeg to use the headset."
instructions = small_font.render(instructions_text, True, (60, 60, 60))

running = True

running = True

while running:
    waiting_for_calibration = False
    dt = clock.get_time()   # ms since the last frame

    events = pygame.event.get()
    # checked every frame, so an artifact is never missed
    pressed = button.pressed(events)

    # the first blink (or spacebar) starts the session
    if not started and intro.accept(pressed):
        started = True
        sounds.play_music("forest.mp3")
        sounds.start_noise()

    # after a finished session, a blink starts a new one, once the guard time has passed
    if started and game_over and pressed and pygame.time.get_ticks() - ended_at > restart_guard_ms:
        restart_game()
        sounds.play_music("forest.mp3")
        sounds.start_noise()

    for event in events:
        if wants_quit([event]):   # window closed, or Escape
            running = False

        # R restarts at any time, mid-session or after it ends, and goes back to the blink prompt
        if event.type == pygame.KEYDOWN and event.key == pygame.K_r:
            restart_game()
            sounds.stop_music()
            sounds.stop_noise()
            started = False

    keys = pygame.key.get_pressed()

    if eeg is not None:
        levels = eeg.levels()
        known = levels is not None and levels["calibrated"] and levels["relaxation"] is not None
        if known:
            # during an artifact the library holds its last value, and the tree keeps growing from it
            calm_level = levels["relaxation"]
            status = "Live: relative relaxation from your headset"
        else:
            calm_level = 0.0
            status = "Calibrate on the dashboard to start the session"
            waiting_for_calibration = True
    else:
        if keys[pygame.K_UP]:
            simulated_level = min(100.0, simulated_level + 1)
        if keys[pygame.K_DOWN]:
            simulated_level = max(0.0, simulated_level - 1)
        calm_level = simulated_level
        known = True
        status = "Keyboard test: simulated level"

    # the forest sound gets louder as relaxation rises, from very quiet at 0% to full at 100%
    if started and not game_over:
        sounds.set_music_volume(forest_volume(calm_level))
        sounds.set_noise_volume(noise_volume(calm_level))

    # the session runs only while the level is known, for 60 seconds or until the tree is fully grown
    if known and started and not game_over:
        active_ms += dt
        level_total += calm_level
        level_frames += 1
        # the growth rate is the level as a share of the maximum rate: 0% stands still, 100% grows at full rate.
        # It never goes negative, so the tree can't sink back into the ground
        growth = min(100.0, growth + (calm_level / 100.0) * MAX_GROWTH_PER_SEC * dt / 1000.0)
        if growth >= 100:
            game_over = True
            won = True
            ended_at = pygame.time.get_ticks()
        elif active_ms >= session_ms:
            game_over = True
            ended_at = pygame.time.get_ticks()
    if game_over:
        sounds.stop_music()
        sounds.stop_noise()

    time_left = max(0, (session_ms - active_ms + 999) // 1000)

    if growth < 25:
        stage = "Sprout"
    elif growth < 50:
        stage = "Small Plant"
    elif growth < 75:
        stage = "Growing Plant"
    elif growth < 100:
        stage = "Young Tree"
    else:
        stage = "Fully Grown"

    screen.fill((220, 235, 220))

    text = font.render(f"Relaxation: {calm_level:.0f}%", True, (40, 40, 40))
    screen.blit(text, (30, 30))

    stage_text = font.render(f"Growth Stage: {stage}", True, (40, 40, 40))
    screen.blit(stage_text, (400, 30))

    display_time = time_left
    timer_text = font.render(f"Time: {display_time}", True, (40, 40, 40))
    screen.blit(timer_text, (600, 80))

    screen.blit(instructions, (30, 130))
    screen.blit(small_font.render(status, True, (60, 60, 60)), (30, 110))

    pygame.draw.rect(screen, (180, 180, 180), (30, 80, 300, 30))
    pygame.draw.rect(screen, (70, 160, 90), (30, 80, int(calm_level * 3), 30))

    ground_y = 520
    center_x = WIDTH // 2

    # the taller trees furthest back, then the nearer ones in front, all behind the ground
    for x, base_y, height, shade in BACK_TREES:
        draw_background_tree(x, base_y, height, shade)

    # the instructions panel sits in front of the tall trees and behind the nearer ones
    if not started:
        intro.draw(screen)

    # background trees, behind the ground so their bases look planted
    for x, base_y, height, shade in BACKGROUND_TREES:
        draw_background_tree(x, base_y, height, shade)

    # Ground
    pygame.draw.rect(
        screen,
        (120, 90, 60),
        (0, ground_y, WIDTH, HEIGHT - ground_y)
    )

    stem_height = int(growth * 3)
    trunk_width = 20 + int(growth / 2)

    pygame.draw.line(
        screen,
        (110, 75, 45),
        (center_x, ground_y),
        (center_x, ground_y - stem_height),
        trunk_width
    )

    pygame.draw.circle(
        screen,
        (60, 150, 70),
        (center_x, ground_y - stem_height),
        18
    )

    # Second top leaf appears as the plant gets larger
    if growth >= 40:
        pygame.draw.circle(
            screen,
            (60, 150, 70),
            (center_x + 28, ground_y - stem_height + 5),
            18
        )
    # Third top leaf appears on the left for symmetry
    if growth >= 55:
        pygame.draw.circle(
            screen,
            (60, 150, 70),
            (center_x - 28, ground_y - stem_height + 5),
            18
        )

    # Additional leaves appear as the tree continues growing
    if growth >= 60:
        pygame.draw.ellipse(
            screen,
            (70, 170, 80),
            (center_x + 15, ground_y - stem_height + 35, 45, 22)
        )

    if growth >= 65:
        pygame.draw.ellipse(
            screen,
            (70, 170, 80),
            (center_x - 55, ground_y - stem_height + 50, 45, 22)
        )

    if growth >= 70:
        pygame.draw.ellipse(
            screen,
            (65, 165, 75),
            (center_x + 10, ground_y - stem_height + 75, 45, 22)
        )

    if growth >= 75:
        pygame.draw.ellipse(
            screen,
            (65, 165, 75),
            (center_x - 50, ground_y - stem_height + 90, 45, 22)
        )

    if growth >= 80:
        pygame.draw.ellipse(
            screen,
            (60, 155, 70),
            (center_x + 5, ground_y - stem_height + 115, 50, 24)
        )

    if growth >= 85:
        pygame.draw.ellipse(
            screen,
            (60, 155, 70),
            (center_x - 45, ground_y - stem_height + 135, 50, 24)
        )
    
    # Visual growth stages
    if growth >= 25:
        # First leaf
        pygame.draw.ellipse(
            screen,
            (70, 170, 80),
            (center_x - 45, ground_y - stem_height + 20, 40, 20)
        )

    if growth >= 50:
        # Second leaf
        pygame.draw.ellipse(
            screen,
            (70, 170, 80),
            (center_x + 5, ground_y - stem_height + 45, 40, 20)
        )

    if growth >= 75:
    # Canopy grows wider as the tree matures
        canopy_size = 28 + int((growth - 75) * 1.2)

        pygame.draw.circle(
            screen,
            (50, 140, 60),
            (center_x - canopy_size // 2, ground_y - stem_height),
            canopy_size
        )

        pygame.draw.circle(
            screen,
            (50, 140, 60),
            (center_x + canopy_size // 2, ground_y - stem_height),
            canopy_size
        )

        pygame.draw.circle(
            screen,
            (55, 150, 65),
            (center_x, ground_y - stem_height - canopy_size // 2),
            canopy_size
        )

    if growth >= 100:
        # Flowers appear when fully grown
        pygame.draw.circle(
            screen,
            (220, 120, 160),
            (center_x - 30, ground_y - stem_height - 15),
            8
        )

        pygame.draw.circle(
            screen,
            (220, 120, 160),
            (center_x + 30, ground_y - stem_height - 15),
            8
        )
    if game_over:
        average = level_total / level_frames if level_frames else 0
        message = "Tree Fully Grown!" if won else "Session complete"
        end_text = font.render(f"{message}. Average relaxation {average:.0f}%", True, (40, 40, 40))
        screen.blit(end_text, (120, 250))
        # the prompt appears once the restart guard has passed
        if pygame.time.get_ticks() - ended_at > restart_guard_ms:
            restart_text = small_font.render(
                "Blink or press R to start a new session",
                True,
                (60, 60, 60)
            )
            screen.blit(restart_text, (535, 290))

    if waiting_for_calibration:
        draw_calibration_popup(screen, "Relaxation calibration needed", font, small_font)
    present()
    clock.tick(60)

pygame.quit()