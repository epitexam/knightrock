"""Debug drawing of what enemies perceive.

The simulation never imports this module. It only exposes plain perception
scalars on its fighters; the layer turns those into a cone fan, a ring at the
last known position and a certainty bar. The fan casts rays against the static
rectangles already handed to the overlay, so the drawing shows the same kind of
occlusion the AI uses without giving the renderer a copy of the physics world.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping

import pygame

from src.presentation.rendering.camera import Camera
from src.presentation.ui.panel_renderer import PanelRenderer
from src.presentation.ui.text import t
from src.presentation.ui.world_overlay.bars import health_bar_rect
from src.presentation.ui.world_overlay.metrics import (
    CONE_RAY_COUNT,
    MetricsCache,
    WorldOverlayMetrics,
)
from src.shared.colors import Color, Colors
from src.simulation.perception.awareness import Phase
from src.simulation.perception.belief_map import BeliefMap
from src.simulation.perception.geometry import (
    BoxIndex,
    coffin_half_angle,
    eye_point,
    ray_hit_distance,
)
from src.simulation.perception.model import PerceptionState
from src.simulation.settings import Awareness as AwarenessSettings
from src.simulation.settings import Perception as PerceptionSettings

__all__ = ["PerceptionLayer"]

#: Cone and bar colours by certainty. Calm is deliberately dim: the interesting
#: states are the ones where the enemy is reacting to something.
_PHASE_COLORS: dict[Phase, Color] = {
    Phase.UNAWARE: Colors.debug_cone,
    Phase.SUSPICIOUS: Colors.debug_lkp,
    Phase.ALERT: Colors.debug_awareness,
}


def _mark_scale(progress: float) -> float:
    """Snap out past full size, settle, hold, then vanish: a comic exclamation.

    The hold is the point: an overshoot that immediately shrinks reads as a
    flicker, not as a mark.
    """
    if progress < 0.1:
        return 0.5 + 0.8 * (progress / 0.1)  # 0.5 -> 1.3, almost instantly
    if progress < 0.25:
        return 1.3 - 0.3 * ((progress - 0.1) / 0.15)  # settle back to 1.0
    if progress < 0.6:
        return 1.0
    shrunk = 1.0 - ((progress - 0.6) / 0.4) ** 1.3
    return shrunk if shrunk > 0.0 else 0.0


def _mark_rise(progress: float) -> float:
    """How far up the mark is, in units of its total rise, over its life.

    Not a straight climb: it bounces up, dips back, bounces again with a
    damping envelope, and only the last stretch is a clean departure. The
    oscillation is what makes it feel alive rather than sliding.
    """
    bob = math.sin(progress * math.pi * 5.0) * 0.25 * (1.0 - progress)
    return progress + bob


def _angle_delta(angle: float, facing: float) -> float:
    """Signed shortest rotation from ``facing`` to ``angle``, in [-pi, pi]."""
    return (angle - facing + math.pi) % (2.0 * math.pi) - math.pi


#: Largest angular gap between two drawn rays. Corner rays alone are exact but
#: sparse -- in an open room the fan is just its two edges, which reads as a
#: hollow cone. Filling to this step keeps the exact corners *and* a solid fan.
CONE_MAX_STEP_RAD = math.radians(4.0)


def _cone_angles(
    eye: tuple[float, float],
    facing: float,
    half: float,
    range_px: float,
    walls: list[pygame.Rect | pygame.FRect],
) -> list[float]:
    """Ray angles: the cone edges, every wall corner, and enough fill between.

    Casting at the corner angles (and a hair either side) is the standard trick
    that makes the fan exact instead of approximate: between two consecutive
    such angles the nearest wall cannot change. The fill step is a purely
    visual addition on top, so no interior is left empty.
    """
    epsilon = 1e-4
    angles = [facing - half, facing + half]
    for wall in walls:
        for corner in (
            (wall.left, wall.top),
            (wall.right, wall.top),
            (wall.left, wall.bottom),
            (wall.right, wall.bottom),
        ):
            dx = corner[0] - eye[0]
            dy = corner[1] - eye[1]
            if dx == 0.0 and dy == 0.0:
                continue
            if dx * dx + dy * dy > range_px * range_px:
                continue
            angle = math.atan2(dy, dx)
            if abs(_angle_delta(angle, facing)) <= half:
                angles.append(angle - epsilon)
                angles.append(angle + epsilon)
    # Work in angles relative to the facing: no wrap inside one cone.
    deltas = sorted(_angle_delta(angle, facing) for angle in angles)
    filled: list[float] = []
    for delta in deltas:
        if filled:
            gap = delta - filled[-1]
            if gap > CONE_MAX_STEP_RAD:
                count = int(gap / CONE_MAX_STEP_RAD)
                start = filled[-1]
                filled.extend(start + gap * index / (count + 1) for index in range(1, count + 1))
        filled.append(delta)
    if len(filled) > CONE_RAY_COUNT:
        stride = len(filled) / CONE_RAY_COUNT
        filled = [filled[int(index * stride)] for index in range(CONE_RAY_COUNT)]
        filled[-1] = deltas[-1]
    return [facing + delta for delta in filled]


class PerceptionLayer:
    """Draw cones, last-known positions and awareness for visible fighters."""

    #: The fan is only reconsidered when the eye or the cone has really moved:
    #: a guard that stands still costs nothing, and a crowd of them shares the
    #: work across frames instead of recasting every ray every frame.
    _CACHE_QUANTUM = 4.0
    _CACHE_LIMIT = 64
    #: Degrees the outermost glyphs of a multi-mark lean outward, and how far
    #: apart they sit as a fraction of one glyph's width.
    _TILT_DEG = 18.0
    _SPREAD = 0.85

    def __init__(self, renderer: PanelRenderer, metrics: MetricsCache) -> None:
        self.renderer = renderer
        self.metrics_cache = metrics
        self._wall_key: tuple[tuple[float, float, float, float], ...] = ()
        self._fan_cache: dict[int, tuple[tuple[object, ...], list[tuple[float, float]]]] = {}
        #: Outlined glyphs and their scaled variants, keyed by what shapes them.
        #: Four glyphs and a few scale steps: the whole fight reuses them.
        # Keyed by glyph, colour *and font size*: a window resize rebuilds the
        # font larger, and a cache that ignored the size kept serving the old
        # tiny glyphs.
        self._glyph_cache: dict[tuple[str, Color, int], pygame.Surface] = {}
        self._scaled_cache: dict[tuple[str, Color, int, float], pygame.Surface] = {}
        self._rotated_cache: dict[tuple[str, Color, int, float, float], pygame.Surface] = {}

    def draw(self, sprites: Iterable[pygame.sprite.Sprite], camera: Camera) -> None:
        """Draw one frame of perception hints into the renderer's surface."""
        metrics = self.metrics_cache.current
        walls: list[pygame.Rect | pygame.FRect] = []
        for sprite in sprites:
            if getattr(sprite, "hitbox", None) is not None:
                continue
            rect = getattr(sprite, "rect", None)
            if isinstance(rect, (pygame.Rect, pygame.FRect)):
                walls.append(rect)
        # One bucket per frame, shared by every enemy: a ray then tests only the
        # walls in the cells it crosses instead of the whole level.
        key = tuple((w.x, w.y, w.width, w.height) for w in walls)
        if key != self._wall_key:
            self._fan_cache.clear()
            self._wall_key = key
        wall_index = BoxIndex(walls)
        for sprite in sprites:
            perception: PerceptionState | None = getattr(sprite, "perception", None)
            hitbox = getattr(sprite, "hitbox", None)
            if perception is None or hitbox is None:
                continue
            eye = eye_point(hitbox)
            self._cone(perception, sprite, eye, walls, wall_index, camera, metrics.cone_line_width)
            hints = getattr(sprite, "render_hints", None)
            start = getattr(hints, "sight_origin", None)
            end = getattr(hints, "sight_point", None)
            if hints is not None and start is not None and end is not None:
                color = Colors.red if hints.perception_blocked else Colors.debug_lkp
                pygame.draw.line(
                    self.renderer.surface,
                    color,
                    self._screen_point(start, camera),
                    self._screen_point(end, camera),
                    metrics.cone_line_width + 1,
                )
            self._last_known(
                perception,
                getattr(sprite, "render_hints", None),
                camera,
                metrics.lkp_ring_radius,
                metrics.lkp_ring_width,
            )
            self._awareness(perception, hitbox, camera, metrics)
        self.draw_search_debug(sprites, camera)

    def _cone(
        self,
        perception: PerceptionState,
        sprite: pygame.sprite.Sprite,
        eye: tuple[float, float],
        walls: list[pygame.Rect | pygame.FRect],
        wall_index: BoxIndex,
        camera: Camera,
        width: int,
    ) -> None:
        vision_range = float(getattr(sprite, "vision_range", 0.0))
        if vision_range <= 0.0:
            return
        fov = float(getattr(sprite, "vision_fov_deg", 360.0))
        pitch = float(getattr(sprite, "gaze_pitch", 0.0))
        # Screen y grows down: looking up is a negative angle when facing right,
        # and the other way round when facing left.
        facing = -pitch if getattr(sprite, "facing_right", True) else math.pi + pitch
        half = min(math.pi, math.radians(fov) / 2.0)
        color = _PHASE_COLORS.get(perception.phase, Colors.debug_cone)
        origin = self._screen_point(eye, camera)
        # A target already seen stays in reach longer, exactly as in the rule.
        reach = vision_range * (PerceptionSettings.LOSE_RANGE_MULT if perception.visible else 1.0)
        for tip in self._fan(sprite, eye, facing, half, reach, walls, wall_index, camera):
            pygame.draw.line(
                self.renderer.surface,
                color,
                origin,
                self._screen_point(tip, camera),
                width,
            )

    def _fan(
        self,
        sprite: pygame.sprite.Sprite,
        eye: tuple[float, float],
        facing: float,
        half: float,
        vision_range: float,
        walls: list[pygame.Rect | pygame.FRect],
        wall_index: BoxIndex,
        camera: Camera,
    ) -> list[tuple[float, float]]:
        """Ray tips for this cone, recomputed only when the cone really moved."""
        quantum = self._CACHE_QUANTUM
        viewport = camera.viewport
        occluded = bool(getattr(sprite, "vision_occluded", True))
        key: tuple[object, ...] = (
            round(eye[0] / quantum),
            round(eye[1] / quantum),
            round(facing, 4),
            round(vision_range),
            round(half * 180.0 / math.pi),
            occluded,
            (
                round(viewport.left),
                round(viewport.top),
                round(viewport.width),
                round(viewport.height),
            ),
        )
        cached = self._fan_cache.get(id(sprite))
        if cached is not None and cached[0] == key:
            return cached[1]
        tips: list[tuple[float, float]] = []
        for angle in _cone_angles(eye, facing, half, vision_range, walls):
            direction = (math.cos(angle), math.sin(angle))
            # The visible shape is the coffin, bounded by the view: the walls
            # it could hit off screen are not known here, so it does not
            # pretend to see through them.
            distance = min(
                vision_range,
                self._coffin_limit(abs(_angle_delta(angle, facing)), vision_range, half),
                self._view_limit(eye, direction, viewport),
            )
            if distance <= 0.0:
                continue
            if occluded:
                tip_full = (eye[0] + direction[0] * distance, eye[1] + direction[1] * distance)
                candidates = walls if len(walls) <= 3 else wall_index.near(eye, tip_full)
                distance = ray_hit_distance(eye, direction, distance, candidates)
            tips.append((eye[0] + direction[0] * distance, eye[1] + direction[1] * distance))
        if len(self._fan_cache) >= self._CACHE_LIMIT and id(sprite) not in self._fan_cache:
            self._fan_cache.pop(next(iter(self._fan_cache)))
        self._fan_cache[id(sprite)] = (key, tips)
        return tips

    @staticmethod
    def _coffin_limit(delta: float, reach: float, half: float) -> float:
        """How far this ray stays inside the coffin shape.

        The shape narrows with distance, so a ray near the edge only stays in
        it for a while. Solved by walking back from the limit: the effective
        half-angle is decreasing, so the first distance that contains the ray
        is the boundary.
        """
        if half <= 0.0:
            return 0.0
        distance = reach
        while distance > 0.0:
            effective = coffin_half_angle(
                distance,
                reach,
                half,
                PerceptionSettings.CONE_PEAK_RATIO,
                PerceptionSettings.FAR_CONE_RATIO,
            )
            if delta <= effective:
                return distance
            distance -= 16.0
        return 0.0

    @staticmethod
    def _view_limit(
        origin: tuple[float, float], direction: tuple[float, float], viewport: pygame.FRect
    ) -> float:
        """Distance along the ray until it leaves the viewport.

        Only walls inside the view are handed to the fan, so a ray going past
        the edge would have nothing to hit and would draw a false clear line.
        """
        limit = math.inf
        for position, component, low, high in (
            (origin[0], direction[0], viewport.left, viewport.right),
            (origin[1], direction[1], viewport.top, viewport.bottom),
        ):
            if abs(component) < 1e-9:
                if position < low or position > high:
                    return 0.0
                continue
            first = (low - position) / component
            second = (high - position) / component
            if first > second:
                first, second = second, first
            limit = min(limit, second)
        return max(0.0, limit)

    def draw_search_debug(self, sprites: Iterable[pygame.sprite.Sprite], camera: Camera) -> None:
        """Draw the belief, what was already checked, and each searcher's target.

        Read-only: the overlay asks the enemy's own belief map, it never runs
        the search. Deduplicated by map identity, since the belief is shared.
        """
        seen: set[int] = set()
        for sprite in sprites:
            belief = getattr(sprite, "belief_map", None)
            if belief is not None and id(belief) not in seen:
                seen.add(id(belief))
                self._draw_belief(belief, camera)
            goal = getattr(getattr(sprite, "render_hints", None), "search_goal", None)
            if goal is not None:
                x, y = self._screen_point(goal, camera)
                pygame.draw.circle(self.renderer.surface, Colors.debug_awareness, (x, y), 6, 1)
                pygame.draw.line(
                    self.renderer.surface, Colors.debug_awareness, (x, y - 9), (x, y + 9)
                )

    def _draw_belief(self, belief: BeliefMap, camera: Camera) -> None:
        """One outline per belief cell: gold for likely, grey for already checked."""
        half = belief.cell_size / 2.0
        candidates = set(belief.top_cells(8))
        for key, value in belief.cells.items():
            x, y = belief.center_of(key)
            rect = camera.apply(
                pygame.FRect(x - half, y - half, belief.cell_size, belief.cell_size)
            )
            if key in belief.searched:
                color, width = Colors.grey, 1
            elif key in candidates:
                # The cells the searcher will actually consider: drawn heavier.
                color, width = Colors.debug_awareness, 2
            else:
                color, width = (Colors.debug_lkp if value > 0.5 else Colors.debug_cone), 1
            pygame.draw.rect(self.renderer.surface, color, rect, width)

    def draw_barks(
        self,
        sprites: Iterable[pygame.sprite.Sprite],
        camera: Camera,
    ) -> None:
        """Draw a short shout over a fighter, outlined so it reads anywhere."""
        font = self.renderer.world_label_font
        for sprite in sprites:
            hints = getattr(sprite, "render_hints", None)
            key = getattr(hints, "bark_key", "")
            hitbox = getattr(sprite, "hitbox", None)
            if (
                not key
                or getattr(hints, "bark_timer", 0.0) <= 0.0
                or hitbox is None
                or not camera.is_visible(hitbox)
            ):
                continue
            text = t(key)
            surface = self.renderer.render_text(text, font, Colors.off_white)
            outline = self.renderer.render_text(text, font, Colors.debug_shape_outline)
            screen = camera.apply(hitbox)
            x = screen.centerx - surface.get_width() / 2.0
            y = screen.top - 44.0
            for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)):
                self.renderer.surface.blit(outline, (x + ox, y + oy))
            self.renderer.surface.blit(surface, (x, y))

    def draw_marks(
        self,
        sprites: Iterable[pygame.sprite.Sprite],
        camera: Camera,
        screen_rects: Mapping[int, pygame.Rect | pygame.FRect] | None = None,
    ) -> None:
        """Draw the always-on ``?``/``!`` mark over every visible enemy.

        Part of the gameplay pass, not the F12 layer: it is how the player
        reads that a guard is starting to notice them.
        """
        metrics = self.metrics_cache.current
        font = self.renderer.world_mark_font
        duration = max(1e-6, PerceptionSettings.MARK_DURATION_S)
        for sprite in sprites:
            hints = getattr(sprite, "render_hints", None)
            hitbox = getattr(sprite, "hitbox", None)
            if hints is None or hitbox is None or hints.perception_mark_timer <= 0.0:
                continue
            glyph = hints.perception_mark
            if not glyph or not camera.is_visible(hitbox):
                continue
            color = Colors.debug_awareness if "!" in glyph else Colors.debug_lkp
            screen_rect = (screen_rects.get(id(sprite)) if screen_rects else None) or camera.apply(
                hitbox
            )
            bar = health_bar_rect(self.renderer.surface, sprite, screen_rect)
            top = bar.top if bar is not None else screen_rect.top
            progress = min(1.0, max(0.0, 1.0 - hints.perception_mark_timer / duration))
            scale = _mark_scale(progress)
            if scale < 0.3:
                continue
            # It snaps out, holds, then drifts up and vanishes -- no backdrop,
            # just the glyphs, so it reads as a shout rather than a label.
            anchor_y = top - metrics.mark_gap - _mark_rise(progress) * metrics.mark_rise
            if anchor_y < 0:
                continue
            self._draw_glyphs(glyph, font, color, scale, (screen_rect.centerx, anchor_y))

    def _draw_glyphs(
        self,
        glyph: str,
        font: pygame.font.Font,
        color: Color,
        scale: float,
        anchor: tuple[float, float],
    ) -> None:
        """Draw one mark, fanning repeated glyphs out with the ends leaning away.

        ``!!`` is two exclamation marks tilted outward, not the string "!!":
        the outer ones lean and rise, which is what makes it read as an
        explosion rather than as text.
        """
        char = glyph[0]
        count = len(glyph)
        base = self._scaled_glyph(char, font, color, scale)
        width, height = base.get_size()
        slots = [index - (count - 1) / 2.0 for index in range(count)]
        # Centre last: it must sit on top of the ones it overlaps.
        for slot in sorted(slots, key=abs, reverse=True):
            surface = self._rotated_glyph(char, font, color, scale, -slot * self._TILT_DEG)
            x = anchor[0] + slot * width * self._SPREAD - surface.get_width() / 2.0
            y = anchor[1] - surface.get_height() - abs(slot) * height * 0.25
            self.renderer.surface.blit(surface, (x, y))

    def _rotated_glyph(
        self,
        glyph: str,
        font: pygame.font.Font,
        color: Color,
        scale: float,
        angle: float,
    ) -> pygame.Surface:
        """A cached rotation of the scaled glyph; upright returns it untouched."""
        if angle == 0.0:
            return self._scaled_glyph(glyph, font, color, scale)
        key = (glyph, color, font.get_height(), scale, angle)
        cached = self._rotated_cache.get(key)
        if cached is not None:
            return cached
        # rotozoom antialiases the lean, where ``rotate`` leaves a hard stair.
        rotated = pygame.transform.rotozoom(
            self._scaled_glyph(glyph, font, color, scale), angle, 1.0
        )
        if len(self._rotated_cache) >= 256:
            self._rotated_cache.pop(next(iter(self._rotated_cache)))
        self._rotated_cache[key] = rotated
        return rotated

    def _glyph_surface(self, glyph: str, font: pygame.font.Font, color: Color) -> pygame.Surface:
        """The glyph with its dark rim, baked once into one transparent surface."""
        key = (glyph, color, font.get_height())
        cached = self._glyph_cache.get(key)
        if cached is not None:
            return cached
        text = self.renderer.render_text(glyph, font, color)
        outline = self.renderer.render_text(glyph, font, Colors.debug_shape_outline)
        cached = pygame.Surface((text.get_width() + 2, text.get_height() + 2), pygame.SRCALPHA)
        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)):
            cached.blit(outline, (ox + 1, oy + 1))
        cached.blit(text, (1, 1))
        self._glyph_cache[key] = cached
        return cached

    def _scaled_glyph(
        self, glyph: str, font: pygame.font.Font, color: Color, scale: float
    ) -> pygame.Surface:
        """A cached scale step of the glyph: the pop never allocates per frame."""
        # Twentieths, not tenths: the finer the step, the less the glyph jumps
        # in size from frame to frame, which is what read as trembling.
        step = max(0.05, round(scale * 20) / 20)
        key = (glyph, color, font.get_height(), step)
        cached = self._scaled_cache.get(key)
        if cached is not None:
            return cached
        base = self._glyph_surface(glyph, font, color)
        if step == 1.0:
            cached = base
        else:
            # Smooth, not nearest: at fractional scales the nearest-neighbour
            # edges snap between pixels, which the eye reads as a stutter.
            size = (
                max(1, round(base.get_width() * step)),
                max(1, round(base.get_height() * step)),
            )
            cached = pygame.transform.smoothscale(base, size)
        if len(self._scaled_cache) >= 256:
            self._scaled_cache.pop(next(iter(self._scaled_cache)))
        self._scaled_cache[key] = cached
        return cached

    #: Phase colours for the combat tell: the band over a swinging fighter.
    _ATTACK_PHASE_COLORS: dict[str, Color] = {
        "startup": Colors.debug_lkp,
        "active": Colors.debug_awareness,
        "recovery": Colors.text_muted,
    }

    def draw_combat_tells(
        self,
        sprites: Iterable[pygame.sprite.Sprite],
        camera: Camera,
    ) -> None:
        """Draw a short phase band over an attacking fighter.

        Gold while it winds up, red while the hitbox is live, grey while it
        recovers -- the three questions a player asks about an incoming blow.
        A red fang under the band marks an unblockable one.
        """
        surface = self.renderer.surface
        for sprite in sprites:
            state = getattr(getattr(sprite, "combat", None), "state", None)
            attack = getattr(state, "attack_name", None)
            hitbox = getattr(sprite, "hitbox", None)
            # Enemies only: the player reads their own attack from their hands,
            # and a band over them is noise.
            if (
                attack is None
                or hitbox is None
                or getattr(sprite, "faction", None) != "enemy"
                or not camera.is_visible(hitbox)
            ):
                continue
            sub = getattr(getattr(state, "sub_state", None), "value", "")
            color = self._ATTACK_PHASE_COLORS.get(sub)
            if color is None:
                continue
            screen = camera.apply(hitbox)
            width = max(6, min(20, int(screen.width) // 2))
            band = pygame.Rect(0, 0, width, 3)
            band.midbottom = (screen.centerx, screen.top - 3)
            pygame.draw.rect(surface, color, band)
            phase = getattr(state, "current_phase_def", None)
            if bool(getattr(getattr(phase, "hit", None), "unblockable", False)):
                fang = [
                    (band.centerx, band.top - 6),
                    (band.left - 2, band.top),
                    (band.right + 2, band.top),
                ]
                pygame.draw.polygon(surface, Colors.debug_awareness, fang)

    #: A sound ring lives this long, grows to this radius and thins as it goes.
    _RING_LIFE_S = 0.5
    _RING_MIN_RADIUS = 6.0
    _RING_MAX_RADIUS = 40.0
    _RING_WIDTH = 2
    #: Stimuli that are not sounds: they get their own read elsewhere.
    _NOT_SOUND = ("team", "corpse")

    def draw_sound_rings(
        self,
        sprites: Iterable[pygame.sprite.Sprite],
        camera: Camera,
    ) -> None:
        """Draw one expanding ring per fresh sound, at where it was heard.

        Deduplicated by position: two guards hearing the same step is one ring,
        not two. The ring is the player's proof that a noise was real and where
        it carried -- Mark of the Ninja's second rule.
        """
        surface = self.renderer.surface
        drawn: set[tuple[int, int]] = set()
        for sprite in sprites:
            perception: PerceptionState | None = getattr(sprite, "perception", None)
            if perception is None:
                continue
            for stimulus in perception.stimuli:
                if stimulus.kind in self._NOT_SOUND:
                    continue
                key = (round(stimulus.x), round(stimulus.y))
                if key in drawn:
                    continue
                drawn.add(key)
                share = min(1.0, stimulus.age / self._RING_LIFE_S)
                if share >= 1.0:
                    continue
                radius = (
                    self._RING_MIN_RADIUS + (self._RING_MAX_RADIUS - self._RING_MIN_RADIUS) * share
                )
                color = Colors.debug_awareness if stimulus.priority >= 2 else Colors.debug_lkp
                width = max(1, int(self._RING_WIDTH * (1.0 - share)))
                pygame.draw.circle(
                    surface,
                    color,
                    self._screen_point((stimulus.x, stimulus.y), camera),
                    radius,
                    width,
                )

    def _last_known(
        self,
        perception: PerceptionState,
        hints: object,
        camera: Camera,
        radius: int,
        width: int,
    ) -> None:
        if not perception.has_last_known:
            return
        point = self._screen_point((perception.last_known_x, perception.last_known_y), camera)
        # A ring's opacity follows the confidence: a stale memory is a faint one.
        color = Colors.debug_lkp if perception.memory_confidence > 0.5 else Colors.text_muted
        pygame.draw.circle(self.renderer.surface, color, point, radius, width)
        blocker = getattr(hints, "perception_blocker", None)
        if getattr(hints, "perception_blocked", False) and blocker is not None:
            marker = self._screen_point(blocker, camera)
            pygame.draw.line(
                self.renderer.surface,
                Colors.debug_awareness,
                (marker[0] - radius, marker[1] - radius),
                (marker[0] + radius, marker[1] + radius),
                width,
            )
            pygame.draw.line(
                self.renderer.surface,
                Colors.debug_awareness,
                (marker[0] - radius, marker[1] + radius),
                (marker[0] + radius, marker[1] - radius),
                width,
            )

    def _awareness(
        self,
        perception: PerceptionState,
        hitbox: pygame.FRect,
        camera: Camera,
        metrics: WorldOverlayMetrics,
    ) -> None:
        if not perception.visible and not perception.has_last_known and perception.awareness <= 0.0:
            return
        top = camera.apply(pygame.FRect(hitbox.left, hitbox.top, hitbox.width, 1.0))
        bar_width = float(metrics.awareness_bar_width)
        bar_height = float(metrics.awareness_bar_height)
        gap = float(metrics.awareness_bar_gap)
        x = top.centerx - bar_width / 2.0
        y = top.top - gap - bar_height
        pygame.draw.rect(
            self.renderer.surface,
            Colors.panel_border,
            pygame.FRect(x, y, bar_width, bar_height),
            width=1,
        )
        filled = bar_width * max(0.0, min(1.0, perception.awareness))
        if filled > 0.0:
            pygame.draw.rect(
                self.renderer.surface,
                Colors.debug_awareness,
                pygame.FRect(x, y, filled, bar_height),
            )
        # Threshold notches: where suspicion starts and where the alarm is
        # certain. They turn the bar from a number into a rule a designer can
        # read at a glance while tuning.
        for threshold, color in (
            (AwarenessSettings.SUSPICIOUS_AT, Colors.debug_lkp),
            (AwarenessSettings.ALERT_AT, Colors.debug_awareness),
        ):
            notch = x + bar_width * max(0.0, min(1.0, threshold))
            pygame.draw.line(
                self.renderer.surface,
                color,
                (notch, y - bar_height),
                (notch, y + bar_height * 2.0),
                metrics.cone_line_width,
            )

    @staticmethod
    def _screen_point(point: tuple[float, float], camera: Camera) -> tuple[float, float]:
        """Camera-applied screen position of one world point."""
        box = camera.apply(pygame.FRect(point[0], point[1], 1.0, 1.0))
        return (box.x, box.y)
