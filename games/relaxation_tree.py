import pygame

from controls import EEGClient, open_game_window, present, use_eeg, wants_quit

pygame.init()

WIDTH = 800
HEIGHT = 600

screen = open_game_window(WIDTH, HEIGHT, "Relaxation Tree")
pygame.display.set_caption("Relaxation Tree")

clock = pygame.time.Clock()

font = pygame.font.SysFont(None, 36)
small_font = pygame.font.SysFont(None, 24)

# With --eeg, the tree's height is the relative relaxation from the dashboard (0-100%), right now.
# Without it, Up and Down set a simulated level, so the game can be tried without the headset.
eeg = EEGClient() if use_eeg() else None
simulated_level = 50.0

MAX_GROWTH_PER_SEC = 3.0   # growth rate at 100% relaxation (full height, 100, takes about 33 s)
session_ms = 60 * 1000     # the session counts only the time the level is known
growth = 0.0               # tree height, 0 (ground) to 100 (fully grown). It only ever goes up
won = False
active_ms = 0
level_total = 0.0          # sum of the level over the active frames, for the average at the end
level_frames = 0
game_over = False

if eeg is not None:
    instructions_text = "The tree grows with your relative relaxation: 0% stays at the ground, 100% is full height."
else:
    instructions_text = "Keyboard test: Up and Down set the level. Run with --eeg to use the headset."
instructions = small_font.render(instructions_text, True, (60, 60, 60))

running = True

running = True

while running:
    dt = clock.get_time()   # ms since the last frame

    for event in pygame.event.get():
        if wants_quit([event]):   # window closed, or Escape
            running = False

        if event.type == pygame.KEYDOWN and event.key == pygame.K_r and game_over:
            active_ms = 0
            level_total = 0.0
            level_frames = 0
            simulated_level = 50.0
            game_over = False
            growth = 0.0
            won = False

    keys = pygame.key.get_pressed()

    held = False   # true while the headset reports an artifact: the library is holding its last values
    if eeg is not None:
        levels = eeg.levels()
        known = levels is not None and levels["calibrated"] and levels["relaxation"] is not None
        if known:
            calm_level = levels["relaxation"]
            held = bool(levels.get("artifact"))
            status = "Paused: artifact on, values held" if held else "Live: relative relaxation from your headset"
        else:
            calm_level = 0.0
            status = "Calibrate on the dashboard to start the session"
    else:
        if keys[pygame.K_UP]:
            simulated_level = min(100.0, simulated_level + 1)
        if keys[pygame.K_DOWN]:
            simulated_level = max(0.0, simulated_level - 1)
        calm_level = simulated_level
        known = True
        status = "Keyboard test: simulated level"

    # the session runs only while the level is known, for 60 seconds or until the tree is fully grown
    if known and not game_over:
        active_ms += dt
        level_total += calm_level
        level_frames += 1
        # the growth rate is the level as a share of the maximum rate: 0% stands still, 100% grows at full rate.
        # It never goes negative, so the tree can't sink back into the ground
        if not held:
            growth = min(100.0, growth + (calm_level / 100.0) * MAX_GROWTH_PER_SEC * dt / 1000.0)
        if growth >= 100:
            game_over = True
            won = True
        elif active_ms >= session_ms:
            game_over = True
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
        restart_text = small_font.render(
            "Press R to start a new session",
            True,
            (60, 60, 60)
        )

        screen.blit(end_text, (120, 250))
        screen.blit(restart_text, (535, 290))

    present()
    clock.tick(60)

pygame.quit()