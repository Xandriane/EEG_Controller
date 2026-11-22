import pygame

pygame.init()

WIDTH = 800
HEIGHT = 600

screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption("Relaxation Tree")

clock = pygame.time.Clock()

calm_level = 50
font = pygame.font.SysFont(None, 36)

growth = 0
growth_rate = 0.05

final_time = None
session_time = 60
start_time = pygame.time.get_ticks()

game_over = False
won = False

small_font = pygame.font.SysFont(None, 24)

instructions = small_font.render(
    "Stay calm to grow the tree. Up/Down arrows simulate EEG input.",
    True,
    (60, 60, 60)
)


running = True

while running:
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False

        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_r and game_over:
                calm_level = 50
                growth = 0
                start_time = pygame.time.get_ticks()
                game_over = False
                won = False
                final_time = None
    keys = pygame.key.get_pressed()

    if not game_over:
        if keys[pygame.K_UP]:
            calm_level += 1

        if keys[pygame.K_DOWN]:
            calm_level -= 1

    calm_level = max(0, min(100, calm_level))

    if not game_over:
        if calm_level >= 70:
            growth += growth_rate
        elif calm_level < 40:
            growth -= growth_rate

    growth = max(0, min(100, growth))

    elapsed_time = (pygame.time.get_ticks() - start_time) // 1000
    time_left = max(0, session_time - elapsed_time)

    if growth >= 100 and not game_over:
        game_over = True
        won = True
        final_time = time_left
    elif time_left == 0 and not game_over:
        game_over = True
        final_time = 0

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

    text = font.render(f"Calm Level: {calm_level}", True, (40, 40, 40))
    screen.blit(text, (30, 30))

    stage_text = font.render(f"Growth Stage: {stage}", True, (40, 40, 40))
    screen.blit(stage_text, (400, 30))

    display_time = final_time if game_over else time_left
    timer_text = font.render(f"Time: {display_time}", True, (40, 40, 40))
    screen.blit(timer_text, (600, 80))

    screen.blit(instructions, (30, 130))

    pygame.draw.rect(screen, (180, 180, 180), (30, 80, 300, 30))
    pygame.draw.rect(screen, (70, 160, 90), (30, 80, calm_level * 3, 30))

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
        if won:
            message = "Tree Fully Grown!"
        else:
            message = "Session Complete"

        end_text = font.render(message, True, (40, 40, 40))
        restart_text = small_font.render(
            "Press R to start a new session",
            True,
            (60, 60, 60)
        )

        screen.blit(end_text, (560, 250))
        screen.blit(restart_text, (535, 290))

    pygame.display.flip()
    clock.tick(60)

pygame.quit()