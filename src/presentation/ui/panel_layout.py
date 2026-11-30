"""Panel geometry, hit-testing and layout, extracted from ``panel_renderer.py``."""

from __future__ import annotations

import pygame

PANEL_CLOSE_BOX = 14
PANEL_CLOSE_INSET = 4
PANEL_MARGIN = 10
PANEL_GUTTER = 8


def close_box_rect(right: int, top: int, scale: float = 1.0) -> pygame.Rect:
    """Hit box of a panel's ``×``, inset from that panel's top-right corner.

    Shared by the interaction (hit tests, ``×`` geometry) and the renderer
    (drawing) so the clickable area is pixel-identical to the glyph seen on
    screen -- which is also why the size scales: a 14px box on a window whose
    panels are drawn twice as large is a target half the size it looks, and a
    ``×`` nobody can hit is a panel nobody can close.
    """
    box = max(6, round(PANEL_CLOSE_BOX * scale))
    inset = max(1, round(PANEL_CLOSE_INSET * scale))
    return pygame.Rect(right - box - inset, top + inset, box, box)


class PanelInteraction:
    """Mouse interaction state for the debug panels (close + drag & drop).

    Panels register their screen rect each frame under a stable id (their
    semantic name: ``"combat"``, ``"stats"``...). Closing hides a panel
    until F5 resets the set; dragging stores an override position the
    layout applies next frame, and the flow packs the remaining panels
    around it — the layout stays responsive by construction.
    """

    def __init__(self, scale: float = 1.0) -> None:
        #: The screen scale the panels are drawn at, so a hit box is the size
        #: of the button it belongs to. Set by
        #: :meth:`PanelRenderer.set_surface`, never configured twice.
        self.scale = scale
        self.closed: set[str] = set()
        #: Manual (dropped) top-left positions, applied instead of the flow slot.
        self.positions: dict[str, tuple[int, int]] = {}
        #: Rects painted by the previous frame (what the player can see): the
        #: hit tests and the ``×`` hover all run against this set.
        self.panels: dict[str, pygame.Rect] = {}
        self.drag_id: str | None = None
        self._drag_offset: tuple[int, int] = (0, 0)
        self._drag_target: tuple[int, int] = (0, 0)
        self._pending: dict[str, pygame.Rect] = {}
        #: The pointer's last position in render-target coordinates, from the
        #: events the panels are offered -- the space their rects are in.
        self.pointer: tuple[int, int] | None = None

    def begin_frame(self) -> None:
        """Promote the rects drawn last frame and start a fresh registry.

        A panel skipped by this frame's draw pass (closed with its ``×``, or
        the whole layer hidden with F5) then drops out of the interactive
        set: its ghost never keeps swallowing clicks where it *used* to be.
        """
        self.panels = self._pending
        self._pending = {}

    def register(self, panel_id: str, rect: pygame.Rect) -> None:
        """Remember ``panel_id``'s drawn rect for the next frame's hit tests."""
        self._pending[panel_id] = rect

    def position_for(self, panel_id: str) -> tuple[int, int] | None:
        """Override position to use this frame, if any (drag beats drop)."""
        if self.drag_id == panel_id:
            return self._drag_target
        return self.positions.get(panel_id)

    def start_drag(self, panel_id: str, mouse_pos: tuple[int, int]) -> None:
        """Begin dragging ``panel_id`` from wherever the cursor grabbed it."""
        rect = self.panels.get(panel_id)
        if rect is None:
            return
        self.cancel_drag()
        self.drag_id = panel_id
        self._drag_offset = (mouse_pos[0] - rect.x, mouse_pos[1] - rect.y)
        self._drag_target = rect.topleft

    def move_drag(self, mouse_pos: tuple[int, int]) -> None:
        """Track the cursor while dragging (clamped later, by the layout)."""
        if self.drag_id is None:
            return
        self._drag_target = (
            mouse_pos[0] - self._drag_offset[0],
            mouse_pos[1] - self._drag_offset[1],
        )

    def end_drag(self) -> None:
        """Release the dragged panel: the cursor's last position is the drop.

        The target is persisted rather than the last painted rect, so a drag
        completed within a single frame — press, move and release all seen
        before the next draw — still lands where the cursor left it. Both
        draw paths clamp the position, so an off-screen drop folds back
        inside the display on the very next frame.
        """
        if self.drag_id is not None:
            self.positions[self.drag_id] = self._drag_target
        self._clear_drag()

    def cancel_drag(self) -> None:
        """Discard an in-flight drag without persisting its target."""
        self._clear_drag()

    def _clear_drag(self) -> None:
        self.drag_id = None
        self._drag_offset = (0, 0)
        self._drag_target = (0, 0)

    def set_position(self, panel_id: str, position: tuple[int, int]) -> None:
        self.positions[panel_id] = position
        if self.drag_id == panel_id:
            self._drag_target = position

    def set_closed(self, panel_id: str, closed: bool = True) -> None:
        """Hide (or restore) one panel until the next F5 reset.

        The panel is dropped from the hit registry immediately: no ghost
        frame where an invisible panel could still swallow a click.
        """
        if closed:
            self.closed.add(panel_id)
            self.positions.pop(panel_id, None)
            self.panels.pop(panel_id, None)
            self._pending.pop(panel_id, None)
            if self.drag_id == panel_id:
                self.cancel_drag()
        else:
            self.closed.discard(panel_id)

    def clamp_positions(self, size: tuple[int, int], *, margin: int | None = None) -> None:
        width, height = size
        # ``None`` means "the margin this scale calls for", not "no margin":
        # a panel dropped 10px from the edge on a 4K window is dropped in the
        # middle of nowhere.
        if margin is None:
            margin = max(4, round(PANEL_MARGIN * self.scale))
        max_x = max(margin, width - margin)
        max_y = max(margin, height - margin)
        self.positions = {
            panel_id: (
                max(margin, min(position[0], max_x)),
                max(margin, min(position[1], max_y)),
            )
            for panel_id, position in self.positions.items()
        }
        self.cancel_drag()

    def reset(self) -> None:
        """F5: restore every closed panel and clear drops and drags."""
        self.closed.clear()
        self.positions.clear()
        self._clear_drag()

    def close_rect(self, panel_id: str) -> pygame.Rect | None:
        """Hit box of ``panel_id``'s ``×`` button, if the panel is drawn."""
        rect = self.panels.get(panel_id)
        if rect is None:
            return None
        return close_box_rect(rect.right, rect.top, self.scale)

    def is_closed(self, panel_id: str) -> bool:
        """Whether ``panel_id`` was closed (until the next :meth:`reset`)."""
        return panel_id in self.closed

    def panel_at(self, mouse_pos: tuple[int, int]) -> str | None:
        """Id of the topmost panel under the cursor, if any.

        Panels register in draw order, so the last drawn one is the topmost:
        iterate backwards so a dragged panel wins over what it covers.
        """
        for panel_id, rect in reversed(list(self.panels.items())):
            if rect.collidepoint(mouse_pos):
                return panel_id
        return None

    def handle_event(self, event: pygame.event.Event) -> bool:
        """Route a mouse event; return ``True`` when it was consumed.

        Left click on a ``×`` closes that panel; left click anywhere else on
        a panel grabs it for a drag. Motion and release only matter while a
        drag is in flight, so the rest of the game keeps receiving its input.
        """
        position = getattr(event, "pos", None)
        if event.type in (pygame.MOUSEMOTION, pygame.MOUSEBUTTONDOWN) and position is not None:
            self.pointer = (int(position[0]), int(position[1]))
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            pos = tuple(event.pos)
            for panel_id in reversed(list(self.panels)):
                close = self.close_rect(panel_id)
                if close is not None and close.collidepoint(pos):
                    self.set_closed(panel_id)
                    return True
            hit = self.panel_at(pos)
            if hit is not None:
                self.start_drag(hit, pos)
                return True
        elif event.type == pygame.MOUSEMOTION and self.drag_id is not None:
            self.move_drag(tuple(event.pos))
            return True
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1 and self.drag_id is not None:
            self.end_drag()
            return True
        elif event.type == pygame.WINDOWFOCUSLOST and self.drag_id is not None:
            self.cancel_drag()
            return True
        return False


