import pygame

from src.presentation.rendering.camera import Camera
from src.shared.debug_records import Point, TickRecord


def draw_navigation(surface: pygame.Surface, camera: Camera, record: TickRecord) -> None:
    def screen(pt: Point) -> Point:
        return camera.apply(pygame.FRect(*pt, 1, 1)).topleft

    origin = screen(record.position)
    pygame.draw.circle(surface, (204, 219, 239), origin, 6, 2)
    if record.goal is not None:
        goal = screen(record.goal)
        pygame.draw.line(surface, (238, 191, 70), origin, goal, 1)
        pygame.draw.circle(surface, (238, 191, 70), goal, 9, 2)
    if record.tactical_x is not None:
        pygame.draw.circle(
            surface, (194, 120, 255), screen((record.tactical_x, record.position[1])), 7, 2
        )
    for trial in record.attempts:
        color = (80, 228, 154) if trial.result == "accepted" else (252, 106, 108)
        path = [screen(p) for p in trial.path]
        if len(path) > 1:
            pygame.draw.lines(surface, color, False, path, 2)
            pygame.draw.circle(surface, color, path[-1], 5)
            if trial.result == "accepted":
                x, y = path[-1]
                pygame.draw.line(surface, (98, 175, 250), (x - 14, y + 3), (x + 14, y + 3), 3)


def draw_contacts(
    surface: pygame.Surface, camera: Camera, record: TickRecord, records: tuple[TickRecord, ...]
) -> None:
    for pair in record.pairs:
        pygame.draw.rect(surface, (74, 223, 236), camera.apply(pygame.FRect(pair.target_box)), 2)
        for area in pair.swept:
            pygame.draw.rect(surface, (239, 149, 104), camera.apply(pygame.FRect(area)), 2)
    paths: dict[str, list[Point]] = {}
    for sample in records:
        if not record.tick - 24 < sample.tick <= record.tick:
            continue
        for key, pt in sample.shots:
            paths.setdefault(key, []).append(camera.apply(pygame.FRect(*pt, 1, 1)).topleft)
    for trail in paths.values():
        if len(trail) > 1:
            pygame.draw.lines(surface, (228, 188, 75), False, trail, 2)
