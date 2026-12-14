"""What the drawing reads on a fighter and the simulation never does."""

from dataclasses import dataclass


@dataclass(slots=True)
class RenderHints:
    """Render-only state of one entity: never snapshotted, never read by a rule.

    Kept apart from the entity's simulation state so the split is a type and
    not a comment per field: a rollback restores everything on the entity
    except this object, and nothing in the fixed tick may branch on it.
    """

    flash_timer: float = 0.0
    """Seconds left of the white wash a hit that dealt damage leaves."""

    parry_flash_timer: float = 0.0
    """Seconds left of the gold wash a perfect guard leaves."""

    reaction_age: float = 0.0
    """Seconds for which the last hit reaction still counts as fresh."""

    landed_impact: float = 0.0
    """Fall speed on the tick the entity touched down, 0 on every other tick."""

    turn_ratio: float = 0.0
    """How far through a pivot the fighter is: 1 at the start, 0 when the facing lands."""

    previous_center: tuple[float, float] | None = None
    """Where the hitbox's centre was when the tick being drawn began.

    Written at the top of every tick, a frozen one included, so a frame drawn
    between two ticks can place the fighter between the two positions. None
    until the first tick a fighter lives through.
    """

    sight_origin: tuple[float, float] | None = None
    sight_point: tuple[float, float] | None = None
    search_goal: tuple[float, float] | None = None
    perception_distance: float = 0.0
    """Distance to the target of the last sight test, for the debug overlay."""

    perception_zone: float = 0.0
    """Which cone the last sight test landed in: 1 focused, less peripheral."""

    perception_blocked: bool = False
    """Whether the last sight test was stopped by geometry before anything cleared."""

    perception_blocker: tuple[float, float] | None = None
    """Where along the eye-to-target segment the first blocking wall was crossed."""

    perception_mark: str = ""
    """The comic mark to pop (?, !, !!) and its remaining seconds.

    Written only when a guard's phase *changes*, not while it holds, so the
    mark appears suddenly and retracts instead of sitting over the head.
    """

    perception_mark_timer: float = 0.0

    ai_scores: tuple[tuple[str, float], ...] = ()

    bark_key: str = ""
    """A text key to shout (``bark.suspicious``), and its remaining seconds.

    A key, not a string: the simulation owns when to speak, the interface owns
    what it says and in which language.
    """

    bark_timer: float = 0.0
    interrupt_move: str = ""
    """The move that could interrupt the player's live swing, if one could."""
    """The decision layer's top scores, best first, for the debug card."""

    alert_phase: str = ""
    """The encounter's phase -- alert, evasion, caution -- for the HUD banner."""

    stealth_state: str = ""
    """The player's own read of the situation: hidden, exposed, suspicious, spotted.

    Written by the tick that knows every guard's phase, read by the HUD. It is
    a hint, not a rule: nothing in the simulation branches on it.
    """

    def pop_bark(self, key: str, duration: float) -> None:
        """Shout a text key for a while, replacing whatever was said."""
        self.bark_key = key
        self.bark_timer = duration

    def pop_mark(self, mark: str, duration: float) -> None:
        """Show a mark now and let it retract after ``duration``.

        The one write path for both the perception system and the attack state,
        so a new tier cannot be spelled differently in two places.
        """
        self.perception_mark = mark
        self.perception_mark_timer = duration

    def tick(self, delta_time: float) -> None:
        """Run the three timers down; the other two are written each tick by their owners."""
        if self.flash_timer > 0.0:
            self.flash_timer = max(0.0, self.flash_timer - delta_time)
        if self.parry_flash_timer > 0.0:
            self.parry_flash_timer = max(0.0, self.parry_flash_timer - delta_time)
        if self.reaction_age > 0.0:
            self.reaction_age = max(0.0, self.reaction_age - delta_time)
        if self.bark_timer > 0.0:
            self.bark_timer = max(0.0, self.bark_timer - delta_time)
            if self.bark_timer == 0.0:
                self.bark_key = ""
        if self.perception_mark_timer > 0.0:
            self.perception_mark_timer = max(0.0, self.perception_mark_timer - delta_time)
            if self.perception_mark_timer == 0.0:
                self.perception_mark = ""