class PanelLayoutError(RuntimeError):
    pass


class PanelLayout:
    """Column-flow placement for debug panels (responsive by construction).

    Pin fixed panels first with :meth:`place_top_right` (the performance
    gauge), then stack the flow downward from the top-left margin: a panel
    that would overflow the bottom edge wraps to a new column on the right,
    and a slot that would cover an already drawn panel slides below it
    instead of stacking on it. A dragged panel takes a manual slot via
    :meth:`place_at`: it keeps its dropped position (clamped inside the
    display) and the remaining panels keep packing around it, so the
    layout stays responsive.
    """

    def __init__(
        self,
        width: int,
        height: int,
        *,
        margin: int | None = None,
        gutter: int | None = None,
        scale: float = 1.0,
    ) -> None:
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        #: Panel dimensions for one display scale. ``None`` means "the margin
        #: this scale calls for", so a caller that only knows the surface size
        #: still gets a layout in the panel's own units rather than in pixels
        #: from the era when a world unit was one of them.
        self.scale = scale
        self.margin = max(4, round(PANEL_MARGIN * scale)) if margin is None else margin
        self.gutter = max(2, round(PANEL_GUTTER * scale)) if gutter is None else gutter
        self._column_x = self.margin
        self._cursor_y = self.margin
        self._column_right = self.margin
        self._placed: list[pygame.Rect] = []
        self._pinned: list[pygame.Rect] = []

    def _bounds(self, w: int, h: int) -> tuple[int, int]:
        if w <= 0 or h <= 0:
            raise PanelLayoutError("panel dimensions must be positive")
        max_x = self.width - self.margin - w
        max_y = self.height - self.margin - h
        if max_x < self.margin or max_y < self.margin:
            raise PanelLayoutError(f"panel {w}x{h} cannot fit in {self.width}x{self.height}")
        return max_x, max_y

    def _clamp_x(self, x: int, max_x: int) -> int:
        return max(self.margin, min(x, max_x))

    def _clamp_y(self, y: int, max_y: int) -> int:
        return max(self.margin, min(y, max_y))

    def _hits_placed(self, x: int, y: int, w: int, h: int) -> bool:
        candidate = pygame.Rect(x, y, w, h)
        return any(candidate.colliderect(other) for other in self._placed)

    def _next_column_x(self, w: int) -> int:
        x = self._column_right + self.gutter
        for pin in self._pinned:
            if x + w > pin.left and x < pin.right:
                right_of = pin.right + self.gutter
                if right_of + w <= self.width - self.margin:
                    x = right_of
        return x

    def _find_slot(
        self,
        w: int,
        h: int,
        preferred: list[tuple[int, int]],
        *,
        flow: bool,
    ) -> tuple[int, int] | None:
        max_x, max_y = self._bounds(w, h)
        clamped = [(self._clamp_x(x, max_x), self._clamp_y(y, max_y)) for x, y in preferred]
        xs = {x for x, _ in clamped}
        ys = {y for _, y in clamped}
        xs.update((self.margin, max_x))
        ys.update((self.margin, max_y))
        for rect in self._placed:
            xs.update((rect.right + self.gutter, rect.left - w - self.gutter))
            ys.update((rect.bottom + self.gutter, rect.top - h - self.gutter))
        candidates = [
            (x, y) for x in xs if self.margin <= x <= max_x for y in ys if self.margin <= y <= max_y
        ]
        preferred_x, preferred_y = clamped[0]
        if flow:
            _, preferred_y = min(clamped, key=lambda pos: (pos[1], pos[0]))
            candidates.sort(key=lambda pos: (abs(pos[1] - preferred_y), pos[0], pos[1]))
        else:
            candidates.sort(
                key=lambda pos: (
                    abs(pos[0] - preferred_x) + abs(pos[1] - preferred_y),
                    pos[1],
                    pos[0],
                )
            )
        return next(
            (position for position in candidates if not self._hits_placed(*position, w, h)),
            None,
        )

    def place(self, w: int, h: int) -> tuple[int, int]:
        self._bounds(w, h)
        x, y = self._column_x, self._cursor_y
        preferred = [(x, y)]
        if y > self.margin and y + h > self.height - self.margin:
            preferred.append((self._next_column_x(w), self.margin))
        position = self._find_slot(w, h, preferred, flow=True)
        if position is None:
            raise PanelLayoutError(f"no free slot for panel {w}x{h}")
        x, y = position
        self._placed.append(pygame.Rect(x, y, w, h))
        self._column_x = x
        self._column_right = max(self._column_right, x + w)
        self._cursor_y = y + h + self.gutter
        return x, y

    def place_at(self, x: int, y: int, w: int, h: int) -> tuple[int, int]:
        position = self._find_slot(w, h, [(x, y)], flow=False)
        if position is None:
            raise PanelLayoutError(f"no free slot for panel {w}x{h} at {(x, y)}")
        x, y = position
        self._placed.append(pygame.Rect(x, y, w, h))
        self._column_right = max(self._column_right, x + w)
        return x, y

    def place_top_right(self, w: int, h: int) -> tuple[int, int]:
        max_x, _ = self._bounds(w, h)
        x = self._clamp_x(self.width - self.margin - w, max_x)
        if self._hits_placed(x, self.margin, w, h):
            raise PanelLayoutError(f"no free top-right slot for panel {w}x{h}")
        pinned = pygame.Rect(x, self.margin, w, h)
        self._pinned.append(pinned)
        self._placed.append(pinned)
        return x, self.margin


