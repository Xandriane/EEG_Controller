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

running = True

while running:
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False
    keys = pygame.key.get_pressed()

    if keys[pygame.K_UP]:
        calm_level += 1

    if keys[pygame.K_DOWN]:
        calm_level -= 1

    calm_level = max(0, min(100, calm_level))

    if calm_level >= 70:
        growth += growth_rate
    elif calm_level < 40:
        growth -= growth_rate

    growth = max(0, min(100, growth))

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

    pygame.draw.line(
        screen,
        (50, 130, 60),
        (center_x, ground_y),
        (center_x, ground_y - stem_height),
        8
    )

    pygame.draw.circle(
        screen,
        (60, 150, 70),
        (center_x, ground_y - stem_height),
        18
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
        # Tree canopy begins to fill out
        pygame.draw.circle(
            screen,
            (50, 140, 60),
            (center_x - 25, ground_y - stem_height),
            28
        )

        pygame.draw.circle(
            screen,
            (50, 140, 60),
            (center_x + 25, ground_y - stem_height),
            28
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

    pygame.display.flip()
    clock.tick(60)

pygame.quit()