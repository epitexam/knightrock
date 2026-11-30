# mypy: disable-error-code=attr-defined
from collections.abc import Sequence

import pygame

from src.presentation.display.framing import DEFAULT_FRAMING
from src.presentation.ui.menu_layout import MenuLayout, MenuLayoutPainter
from src.presentation.ui.menu_model import MenuModel
from src.presentation.ui.menu_view_paint import MenuTextPainter
from src.presentation.ui.metrics import Metrics
from src.presentation.ui.pixel import pixel_frame
from src.presentation.ui.shared_cache import PanelSurfaceCache
from src.presentation.ui.styles import (
    GOLD,
    TEXT_TITLE,
)
from src.presentation.ui.text_cache import TextCache

#: The menu's text sizes, in design pixels of a 648-tall picture.
DESIGN_TITLE = 32
DESIGN_ITEM = 16
DESIGN_SMALL = 12
#: How many lines a row's description may take, and the narrowest it wraps at.
DESCRIPTION_LINES = 2
DESCRIPTION_MIN_WIDTH = 480


class MenuView(MenuLayoutPainter, MenuTextPainter):  # type: ignore[misc,assignment]
    def __init__(self, scale: float = 1.0) -> None:
        self._metrics = Metrics.for_scale(scale)
        self._scale = self._metrics.scale
        self._item_rects: list[pygame.Rect] = []
        self._fonts: dict[tuple[int, int, int], tuple[pygame.font.Font, ...]] = {}
        self._panel_surface = PanelSurfaceCache(pixel_frame)
        self._surface_size: tuple[int, int] = (0, 0)
        # The scroll rail's geometry from the last draw, or None when
        # the list fit and nothing scrolls. Kept rather than painted
        # blind so a caller can ask "is there more below" the same way
        # it asks for the row rects.
        self._scroll_rail: pygame.Rect | None = None  # type: ignore[misc,assignment]
        self._scroll_thumb: pygame.Rect | None = None  # type: ignore[misc,assignment]
        # The description's width after being fitted, from the last draw.
        self._description_width = 0
        # The widest the panel has been for the rows it is showing, so it only
        # ever grows while the same screen is up. See ``draw``.
        self._width_key = None  # type: ignore[assignment]
        self._sticky_width = 0
        # Rendered-text cache. One .render() per frame per item allocates a
        # Surface and triggers GC, which shows up as micro-freezes at 60fps.
        # Keyed by (font id, text, colour, width); invalidated on selection change.
        self._text_cache = TextCache(512)
        self._text_cache_key = None  # type: ignore[misc,assignment]

    @property
    def item_rects(self) -> Sequence[pygame.Rect]:
        """Live item rectangles from the last draw.

        Returned without copying: the list is rebuilt in ``draw`` and no caller
        mutates it, so copying it on every routed input only allocated.
        """
        return self._item_rects

    @property
    def scroll_rail(self) -> pygame.Rect | None:
        """The rail of a list that scrolls, or ``None`` when it fits.

        The rail says "there is more" without the player having to
        scroll and find out -- a list cut off with no mark is a list
        whose last visible row reads as the last row.
        """
        return self._scroll_rail

    @property
    def scroll_thumb(self) -> pygame.Rect | None:
        """The thumb inside :attr:`scroll_rail`, at the position in force.

        Its height is the visible fraction of the list and its place
        is the scrolled-to fraction, so it answers "how much is left"
        and "how far in" in one shape.
        """
        return self._scroll_thumb

    @property
    def description_width(self) -> int:
        """How wide the description was drawn, after being fitted.

        The description is the one line of prose that can outgrow its
        panel, and this is the width it was *given* rather than the
        one it asked for -- which is the number that says whether a
        note was cut.
        """
        return self._description_width

    @staticmethod
    def scaled_top(top: int, surface: pygame.Surface) -> int:
        """A panel's ``top``, given in design pixels of a 648-tall picture.

        Scaled with the target's height, so a menu sits at the same place on a
        640x360 picture and on a 3840x2160 one instead of eating half of the first
        and hugging the top of the second.
        """
        return round(top * surface.get_height() / DEFAULT_FRAMING.height)

    @staticmethod
    def design_y(y: int, surface: pygame.Surface) -> int:
        """The inverse of :meth:`scaled_top`: a target y in design pixels."""
        return round(y * DEFAULT_FRAMING.height / max(1, surface.get_height()))

    def set_scale(self, scale: float) -> None:
        """Set the UI scale, discarding caches only when it really changed.

        Several scenes call this from ``draw()`` with the current setting on
        every frame. Invalidating the font/panel/text caches unconditionally
        rebuilt two ``SysFont`` objects and re-rendered every label each frame
        (0.82ms instead of 0.07ms at 1920x1080), so an unchanged scale must
        be a no-op.
        """
        scale = self._valid_scale(scale)
        if scale == self._scale:
            return
        self._scale = scale
        self._metrics = Metrics.for_scale(scale)
        self.reset_cache()

    def set_surface(self, surface: pygame.Surface) -> None:
        size = surface.get_size()
        if size == self._surface_size:
            return
        self._surface_size = size
        self.reset_cache()

    def draw(
        self,
        surface: pygame.Surface,
        title: str,
        model: MenuModel,
        *,
        top: int,
        title_color: tuple[int, int, int] = TEXT_TITLE,
        highlighted: int = -1,
        highlight_color: tuple[int, int, int] = GOLD,
        footers: tuple[str, ...] = (),
        description: str = "",
        notes: Sequence[str] = (),
        scroll: int = 0,
        scrollable: bool = False,
    ) -> pygame.Rect:
        """Lay the panel out, paint it, and return its rect.

        The two halves are :meth:`layout`, which measures and places everything
        and paints nothing, and :meth:`paint`, which blits what the layout
        placed and decides nothing. See :meth:`layout` for the arguments.
        """
        placed = self.layout(
            surface,
            title,
            model,
            top=top,
            title_color=title_color,
            highlighted=highlighted,
            highlight_color=highlight_color,
            footers=footers,
            description=description,
            notes=notes,
            scroll=scroll,
            scrollable=scrollable,
        )
        self.paint(surface, placed)
        return placed.panel

    def layout(
        self,
        surface: pygame.Surface,
        title: str,
        model: MenuModel,
        *,
        top: int,
        title_color: tuple[int, int, int] = TEXT_TITLE,
        highlighted: int = -1,
        highlight_color: tuple[int, int, int] = GOLD,
        footers: tuple[str, ...] = (),
        description: str = "",
        notes: Sequence[str] = (),
        scroll: int = 0,
        scrollable: bool = False,
    ) -> MenuLayout:
        """Measure and place the panel for ``surface``; paint nothing.

        It also publishes what a hit-test needs -- :attr:`item_rects` and the
        scroll rail -- because a click is measured against the layout, not
        against the pixels.

        ``top`` is where the panel prefers to sit, in design pixels of a
        648-tall picture; a panel too tall for that is pulled up.

        ``highlighted`` lights one row in ``highlight_color`` for a moment,
        which is how a value row reports a change the player just made.

        ``footers`` are hint lines under the rows, and ``description`` is a note
        of up to :data:`DESCRIPTION_LINES` lines above them. Both are reserved in
        the panel's height, so they never land on a row.

        ``scroll`` is the first row shown, and only counts when ``scrollable``
        is set: a list that cannot scroll grows past the window rather than
        losing its last rows -- a Back row cut off is a menu you cannot leave.
        Rows out of view keep an empty rect in :attr:`item_rects`, so the rects
        stay index-aligned with ``model.items``.
        """
        if self._surface_size != surface.get_size():
            self._surface_size = surface.get_size()
            self.reset_cache()
        top = self.scaled_top(top, surface)
        # Sized for every note the page can show, not the focused row's: a band
        # that came and went with the focus moved every row under the pointer,
        # which then focused another row, which brought the band back.
        all_notes = tuple(note for note in notes if note) or ((description,) if description else ())
        bands = self._bands(surface, model, footers, bool(all_notes), scroll, scrollable)
        content = self._content(
            surface,
            title,
            title_color,
            model,
            bands,
            highlighted,
            highlight_color,
            footers,
            description,
            all_notes,
        )
        return self._place(surface, top, model, bands, content, highlighted)
