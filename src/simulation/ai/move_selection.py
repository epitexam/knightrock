from collections.abc import Sequence

from src.simulation.entities.enemies.schema import EnemyMove


def best_move(
    candidates: Sequence[EnemyMove],
    distance: float,
    interrupt: str | None,
    recent_moves: Sequence[str],
    blocked_moves: Sequence[str],
) -> str | None:
    best: tuple[bool, bool, float, str] | None = None
    for move in candidates:
        repeated = len(recent_moves) >= 2 and recent_moves[-1] == recent_moves[-2] == move.name
        fit = 1.0 - min(1.0, abs(move.range - distance) / max(move.range, 1.0))
        score = (
            fit * move.weight
            - recent_moves.count(move.name) * 0.5
            - blocked_moves.count(move.name) * 0.75
            + float(move.name == interrupt)
        )
        key = (distance >= move.range, repeated, -score, move.name)
        if best is None or key < best:
            best = key
    return None if best is None else best[-1]
