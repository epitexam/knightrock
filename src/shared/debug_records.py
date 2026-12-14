"""Small, bounded samples. A tick probe belongs to one selected actor for one tick."""

from dataclasses import dataclass, field

type Point = tuple[float, float]
type Bounds = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class Pair:
    source: str
    target: str
    kind: str
    outcome: str
    zone: int | None
    delta_hp: float
    swept: tuple[Bounds, ...]
    target_box: Bounds


@dataclass(frozen=True, slots=True)
class Attempt:
    vx: float
    vy: float
    result: str
    steps: int
    path: tuple[Point, ...]


@dataclass(slots=True)
class Projection:
    path: list[Point] = field(default_factory=list)
    result: str = "flight limit"

    def reject(self, reason: str) -> None:
        self.result = reason


@dataclass(slots=True)
class TickProbe:
    actor_id: str
    other_id: str = ""
    pairs: list[Pair] = field(default_factory=list)
    physics: list[str] = field(default_factory=list)
    inputs: list[str] = field(default_factory=list)
    missed: int = 0
    attempts: list[Attempt] = field(default_factory=list)
    goal: Point | None = None
    travel: str = ""
    options: list[str] = field(default_factory=list)
    scores: tuple[tuple[str, float], ...] = ()
    events: list[str] = field(default_factory=list)

    def watches(self, owner: str, target: str) -> bool:
        return (owner == self.actor_id and (not self.other_id or target == self.other_id)) or (
            target == self.actor_id and (not self.other_id or owner == self.other_id)
        )

    def finish(self, trial: Projection, vx: float, vy: float, result: str) -> None:
        if len(self.attempts) < 8:
            self.attempts.append(Attempt(vx, vy, result, len(trial.path) - 1, tuple(trial.path)))


@dataclass(frozen=True, slots=True)
class TickRecord:
    tick: int
    sequence: int
    frame: int
    actor_id: str
    position: Point
    state: str
    grounded: bool
    visible: bool
    role: str
    goal: Point | None
    tactical_x: float | None
    attempts: tuple[Attempt, ...]
    events: tuple[str, ...]
    ai: tuple[str, ...]
    navigation: tuple[str, ...]
    hit_stop: bool
    attack: str = ""
    combat: tuple[str, ...] = ()
    physics: tuple[str, ...] = ()
    pairs: tuple[Pair, ...] = ()
    shots: tuple[tuple[str, Point], ...] = ()
