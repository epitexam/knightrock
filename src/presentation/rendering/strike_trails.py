"""Strikes made visible: each family of blow drawn its own way.

Render-only, like the afterimages: nothing here is read by the simulation or
captured by a snapshot. What is drawn follows the hitbox -- the live attack
shapes of every fighter -- so the player sees exactly what can hit, but each
family has its own :class:`Look`:

- the blade cuts a thin, sharp crescent, a heavy cut a wider one;
- the body leaves a short streak and a knuckle or a heel at its tip;
- a charged cut is gold, brighter the longer it was held; a full charge is
  white-hot and leaves afterimages; the death blow is a dark red slash;
- an enemy's blow is red, a blow no guard stops is violet.

Three things are drawn besides the blows:

- **the charge** gathering at the hand while a button is held, a ring that
  closes in as it fills and flashes when it is full;
- **the warning** of an enemy blow while it winds up: a chevron at the height
  it will strike (red high or low, violet when no guard stops it), so the
  guard can be chosen from the screen;
- **the shots**, each with its own shape and trail: the bolt, the piercing
  bolt, the crescent of a full cut, the slime's glob.

A segment per live shape: the long axis of a turned box (a blade) or of a
capsule (a limb), from its inner end to its tip. The segments a strike leaves
over the last frames join into a ribbon that fades as it ages.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import pygame

from src.presentation.rendering.camera import Camera
from src.presentation.rendering.strike_look import (  # noqa: F401 - public re-export
    _RUSH_TINT_CACHE_MAX,
    BLADE,
    BODY,
    CHARGE_COLORS,
    CHARGED,
    CHARGED_BODY,
    CHARGED_FULL,
    DASH_LINGER,
    DEATH,
    ENEMY,
    ENEMY_BLADE,
    ENEMY_RING,
    ENEMY_UNBLOCKABLE,
    HEAVY_BLADE,
    IMPACT_TTL,
    NAMED_LOOKS,
    RUSH_COLOR,
    RUSH_FADE,
    RUSH_RING_TTL,
    RUSH_TINT,
    SHOT_COLORS,
    SHOT_TTL,
    SPEED_LINE_COLOR,
    SPEED_LINE_ROWS,
    THROW,
    WARN_COLOR,
    WARN_FRAMES,
    WARN_UNBLOCKABLE,
    Look,
    _enemy_look,
    look_for,
)
from src.presentation.rendering.strike_sampling import StrikeSampler
from src.presentation.rendering.strike_state import (
    _Charge,
    _Dash,
    _Impact,
    _segment,
    _Shot,
    _Trail,
    _Warning,
)

#: A sample is taken only if the tip moved at least this far (world px).
MIN_STEP = 1.0
#: A dark line under every edge: a pale blade on a pale sky still reads.
OUTLINE: tuple[int, int, int, int] = (20, 28, 60, 140)

Point = tuple[float, float]
Screen = Callable[[Point], Point]


class StrikeTrails(StrikeSampler):
    def draw(self, surface: pygame.Surface, camera: Camera) -> None:
        """Paint the swaths, the live strikes, the charges, the warnings and the shots."""
        density = camera.density

        def screen(point: Point) -> Point:
            moved = camera.apply(pygame.FRect(point[0], point[1], 0.0, 0.0))
            return (moved.x, moved.y)

        self._draw_rush_tint(surface)
        for trail in self._trails.values():
            if trail.look.live == "ring":
                self._draw_rings(surface, trail, screen, density)
                continue
            self._draw_swath(surface, trail, screen)
            if trail.live is not None:
                self._draw_live(surface, trail, screen, density)
        for dash in self._dashes.values():
            self._draw_speed_lines(surface, dash, screen, density)
        for shot in self._shots.values():
            self._draw_shot(surface, shot, screen, density)
        for charge in self._charges.values():
            self._draw_charge(surface, charge, screen, density)
        for warning in self._warnings:
            self._draw_warning(surface, warning, screen, density)
        for impact in self._impacts:
            self._draw_impact(surface, impact, screen, density)

    @staticmethod
    def _layer(
        surface: pygame.Surface, points: list[Point], pad: int = 2
    ) -> tuple[pygame.Surface, Point] | None:
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        left, top = math.floor(min(xs)) - pad, math.floor(min(ys)) - pad
        width, height = math.ceil(max(xs)) - left + pad + 1, math.ceil(max(ys)) - top + pad + 1
        if width <= 0 or height <= 0 or width > surface.get_width() * 2:
            return None
        return pygame.Surface((width, height), pygame.SRCALPHA), (left, top)

    def _draw_swath(self, surface: pygame.Surface, trail: _Trail, screen: Screen) -> None:
        samples = trail.samples
        if len(samples) < 2:
            return
        look = trail.look
        inner = [screen(s.inner) for s in samples]
        outer = [screen(s.outer) for s in samples]
        made = self._layer(surface, inner + outer, pad=look.glow + 2)
        if made is None:
            return
        layer, (left, top) = made
        strength = trail.strength
        for i in range(len(samples) - 1):
            fade = 1.0 - samples[i].age / look.ttl
            share = 0.35 + 0.65 * (i + 1) / len(samples)
            alpha = max(0, int(look.alpha * fade * share * strength))
            quad = [inner[i], outer[i], outer[i + 1], inner[i + 1]]
            pygame.draw.polygon(layer, (*look.core, alpha), [(x - left, y - top) for x, y in quad])
        rim = [(x - left, y - top) for x, y in outer]
        pygame.draw.lines(layer, OUTLINE, False, rim, look.rim + 2)
        if look.glow:
            pygame.draw.lines(layer, (*look.edge, int(60 * strength)), False, rim, look.glow)
        pygame.draw.lines(layer, (*look.edge, int(look.alpha * strength)), False, rim, look.rim)
        surface.blit(layer, (left, top))

    def _draw_live(
        self, surface: pygame.Surface, trail: _Trail, screen: Screen, density: float
    ) -> None:
        shape = trail.live
        assert shape is not None
        look = trail.look
        inner, outer = _segment(shape)
        a, b = screen(inner), screen(outer)
        made = self._layer(surface, [a, b], pad=look.glow + 8)
        if made is None:
            return
        layer, (left, top) = made
        la, lb = (a[0] - left, a[1] - top), (b[0] - left, b[1] - top)
        if look.live == "blade":
            # The blade: a hard, bright line, haloed when charged.
            if look.glow:
                pygame.draw.line(layer, (*look.edge, 70), la, lb, look.rim + look.glow)
            pygame.draw.line(layer, OUTLINE, la, lb, look.rim + 3)
            pygame.draw.line(layer, (*look.core, 230), la, lb, look.rim + 1)
            pygame.draw.line(layer, (*look.edge, 255), la, lb, max(1, look.rim - 1))
        else:
            # A limb: a short streak behind the tip, and the knuckle or the heel.
            tip = max(3, int(round((shape.size[1] / 2.0 + 1.0) * density)))
            back = (lb[0] + (la[0] - lb[0]) * 0.45, lb[1] + (la[1] - lb[1]) * 0.45)
            if look.glow:
                pygame.draw.circle(layer, (*look.core, 70), lb, tip + look.glow)
            pygame.draw.line(layer, OUTLINE, back, lb, tip * 2 + 2)
            pygame.draw.line(layer, (*look.core, 190), back, lb, tip * 2)
            pygame.draw.circle(layer, OUTLINE, lb, tip + 1)
            pygame.draw.circle(layer, (*look.core, 235), lb, tip)
            pygame.draw.circle(layer, (*look.edge, 255), lb, max(1, tip // 2))
        surface.blit(layer, (left, top))

    def _draw_rings(
        self, surface: pygame.Surface, trail: _Trail, screen: Screen, density: float
    ) -> None:
        look = trail.look
        for sample in trail.samples:
            fade = 1.0 - sample.age / look.ttl
            center = screen(sample.outer)
            radius = max(2, int(round(sample.radius * density)))
            made = self._layer(
                surface,
                [
                    (center[0] - radius, center[1] - radius),
                    (center[0] + radius, center[1] + radius),
                ],
            )
            if made is None:
                continue
            layer, (left, top) = made
            local = (center[0] - left, center[1] - top)
            pygame.draw.circle(layer, (*look.core, int(look.alpha * 0.25 * fade)), local, radius)
            pygame.draw.circle(
                layer, (*look.edge, int(look.alpha * fade)), local, radius, max(2, radius // 7)
            )
            surface.blit(layer, (left, top))

    def _draw_charge(
        self, surface: pygame.Surface, charge: _Charge, screen: Screen, density: float
    ) -> None:
        gathering, full = CHARGE_COLORS.get(charge.family, CHARGE_COLORS["slash"])
        center = screen(charge.hand)
        ratio = charge.ratio
        is_full = ratio >= 1.0
        color = full if is_full else gathering
        radius = max(3, int(round((16.0 - 10.0 * ratio) * density)))
        flash = is_full and charge.full_for < 0.12
        reach = radius + int(10 * density) + (int(8 * density) if flash else 0)
        made = self._layer(
            surface,
            [(center[0] - reach, center[1] - reach), (center[0] + reach, center[1] + reach)],
        )
        if made is None:
            return
        layer, (left, top) = made
        local = (center[0] - left, center[1] - top)
        alpha = int(90 + 140 * ratio)
        pulse = 0.5 + 0.5 * math.sin(self._clock * (22.0 if is_full else 10.0))
        if is_full:
            pygame.draw.circle(
                layer, (*color, int(60 + 60 * pulse)), local, radius + int(4 * density)
            )
        pygame.draw.circle(layer, (*color, alpha), local, radius, max(1, int(2 * density)))
        # Three sparks drawn in towards the hand as the charge grows.
        for k in range(3):
            angle = self._clock * 7.0 + k * (2 * math.pi / 3)
            r = radius + (1.0 - ratio) * 8.0 * density
            spark = (local[0] + math.cos(angle) * r, local[1] + math.sin(angle) * r)
            pygame.draw.circle(layer, (*color, alpha), spark, max(1, int(1.5 * density)))
        if flash:
            pygame.draw.circle(layer, (255, 255, 255, 200), local, reach, max(1, int(2 * density)))
        surface.blit(layer, (left, top))

    def _draw_warning(
        self, surface: pygame.Surface, warning: _Warning, screen: Screen, density: float
    ) -> None:
        center = screen(warning.point)
        size = max(3.0, 5.0 * density)
        color = WARN_UNBLOCKABLE if warning.unblockable else WARN_COLOR
        # Blinks faster as the blow comes: the last frames read as a flash.
        blink = 0.5 + 0.5 * math.sin(self._clock * (12.0 + 30.0 * warning.progress))
        alpha = int(110 + 145 * max(warning.progress, blink * warning.progress))
        made = self._layer(
            surface,
            [
                (center[0] - size * 2, center[1] - size * 2),
                (center[0] + size * 2, center[1] + size * 2),
            ],
        )
        if made is None:
            return
        layer, (left, top) = made
        x, y = center[0] - left, center[1] - top
        f = warning.facing
        chevron = [(x - f * size, y - size), (x + f * size, y), (x - f * size, y + size)]
        pygame.draw.lines(layer, (*color, alpha), False, chevron, max(2, int(2 * density)))
        surface.blit(layer, (left, top))

    def _draw_speed_lines(
        self, surface: pygame.Surface, dash: _Dash, screen: Screen, density: float
    ) -> None:
        """Streaks behind a dash, longer the faster it goes, each flickering on its own beat."""
        base = min(60.0, dash.speed * 0.06)
        points = []
        lines = []
        for row, dy in enumerate(SPEED_LINE_ROWS):
            beat = 0.5 + 0.5 * math.sin(self._clock * 40.0 + row * 1.9)
            length = base * (0.55 + 0.45 * beat)
            gap = 3.0 + 4.0 * ((row * 7) % 3)
            start = (dash.back[0] - dash.direction * gap, dash.back[1] + dy)
            end = (start[0] - dash.direction * length, start[1])
            a, b = screen(start), screen(end)
            lines.append((a, b, beat))
            points += [a, b]
        made = self._layer(surface, points)
        if made is None:
            return
        layer, (left, top) = made
        for a, b, beat in lines:
            la, lb = (a[0] - left, a[1] - top), (b[0] - left, b[1] - top)
            fade = 1.0 - dash.age / DASH_LINGER
            alpha = int((90 + 120 * beat) * fade)
            pygame.draw.line(layer, (*SPEED_LINE_COLOR, alpha), la, lb, max(1, int(density)))
        surface.blit(layer, (left, top))

    def _draw_rush_tint(self, surface: pygame.Surface) -> None:
        """The world on a slow clock, tinted: in and out over ``RUSH_FADE``."""
        if not self._rushing:
            return
        left = max(self._rushing.values())
        level = min(1.0, left / RUSH_FADE)
        r, g, b, a = RUSH_TINT
        alpha = int(a * level)
        key = (surface.get_size(), alpha)
        tint = self._rush_tints.get(key)
        if tint is None:
            tint = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
            tint.fill((r, g, b, alpha))
            if len(self._rush_tints) >= _RUSH_TINT_CACHE_MAX:
                self._rush_tints.pop(next(iter(self._rush_tints)))
            self._rush_tints[key] = tint
        surface.blit(tint, (0, 0))

    def clear_tints(self) -> None:
        """Drop the full-screen tints after a display-format change or resize."""
        self._rush_tints.clear()

    def _draw_impact(
        self, surface: pygame.Surface, impact: _Impact, screen: Screen, density: float
    ) -> None:
        if impact.kind == "rush":
            self._draw_rush_ring(surface, impact, screen, density)
            return
        if impact.kind == "whoosh":
            self._draw_whoosh(surface, impact, screen, density)
            return
        t = impact.age / IMPACT_TTL
        fade = 1.0 - t
        grow = (0.8 + 0.9 * t) * impact.size * density
        center = screen(impact.point)
        reach = 18.0 * grow + 4
        made = self._layer(
            surface,
            [(center[0] - reach, center[1] - reach), (center[0] + reach, center[1] + reach)],
        )
        if made is None:
            return
        layer, (left, top) = made
        x, y = center[0] - left, center[1] - top
        alpha = int(255 * fade)
        if impact.kind == "burst":
            # A shock: a ring that widens, and short lines thrown out from it.
            radius = max(3, int(13 * grow))
            pygame.draw.circle(
                layer, (*impact.color, alpha), (x, y), radius, max(1, int(2 * density))
            )
            for k in range(8):
                a = k * math.pi / 4 + 0.3
                r0, r1 = radius * 0.9, radius * 0.9 + 7 * grow * fade + 2
                p0 = (x + math.cos(a) * r0, y + math.sin(a) * r0)
                p1 = (x + math.cos(a) * r1, y + math.sin(a) * r1)
                pygame.draw.line(layer, OUTLINE, p0, p1, max(2, int(3 * density)))
                pygame.draw.line(layer, (*impact.color, alpha), p0, p1, max(1, int(2 * density)))
        else:
            # A cut: a sharp mark across the blade's line, and a flash if charged.
            if impact.kind == "flash":
                pygame.draw.circle(layer, (255, 255, 255, int(160 * fade)), (x, y), int(12 * grow))
            a = math.radians(impact.angle + 90.0)
            half = 18.0 * grow
            dx, dy = math.cos(a) * half, math.sin(a) * half
            pygame.draw.line(
                layer, OUTLINE, (x - dx, y - dy), (x + dx, y + dy), max(3, int(4 * density))
            )
            pygame.draw.line(
                layer,
                (*impact.color, alpha),
                (x - dx, y - dy),
                (x + dx, y + dy),
                max(1, int(2 * density)),
            )
        surface.blit(layer, (left, top))

    def _draw_rush_ring(
        self, surface: pygame.Surface, impact: _Impact, screen: Screen, density: float
    ) -> None:
        """A ring that sweeps out from the dark step, thick and bright, then thin."""
        t = impact.age / RUSH_RING_TTL
        grow = 1.0 - (1.0 - t) ** 3
        radius = max(3, int((10.0 + 90.0 * grow) * density))
        center = screen(impact.point)
        made = self._layer(
            surface,
            [(center[0] - radius, center[1] - radius), (center[0] + radius, center[1] + radius)],
        )
        if made is None:
            return
        layer, (left, top) = made
        local = (center[0] - left, center[1] - top)
        fade = 1.0 - t
        width = max(1, int((6.0 * fade + 1.0) * density))
        pygame.draw.circle(layer, (*impact.color, int(220 * fade)), local, radius, width)
        pygame.draw.circle(
            layer, (255, 255, 255, int(180 * fade)), local, max(1, radius - width), 1
        )
        surface.blit(layer, (left, top))

    def _draw_whoosh(
        self, surface: pygame.Surface, impact: _Impact, screen: Screen, density: float
    ) -> None:
        """Two arcs of displaced air behind the dash's start, opening away from it."""
        t = impact.age / IMPACT_TTL
        fade = 1.0 - t
        center = screen(impact.point)
        reach = int(30 * density) + 4
        made = self._layer(
            surface,
            [(center[0] - reach, center[1] - reach), (center[0] + reach, center[1] + reach)],
        )
        if made is None:
            return
        layer, (left, top) = made
        x, y = center[0] - left, center[1] - top
        behind = -1.0 if impact.angle == 0.0 else 1.0
        # The arcs bulge away from the dash, like air clapping shut behind it.
        if behind < 0:
            start, stop = math.pi / 2, 3 * math.pi / 2
        else:
            start, stop = -math.pi / 2, math.pi / 2
        for k, scale in enumerate((0.6, 1.0)):
            r = (8.0 + 14.0 * t) * scale * density
            rect = pygame.Rect(0, 0, max(2, int(r * 1.2)), max(2, int(r * 2.4)))
            rect.center = (int(x + behind * (4 + 10 * t + 6 * k) * density), int(y))
            pygame.draw.arc(
                layer, (*impact.color, int(200 * fade)), rect, start, stop, max(1, int(2 * density))
            )
        surface.blit(layer, (left, top))

    def _draw_shot(
        self, surface: pygame.Surface, shot: _Shot, screen: Screen, density: float
    ) -> None:
        body, core = SHOT_COLORS.get(shot.look, SHOT_COLORS["bolt"])
        points = [screen(p) for p, _ in shot.trail]
        head = screen(shot.head)
        reach = max(shot.size) * density + 12
        made = self._layer(
            surface,
            [*points, (head[0] - reach, head[1] - reach), (head[0] + reach, head[1] + reach)],
        )
        if made is None:
            return
        layer, (left, top) = made
        local = [(x - left, y - top) for x, y in points]
        lh = (head[0] - left, head[1] - top)
        hx, hy = shot.heading
        width = max(2, int(round(min(shot.size) * density)))
        # The wake: a line along the last positions, thinner and fainter behind.
        for i in range(len(local) - 1):
            age = shot.trail[i][1]
            fade = 1.0 - age / SHOT_TTL
            pygame.draw.line(
                layer, (*body, int(170 * fade)), local[i], local[i + 1], max(1, int(width * fade))
            )
        if not shot.live:
            surface.blit(layer, (left, top))
            return
        if shot.look == "glob":
            radius = max(3, int(round(shot.size[0] / 2.0 * density)))
            pygame.draw.circle(layer, (*body, 235), lh, radius)
            pygame.draw.circle(
                layer, (*core, 255), (lh[0] - radius / 3, lh[1] - radius / 3), max(1, radius // 3)
            )
        elif shot.look == "crescent":
            radius = max(4, int(round(shot.size[1] / 2.0 * density)))
            facing = 1.0 if hx >= 0 else -1.0
            rect = pygame.Rect(0, 0, radius * 2, radius * 2)
            rect.center = (int(lh[0] - facing * radius * 0.6), int(lh[1]))
            start, stop = (-1.1, 1.1) if facing > 0 else (math.pi - 1.1, math.pi + 1.1)
            pygame.draw.arc(layer, (*body, 120), rect.inflate(6, 6), start, stop, max(2, width + 4))
            pygame.draw.arc(layer, (*core, 255), rect, start, stop, max(2, width // 2 + 2))
        else:
            length = max(6.0, shot.size[0] * density)
            tail = (lh[0] - hx * length, lh[1] - hy * length)
            if shot.look == "charged_bolt":
                pygame.draw.line(layer, (*body, 90), tail, lh, width + 8)
            pygame.draw.line(layer, (*body, 230), tail, lh, width)
            pygame.draw.line(layer, (*core, 255), tail, lh, max(1, width // 2))
        surface.blit(layer, (left, top))
