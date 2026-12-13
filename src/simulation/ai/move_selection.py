from collections.abc import Sequence

from src.simulation.entities.enemies.schema import EnemyMove


def best_move(
    candidates: Sequence[EnemyMove],
    distance: float,
    interrupt: str | None,
    recent_moves: Sequence[str],
    blocked_moves: Sequence[str],
) -> str | None:
    if not candidates:
        return None
    scored: list[tuple[float, str]] = []
    for move in candidates:
        if len(recent_moves) >= 2 and recent_moves[-1] == recent_moves[-2] == move.name:
            continue  # never three in a row, whatever the table says
        fit = 1.0 - min(1.0, abs(move.range - distance) / max(move.range, 1.0))
        reach = 1.0 if distance <= move.range else 0.0
        repeats = recent_moves.count(move.name)
        blocked = blocked_moves.count(move.name)
        beats_swing = 1.0 if move.name == interrupt else 0.0
        scored.append(
            (
                reach * 2.0 + fit * move.weight - repeats * 0.5 - blocked * 0.75 + beats_swing,
                move.name,
            )
        )
    if not scored:
        return candidates[0].name
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return scored[0][1]
