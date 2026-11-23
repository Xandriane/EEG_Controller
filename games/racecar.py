import random

import pygame

from controls import (EEGArtifactButton, EEGClient, SpacebarButton, open_game_window, present, use_eeg,
                      wants_quit)

pygame.init()

# -----------------------------
# Window setup
# -----------------------------
WIDTH = 800
HEIGHT = 600

screen = open_game_window(WIDTH, HEIGHT, "EEG Racecar")
pygame.display.set_caption("EEG Racecar")

# With --eeg, the headset gives two things: artifacts make the car dodge, and attention sets the speed.
# Without it, the spacebar dodges and UP/DOWN set a simulated attention level.
eeg = EEGClient() if use_eeg() else None
button = EEGArtifactButton(eeg) if eeg is not None else SpacebarButton()

clock = pygame.time.Clock()
font = pygame.font.SysFont(None, 36)
small_font = pygame.font.SysFont(None, 24)


# -----------------------------
# Road setup
# -----------------------------
road_width = 400
road_left = (WIDTH - road_width) // 2
road_right = road_left + road_width
center_x = WIDTH // 2


# -----------------------------
# Player car setup
# -----------------------------
car_width = 50
car_height = 80

car_center_x = center_x - car_width // 2
car_y = HEIGHT - 120

car_x = car_center_x


# -----------------------------
# Dodge setup
# -----------------------------
dodge_frames = 0

# At 60 FPS, 40 frames is about 2/3 second
dodge_duration = 40

dodge_distance = 100

# Alternate left/right for each dodge
dodge_direction = -1


# -----------------------------
# Obstacle setup
# -----------------------------
obstacle_width = 60
obstacle_height = 70

# gap above the top of the screen before an obstacle comes back, in pixels (random within these bounds)
obstacle_gap_min = 200
obstacle_gap_max = 450

obstacle_x = center_x - obstacle_width // 2
obstacle_y = -obstacle_height - random.randint(obstacle_gap_min, obstacle_gap_max)


# -----------------------------
# Game values
# -----------------------------
distance = 0

# attention_level: 0 = not focused (faster), 100 = very focused (slower)
attention_level = 50

# speed range, in pixels per frame
minimum_speed = 3
maximum_speed = 12

# the speed moves toward the target from the attention level. Its rate depends on attention:
# high attention slows the car quickly; low attention lets it speed up slowly
speed = maximum_speed
slowdown_rate_base = 0.5    # speed units per second at zero attention
slowdown_rate_extra = 4.5   # extra per second at full attention
speedup_rate_base = 0.3     # speed units per second at full attention
speedup_rate_extra = 1.5    # extra per second at zero attention

# after a crash, a blink is ignored for this long, so one artifact burst can't restart the game at once
restart_guard_ms = 1000
crashed_at = 0

started = False     # the game waits for the first blink (or spacebar) before the car moves
game_over = False
running = True


def restart_game():
    """Puts the game back to the start: road empty, car centred, speed at the top."""
    global obstacle_y, distance, dodge_frames, car_x, speed, game_over
    obstacle_y = -obstacle_height - random.randint(obstacle_gap_min, obstacle_gap_max)
    distance = 0
    dodge_frames = 0
    car_x = car_center_x
    speed = maximum_speed
    game_over = False