#: The debug panels come in a full and a compact layout. Which one is used used
#: to be decided by comparing the surface against 1100x800, which meant the
#: player's *render scale* -- a sharpness setting -- silently rearranged the
#: panels. The design size is 1152x648 and the tall panels do not fit it, so the
#: layout is now the developer's choice, toggled with F11, and the full stack
#: stays reachable instead of rotting behind an unreachable branch.
def _close_glyph(rect: pygame.Rect) -> tuple[tuple[int, int], tuple[int, int], int]:
    """The two endpoints and the stroke width of a close box's ``×``.

    Derived from the box rather than written as pixel offsets, because the box
    used to have a floor: ``screen_scale`` could not go below 1.0, so the smallest
    box was 14px and fixed insets of 3 and 4 fitted inside it. The player-settable
    panel scale removes that floor, and at 0.5 the insets met -- the ``×`` collapsed
    to a single pixel -- and at 0.4 the second endpoint landed *before* the first,
    so the cross was drawn diagonally the wrong way, out of the box it belongs to.

    22% and 14% reproduce the old insets and stroke exactly at the 14px box and
    hold at every rung, so nothing moves at the size the panels were designed for
    and the small rungs stay legible.

    Why it cannot invert: the inset is 22% of the edge and the far end is a whole
    inset from the other side, so the run spans ``0.56 * edge - 1`` -- positive
    from a 4px box up. That is why the number is 22% and not 30%: below a quarter,
    the inset stays under half the box by a margin rather than landing on it. At 30%
    a 6px box inverts again. A cap like ``min(inset, (edge - 2) // 2)`` would also
    hold, and was tried, but 22% already implies it and a branch that cannot change
    the answer is a second thing to keep true.

    The return is a plain tuple rather than a shape so a test can read the
    endpoints without opening a surface.
    """
    edge = min(rect.width, rect.height)
    inset = max(1, round(edge * 0.22))
    stroke = max(1, round(edge * 0.14))
    near = (rect.left + inset, rect.top + inset)
    far = (rect.right - 1 - inset, rect.bottom - 1 - inset)
    return near, far, stroke


def _checked_panel_scale(scale: float) -> float:
    """A panel scale, or a refusal.

    Shared by the constructor and :meth:`PanelRenderer.set_panel_scale` so the two
    cannot drift: a value accepted when the overlay is built and refused when the
    player cycles it would be a setting that fails on the second run and not the
    first.
    """
    if not scale > 0.0:
        raise ValueError(f"panel scale must be positive, got {scale}")
    return float(scale)
