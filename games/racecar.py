import pygame

from controls import single_button, open_game_window, present, wants_quit

pygame.init()

# -----------------------------
# Window setup
# -----------------------------
WIDTH = 800
HEIGHT = 600

screen = open_game_window(WIDTH, HEIGHT, "EEG Racecar")
pygame.display.set_caption("EEG Racecar")

# the dodge button: spacebar, or EEG artifacts when run with --eeg
button = single_button()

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

obstacle_x = center_x - obstacle_width // 2
obstacle_y = -100


# -----------------------------
# Game values
# -----------------------------
distance = 0

calm_level = 50
minimum_speed = 4
maximum_speed = 12

game_over = False
running = True

while running:

    # -----------------------------
    # Event handling
    # -----------------------------
    events = pygame.event.get()

    # An artifact (or the spacebar) makes the car dodge. Checked every frame so artifacts are never missed
    if button.pressed(events) and not game_over:

        # Only allow a new dodge if we are not already dodging
        if dodge_frames == 0:
            # Adjust dodge time based on current game speed
            dodge_frames = int(dodge_duration * (8 / obstacle_speed))

            # Alternate dodge direction
            dodge_direction *= -1

    for event in events:

        if wants_quit([event]):   # window closed, or Escape
            running = False

        if event.type == pygame.KEYDOWN:

            # R restarts after a crash
            if event.key == pygame.K_r and game_over:
                obstacle_y = -100
                distance = 0
                calm_level = 50
                dodge_frames = 0
                car_x = car_center_x
                game_over = False

    # -----------------------------
    # Simulated calm level
    # -----------------------------
    keys = pygame.key.get_pressed()

    if not game_over:
        if keys[pygame.K_UP]:
            calm_level += 0.5

        if keys[pygame.K_DOWN]:
            calm_level -= 0.5

    # Keep calm level between 0 and 100
    calm_level = max(0, min(100, calm_level))

    # -----------------------------
    # Calculate speed from calm level
    # -----------------------------
    obstacle_speed = maximum_speed - (
        calm_level / 100
    ) * (maximum_speed - minimum_speed)

    # -----------------------------
    # Dodge movement
    # -----------------------------
    if not game_over:

        if dodge_frames > 0:

            car_x = car_center_x + (dodge_distance * dodge_direction)

            dodge_frames -= 1

        else:

            # Automatically return to center
            car_x = car_center_x


    # -----------------------------
    # Move obstacle
    # -----------------------------
    if not game_over:

        obstacle_y += obstacle_speed

        # Increase distance while driving
        distance += obstacle_speed / 60


        # When obstacle leaves screen,
        # move it back to the top
        if obstacle_y > HEIGHT:
            obstacle_y = -100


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

    if not game_over and car_rect.colliderect(obstacle_rect):
        game_over = True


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
        "UP/DOWN = calm level   SPACE = artifact/dodge",
        True,
        (255, 255, 255)
    )

    screen.blit(instruction_text, (20, 140))

    # Display calm level
    calm_text = font.render(
        f"Calm: {int(calm_level)}",
        True,
        (255, 255, 255)
    )

    screen.blit(calm_text, (20, 60))


    # Display current speed
    speed_text = font.render(
        f"Speed: {obstacle_speed:.1f}",
        True,
        (255, 255, 255)
    )

    screen.blit(speed_text, (20, 100))


    # -----------------------------
    # Game over message
    # -----------------------------
    if game_over:

        crash_text = font.render(
            "CRASH!",
            True,
            (255, 255, 255)
        )

        restart_text = small_font.render(
            "Press R to restart",
            True,
            (255, 255, 255)
        )

        screen.blit(crash_text, (350, 250))
        screen.blit(restart_text, (330, 290))


    present()
    clock.tick(60)


pygame.quit()