while running:

    # -----------------------------
    # Event handling
    # -----------------------------
    events = pygame.event.get()

    # checked every frame, so an artifact is never missed
    pressed = button.pressed(events)

    if not started:
        # the first blink (or spacebar) starts the game; it doesn't dodge yet
        if pressed:
            started = True

    elif game_over:
        # a blink restarts after a crash, once the guard time has passed
        if pressed and pygame.time.get_ticks() - crashed_at > restart_guard_ms:
            restart_game()
            started = True

    elif pressed:
        # an artifact (or the spacebar) makes the car dodge. Only allow a new dodge if we are not already dodging
        if dodge_frames == 0:
            # Adjust dodge time based on current game speed
            dodge_frames = int(dodge_duration * (8 / speed))

            # Alternate dodge direction
            dodge_direction *= -1

    for event in events:

        if wants_quit([event]):   # window closed, or Escape
            running = False

        if event.type == pygame.KEYDOWN:

            # R restarts after a crash too, as a backup to the blink
            if event.key == pygame.K_r and game_over and pygame.time.get_ticks() - crashed_at > restart_guard_ms:
                restart_game()
                started = True

    # -----------------------------
    # Attention level: from the headset with --eeg, otherwise UP/DOWN
    # -----------------------------
    keys = pygame.key.get_pressed()
    if eeg is not None:
        levels = eeg.levels()
        if levels is not None and levels["calibrated"] and levels["attention"] is not None:
            # while an artifact is on, the library is holding its last values, so keep the speed as it is
            if not levels["artifact"]:
                attention_level = levels["attention"]
            status = "Live: relative attention from your headset"
            if levels["artifact"]:
                status = "Paused: artifact on, speed held"
        else:
            status = "Calibrate on the dashboard to set the speed"
    else:
        if not game_over:
            if keys[pygame.K_UP]:
                attention_level += 0.5
            if keys[pygame.K_DOWN]:
                attention_level -= 0.5
        status = "Keyboard test: simulated attention"

    # Keep attention between 0 and 100
    attention_level = max(0, min(100, attention_level))

    # -----------------------------
    # Speed: more attention, slower. The change is gradual, and its rate depends on attention
    # -----------------------------
    attention = attention_level / 100
    target_speed = maximum_speed - attention * (maximum_speed - minimum_speed)

    # seconds since the last frame, capped so a stall doesn't make a big jump
    dt = min(clock.get_time(), 100) / 1000

    if speed > target_speed:
        # slowing down: quick when attention is high
        speed = max(target_speed, speed - (slowdown_rate_base + slowdown_rate_extra * attention) * dt)
    elif speed < target_speed:
        # speeding up: slow when attention is high, quicker when it's low
        speed = min(target_speed, speed + (speedup_rate_base + speedup_rate_extra * (1 - attention)) * dt)

    obstacle_speed = speed

    # -----------------------------
    # Dodge movement
    # -----------------------------
    if started and not game_over:

        if dodge_frames > 0:

            car_x = car_center_x + (dodge_distance * dodge_direction)

            dodge_frames -= 1

        else:

            # Automatically return to center
            car_x = car_center_x


    # -----------------------------
    # Move obstacle
    # -----------------------------
    if started and not game_over:

        obstacle_y += obstacle_speed

        # Increase distance while driving
        distance += obstacle_speed / 60


        # When the obstacle leaves the bottom of the screen, bring it back from above with a random gap
        if obstacle_y > HEIGHT:
            obstacle_y = -obstacle_height - random.randint(obstacle_gap_min, obstacle_gap_max)


    # -----------------------------
    # Collision detection
    # -----------------------------
    car_rect = pygame.Rect(
        car_x,
        car_y,
        car_width,
        car_height
    )

    obstacle_rect = pygame.Rect(
        obstacle_x,
        obstacle_y,
        obstacle_width,
        obstacle_height
    )

    if started and not game_over and car_rect.colliderect(obstacle_rect):
        game_over = True
        crashed_at = pygame.time.get_ticks()


    # -----------------------------
    # Draw background
    # -----------------------------
    screen.fill((60, 140, 60))


    # -----------------------------
    # Draw road
    # -----------------------------
    pygame.draw.rect(
        screen,
        (70, 70, 70),
        (road_left, 0, road_width, HEIGHT)
    )


    # Road edges
    pygame.draw.line(
        screen,
        (255, 255, 255),
        (road_left, 0),
        (road_left, HEIGHT),
        5
    )

    pygame.draw.line(
        screen,
        (255, 255, 255),
        (road_right, 0),
        (road_right, HEIGHT),
        5
    )


    # -----------------------------
    # Draw player car
    # -----------------------------
    pygame.draw.rect(
        screen,
        (50, 100, 220),
        car_rect
    )


    # -----------------------------
    # Draw obstacle
    # -----------------------------
    pygame.draw.rect(
        screen,
        (220, 60, 60),
        obstacle_rect
    )


    # -----------------------------
    # Display distance
    # -----------------------------
    distance_text = font.render(
        f"Distance: {int(distance)} m",
        True,
        (255, 255, 255)
    )

    screen.blit(distance_text, (20, 20))


    # Instructions
    instruction_text = small_font.render(
        "More attention slows the car. SPACE or an artifact dodges.",
        True,
        (255, 255, 255)
    )

    screen.blit(instruction_text, (20, 140))

    # Display attention level
    attention_text = font.render(
        f"Attention: {int(attention_level)}",
        True,
        (255, 255, 255)
    )

    screen.blit(attention_text, (20, 60))


    # Display current speed
    speed_text = font.render(
        f"Speed: {obstacle_speed:.1f}",
        True,
        (255, 255, 255)
    )

    screen.blit(speed_text, (20, 100))

    status_text = small_font.render(status, True, (255, 255, 255))
    screen.blit(status_text, (20, 170))


    # -----------------------------
    # Start and game over messages
    # -----------------------------
    if not started:

        start_text = font.render(
            "Blink to start",
            True,
            (255, 255, 255)
        )

        screen.blit(start_text, (330, 250))

    elif game_over:

        crash_text = font.render(
            "CRASH!",
            True,
            (255, 255, 255)
        )

        restart_text = small_font.render(
            "Blink or press R to restart",
            True,
            (255, 255, 255)
        )

        screen.blit(crash_text, (350, 250))
        screen.blit(restart_text, (300, 290))


    present()
    clock.tick(60)


pygame.quit()
