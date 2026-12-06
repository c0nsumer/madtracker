"""The scoreboard layouts, one painted widget each.

Painting by hand rather than composing labels keeps every size a pure
function of the board height, which is what makes one layout serve a
1080p and a 4K TV. Each page draws only from its payload; nothing here
knows how standings are computed.
"""

import copy
import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import partial
from typing import NamedTuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

from madtracker.board import rotation, scorebug, team_rows
from madtracker.board import theme as t
from madtracker.board.motion import (
    FRAME_MS,
    Clock,
    Ticker,
    ease_back,
    ease_in,
    ease_in_out,
    ease_out,
    phase,
)
from madtracker.board.payloads import (
    Between,
    Elimination,
    Entry,
    Finish,
    Placing,
    PreRace,
    StandingRow,
    Standings,
    lap_text,
    lap_words,
    ordinal,
    total_text,
)
from madtracker.board.scorebug import Frame, Key, Play, ScoreQueue, Step
from madtracker.board.texture import DEFAULT_PATTERN, Texture, make_texture

_default_texture: Texture | None = None


def default_texture() -> Texture | None:
    """The default pattern, built once for every page."""
    global _default_texture
    if _default_texture is None:
        _default_texture = make_texture(DEFAULT_PATTERN, None)
    return _default_texture


LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
CENTER = Qt.AlignmentFlag.AlignCenter

# What a team table's total column is sized for from the first lap, so it
# never widens as the race goes on: three figures (the figures are
# tabular, so 888 is as wide as any) and a negative two.
TOTAL_SAMPLES = ("888", total_text(-88))
# What a team page's size is decided for, beside the race's own figures: a
# lap and a penalty, so the first lap gained or penalty given never steps
# the totals down partway through a race.
LAP_SAMPLES = ("+8L", f"{lap_text(-8)}L")
PENALTY_SAMPLES = (lap_text(-88),)


def team_laps_text(n: int) -> str:
    """The Madison table's laps, "+1L" or "−1L": it has no headings, so the L
    keeps a lap apart from a penalty, which stays a bare "−5"."""
    return f"{lap_text(n)}L" if n else ""


# Between two figure columns on a team row.
FIGURE_GAP = 40


def lap_chip_height(u: float) -> float:
    """A lap chip whose type is the board's floor, so it reads from the stands."""
    return t.MIN_PX * u / t.CHIP_TYPE


def band_gap(pitch: float, u: float) -> float:
    """The space between two rows of a list ``pitch`` apart.

    It gives way in a dense list, so the plate keeps its size rather than
    the air around it.
    """
    return min(12 * u, pitch * 0.12)


@dataclass
class Turn:
    """The start list turning into the table before the race's first score plays.

    The Elimination page turns the same way before its first rider out
    moves (``EliminationPage._first_out``). ``start`` is the clock's
    time at the turn and ``picture`` the start
    list as the board showed it (None when there was none to take).
    ``rows`` turn on ``page``, the table's page that holds the first
    play, once the start list has cleared (INTRO_CLEAR_MS). ``plays`` are the score changes that wait
    for the turn: they join the queue at ``release``, a time
    worked out from the turn's start and not from when a board next
    paints, so the TV and the preview start them at one moment.
    ``joined`` is when the last of them joined the turn.
    """

    start: float
    picture: QPixmap | None
    rows: int
    page: int
    plays: list[Play] = field(default_factory=list)
    joined: float = -math.inf

    @property
    def release(self) -> float:
        """When the plays join the queue, or the turn ends with none.

        The plays start as the first row is in, under the rows still
        coming in, so the turn and the first chip read as one motion
        (``wait``). A play that joins later never starts before it
        joined, so no chip starts partway. With nothing to play, the turn
        ends as its last row is in.
        """
        if not self.plays:
            return self.last_in
        return max(self.first_in + self.wait(), self.joined)

    @property
    def first_in(self) -> float:
        return self.start + scorebug.INTRO_CLEAR_MS + scorebug.INTRO_FADE_MS

    @property
    def last_in(self) -> float:
        return self.start + scorebug.INTRO_CLEAR_MS + scorebug.intro_ms(self.rows)

    def row_ms(self, now: float) -> float:
        """Milliseconds into the rows' turn at ``now``; negative while the start list clears."""
        return now - self.start - scorebug.INTRO_CLEAR_MS

    def slots(self) -> dict[Key, int]:
        """Each row's slot in the turn by its key, in the first play's starting order."""
        if not self.plays:
            return {}
        play = self.plays[0]
        keys = (play.at_before(i) for i in range(self.rows))
        return {k: i for i, k in enumerate(keys) if k is not None}

    def wait(self) -> float:
        """How long the plays wait after the first row is in: the least that keeps chips off rows still coming in.

        Each step's chip must start no earlier than its row is in. The
        chips are reckoned at the earliest the queue could play them, as
        though every play ran at RUSH, since a later entry can only
        speed the queue up. A first score's chips normally run down
        from the top, a step every STEP_GAP_MS against a row every
        INTRO_STAGGER_MS, so this is 0; a step low on the page (a first
        entry that is a penalty) waits for its row. The plays, at the
        speed they will run, also last until the last row is in, so the
        table never rests with a row still coming in and an entry made
        meanwhile never chips onto one.
        """
        slots = self.slots()
        fade = scorebug.INTRO_FADE_MS
        need = 0.0
        earliest = 0.0
        for play in self.plays:
            for i, step in enumerate(play.steps):
                slot = slots.get(step.key)
                if slot is not None:
                    at = earliest + i * scorebug.STEP_GAP_MS / scorebug.RUSH
                    need = max(need, slot * scorebug.INTRO_STAGGER_MS - at)
            earliest += scorebug.duration(play) / scorebug.RUSH
        lasts = 0.0
        for j, play in enumerate(self.plays):
            behind = len(self.plays) - 1 - j
            lasts += scorebug.duration(play) / (scorebug.RUSH if behind >= 2 else 1.0)
        return max(need, scorebug.intro_ms(self.rows) - fade - lasts)


class Page(QWidget):
    """Base for one layout: holds the payload, the size unit and how riders are named.

    ``rider_label`` is the venue's choice (design section 10): names
    only, bibs and names, or bibs only. Every layout honors it where a
    rider is named; the payloads stay the same.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.data = None
        self.u = 1.0
        # The canvas sets the time source; None leaves the page at rest.
        self.clock: Clock | None = None
        self.rider_label = "bibs_names"
        # The venue's texture, shared by every page of every board until
        # the window sets one.
        self.texture = default_texture()
        # The team column of the list being drawn and how its riders are
        # set beside it (``entry_scale`` sets both, see ``team_layout``).
        self.team_w = 0.0
        self.team_mode = ""
        # The least of a row a team block takes when its riders leave it
        # the room, as a share of the row; 0 is the widest team name. The
        # color is what a rider at speed sees first, so a list with room
        # to spare gives it to the block rather than leave small bars and
        # names in an empty row.
        self.team_fill = 0.0
        # The page the board turns from while ``set_data`` runs, so a page
        # can turn in from what was on screen; None at any other time.
        self.outgoing: Page | None = None
        # The page paints its whole rect, so Qt can skip clearing it.
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    @property
    def show_bibs(self) -> bool:
        return self.rider_label != "names"

    @property
    def bibs_only(self) -> bool:
        return self.rider_label == "bibs"

    def set_data(self, data, prev=None) -> None:
        """Show ``data``; ``prev`` is the payload the board last showed for the same race, if any."""
        self.data = data
        self.update()

    def stop_motion(self) -> None:
        """Drop any motion still to play, as the board turns to another page."""

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        # The painter is ended whatever the page raises: one left open
        # fails every later frame and takes the process down with the board.
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            p.fillRect(self.rect(), t.BG)
            if self.data is not None:
                self.paint(p, self.margin_rect())
        finally:
            p.end()

    def margin_rect(self) -> QRectF:
        u = self.u
        edge, top, bottom = t.EDGE * u, t.PAGE_TOP * u, t.PAGE_BOTTOM * u
        return QRectF(edge, top, self.width() - 2 * edge, self.height() - top - bottom)

    def paint(self, p: QPainter, area: QRectF) -> None:
        raise NotImplementedError

    # The turn from the start list ---------------------------------------

    def start_list_picture(self) -> QPixmap | None:
        """The start list the board turns from, as it stands on screen; None from any other page."""
        outgoing = self.outgoing
        return outgoing.grab() if isinstance(outgoing, PreRacePage) else None

    def clear_edge(self, cleared: float) -> float:
        """The top of the soft edge clearing the start list, ``cleared`` of the way down the page."""
        band = scorebug.INTRO_CLEAR_BAND * self.u
        return -band + cleared * (self.height() + band)

    def clear_picture(self, p: QPainter, turn: Turn, cleared: float) -> None:
        """The start list's picture, cleared down to a soft edge ``cleared`` of the way down.

        Above the edge the board is bare; across its INTRO_CLEAR_BAND
        units the picture comes up from nothing to full; below it the
        picture stands untouched.
        """
        if cleared >= 1 or turn.picture is None:
            return
        picture = turn.picture
        self.clear_off(
            p,
            cleared,
            lambda q, dy: q.drawPixmap(QPointF(0, dy), picture),
            picture.devicePixelRatio(),
        )

    def clear_off(
        self, p: QPainter, cleared: float, draw: Callable[[QPainter, float], None], dpr: float
    ) -> None:
        """What stood on the board, cleared down to a soft edge ``cleared`` of the way down.

        ``draw(painter, dy)`` paints it, the board's background included,
        ``dy`` down the page. Below the edge it is drawn as it stood; across
        the edge it comes up from nothing to full (``clear_picture``).
        """
        band = scorebug.INTRO_CLEAR_BAND * self.u
        top = self.clear_edge(cleared)
        foot = top + band
        p.save()
        p.setClipRect(QRectF(0, foot, self.width(), self.height() - foot))
        draw(p, 0.0)
        p.restore()
        if foot <= 0:
            return
        # The edge itself: its strip of the board masked by a gradient, so
        # the mask costs one strip of the board a frame, not the whole page.
        strip = QImage(
            max(1, math.ceil(self.width() * dpr)),
            max(1, math.ceil(band * dpr)),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        strip.setDevicePixelRatio(dpr)
        strip.fill(Qt.GlobalColor.transparent)
        q = QPainter(strip)
        draw(q, -top)
        q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        fade = QLinearGradient(0, 0, 0, band)
        fade.setColorAt(0, QColor(0, 0, 0, 0))
        fade.setColorAt(1, QColor(0, 0, 0, 255))
        q.fillRect(QRectF(0, 0, self.width(), band), fade)
        q.end()
        p.drawImage(QPointF(0, top), strip)

    def turn_arriving(self, p: QPainter, k: float) -> None:
        """Saves the painter and sets it for a row or card ``k`` into its turn; the caller restores it.

        The opacity is within the painter's own, and a row all the way in
        leaves the painter as it was.
        """
        p.save()
        if k < 1:
            p.setOpacity(p.opacity() * k)
            p.translate(scorebug.INTRO_DRIFT * self.u * (1 - k), 0)

    # Shared row pieces -------------------------------------------------

    def entry_texts(
        self,
        rect: QRectF,
        entry: Entry,
        size: float,
        two_line_names: bool,
        scale: float = 1.0,
    ) -> list[tuple[QRectF, str, QFont, str]]:
        """Where each piece of an entry's text goes: ``(rect, string, font, kind)``.

        ``size`` sets the geometry and ``scale`` only the type, so a list
        drawn at a smaller scale keeps its columns where they were. Kind
        is "team" for the team block (its rect is the block's) and "name"
        for a rider's name, a team's riders taking one line each.
        """
        u = self.u
        h = rect.height()
        k = size * scale
        if entry.color:
            if self.team_w:
                team_w, mode = self.team_w, self.team_mode
            else:
                team_w, mode = self.team_layout([entry], rect, size, two_line_names)
            out = [
                (
                    QRectF(rect.x(), rect.y(), team_w, h),
                    entry.team or "",
                    t.font(self.team_px(k, size, h), t.BOLD),
                    "team",
                )
            ]
            if mode == "alone" or not entry.names:
                return out
            x = rect.x() + team_w + TEAM_GAP * u
            names_rect = QRectF(x, rect.y(), max(0.0, rect.right() - x), h)
            small = t.font(self.pair_size(k), t.SEMI)
            if len(entry.names) > 1:
                lines = t.stacked_lines(names_rect, small, 2)
                for r, name in zip(lines, entry.names[:2], strict=True):
                    out.append((r, name, small, "name"))
            else:
                out.append((names_rect, entry.names[0], small, "name"))
            return out
        name = entry.names[0] if entry.names else ""
        # A rider with no bib yet is named in every mode, and keeps the
        # name's column, so the start list still reads as one list.
        if self.bibs_only and entry.bibs:
            name = ""
        if not self.show_bibs:
            # Without the plate the name is the whole row, so it takes the
            # weight the plate had.
            return [(rect, name, t.font(k, t.BOLD), "name")]
        x = rect.x() + t.plate_width(self.plate_height(h)) + PLATE_NAME_GAP * u
        return [(QRectF(x, rect.y(), rect.right() - x, h), name, t.font(k, t.SEMI), "name")]

    def team_px(self, k: float, size: float, h: float) -> float:
        """A team name's type in a row ``h`` tall: the list's, never larger than the block holds."""
        return min(max(k, min(size, t.MIN_PX * self.u)), h * 0.56)

    def team_want(self, entries: list[Entry], rect: QRectF, size: float) -> float:
        """A block wide enough for the list's widest team name at its own type."""
        f = t.font(self.team_px(size, size, rect.height()), t.BOLD)
        widest = max((t.text_width(e.team or "", f) for e in entries if e.color), default=0.0)
        return widest + 2 * f.pixelSize() * t.TEAM_PAD

    def team_least(self, entries: list[Entry], rect: QRectF, size: float) -> float:
        """The narrowest block that holds the widest team name whole, at the board's floor."""
        px = self.team_px(size, size, rect.height())
        f = t.font(min(px, t.MIN_PX * self.u), t.BOLD)
        widest = max((t.text_width(e.team or "", f) for e in entries if e.color), default=0.0)
        # The padding stays the list type's, as ``t.team_block`` sets it.
        pad = 2 * t.font(px, t.BOLD).pixelSize() * t.TEAM_PAD
        return min(self.team_want(entries, rect, size), widest + pad)

    def team_layout(
        self,
        entries: list[Entry],
        rect: QRectF,
        size: float,
        two_line_names: bool = False,
        reserve: list[float] | None = None,
    ) -> tuple[float, str]:
        """The team block's width and how the riders sit beside it: "stack" or "alone".

        One width for the whole list keeps the blocks a column and the
        riders' names aligned beside them. The block is the list's widest
        team name and its padding, capped at TEAM_SHARE of the row so one
        long name ("The Fast and the Furious Crew!") shrinks inside its
        own block rather than widening every row; past the cap a name
        shrinks to the board's floor, and the block grows to hold it
        there. Then, when the riders fit beside it with room to spare,
        the block widens into that room up to ``team_fill`` of the row,
        so the color is as big as the list allows (a block alone takes
        the whole row at a fill of 1). The riders sit stacked one per
        line beside the block when ``two_line_names`` asks for it or the
        row has the height for two lines; otherwise the block is alone.
        A team name has no initial to give up, so the riders give way
        first, in order: their initials, the block shrunk toward its
        widest name at the floor, and last the riders left off, the
        block alone with the row. Only a team name too long for the
        whole row is ever cut. ``reserve`` is each entry's lap chip,
        which the riders give way to as well.
        """
        u = self.u
        room, h = rect.width(), rect.height()
        want = self.team_want(entries, rect, size)
        least = self.team_least(entries, rect, size)
        reserve = reserve or [0.0] * len(entries)
        named = [
            (e, chip) for e, chip in zip(entries, reserve, strict=False) if e.color and e.names
        ]
        if not named:
            return self.filled(min(room, want), room, room), "alone"
        block = min(room, want, max(room * TEAM_SHARE, least))
        # The riders at the least they are set before an initial is
        # taken; past that the initial is all they have to give.
        small = t.font(self.pair_size(size * self.name_floor(size)), t.SEMI)

        def short(name: str) -> str:
            return t.initialed(name) or name

        if not two_line_names and h < small.pixelSize() * (1 + t.STACK_LEADING):
            return min(room, want), "alone"
        gap = TEAM_GAP * u
        riders = max(max(t.text_width(short(n), small) for n in e.names[:2]) + c for e, c in named)
        # The riders at their full names: what the fill must leave them.
        whole = max(max(t.text_width(n, small) for n in e.names[:2]) + c for e, c in named)
        if riders <= room - block - gap:
            # The spare room is what the full names leave, so widening the
            # block never costs a rider an initial.
            return self.filled(block, room - gap - whole, room), "stack"
        # The block gives up what the riders need, down to its widest
        # name at the floor.
        width = room - gap - riders
        if width >= least:
            return width, "stack"
        return min(room, want), "alone"

    def filled(self, block: float, spare: float, room: float) -> float:
        """``block`` widened into ``spare`` up to ``team_fill`` of ``room``, never narrowed."""
        return max(block, min(spare, room * self.team_fill))

    def pair_size(self, k: float) -> float:
        """A team's rider names: 80% of its team name, never under the design's floor.

        Still legible from the stands, and the block stays the row's
        anchor.
        """
        return max(k * 0.8, min(k, t.MIN_PX * self.u))

    def plate_height(self, h: float) -> float:
        """A bib plate's height in an entry ``h`` tall (``plate_height``)."""
        return plate_height(h, self.u)

    def lap_room(self, laps: int) -> float:
        """The width a lap chip takes at the end of an entry, its gap included."""
        words = lap_words(laps)
        return t.chip_width(lap_chip_height(self.u), words) + 16 * self.u if words else 0.0

    def lap_rooms(self, laps: list[int] | None, n: int) -> list[float]:
        """``lap_room`` for each of ``n`` entries; ``laps`` may be short or empty."""
        return [self.lap_room(laps[i] if laps and i < len(laps) else 0) for i in range(n)]

    def entry_scale(
        self,
        entries: list[Entry],
        rect: QRectF,
        size: float,
        two_line_names: bool = True,
        laps: list[int] | None = None,
    ) -> float:
        """One type scale for a whole list, the largest at which every name fits.

        Every row of a table at the same size reads as one table; a row
        shrunk on its own looks like a mistake. Team labels are left out:
        one long label should not shrink every rider's name. ``laps``,
        each entry's, measures the names in what the lap chips leave.
        """
        reserve = self.lap_rooms(laps, len(entries))

        def needs(scale: float):
            for e, chip in zip(entries, reserve, strict=True):
                r0 = rect.adjusted(0, 0, -chip, 0)
                texts = self.entry_texts(r0, e, size, two_line_names, scale)
                for r, s, f, kind in texts:
                    if kind != "team":
                        yield s, r.width(), f

        # The list's team column, set here because every list is measured
        # once, whole, before its rows are drawn.
        if any(e.color for e in entries):
            self.team_w, self.team_mode = self.team_layout(
                entries, rect, size, two_line_names, reserve
            )
        else:
            self.team_w, self.team_mode = 0.0, ""
        floor = self.name_floor(size)
        scale = t.fit_scale(needs(1.0), floor)
        # Text width is not exactly linear in pixel size (hinting), so step
        # down a pixel at a time until the real widths fit; otherwise a name
        # that should fit would lose its first name to a rounding error.
        while scale > floor and any(t.text_width(s, f) > w for s, w, f in needs(scale)):
            scale = max(floor, scale - 1 / max(size, 1))
        return scale

    def names_whole(self, entries: list[Entry], rect: QRectF, size: float) -> bool:
        """Whether every rider's name in the list fits ``rect`` whole on one line at ``size`` itself.

        At ``size`` and not at the list's shrink: a table whose figures grow
        while its names shrink to fit beside them has traded the names for
        the figures.
        """
        return all(
            t.text_width(s, f) <= r.width()
            for e in entries
            for r, s, f, kind in self.entry_texts(rect, e, size, True, 1.0)
            if kind == "name"
        )

    def name_floor(self, size: float) -> float:
        """The least a list set at ``size`` may shrink: NAME_FLOOR, but never under MIN_PX.

        A dense table already sets its names near the board's minimum; the
        usual shrink would take one long name's whole list under it, so
        such a list initials the long name instead.
        """
        if size <= 0:
            return t.NAME_FLOOR
        return max(t.NAME_FLOOR, min(1.0, t.MIN_PX * self.u / size))

    def entry_line(
        self,
        p: QPainter,
        rect: QRectF,
        entry: Entry,
        size: float,
        two_line_names: bool = True,
        scale: float | None = None,
        laps: int = 0,
    ) -> None:
        """Plate and name for a rider, or the team block and both names for a team.

        ``scale`` comes from ``entry_scale`` over the whole list; without
        one the entry is fitted on its own. ``laps``, when not even, adds
        a lap chip just after the name.
        """
        h = rect.height()
        if scale is None:
            scale = self.entry_scale([entry], rect, size, two_line_names, [laps])
        chip_h = lap_chip_height(self.u)
        words = lap_words(laps)
        chip_w = self.lap_room(laps)
        # The name gives way to the chip, never the chip to the name: a
        # lap is part of the result, a long name has an initial to spare.
        names_rect = rect.adjusted(0, 0, -chip_w, 0)
        end = self._entry_body(p, rect, names_rect, entry, size, two_line_names, scale)
        if words:
            x = min(end + 16 * self.u, rect.right() - chip_w + 16 * self.u)
            y = rect.y() + (h - chip_h) / 2
            # Neutral, not the accent: beside a winner's "1st" a second
            # accent object would split the emphasis, and a light accent
            # would make the chip look like a second bib plate.
            t.chip(p, x, y, chip_h, words, t.RULE, t.TEXT)

    def _entry_body(
        self,
        p: QPainter,
        rect: QRectF,
        names_rect: QRectF,
        entry: Entry,
        size: float,
        two_line_names: bool,
        scale: float,
    ) -> float:
        """Draw the entry's plate or team block and its text; return where the text ends."""
        h = rect.height()
        if not entry.color and self.show_bibs and entry.bibs:
            ph = self.plate_height(h)
            t.plate(
                p,
                QRectF(rect.x(), rect.y() + (h - ph) / 2, t.plate_width(ph), ph),
                entry.bibs[0] if entry.bibs else "",
            )
        end = rect.x()
        texts = self.entry_texts(names_rect, entry, size, two_line_names, scale)
        for r, s, f, kind in texts:
            if kind == "team":
                t.team_block(p, r, entry.color, s, f, t.MIN_PX * self.u)
                end = max(end, r.right())
                continue
            s = t.fit_name(s, r.width(), f)
            t.text(p, r, s, f, t.TEXT)
            end = max(end, r.x() + min(r.width(), t.text_width(s, f)))
        return end

    def names_scale(self, names: list[str], width: float, px: float) -> float:
        """One scale for a list of single-line names drawn bold at ``px``."""
        return t.fit_scale((n, width, t.font(px, t.BOLD)) for n in names)

    def line_start(self, line: QRectF, f: QFont, card: QRectF | None) -> float:
        """Where a line of ``f`` set in ``line`` may start: on ``card``, clear of its bar.

        The bar leans nearest the line at its capitals' top
        (``team_rows.bar_clear``).
        """
        if card is None:
            return line.left()
        return max(line.left(), team_rows.bar_clear(card, caps_top(line, f), self.u))

    def line_room(self, line: QRectF, f: QFont, card: QRectF | None) -> float:
        """How wide a line of ``f`` set in ``line`` may be: on ``card``, what its bar leaves."""
        return max(0.0, line.right() - self.line_start(line, f, card))

    def card_axis(self, card: QRectF, top: float, right: float) -> float:
        """The axis a card's content is centered on: the middle of what the card's bar leaves.

        ``top`` is the content's highest point at its largest, where the
        bar leans nearest it, and ``right`` its right limit; the content
        reads centered in the card's open room rather than under the bar.
        """
        return (team_rows.bar_clear(card, top, self.u) + right) / 2

    def card_line(
        self,
        p: QPainter,
        line: QRectF,
        s: str,
        f: QFont,
        color: QColor,
        card: QRectF | None = None,
        axis: float | None = None,
    ) -> None:
        """One line centered in ``line``; on ``card``, centered on ``axis`` and clear of its bar.

        A line too wide to center there keeps to the bar's clearance on
        the left and ``line``'s right edge, so it has the whole room the
        bar leaves rather than a centered share of it.
        """
        if card is None:
            t.text(p, line, s, f, color, CENTER)
            return
        start = self.line_start(line, f, card)
        w = t.text_width(s, f)
        x = max(start, min((line.center().x() if axis is None else axis) - w / 2, line.right() - w))
        t.text(p, QRectF(x, line.y(), line.right() - x, line.height()), s, f, color, LEFT)

    def block_scale(
        self, names: list[str], rect: QRectF, px: float, card: QRectF | None = None
    ) -> float:
        """One scale for a grid of ``name_block`` cards.

        Each name may use one line or two (first name over the rest), so
        its own best scale is the better of the two; the grid takes the
        smallest of those so every card matches. On ``card`` each line
        has the room the bar leaves it (``line_room``).
        """
        f = t.font(px, t.BOLD)

        def rooms(g: QFont) -> tuple[float, list[float]]:
            one = self.line_room(t.stacked_lines(rect, g, 1)[0], g, card)
            return one, [self.line_room(r, g, card) for r in t.stacked_lines(rect, g, 2)]

        one_w, two_w = rooms(f)
        scale = 1.0
        for name in names:
            one = t.fit_scale([(name, one_w, f)], floor=0.0)
            first, sep, rest = name.strip().partition(" ")
            two = (
                t.fit_scale([(first, two_w[0], f), (rest, two_w[1], f)], floor=0.0) if sep else 0.0
            )
            scale = min(scale, max(one, two))
        scale = max(t.NAME_FLOOR, scale)

        def fits(scale: float) -> bool:
            g = t.scaled(f, scale)
            one_w, two_w = rooms(g)
            for name in names:
                first, sep, rest = name.strip().partition(" ")
                if t.text_width(name.strip(), g) <= one_w:
                    continue
                if sep and t.text_width(first, g) <= two_w[0] and t.text_width(rest, g) <= two_w[1]:
                    continue
                return False
            return True

        # As in entry_scale: hinting makes widths not quite linear, and a
        # name one pixel too wide would lose its last name to an ellipsis.
        while scale > t.NAME_FLOOR and not fits(scale):
            scale = max(t.NAME_FLOOR, scale - 1 / max(px, 1))
        return scale

    def name_block(
        self,
        p: QPainter,
        rect: QRectF,
        name: str,
        px: float,
        color=t.TEXT,
        scale: float = 1.0,
        card: QRectF | None = None,
        axis: float | None = None,
    ) -> None:
        """A name centered in ``rect``, on two lines when one would not fit.

        Used where a card shows the name alone: "Jenna Whitfield" reads
        better as two big lines than as one line squeezed to fit. The
        first word goes on top so a multi-word last name stays together.
        Two lines are set as one block (``t.stacked_lines``) so they read
        as one name, centered in the card. On a rider row's ``card`` the
        lines center on ``axis`` and each keeps clear of the bar
        (``card_line``).
        """
        f = t.scaled(t.font(px, t.BOLD), scale)
        name = name.strip()
        first, sep, rest = name.partition(" ")
        rest = rest.strip()
        w = self.line_room(t.stacked_lines(rect, f, 1)[0], f, card)
        w1, w2 = (self.line_room(r, f, card) for r in t.stacked_lines(rect, f, 2))

        def fits(s: str, width: float = w) -> bool:
            return t.text_width(s, f) <= width

        # The steps run in the order of ``fit_name``: the first name gives
        # way to its initial before the last name is ever cut.
        short = t.initialed(name)
        if fits(name) or not short:
            lines = [t.fit_name(name, w, f)]
        elif fits(first, w1) and fits(rest, w2):
            lines = [first, rest]
        elif fits(short):
            lines = [short]
        else:
            # The initial keeps a line of its own so the last name gets
            # the whole width before it is elided.
            lines = [f"{first[0]}.", t.elide(rest, w2, f)]
        for r, s in zip(t.stacked_lines(rect, f, len(lines)), lines, strict=True):
            self.card_line(p, r, s, f, color, card, axis)

    def section_label(
        self, p: QPainter, x: float, y: float, s: str, color: QColor = t.MUTED
    ) -> None:
        t.text(p, QRectF(x, y, 1200 * self.u, 44 * self.u), s.upper(), t.label(self.u), color)

    def list_columns(self, count: int, height: float, most: int = 3) -> int:
        """How many columns a list of ``count`` rows needs in ``height``.

        Two columns are the start list's usual shape; a third opens only
        when two would set rows tighter than LIST_MIN_PITCH, which is where
        the names reach the board's minimum.
        """
        fit = max(1, int(height // (LIST_MIN_PITCH * self.u)))
        return max(1, min(most, -(-count // fit)))

    def bar_lead(self, band_h: float, h: float, size: float, teams: bool = False) -> float:
        """How far a rider row's plate, or its name without one, stands from the row's left end; see ``bar_lead``."""
        return bar_lead(band_h, h, size, self.u, self.show_bibs, teams)

    def rows_geometry(
        self,
        area: QRectF,
        count: int,
        cols: int,
        pitch_cap: float = 112,
        name_cap: float = 46,
    ) -> tuple[int, float, float, QRectF, tuple[float, float, float, float]]:
        """``entry_rows``' layout: rows a column, pitch, name size, first entry rect, padding."""
        u = self.u
        col_w = (area.width() - LIST_COL_GAP * u * (cols - 1)) / cols
        fit = max(1, int(area.height() // (LIST_MIN_PITCH * u)))
        per_col = min(fit, math.ceil(count / cols))
        pitch = min(pitch_cap * u, area.height() / per_col)
        size = min(name_cap * u, pitch * LIST_NAME_SHARE)
        band_h = pitch - band_gap(pitch, u)
        vpad = min(8 * u, pitch * 0.07)
        pad = (18 * u, vpad, -18 * u, -vpad)
        inner = QRectF(area.x(), area.y(), col_w, band_h).adjusted(*pad)
        return per_col, pitch, size, inner, pad

    def team_fit(
        self,
        entries: list[Entry],
        rect: QRectF,
        size: float,
        two_line_names: bool,
        laps: list[int] | None = None,
    ) -> int:
        """How whole a team list is in entries the size of ``rect``.

        2 is every team with its riders, 1 the blocks alone, 0 a team name
        cut even alone. A list picks its columns by this, so a narrow
        column never cuts a team name or leaves riders off while a wider
        one would not.
        """
        reserve = self.lap_rooms(laps, len(entries))
        width, mode = self.team_layout(entries, rect, size, two_line_names, reserve)
        if width < self.team_least(entries, rect, size):
            return 0
        return 1 if mode == "alone" and any(e.names for e in entries if e.color) else 2

    def entry_rows(
        self,
        p: QPainter,
        area: QRectF,
        entries: list[Entry],
        cols: int,
        pitch_cap: float = 112,
        name_cap: float = 46,
        laps: list[int] | None = None,
    ) -> None:
        """Entries as banded rows in ``cols`` columns, filled top to bottom.

        The name is a fixed share of the row's pitch up to ``name_cap``, so
        a long list sets smaller type in shorter rows; at 24 riders a
        fixed 46 px name would lose its descenders to the next row. Rows never
        go tighter than LIST_MIN_PITCH: what still does not fit is left off,
        never drawn over itself. Each row is the Madison's row without a
        bar (``team_rows.paint_band``): a list of riders has no leader, so
        a bar would say nothing, and the names take its room.
        """
        u = self.u
        if not entries:
            return
        gap = LIST_COL_GAP * u
        per_col, pitch, size, inner, pad = self.rows_geometry(
            area, len(entries), cols, pitch_cap, name_cap
        )
        col_w = (area.width() - gap * (cols - 1)) / cols
        band_h = inner.height() + pad[1] - pad[3]
        entries = entries[: per_col * cols]
        scale = self.entry_scale(entries, inner, size, laps=laps)
        for i, entry in enumerate(entries):
            c, r = divmod(i, per_col)
            row = QRectF(area.x() + c * (col_w + gap), area.y() + r * pitch, col_w, band_h)
            team_rows.paint_band(p, row, None, u)
            lap = laps[i] if laps and i < len(laps) else 0
            self.entry_line(p, row.adjusted(*pad), entry, size, scale=scale, laps=lap)


def plate_height(h: float, u: float) -> float:
    """A bib plate's height in an entry ``h`` tall.

    Three quarters of the row when the row is roomy; in a dense list
    the plate takes more of its row, up to nearly all of it, so its
    digits stay near the board's minimum instead of shrinking with the
    row. The digits are 0.68 of the plate (``t.plate``).
    """
    return min(h * 0.92, max(h * 0.74, t.MIN_PX * u / 0.68))


def bar_lead(
    band_h: float, h: float, size: float, u: float, show_bibs: bool, teams: bool = False
) -> float:
    """How far a rider row's plate, or its name without one, stands from the row's left end.

    Past the bar and ROW_PAD, and as much further as keeps the plate's
    top and the name's capitals SLANT_AIR from the bar's slanted edge
    (``team_rows.clearance``), as the Madison start list's riders are:
    ``band_h`` is the row's height, ``h`` the entry's that the plate
    is sized in, and ``size`` the name's largest, so a list set
    smaller never moves its plates or names. ``teams`` is a list that
    holds a team, whose block is the entry's whole height.
    """
    shift = team_rows.slant_shift(band_h, size, u)
    if show_bibs:
        ph = plate_height(h, u)
        # The name stands a plate's width and its gap further right.
        beside = shift - t.plate_width(ph) - PLATE_NAME_GAP * u
        shift = max(team_rows.clearance(band_h, ph / 2, u), beside)
    if teams:
        shift = max(shift, team_rows.clearance(band_h, h / 2, u))
    return (team_rows.SWATCH_W + team_rows.ROW_PAD) * u + shift


def rider_row_fill(span: float, n: int) -> float:
    """One rider table row's pitch when ``n`` rows share ``span``, down to RIDER_FILL_LEAST."""
    return span / max(n, RIDER_FILL_LEAST)


# Between a team block and its riders' names.
TEAM_GAP = 28
# Between a rider's bib plate and the name beside it.
PLATE_NAME_GAP = 26
# Between the columns of a list of entries.
LIST_COL_GAP = 48
# The most of an entry's width a team block takes for its name at full
# size; a longer name shrinks inside it, down to the board's floor.
TEAM_SHARE = 0.4
# How much of a row a block takes beside its riders when they leave the
# room (the result's podium): the color is the thing a rider at speed
# finds first, so it gets the spare room, and the riders keep one column
# beside it.
TEAM_FILL = 0.6
# A list row's name as a share of the row's pitch.
LIST_NAME_SHARE = 0.56
# The tightest a list of riders is set: its names at the board's minimum.
LIST_MIN_PITCH = t.MIN_PX / LIST_NAME_SHARE
# How much larger one column must set a list's names than its columns do
# to take their place: one long column of names barely larger has
# shorter rows and smaller plates.
ONE_COLUMN_GAIN = 1.03
# The widest lap chips a list keeps room for while it grows, so a lap
# taken mid-race never steps the list's names down.
LAP_CHIP_SAMPLES = (8, -8)


class PreRacePage(Page):
    """The start list: riders as a list of rows, or a Madison's teams as one row each.

    A team list longer than TEAM_PAGE_ROWS is shown a page at a time, as
    the team standings are; ``advance`` turns the page.
    """

    page = 0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # The last list's layout and what it was worked out for: finding
        # the largest whole size measures the list many times over, and a
        # repaint of the same list on the same page needs none of that.
        self._layout: tuple[tuple, tuple[int, float, float]] | None = None
        # A Madison list's team-name font and what it was worked out for.
        self._block: tuple[tuple, QFont] | None = None

    def set_data(self, data, prev=None) -> None:
        if self.data is None or getattr(self.data, "header", None) != getattr(data, "header", None):
            self.page = 0
        super().set_data(data, prev)

    def teams(self) -> bool:
        return self.data is not None and any(e.color for e in self.data.roster)

    def page_count(self) -> int:
        if not self.teams():
            return 1
        n = len(self.data.roster)
        return max(1, -(-n // page_rows(n, TEAM_PAGE_ROWS)))

    def advance(self) -> None:
        if self.page_count() > 1:
            self.page = (self.page + 1) % self.page_count()
            self.update()

    def paint(self, p: QPainter, area: QRectF) -> None:
        d: PreRace = self.data
        u = self.u
        if self.teams():
            self.team_list(p, area, d)
            return
        # No count label, as on a Madison's: the list shows the field, so
        # the rows take the page from its top.
        laps = any(d.laps)
        room = QRectF(area)
        if self.bibs_only and not laps and all(e.bibs for e in d.roster):
            plate_grid(p, room, [e.bibs[0] for e in d.roster], u)
            return
        if not d.roster:
            return
        key = (room.width(), room.height(), u, self.rider_label, d)
        if self._layout is None or self._layout[0] != key:
            # A copy, so a payload changed where it stands is not taken for the one measured.
            self._layout = ((*key[:-1], copy.deepcopy(d)), self.list_layout(room, d))
        cols, pitch_cap, name_cap = self._layout[1]
        self.entry_rows(p, room, d.roster, cols, pitch_cap, name_cap, d.laps)

    def team_list(self, p: QPainter, area: QRectF, d: PreRace) -> None:
        """A Madison's teams, one row each: the team's block, then its riders' names.

        No section label. Each row opens with the team's block, its color
        solid with the team's name on it (``team_rows.paint_block_name``),
        every name at the one size the longest on the list needs, never
        larger than the surnames (design section 10). The rows share the page down to
        TEAM_FILL_LEAST rows' worth, so fewer teams get larger names and a
        lone team takes half the page. Every page is set for a full page's
        rows, so the names keep one size as the pages turn. The list
        leaves the board at the first sprint or lap, so a row keeps no
        room for a lap. The rows are the table's: a square left end and a
        block whose right edge leans at the score chip's slant
        (``theme.SLANT``), so the turn to the table crossfades like for
        like.
        """
        u = self.u
        pages = self.page_count()
        page = self.page % pages
        per_page = page_rows(len(d.roster), TEAM_PAGE_ROWS)
        rows = d.roster[page * per_page : (page + 1) * per_page]
        bottom = area.bottom() - (PAGE_DOTS_H * u if pages > 1 else 0)
        gap = team_rows.ROW_GAP * u
        rh = team_rows.stacked_row_h(bottom - area.y(), per_page, u, TEAM_FILL_LEAST)
        first_px, last_px = team_rows.start_name_px(rh, u)
        foot = team_rows.block_foot(QRectF(0, 0, area.width(), rh))
        # Every page's names, so the size holds as the pages turn.
        names = tuple(e.team or "" for e in d.roster)
        key = (names, rh, foot, last_px, u)
        if self._block is None or self._block[0] != key:
            px = team_rows.block_name_px(names, rh, foot, last_px, t.MIN_PX * u)
            self._block = (key, t.font(px, team_rows.BLOCK_WEIGHT))
        block_f = self._block[1]
        for i, e in enumerate(rows):
            row = QRectF(area.x(), area.y() + i * (rh + gap), area.width(), rh)
            team_rows.paint_band(
                p,
                row,
                e.color,
                u,
                slant=t.SLANT,
                texture=self.texture,
                dpr=self.devicePixelRatioF(),
                swatch=foot,
            )
            if e.color:
                ink = t.team_ink(QColor(e.color))
                team_rows.paint_block_name(p, row, foot, e.team or "", block_f, ink)
            team_rows.paint_start_riders(
                p, row, e.bibs, e.names, first_px, last_px, u, self.rider_label, e.surnames, foot
            )
        if pages > 1:
            page_dots(p, area, pages, page, u)

    def list_layout(self, room: QRectF, d: PreRace) -> tuple[int, float, float]:
        """The list's columns and its pitch and name caps: the plan that sets its names largest."""
        u = self.u
        count = len(d.roster)
        if count <= 6:
            # A small field is one column of big names.
            plans = [(1, 128, 56)]
        else:
            cols = max(2, self.list_columns(count, room.height()))
            plans = [(cols, 112, 46)]
            if count <= room.height() // (LIST_MIN_PITCH * u):
                # A mid-size field may read larger in one column than in
                # two, whose half-width rows cap the names.
                plans.append((1, 112, 46))
        best = None
        for cols, pitch_cap, name_cap in plans:
            caps = self.grown_caps(room, d.roster, cols, pitch_cap, name_cap)
            _per, pitch, size, _inner, _pad = self.rows_geometry(room, count, cols, *caps)
            if best is None:
                best, least_pitch = (size, cols, caps), pitch
            elif size > best[0] * ONE_COLUMN_GAIN and pitch >= least_pitch:
                # One column takes the place of the columns only with rows
                # as tall as theirs, so the plates keep their size.
                best = (size, cols, caps)
        _size, cols, (pitch_cap, name_cap) = best
        return cols, pitch_cap, name_cap

    def grown_caps(
        self, room: QRectF, roster: list[Entry], cols: int, pitch_cap: float, name_cap: float
    ) -> tuple[float, float]:
        """The list's pitch and name caps, grown so a small field's rows share the page.

        The rows share the room down to RIDER_FILL_LEAST rows, as the race's
        own table does, shared by the list's columns; the type grows with
        them only while every name fits whole at its size. The list keeps
        room for a lap chip on every row, so the first lap taken never
        steps it down. The caps never go under ``pitch_cap`` and
        ``name_cap``, so a long list keeps its base sizes.
        """
        u = self.u
        per_col = math.ceil(len(roster) / cols)
        least = math.ceil(RIDER_FILL_LEAST / cols)
        fill = room.height() / max(per_col, least)
        base_size = min(name_cap * u, min(pitch_cap * u, room.height() / per_col) * LIST_NAME_SHARE)
        chip = max(LAP_CHIP_SAMPLES, key=self.lap_room)
        laps = [chip] * len(roster)
        size = fill * LIST_NAME_SHARE
        while size > base_size:
            # The rows never come out shorter than the base list's, which
            # would cost the plates what the names gain.
            caps = (max(size / LIST_NAME_SHARE / u, pitch_cap), size / u)
            _per, _pitch, got, inner, _pad = self.rows_geometry(room, len(roster), cols, *caps)
            if self.entry_scale(roster, inner, got, True, laps) >= 1.0:
                return caps
            size *= 0.96
        return pitch_cap, name_cap


# The most riders still in that show as cards; more open as rows. Four
# columns of cards would set long names at 25 px, under the design's floor.
CARDS_UP_TO = 6
# A row's name size when the rows have room; a long list sets it smaller,
# down to the board's minimum (LIST_NAME_SHARE).
ROW_NAME_PX = 50
# The tallest bib plate on a remaining-rider card: the plate grid's own
# largest, which a three-digit bib fills from the far end of the stands.
PLATE_CAP = 170
# Elimination's side column and its gap from the riders still in, the
# gap a list's columns have. The last-out card's bar takes the left of
# the column, so the column is as wide as keeps a 17-letter surname such
# as Featherstonehaugh whole above the floor beside it, and the riders
# still in keep their room. On a board narrower than 16:9 the column
# takes no more than SIDE_SHARE of the page, so two cards still hold
# their plates beside their bars.
SIDE_W = 616
SIDE_GAP = 48
SIDE_SHARE = 0.38
# Between two cards of riders still in.
CARD_GAP = 24
# Between a card's content and its rounded right end.
CARD_PAD = 16


def caps_top(line: QRectF, f: QFont) -> float:
    """Where the capitals of a line of ``f`` set centered in ``line`` start."""
    fm = QFontMetricsF(f)
    return line.center().y() + (fm.ascent() - fm.descent()) / 2 - fm.capHeight()


def plate_grid_rects(area: QRectF, n: int, u: float) -> list[QRectF]:
    """Where ``plate_grid`` puts ``n`` plates in ``area``, in order."""
    if not n:
        return []
    gap = 28 * u
    best = (0.0, 1)
    for cols in range(1, 9):
        rows = math.ceil(n / cols)
        ph = min((area.height() - gap * (rows - 1)) / rows, 170 * u)
        pw = t.plate_width(ph)
        if pw * cols + gap * (cols - 1) > area.width():
            ph = (area.width() - gap * (cols - 1)) / cols * ph / pw
        if ph > best[0]:
            best = (ph, cols)
    ph, cols = best
    pw = t.plate_width(ph)
    # Centered across the area, so a grid narrower than the page sits
    # under the title rather than leaving the right half empty.
    x0 = area.x() + (area.width() - cols * pw - (cols - 1) * gap) / 2
    out = []
    for i in range(n):
        r, c = divmod(i, cols)
        out.append(QRectF(x0 + c * (pw + gap), area.y() + r * (ph + gap), pw, ph))
    return out


def plate_grid(p: QPainter, area: QRectF, bibs: list[str], u: float) -> None:
    """Bibs as a grid of plates as big as the area allows, for the bibs-only board.

    A venue that shows bibs only is saying the number is everything;
    rows sized for a name would leave a small plate beside empty space.
    """
    for rect, bib in zip(plate_grid_rects(area, len(bibs), u), bibs, strict=True):
        t.plate(p, rect, bib)


# The elimination move. The rider put out first lifts in place, washed
# and edged in the out color for ELIM_LIFT_MS, so the stands see who it
# is before it moves. It then travels to the red card over the score
# play's reorder (scorebug.REORDER_MS, with its easing) while the riders
# still in close the gap, so the board moves at one pace across formats.
# The count of riders remaining fades out over the lift, so the card
# never passes over it, and fades in at its new number over the travel's
# last ELIM_COUNT_MS, as the card lands: two numbers are never drawn at
# once.
ELIM_LIFT_MS = 150
ELIM_COUNT_MS = 200
# A rider still in whose new place is in another row of a grid of plates
# or of cards, or another column of rows, would slide across the others.
# Such a rider fades out of its old place over the travel's first
# ELIM_STEP instead, on an ease-in, so it reads until late in the fade. A
# row or column of riders who stay in it slides together over ELIM_SLIDE
# of the travel, as soon as no rider fading out is in its way. A rider
# fading in starts as soon as every slide has left its new place, so it
# is gone only as long as the one slide that clears its cell takes, and
# no rider passes over another.
ELIM_STEP = 0.3
ELIM_SLIDE = 0.4
# The travel's fractions at which the move's plan is checked for riders
# in each other's way.
ELIM_SAMPLES = 100
# The turn from the start list brings the page's rows in over the time
# this many rows take one after another, however many rows the canvas
# lays out: a TV and the preview of another shape lay out different rows,
# and both start the move at one moment.
ELIM_TURN_ROWS = 5
# The traveling card's drawing gives way from the rider's cell to the
# red card's over this stretch of the travel, so each reads whole at
# its own end and the plate between them is never drawn twice faint.
ELIM_FADE_FROM = 0.25
ELIM_FADE_SPAN = 0.5
# The air the lift's wash leaves around a plate on a bibs-only grid,
# which has no band to wash.
ELIM_PLATE_AIR = 12


def elim_key(e: Entry) -> tuple:
    """A rider on the Elimination page, the same in every payload of the race."""
    return tuple(e.bibs), tuple(e.names)


def shape_dip(x: float) -> tuple[float, float]:
    """The old list's and the new list's opacities ``x`` of the way through a change of shape.

    Laid over each other, two layouts of one field pile plates and
    names, so the old list fades out on an ease-in and the new one fades
    in on an ease-out, overlapping only so far that one falls under FAINT
    as the other rises over it: the two are never above FAINT at once,
    and the grid is never empty for longer than that instant.
    """
    c = (1 - FAINT) ** (1 / 3)
    span = 1 / (2 * c)
    old, new = 1 - ease_in(phase(x, 0, span)), ease_out(phase(x, 1 - span, span))
    # At the instant they cross, rounding must not leave both over it.
    return old, min(new, FAINT) if old > FAINT else new


def clear_of(a: QRectF, b: QRectF) -> bool:
    common = a.intersected(b)
    return common.width() <= 0.5 or common.height() <= 0.5


class ElimPlan(NamedTuple):
    """When each rider still in moves, as fractions of the travel, for a move that holds its shape.

    ``slides`` holds the start of each sliding rider's ELIM_SLIDE, ``ins``
    the start of each fading rider's ELIM_STEP into its new place.
    """

    slides: dict[tuple, float]
    ins: dict[tuple, float]


def lerp_rect(a: QRectF, b: QRectF, k: float) -> QRectF:
    return QRectF(
        a.x() + (b.x() - a.x()) * k,
        a.y() + (b.y() - a.y()) * k,
        a.width() + (b.width() - a.width()) * k,
        a.height() + (b.height() - a.height()) * k,
    )


class Cell(NamedTuple):
    """A rider still in as the grid draws them, and the look the move carries to the red card.

    ``rect`` is the rider's band, or the plate itself on a bibs-only
    grid (``band`` False). The look is the plate's middle and height
    when the rider shows a plate (``bib``), else the name's middle and
    type size.
    """

    key: tuple
    rect: QRectF
    band: bool
    content: Callable[[QPainter], None]
    anchor: QPointF
    size: float
    bib: str | None


@dataclass
class ElimMove:
    """One rider put out, moving from the grid to the red card."""

    start: float
    before: Elimination
    out: tuple
    # Whether the card the move replaces was drawn fresh, so it fades out
    # as the stands last saw it.
    fresh: bool
    # The rider label and size the move began at; a change of either
    # shows the page at rest at once.
    look: tuple
    # Both lists' cells and the red card's look, worked out on the first
    # frame, so a frame measures nothing.
    layout: tuple | None = None
    # The turn from the start list that comes before the race's first
    # rider out moves; the move starts as the turn's first row is in.
    turn: Turn | None = None
    # Each rider's row of the page in the turn, as a share of its span.
    turn_rows: dict | None = None


class EliminationPage(Page):
    """Remaining riders as cards, with the last one out called out loudly.

    ``fresh`` is set by the window for a few seconds after an elimination
    and drives the red treatment; afterwards the card stays, quieter, so a
    spectator who looked away can still see who went. Every card and row
    is a rider row (design section 10): the riders still in have no
    bar, since an elimination has no leader, so their names and plates
    have its room; the last-out card's bar is the out color, the one bar
    on the page. With a clock, a rider put out moves from the grid to the
    red card (``_move_for``), the race's first rider out after the start
    list clears (``_first_out``); every other change shows at once.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ticker = Ticker(self, self._busy)
        self._move: ElimMove | None = None
        self._fresh = True
        # Whether the last-out card on screen is the fresh one: the window
        # sets ``fresh`` for the next payload before the page sees it. Kept
        # from the flag and not from a paint, so a board hidden while the
        # card settles moves from the card one shown all along does.
        self._shown_fresh = False

    @property
    def fresh(self) -> bool:
        return self._fresh

    @fresh.setter
    def fresh(self, value: bool) -> None:
        self._shown_fresh = self._fresh
        self._fresh = value

    def now(self) -> float:
        return self.clock.now() if self.clock is not None else 0.0

    def set_data(self, data, prev=None) -> None:
        if self.moving_now() and data == self.data:
            # The same payload pushed again leaves the move alone.
            super().set_data(data, prev)
            return
        self._move = self._move_for(data, prev, self.now())
        super().set_data(data, prev)
        if self._move is not None:
            self._ticker.poke()

    def stop_motion(self) -> None:
        self._move = None

    def _look(self) -> tuple:
        return self.rider_label, self.u, self.width(), self.height()

    def _move_for(self, data: Elimination, prev, now: float) -> ElimMove | None:
        """The move from ``prev`` to ``data``, when one rider was just put out.

        Only for the same race, with exactly one rider more out, that
        rider the new last out and every other rider unchanged. The
        last-out card on screen joins the riders out earlier; a page with
        no card yet, which a Did Not Finish or a Disqualify brought up
        before anyone was put out, has none to move. From the start list
        the page turns first (``_first_out``). The last rider left is the
        race's end, so it shows at once. Anything else (an Undo, a status,
        a correction) shows at once too.
        """
        if self.clock is None:
            return None
        if isinstance(prev, PreRace):
            return self._first_out(data, prev, now)
        if not isinstance(prev, Elimination):
            return None
        last, was = data.last_eliminated, prev.last_eliminated
        if prev.header.race_id != data.header.race_id or last is None:
            return None
        joined = [] if was is None else [was]
        if len(data.remaining) < 2 or data.eliminated != [*prev.eliminated, *joined]:
            return None
        out = elim_key(last)
        if [e for e in prev.remaining if e == last] != [last]:
            return None
        if [e for e in prev.remaining if elim_key(e) != out] != data.remaining:
            return None
        return ElimMove(now, prev, out, self._shown_fresh, self._look())

    def _first_out(self, data: Elimination, prev: PreRace, now: float) -> ElimMove | None:
        """The turn from the start list, then the move of the race's first rider out.

        Only for the same race, with one rider out who was on the start
        list, every other rider on it still in, and two riders or more
        left. The start list clears as the tables' does (``Turn``), and
        the riders still in come in, the one put out among them, as the
        page draws a field that size with nobody out yet. They come in a
        row of the page at a time, top to bottom, cards as rows are, so
        the list follows the clear down the page. The rider moves as
        every later rider out does, starting as soon as the first row
        is in, while the rows below it are still coming in, so the turn
        and the move read as one motion: the list is the same riders the
        start list showed, and needs no hold to be read.
        """
        last = data.last_eliminated
        if prev.header.race_id != data.header.race_id or last is None or data.eliminated:
            return None
        if len(data.remaining) < 2 or prev.roster.count(last) != 1:
            return None
        if [e for e in prev.roster if e != last] != data.remaining:
            return None
        picture = self.start_list_picture()
        if picture is None:
            return None
        # A page the board has not shown yet has no size of its own; it
        # takes the start list's, which the board gives it as it turns, so
        # the move is worked out for the layout the stands will see.
        self.setGeometry(self.outgoing.geometry())
        before = Elimination(header=data.header, remaining=list(prev.roster))
        turn = Turn(start=now, picture=picture, rows=ELIM_TURN_ROWS, page=0)
        start = now + scorebug.INTRO_CLEAR_MS + scorebug.INTRO_FADE_MS
        return ElimMove(start, before, elim_key(last), False, self._look(), turn=turn)

    @staticmethod
    def _cell_rows(cells: list[Cell]) -> list[int]:
        """Each cell's row on the page, counted from the top."""
        tops = sorted({round(c.rect.y(), 3) for c in cells})
        return [tops.index(round(c.rect.y(), 3)) for c in cells]

    def moving_now(self) -> bool:
        """Whether a rider put out is moving to the red card."""
        m = self._move
        if m is None or self.clock is None:
            return False
        if (
            self.clock.now() - m.start >= ELIM_LIFT_MS + scorebug.REORDER_MS
            or m.look != self._look()
        ):
            self._move = None
            return False
        return True

    def _busy(self) -> bool:
        return self.isVisible() and self.moving_now()

    def _areas(self, area: QRectF) -> tuple[QRectF, QRectF, float]:
        """The riders still in, the side column, and where the riders' cells start."""
        u = self.u
        side_w = min(SIDE_W * u, area.width() * SIDE_SHARE)
        gap = SIDE_GAP * u
        grid = QRectF(area.x(), area.y(), area.width() - side_w - gap, area.height())
        side = QRectF(grid.right() + gap, area.y(), side_w, area.height())
        return grid, side, grid.y() + 64 * u

    def paint(self, p: QPainter, area: QRectF) -> None:
        d: Elimination = self.data
        grid, side, top = self._areas(area)
        ms = self.clock.now() - self._move.start if self.moving_now() else None
        if ms is not None and ms < 0:
            self._paint_turn(p, grid, side, top)
            # A page shown partway through the turn picks up its frames from here.
            self._ticker.poke()
            return
        self.section_label(p, grid.x(), grid.y(), "Still racing")
        if ms is not None:
            self._paint_move(p, grid, side, top, ms)
            # A page shown partway through the move picks up its frames
            # from here: the ticker stood idle while nothing could see it.
            self._ticker.poke()
        else:
            for cell in self._cells(d.remaining, grid, top)[1]:
                self._draw_cell(p, cell)
            self._side(p, side, len(d.remaining))

    def _draw_cell(self, p: QPainter, cell: Cell) -> None:
        # A cell whose row of the turn is still coming in is drawn that
        # far in wherever the move has it, so the move can start under
        # the turn with no rider jumping to full strength.
        k = self._arrived(cell.key)
        if k <= 0:
            return
        p.save()
        self._arriving(p, k)
        if cell.band:
            team_rows.paint_band(p, cell.rect, None, self.u)
        cell.content(p)
        p.restore()

    def _arriving(self, p: QPainter, k: float) -> None:
        """Set the painter for a rider ``k`` into the turn, within the opacity it has."""
        if k < 1:
            p.setOpacity(p.opacity() * k)
            p.translate(scorebug.INTRO_DRIFT * self.u * (1 - k), 0)

    def _arrived(self, key: tuple) -> float:
        """How far the rider's row has come in on the turn from the start list, 0..1; 1 with no turn."""
        m = self._move
        if m is None or m.turn is None or m.turn_rows is None or self.clock is None:
            return 1.0
        row = m.turn_rows.get(key)
        if row is None:
            return 1.0
        return scorebug.intro_row(m.turn.row_ms(self.clock.now()), row)

    def _cells(self, entries: list[Entry], grid: QRectF, top: float) -> tuple[tuple, list[Cell]]:
        """The riders still in as cells, and the layout's shape.

        Two lists of one shape draw each rider alike, so a move slides
        their cells; a list of another shape is drawn anew.
        """
        u = self.u
        n = len(entries)
        room = QRectF(grid.x(), top, grid.width(), grid.bottom() - top)
        if self.bibs_only and all(e.bibs for e in entries):
            rects = plate_grid_rects(room, n, u)
            cells = [
                Cell(
                    elim_key(e),
                    r,
                    False,
                    lambda p, r=r, bib=e.bibs[0]: t.plate(p, r, bib),
                    r.center(),
                    r.height(),
                    e.bibs[0],
                )
                for r, e in zip(rects, entries, strict=True)
            ]
            shape = ("plates", rects[0].size() if rects else None, len({r.x() for r in rects}))
            return shape, cells
        if n > CARDS_UP_TO:
            # Cards narrow enough for a big field put names under the
            # floor; it opens as two columns of start-list rows instead.
            return self._row_cells(entries, room)
        return self._card_cells(entries, grid, top)

    def _row_cells(self, entries: list[Entry], room: QRectF) -> tuple[tuple, list[Cell]]:
        """The riders still in as columns of rider rows, for a big field (``entry_rows``)."""
        u = self.u
        cols = max(2, self.list_columns(len(entries), room.height()))
        gap = LIST_COL_GAP * u
        per_col, pitch, size, inner, pad = self.rows_geometry(
            room, len(entries), cols, name_cap=ROW_NAME_PX
        )
        col_w = (room.width() - gap * (cols - 1)) / cols
        band_h = inner.height() + pad[1] - pad[3]
        entries = entries[: per_col * cols]
        scale = self.entry_scale(entries, inner, size)
        cells = []
        for i, entry in enumerate(entries):
            c, r = divmod(i, per_col)
            row = QRectF(room.x() + c * (col_w + gap), room.y() + r * pitch, col_w, band_h)
            body = row.adjusted(*pad)

            def content(p: QPainter, body=body, entry=entry) -> None:
                self.entry_line(p, body, entry, size, scale=scale)

            cells.append(
                Cell(elim_key(entry), row, True, content, *self._row_look(body, entry, size, scale))
            )
        return ("rows", cols, col_w, band_h, size, scale), cells

    def _row_look(self, body: QRectF, entry: Entry, size: float, scale: float):
        """A rider row's plate, or its name without one: middle, size, and bib."""
        h = body.height()
        if self.show_bibs and entry.bibs and not entry.color:
            ph = self.plate_height(h)
            r = QRectF(body.x(), body.y() + (h - ph) / 2, t.plate_width(ph), ph)
            return r.center(), ph, entry.bibs[0]
        r, s, f, _kind = self.entry_texts(body, entry, size, True, scale)[-1]
        shown = t.fit_name(s, r.width(), f)
        return QPointF(r.x() + t.text_width(shown, f) / 2, r.center().y()), f.pixelSize(), None

    def _card_cells(
        self, entries: list[Entry], grid: QRectF, top: float
    ) -> tuple[tuple, list[Cell]]:
        """The riders still in as cards, for six or fewer."""
        u = self.u
        n = len(entries)
        room_h = grid.bottom() - top
        cols, cw, ch = self.cards(grid.width(), room_h, n)
        cg = CARD_GAP * u
        # The last few riders are the race's climax: their cards grow.
        final = n <= 4
        names = [e.names[0] if e.names and not self.bibs_only else "" for e in entries]
        block_px = min((88 if final else 52) * u, ch * 0.26)
        card_px = min((64 if final else 36) * u, ch * 0.15)
        # Every card has one geometry, worked out on one card at the
        # origin, its content centered, so every card reads the same.
        axis = cw / 2
        ph = 0.0
        if self.show_bibs:
            name_rect = QRectF(16 * u, ch * 0.64, cw - 32 * u, ch * 0.28)
            f = t.font(card_px, t.SEMI)
            scale = t.fit_scale(
                ((n, name_rect.width(), f) for n in names), self.name_floor(card_px)
            )
            plate_top = ch * 0.13
            # One plate size from four left to two, the least any of their
            # layouts holds, and never more for five or six: the plates
            # never shrink as riders go out. The last rider's card is the
            # widest, so it keeps its own.
            least = min(
                self.card_plate(*self.cards(grid.width(), room_h, k)[1:]) for k in range(2, 5)
            )
            own = self.card_plate(cw, ch)
            ph = own if n == 1 else (least if final else min(own, least))
        else:
            inner = QRectF(16 * u, 10 * u, cw - 32 * u, ch - 20 * u)
            scale = self.block_scale(names, inner, block_px)
        cells = []
        for i, entry in enumerate(entries):
            r, c = divmod(i, cols)
            x = grid.x() + c * (cw + cg)
            if n == 3 and cols == 2 and i == 2:
                # The third card alone on its row sits under the gap
                # between the two, so the three read as one group.
                x = grid.x() + (grid.width() - cw) / 2
            card = QRectF(x, top + r * (ch + cg), cw, ch)
            at = card.topLeft()
            name = names[i]
            if not self.show_bibs:
                rect = inner.translated(at)

                def content(p: QPainter, rect=rect, name=name) -> None:
                    self.name_block(p, rect, name, block_px, scale=scale)

                look = (rect.center(), block_px * scale, None)
            else:
                pw = t.plate_width(ph)
                bib = entry.bibs[0] if entry.bibs else ""
                plate = QRectF(card.x() + axis - pw / 2, card.y() + plate_top, pw, ph)
                line = name_rect.translated(at)

                def content(p: QPainter, plate=plate, bib=bib, line=line, name=name) -> None:
                    t.plate(p, plate, bib)
                    f = t.scaled(t.font(card_px, t.SEMI), scale)
                    shown = t.fit_name(name, line.width(), f)
                    self.card_line(p, line, shown, f, t.TEXT)

                look = (plate.center(), ph, bib)
            cells.append(Cell(elim_key(entry), card, True, content, *look))
        return ("cards", cols, cw, ch, scale, ph, block_px, card_px), cells

    def cards(self, width: float, height: float, n: int) -> tuple[int, float, float]:
        """The columns, card width, and card height for ``n`` cards in ``width`` by ``height``.

        Four to six left are two columns of cards: three across are too
        narrow for a name such as M. Vanderbilt-Rochester at the board's
        minimum, and four would leave the fourth alone on a second row.
        Three left keep four's two columns, two and one with the third
        centered under the two, unless three across hold a larger plate:
        the plates are one size from four left to two, so three narrower
        cards across would gain no plate and cost the names their size.
        """
        u = self.u
        cg = CARD_GAP * u

        def layout(cols: int, final: bool) -> tuple[int, float, float]:
            rows = max(1, math.ceil(n / cols))
            cw = (width - cg * (cols - 1)) / cols
            ch = min((420 if final else 250) * u, (height - cg * (rows - 1)) / rows)
            return cols, cw, ch

        if n == 3:
            across, two = layout(3, True), layout(2, True)
            return across if self.card_plate(*across[1:]) > self.card_plate(*two[1:]) else two
        return layout(2 if n >= 4 else max(n, 1), n <= 4)

    def card_plate(self, cw: float, ch: float) -> float:
        """The tallest plate a card ``cw`` by ``ch`` holds.

        The plate grows with the card, but never past the size a
        three-digit bib needs, and never wider than the card less a
        margin, or three left on a wide monitor would draw plates taller
        than the cards are wide, running into each other.
        """
        u = self.u
        unit = t.plate_width(1.0)
        return max(0.0, min(ch * 0.46, PLATE_CAP * u, (cw - 48 * u) / unit))

    def _side(self, p: QPainter, side: QRectF, n: int) -> None:
        """The side column: who just went, how many are left, who went before."""
        d: Elimination = self.data
        y = side.y()
        if d.last_eliminated is not None:
            self._out_label(p, side)
            card = self._out_card_rect(side)
            self._out_card(p, card, d.last_eliminated, self.fresh)
            y = card.bottom() + 56 * self.u
        self._remaining(p, side, y, n)

    def _out_label(self, p: QPainter, side: QRectF) -> None:
        fresh = self.fresh
        self.section_label(
            p,
            side.x(),
            side.y(),
            "Eliminated" if fresh else "Last out",
            t.OUT if fresh else t.MUTED,
        )

    def _out_card_rect(self, side: QRectF) -> QRectF:
        u = self.u
        return QRectF(side.x(), side.y() + 56 * u, side.width(), 330 * u)

    def _out_card(self, p: QPainter, card: QRectF, entry: Entry, fresh: bool) -> None:
        """The last-out card for ``entry``: the out color's bar, and its wash while ``fresh``."""
        team_rows.paint_band(
            p,
            card,
            t.OUT.name(),
            self.u,
            slant=t.SLANT,
            texture=self.texture,
            dpr=self.devicePixelRatioF(),
        )
        if fresh:
            # The bell's news: the card washed and edged in the out
            # color for a few seconds.
            self._wash(p, card)
        self._card_content(p, card, entry)

    def _wash(self, p: QPainter, rect: QRectF) -> None:
        u = self.u
        p.save()
        p.setBrush(t.OUT_SOFT)
        p.setPen(QPen(t.OUT, 4 * u))
        p.drawPath(team_rows.band_shape(rect.adjusted(2 * u, 2 * u, -2 * u, -2 * u), u))
        p.restore()

    def _out_name(self, entry: Entry) -> str:
        return "" if self.bibs_only or not entry.names else entry.names[0]

    def _card_names(self, card: QRectF, name: str) -> tuple[QRectF, float, float, float]:
        """A names-only card's name block: its rect, type, axis, and scale."""
        u = self.u
        inner = card.adjusted(32 * u, 40 * u, -CARD_PAD * u, -40 * u)
        # 76 px of Inter has the capitals of the 84 px this card was
        # designed at, and lets a 17-letter last name such as
        # Featherstonehaugh stay whole above the floor beside the bar.
        out_px = 76 * u
        f = t.font(out_px, t.BOLD)
        first = t.stacked_lines(inner, f, 2)[0]
        axis = self.card_axis(card, caps_top(first, f), inner.right())
        scale = self.block_scale([name], inner, out_px, card)
        return inner, out_px, axis, scale

    def _card_content(self, p: QPainter, card: QRectF, entry: Entry) -> None:
        name = self._out_name(entry)
        if self.show_bibs:
            self._last_out_plate(p, card, name, entry.bibs[0] if entry.bibs else "")
            return
        inner, out_px, axis, scale = self._card_names(card, name)
        self.name_block(p, inner, name, out_px, scale=scale, card=card, axis=axis)

    def _card_look(self, card: QRectF, entry: Entry) -> tuple[QPointF, float, str | None]:
        """The last-out card's plate, or its name without one: middle, size, and bib."""
        name = self._out_name(entry)
        if self.show_bibs:
            plate, _axis = self._out_plate(card, name)
            return plate.center(), plate.height(), entry.bibs[0] if entry.bibs else ""
        inner, out_px, axis, scale = self._card_names(card, name)
        return QPointF(axis, inner.center().y()), out_px * scale, None

    def _out_plate(self, card: QRectF, name: str) -> tuple[QRectF, float]:
        """The last-out card's plate and the axis its content centers on."""
        u = self.u
        right = card.right() - 24 * u
        unit = t.plate_width(1.0)
        if not name:
            # Bibs only: the plate alone, larger, in the middle of its card.
            top = card.center().y() - 100 * u
            ph = min(200 * u, (right - team_rows.bar_clear(card, top, u)) / unit)
            pw = t.plate_width(ph)
            top = card.center().y() - ph / 2
            axis = self.card_axis(card, top, right)
            return QRectF(axis - pw / 2, top, pw, ph), axis
        ph = min(150 * u, (right - team_rows.bar_clear(card, card.y() + 44 * u, u)) / unit)
        pw = t.plate_width(ph)
        axis = self.card_axis(card, card.y() + 44 * u, right)
        return QRectF(axis - pw / 2, card.y() + 44 * u, pw, ph), axis

    def _last_out_plate(self, p: QPainter, card: QRectF, name: str, bib: str) -> None:
        u = self.u
        plate, axis = self._out_plate(card, name)
        t.plate(p, plate, bib)
        if not name:
            return
        rect = QRectF(card.x() + 24 * u, card.y() + 220 * u, card.width() - 48 * u, 80 * u)
        f = t.font(50 * u, t.BOLD)
        f = t.scaled(f, self.names_scale([name], self.line_room(rect, f, card), 50 * u))
        shown = t.fit_name(name, self.line_room(rect, f, card), f)
        self.card_line(p, rect, shown, f, t.TEXT, card, axis)

    def _remaining(self, p: QPainter, side: QRectF, y: float, n: int) -> None:
        """How many are left, then who went before the last one out."""
        d: Elimination = self.data
        self._count(p, side, y, n)
        y += 140 * self.u
        if not d.eliminated:
            return
        self.section_label(p, side.x(), y, "Out earlier")
        for _key, rect, entry in self._earlier(side, y + 52 * self.u, d.eliminated):
            self._earlier_one(p, rect, entry)

    def _count(self, p: QPainter, side: QRectF, y: float, n: int) -> None:
        w = self._count_figure(p, side, y, n)
        self._count_words(p, side, y, n, w)

    def _count_font(self) -> QFont:
        # Below the eliminated rider in size: the news is who went, not
        # how many stay.
        return t.font(96 * self.u, t.HEAVY)

    def _count_figure(self, p: QPainter, side: QRectF, y: float, n: int) -> float:
        """The count's figure; returns its width."""
        rect = QRectF(side.x(), y, side.width(), 110 * self.u)
        return t.text(p, rect, str(n), self._count_font(), t.ACCENT)

    def _count_words(self, p: QPainter, side: QRectF, y: float, n: int, w: float) -> None:
        """The words after a figure ``w`` wide."""
        u = self.u
        t.text(
            p,
            QRectF(side.x() + w + 24 * u, y + 20 * u, side.width() - w, 80 * u),
            "riders remaining" if n != 1 else "rider remaining",
            t.font(40 * u, t.SEMI),
            t.TEXT,
        )

    def _earlier(
        self, side: QRectF, y: float, eliminated: list[Entry]
    ) -> list[tuple[tuple, QRectF, Entry]]:
        """Where each rider out before the last one stands, newest first, while the column holds them."""
        u = self.u
        out = []
        if not self.show_bibs:
            # Names, newest first, one a line, dimmed like the plates.
            lh = 50 * u
            for e in reversed(eliminated):
                if y + lh > side.bottom():
                    break
                out.append((elim_key(e), QRectF(side.x(), y, side.width(), lh), e))
                y += lh
            return out
        # The chips are small by role, not by type: their digits stay at
        # the board's minimum size. They wrap onto as many rows as the
        # column holds, so a long Elimination shows more than its last few.
        ph = 72 * u
        gap = 16 * u
        x = side.x()
        for e in reversed(eliminated):
            pw = t.plate_width(ph)
            if x + pw > side.right() and x > side.x():
                x = side.x()
                y += ph + gap
            if y + ph > side.bottom() or x + pw > side.right():
                break
            out.append((elim_key(e), QRectF(x, y, pw, ph), e))
            x += pw + gap
        return out

    def _earlier_one(self, p: QPainter, rect: QRectF, e: Entry) -> None:
        if not self.show_bibs:
            # Already at the board's minimum: a long name is initialed by
            # fit_name, never shrunk under it.
            f = t.font(t.MIN_PX * self.u, t.SEMI)
            name = e.names[0] if e.names else ""
            t.text(p, rect, t.fit_name(name, rect.width(), f), f, t.MUTED)
            return
        t.plate(p, rect, e.bibs[0] if e.bibs else "", out=True)

    # The move -----------------------------------------------------------

    def _paint_move(self, p: QPainter, grid: QRectF, side: QRectF, top: float, ms: float) -> None:
        """A frame of the move ``ms`` in: the grid closing, the side turning, the rider traveling."""
        m: ElimMove = self._move
        d: Elimination = self.data
        u = self.u
        lift = ease_out(phase(ms, 0, ELIM_LIFT_MS))
        x = phase(ms, ELIM_LIFT_MS, scorebug.REORDER_MS)
        k = ease_out(x)
        count_at = ELIM_LIFT_MS + scorebug.REORDER_MS - ELIM_COUNT_MS
        count = ease_in_out(phase(ms, count_at, ELIM_COUNT_MS))
        card = self._out_card_rect(side)
        old_shape, old, new_shape, new, to_look, plan = self._move_layout(grid, card, top)
        going = next((c for c in old if c.key == m.out), None)
        if old_shape == new_shape:
            self._close_gap(p, old, new, x, k, plan)
        else:
            # Rows to cards, or another column count or cell size: one
            # shape is never morphed into another, so the list dips from
            # the old layout to the new. A plate whose rect is the same in
            # both draws the same, so it stays.
            was = {c.key: c.rect for c in old}
            stays = {c.key for c in new if not c.band and was.get(c.key) == c.rect}
            p.save()
            for cells, opacity in zip((old, new), shape_dip(x), strict=True):
                p.setOpacity(opacity)
                for cell in cells:
                    if opacity > 0 and cell.key != m.out and cell.key not in stays:
                        self._draw_cell(p, cell)
            p.setOpacity(1.0)
            for cell in new:
                if cell.key in stays:
                    self._draw_cell(p, cell)
            p.restore()

        first = m.before.last_eliminated is None
        p.save()
        if first:
            # The race's first rider out: the label comes in with its card.
            p.setOpacity(k)
        self._out_label(p, side)
        p.restore()
        y = card.bottom() + 56 * u
        if not first:
            p.save()
            p.setOpacity(1 - k)
            self._out_card(p, card, m.before.last_eliminated, m.fresh)
            p.restore()
        # The count is gone before the card leaves its cell and back once
        # it has landed, so the card's path is clear of it wherever the
        # rider stood. With no card above it, the count stood at the
        # column's top, in the card's place.
        gone = ease_in_out(phase(ms, 0, ELIM_LIFT_MS))
        for at, n, opacity in (
            (side.y() if first else y, len(m.before.remaining), 1 - gone),
            (y, len(d.remaining), count),
        ):
            if opacity > 0:
                p.save()
                p.setOpacity(opacity)
                self._count(p, side, at, n)
                p.restore()
        y += 140 * u
        self._earlier_move(p, side, y, m.before.eliminated, d.eliminated, k)

        if going is None:
            # A rider the grid had no room for has no place to travel from.
            p.save()
            p.setOpacity(k)
            self._out_card(p, card, d.last_eliminated, self.fresh)
            p.restore()
        else:
            p.save()
            self._arriving(p, self._arrived(going.key))
            self._travel(p, going, card, d.last_eliminated, to_look, lift, k)
            p.restore()

    def _close_gap(
        self,
        p: QPainter,
        old: list[Cell],
        new: list[Cell],
        x: float,
        k: float,
        plan: ElimPlan | None,
    ) -> None:
        """The riders still in closing the gap, ``x`` of the way through the travel, one shape held.

        A rider whose new cell is in its old row, or its old column, slides
        along it; the riders of one row or column keep their order and
        their spacing as they go, so none passes over another. A rider who
        changes row or column (plates and cards fill rows, rider rows fill
        columns), or comes into view, fades out of its old cell and into
        its new one, at the times ``plan`` sets (``_plan``). With no such
        rider, every rider slides over the whole travel.
        """
        was = {c.key: c.rect for c in old}
        leaving = 1 - ease_in(phase(x, 0, ELIM_STEP))
        for cell in new:
            at = was.get(cell.key)
            if plan is None or cell.key in plan.slides:
                slide = k if plan is None else ease_out(phase(x, plan.slides[cell.key], ELIM_SLIDE))
                shifts = [((at.topLeft() - cell.rect.topLeft()) * (1 - slide), 1.0)]
            else:
                shifts = [(QPointF(), ease_out(phase(x, plan.ins[cell.key], ELIM_STEP)))]
                if at is not None:
                    shifts.append((at.topLeft() - cell.rect.topLeft(), leaving))
            for shift, opacity in shifts:
                if opacity <= 0:
                    continue
                p.save()
                p.setOpacity(opacity)
                p.translate(shift)
                self._draw_cell(p, cell)
                p.restore()

    def _move_layout(self, grid: QRectF, card: QRectF, top: float) -> tuple:
        """Both lists' cells and shapes and the red card's look, worked out once a move."""
        m: ElimMove = self._move
        d: Elimination = self.data
        if m.layout is None:
            old_shape, old = self._cells(m.before.remaining, grid, top)
            new_shape, new = self._cells(d.remaining, grid, top)
            plan = self._plan(old, new) if old_shape == new_shape else None
            m.layout = (
                old_shape,
                old,
                new_shape,
                new,
                self._card_look(card, d.last_eliminated),
                plan,
            )
            if m.turn is not None:
                rows = self._cell_rows(old)
                # Rows past ELIM_TURN_ROWS come in closer together, so the
                # last starts when the span's last would on every canvas.
                spread = min(1.0, (m.turn.rows - 1) / max(1, max(rows, default=0)))
                m.turn_rows = {c.key: row * spread for c, row in zip(old, rows, strict=True)}
        return m.layout

    @staticmethod
    def _plan(old: list[Cell], new: list[Cell]) -> ElimPlan | None:
        """When each rider still in moves, for a move whose shape holds and where a rider wraps.

        The riders fading out start at once. Each row or column of riders
        sliding along it starts at the first moment its slide meets no
        rider still fading out, and each rider fading in starts at the
        first moment its new cell is clear of every slide and every rider
        fading out for the rest of the travel; never before its own drawing in its old cell is under
        FAINT, so no rider shows twice. Worked out at the travel's
        ELIM_SAMPLES, once a move.
        """
        was = {c.key: c.rect for c in old}

        def in_line(cell: Cell) -> bool:
            at = was.get(cell.key)
            if at is None:
                return False
            return math.isclose(at.y(), cell.rect.y()) or math.isclose(at.x(), cell.rect.x())

        sliding = [c for c in new if in_line(c)]
        fading = [c for c in new if not in_line(c)]
        if not fading:
            return None
        xs = [i / ELIM_SAMPLES for i in range(ELIM_SAMPLES + 1)]
        # A slide nears a rider fading out until the fade ends, so its
        # last moment is where the two come closest.
        fading_xs = [x for x in xs if x < ELIM_STEP] + [math.nextafter(ELIM_STEP, 0)]
        leavers = [(c.key, was[c.key]) for c in fading if c.key in was]

        def slid(cell: Cell, start: float, x: float) -> QRectF:
            shift = was[cell.key].topLeft() - cell.rect.topLeft()
            return cell.rect.translated(shift * (1 - ease_out(phase(x, start, ELIM_SLIDE))))

        # A line keeps its riders' spacing, so it starts as one.
        lines: dict[tuple, list[Cell]] = {}
        for c in sliding:
            along_row = math.isclose(was[c.key].y(), c.rect.y())
            lines.setdefault((along_row, c.rect.y() if along_row else c.rect.x()), []).append(c)
        slides: dict[tuple, float] = {}
        for cells in lines.values():

            def clear(start: float, cells=cells) -> bool:
                return all(
                    clear_of(slid(c, start, x), r)
                    for x in fading_xs
                    for c in cells
                    for _key, r in leavers
                )

            lo, hi = 0.0, ELIM_STEP
            if clear(lo):
                hi = lo
            for _ in range(12):
                mid = (lo + hi) / 2
                lo, hi = (lo, mid) if clear(mid) else (mid, hi)
            slides.update(dict.fromkeys((c.key for c in cells), hi))

        def blocked(cell: Cell, x: float) -> bool:
            others = [slid(c, slides[c.key], x) for c in sliding]
            if x < ELIM_STEP:
                others += [r for key, r in leavers if key != cell.key]
            return any(not clear_of(cell.rect, r) for r in others)

        # The rider's drawing in its old cell falls under FAINT as its
        # drawing in its new one rises over it, at the earliest.
        c = (1 - FAINT) ** (1 / 3)
        least = ELIM_STEP * (2 * c - 1)
        step = 1 / ELIM_SAMPLES
        ins = {}
        for cell in fading:
            last = max((x for x in xs if blocked(cell, x)), default=-step)
            first = least if cell.key in was else 0.0
            ins[cell.key] = min(max(first, last + step), 1 - ELIM_STEP)
        return ElimPlan(slides, ins)

    def _paint_turn(self, p: QPainter, grid: QRectF, side: QRectF, top: float) -> None:
        """A frame of the turn from the start list, before the move starts.

        The start list clears top to bottom (``clear_picture``); the
        riders still in, the first one out among them, then come in on
        the cleared board a row of the page at a time, as a table's rows
        do (``turn_arriving``). The heading and the count of the whole
        field come with the first row, and nothing stands in the red
        card's place until the move brings it.
        """
        m: ElimMove = self._move
        turn = m.turn
        now = self.clock.now()
        self.clear_picture(p, turn, scorebug.intro_clear(now - turn.start))
        row_ms = turn.row_ms(now)
        _shape, cells = self._move_layout(grid, self._out_card_rect(side), top)[:2]
        k = scorebug.intro_row(row_ms, 0)
        if k > 0:
            self.turn_arriving(p, k)
            self.section_label(p, grid.x(), grid.y(), "Still racing")
            self._count(p, side, side.y(), len(m.before.remaining))
            p.restore()
        for cell in cells:
            self._draw_cell(p, cell)

    def _earlier_move(
        self,
        p: QPainter,
        side: QRectF,
        y: float,
        before: list[Entry],
        after: list[Entry],
        k: float,
    ) -> None:
        """The riders out earlier, moved over one place as the card going away joins them."""
        if not after:
            return
        p.save()
        if not before:
            p.setOpacity(k)
        self.section_label(p, side.x(), y, "Out earlier")
        p.restore()
        y += 52 * self.u
        was = {key: rect for key, rect, _e in self._earlier(side, y, before)}
        now = self._earlier(side, y, after)
        for key, rect, e in now:
            p.save()
            at = was.get(key)
            if at is None:
                # In once the plates beside it have made its room.
                p.setOpacity(ease_in_out(phase(k, 0.5, 0.5)))
            else:
                p.translate((at.topLeft() - rect.topLeft()) * (1 - k))
            self._earlier_one(p, rect, e)
            p.restore()
        stays = {key for key, _r, _e in now}
        for key, rect, e in self._earlier(side, y, before):
            if key not in stays:
                # Pushed past the column's foot: it fades where it stood.
                p.save()
                p.setOpacity(1 - k)
                self._earlier_one(p, rect, e)
                p.restore()

    def _travel(
        self,
        p: QPainter,
        cell: Cell,
        card: QRectF,
        entry: Entry,
        look: tuple[QPointF, float, str | None],
        lift: float,
        k: float,
    ) -> None:
        """The rider put out: lifting in place, then carried to the red card.

        The traveling card is drawn at a rect between the cell and the red
        card. Its plate, or its name without one, grows from the cell's
        size to the card's; the cell's drawing and the card's are each
        scaled about it, crossfading over the travel's middle.
        """
        u = self.u
        # Every opacity here is within the painter's own, so a rider still
        # coming in on the turn travels at that strength.
        base = p.opacity()
        air = ELIM_PLATE_AIR * u
        start = cell.rect if cell.band else cell.rect.adjusted(-air, -air, air, air)
        if k <= 0:
            # Under the content, as on the red card, so the plate stays white.
            if cell.band:
                team_rows.paint_band(p, cell.rect, None, u)
            p.save()
            p.setOpacity(base * lift)
            self._wash(p, start)
            p.restore()
            cell.content(p)
            return
        rect = lerp_rect(start, card, k)
        p.save()
        if not cell.band:
            p.setOpacity(base * k)
        team_rows.paint_band(p, rect, None, u)
        p.setOpacity(base * k)
        team_rows.paint_band(
            p,
            rect,
            t.OUT.name(),
            u,
            slant=t.SLANT * k,
            texture=self.texture,
            dpr=self.devicePixelRatioF(),
        )
        p.setOpacity(base * (1.0 if self.fresh else 1 - k))
        self._wash(p, rect)
        p.restore()

        to, to_size, to_bib = look
        anchor = cell.anchor + (to - cell.anchor) * k
        size = cell.size + (to_size - cell.size) * k
        fade = ease_in_out(phase(k, ELIM_FADE_FROM, ELIM_FADE_SPAN))
        p.save()
        p.setClipPath(team_rows.band_shape(rect, u))
        drawings = (
            (cell.content, cell.anchor, cell.size, 1 - fade),
            (partial(self._card_content, card=card, entry=entry), to, to_size, fade),
        )
        for draw, at, at_size, opacity in drawings:
            if opacity <= 0 or at_size <= 0:
                continue
            p.save()
            p.setOpacity(base * opacity)
            p.translate(anchor)
            p.scale(size / at_size, size / at_size)
            p.translate(-at.x(), -at.y())
            draw(p)
            p.restore()
        if cell.bib is not None and to_bib is not None:
            # The plate is the rider to the stands: drawn once, whole, at
            # its size between the two, over both drawings.
            pw = t.plate_width(size)
            t.plate(p, QRectF(anchor.x() - pw / 2, anchor.y() - size / 2, pw, size), cell.bib)
        p.restore()


# The most rows a page shows. Sixteen is the most riders a 166 m track
# may start (USAC 2B7), so a full field at the venue is one page the
# stands can read whole, its names at the design's floor (section 10). A
# longer table, from a bigger track, turns its pages every few seconds
# rather than shrinking its names, and its pages share the rows evenly, so
# 24 riders show as 12 and 12, not 16 and a lonely 8.
PAGE_ROWS = 16
# A madison row carries two riders, so a page holds half as many. USAC
# 2B7 allows twelve teams on a 166.66 m track; twelve rows would set the
# surnames under MIN_PX, so a full field shows as two pages of six.
TEAM_PAGE_ROWS = 8
# Team rows share the page's height whatever the field, so two teams read
# from the track as large as the page allows; a lone team takes half the
# page rather than one row the whole height.
TEAM_FILL_LEAST = 2
# A team row's total, its largest type, as a share of the row: with the
# team's block, the thing the row is for, so a rider finds the team's
# color at the left and lands on its total at the right in one glance.
TEAM_FIGURE_SHARE = 0.84
# The place beside the total's size: Black weight like the total, a step
# under it, so the total stays the figure the eye finds first.
TEAM_PLACE_SCALE = 0.85
# The widest the place column grows, as a share of the page's width.
TEAM_PLACE_SHARE = 0.14
# The laps and the penalty grow with the row, under the total.
TEAM_LAPS_SHARE = 0.44
# The laps and the penalty stop growing here, as the surnames do: a lone
# team's or a pair's tall row would otherwise give their columns the width
# the surnames need, and the total is the figure the riders read.
TEAM_LAPS_MOST = 72
# The total's column, at its widest sample, takes at most this share of
# the page: the total is sized from the row's height and this alone, so a
# small field's totals stay large whatever the riders are called, and the
# surnames take what the block and the figures leave.
TEAM_TOTAL_SHARE = 0.2
# The riders' surnames, side by side on the row, as a share of its height.
# They stop growing at the start list's largest surname
# (``team_rows.START_SURNAME_MOST``), and are set at the size where every
# surname of LONG_SURNAME characters or fewer fits its half of the row; a
# longer one shrinks alone, to the floor, and is cut only past it, so one
# long surname never sets the rest of the table small.
TEAM_SURNAME_SHARE = 0.48
LONG_SURNAME = 12
# With Bibs and Names, a rider's plate before the surname, this many times
# the surname's size: its digits a little under the surname's capitals.
TEAM_PLATE_OVER_SURNAME = 1.1
# A row stacks its two riders, one a line across the whole names area,
# where that sets the surnames this many times larger than side by side:
# a small field's tall rows, whose halves would leave the surnames small
# beside the figures. The two lines take at most TEAM_STACK_HEIGHT of the
# row, and a plate at most TEAM_STACK_PLATE of a line's pitch, so the two
# plates never touch.
TEAM_STACK_GAIN = 1.2
TEAM_STACK_HEIGHT = 0.8
TEAM_STACK_PLATE = 0.9
# Whether a clocked Madison table turns between its names view and its
# color view (``rotation``), its pages turning with that cycle. Off, the
# table rests on the names view and turns its pages on the board's pager,
# as a rider table does: each row's block carries the team at every
# moment, so the color view shows nothing the block does not.
MADISON_ROTATES = False
# The team's name in the color view, as a share of the row's height.
TEAM_LABEL_SHARE = 0.52
# The color view's solid color stops this far short of the first figure
# column, so the figures keep the dark row around them in both views.
COLOR_ZONE_GAP = 60
# The total's right edge is set in this far from the row's right end.
TEAM_FIGURE_PAD = 24
# Row height to type in a rider table: the name is this share of the row,
# so sixteen rows set it at MIN_PX and fewer rows set it larger.
STANDINGS_NAME_SHARE = 0.69
# The rider row at which the table's type and columns reach their base
# sizes; nine riders or more fill a 1080p page at it or less. A smaller
# field's taller rows scale the type and the columns together, so the
# figures keep their columns.
RIDER_ROW_FULL = 96
# Rider rows share the page down to this many rows' worth. A smaller field
# takes rows that tall at most: its riders' names, not the page, then limit
# how far the type grows, as the wider figure columns leave a name less
# room, and a name that holds the type back shortens the rows with it.
RIDER_FILL_LEAST = 5
# A rider table's heading row and the air under it, and the share of a row
# its entry leaves clear at the top and the bottom each.
RIDER_HEAD_H = 44
RIDER_HEAD_GAP = 8
RIDER_INSET = 0.05
# The rider table's total and its other figures at the figure unit. They
# fill their columns' width (TOTAL is 170 units over a 20-unit inset,
# the others 150 over a 24-unit pad), so a small field's larger rows set
# them as large as the columns hold without taking room from the names.
RIDER_TOTAL = 72
RIDER_FIGURE = 56


# The header words of a race the officials have decided.
DECIDED = ("Provisional", "Final")
# The share of the PENALTY column's opening or closing its heading fades
# over: the last part of the opening, once the column stands open, and the
# first part of the closing, before the column starts to shut.
PENALTY_HEAD_SHARE = 0.4


class RiderColumns(NamedTuple):
    """The rider table's columns at one figure unit: each column's left edge and width."""

    rank_w: float
    name_x: float
    name_w: float
    sprints_x: float
    sprints_w: float
    laps_x: float
    laps_w: float
    penalty_x: float
    penalty_w: float
    total_x: float
    total_w: float


def rider_columns(area: QRectF, g: float, gutter: float, penalized: bool) -> RiderColumns:
    """The rider table's columns at figure unit ``g``, laid out from the right.

    The total keeps the page's right edge, row to row and page to page. Every figure
    column is right-aligned, heading and figures to one padded edge, as
    TOTAL is: a heading wider than its figures ("SPRINT PTS" is 236u in
    the label face over 93u of figures; "PENALTY" 184u over "−20" at
    93u) then runs left over the heading row's empty middle instead of
    into the next column, and the columns stay as narrow as their
    figures. "LAPS" is 104u over "+1" at 62u; "TOTAL" 129u over a
    three-digit total at 116u; a rank 62u. The rest is the names'. A
    PENALTY column opens between LAPS and TOTAL only while a row on the
    board carries one, so the names keep the room on every other night.
    """
    total_w, laps_w, sprints_w, rank_w = 170 * g, 150 * g, 150 * g, 80 * g
    # Wide enough for its heading to clear LAPS's by a gutter.
    penalty_w = 210 * g if penalized else 0
    total_x = area.right() - total_w
    penalty_x = total_x - penalty_w
    laps_x = penalty_x - laps_w
    sprints_x = laps_x - sprints_w
    name_x = area.x() + rank_w
    return RiderColumns(
        rank_w,
        name_x,
        sprints_x - name_x - gutter,
        sprints_x,
        sprints_w,
        laps_x,
        laps_w,
        penalty_x,
        penalty_w,
        total_x,
        total_w,
    )


def page_rows(count: int, most: int = PAGE_ROWS) -> int:
    """Rows on each page of a ``count``-row table, the pages balanced."""
    pages = max(1, -(-count // most))
    return max(1, -(-count // pages))


# The strip under a paged list that its page dots take.
PAGE_DOTS_H = 32


def page_dots(p: QPainter, area: QRectF, pages: int, page: int, u: float) -> None:
    """Page dots at the bottom right of ``area``, the page in view lit.

    Dots, not a "1-8 of 16" footer: they say there is more without asking
    anyone to read a line of small print.
    """
    dot, gap = 16 * u, 14 * u
    x = area.right() - pages * dot - (pages - 1) * gap - 20 * u
    y = area.bottom() - dot - 6 * u
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(pages):
        p.setBrush(t.TEXT if i == page else t.RULE)
        p.drawEllipse(QRectF(x + i * (dot + gap), y, dot, dot))


class TeamTable(NamedTuple):
    """A Madison table's layout, worked out once per payload and board size.

    A frame only reads it, so the motion never measures text.
    ``labels`` holds each row's color-view team name and its font, in the
    payload's row order; ``riders`` each row's two surnames as shown and
    their fonts, by the row's key. ``block_foot`` is the team block's
    width at its foot and ``block_f`` the one font of its names;
    ``plate_h`` is a Bibs Only plate's height and ``names_plate_h`` a
    plate's before a surname with Bibs and Names. ``ordinal_w`` is the
    widest place as an ordinal, the same at every look.
    """

    rows_top: float
    rh: float
    gap: float
    row_x: float
    rank_w: float
    place_f: QFont
    total_f: QFont
    num: QFont
    total_r: float
    total_col: float
    pen_r: float
    pen_col: float
    laps_r: float
    laps_col: float
    penalized: bool
    zone_r: float
    names_x: float
    half: float
    surname_f: QFont
    plate_h: float
    labels: list[tuple[str, QFont]]
    block_foot: float
    block_f: QFont
    riders: dict[Key, list[tuple[str, QFont]]]
    names_plate_h: float
    stacked: bool
    ordinal_w: float


# A score chip: its type and its padding as shares of the total's type,
# and its height as a share of the row, so it covers the total it replaces.
CHIP_TYPE = 0.82
CHIP_PAD = 0.5
CHIP_HEIGHT = 0.78
# It drops from this many times its size, slanted at the board's slant
# (``theme.SLANT``), so it lands as a stamp cut like the rows it lands on.
CHIP_START = 2.4
# It fades in over its first moments, so its large start reads as a drop
# and not as a flash over the row above.
CHIP_IN_MS = 90
CHIP_RADIUS = 14
# The ring that grows out of the chip as it lands: its starting alpha,
# its growth over the chip's size, and its line.
RING_ALPHA = 0.6
RING_GROWTH = 0.6
RING_LINE = 6
# The sheen's alpha at its middle as it crosses the chip.
SHEEN_ALPHA = 150
# How far, in rows, the old total is knocked down, the chip lifts away,
# and the new total rises from.
OLD_DROP = 0.35
CHIP_LIFT = 1 / 3
NEW_RISE = 0.8
# The opacity under which a chip or a figure no longer reads: a chip on
# its way out is under it before it reaches the row above, and a figure
# changing in place never shows its old and new values both above it.
FAINT = 0.15
# How long the chip takes to leave from SWAP_AT_MS. Its fade eases out,
# so it is under FAINT about halfway, before the new total rising under
# it reads, while its lift runs evenly, so it is still short of the row
# above's total and chip when it gets there.
CHIP_OUT_MS = 140
# How long a total its chip hid takes to come back in, on an ease-out,
# when a quiet change stops the play and takes the chip away at once: a
# total back at full strength in one frame would read as a cut.
UNVEIL_MS = 150


def score_chip(
    p: QPainter,
    rect: QRectF,
    s: str,
    f: QFont,
    fill: QColor,
    ink: QColor,
    ms: float,
    rh: float,
    u: float,
) -> None:
    """A score change's chip at rest in ``rect``, ``ms`` into its team's step.

    It drops from CHIP_START times its size with an overshoot, a ring in
    its color grows out of it and a sheen crosses it as it lands, and from
    ``SWAP_AT_MS`` it lifts away and fades over CHIP_OUT_MS. Only the
    painter's transform and opacity move; the chip's size is set once.
    """
    gone = phase(ms, scorebug.SWAP_AT_MS, CHIP_OUT_MS)
    if gone >= 1:
        return
    scale = CHIP_START - (CHIP_START - 1) * ease_back(phase(ms, 0, scorebug.SLAM_MS))
    c = rect.center()
    w, h = rect.width(), rect.height()
    radius = CHIP_RADIUS * u
    p.save()
    p.setOpacity(p.opacity() * phase(ms, 0, CHIP_IN_MS) * (1 - ease_out(gone)))
    p.translate(c.x(), c.y() - gone * CHIP_LIFT * rh)
    p.scale(scale, scale)
    # Qt's shear moves x by its factor times y, and y runs down the
    # board, so the negative factor leans the top to the right.
    p.shear(-t.SLANT, 0)
    p.translate(-c.x(), -c.y())
    if scorebug.RING_AT_MS < ms < scorebug.RING_AT_MS + scorebug.RING_MS:
        k = ease_out(phase(ms, scorebug.RING_AT_MS, scorebug.RING_MS))
        ring = QColor(fill)
        ring.setAlphaF(RING_ALPHA * (1 - k))
        g = 1 + RING_GROWTH * k
        p.setPen(QPen(ring, RING_LINE * u))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(
            QRectF(c.x() - w * g / 2, c.y() - h * g / 2, w * g, h * g), radius * g, radius * g
        )
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(fill)
    p.drawRoundedRect(rect, radius, radius)
    sheen = phase(ms, scorebug.SLAM_MS, scorebug.SHEEN_MS)
    if 0 < sheen < 1:
        x = rect.left() - w * 0.4 + w * 1.8 * sheen
        light = QLinearGradient(x - w * 0.2, 0, x + w * 0.2, 0)
        light.setColorAt(0, QColor(255, 255, 255, 0))
        light.setColorAt(0.5, QColor(255, 255, 255, SHEEN_ALPHA))
        light.setColorAt(1, QColor(255, 255, 255, 0))
        p.setBrush(QBrush(light))
        p.drawRoundedRect(rect, radius, radius)
    t.text(p, rect, s, f, ink, CENTER)
    p.restore()


class Scene(NamedTuple):
    """What a play's frames draw beside its steps.

    ``end`` is the payload the play ends on: a play waiting in the queue
    was built against the one before it, so a frame reads its rows, not
    the newest payload's. ``places`` (each row's rank), ``penalties`` and
    ``sprints`` (a rider's SPRINT PTS) are each row's as the table stood
    before the play, ``leaders`` the rows ranked first then, and ``page``
    the page it plays on. ``penalized`` says whether a PENALTY column
    stood before the play and stands after it. ``start`` is the table the
    play starts from, so a quiet change that stops it can work out what
    the stands were looking at (``_on_screen``). ``pen_from`` is how far
    a quiet move's PENALTY column stood open when it began, when that is
    not as ``penalized`` says: the column of a play it stopped partway.
    ``unveil`` is the strength each total stood at under a chip the
    quiet move took away, by the row's key; it comes back in from there.
    """

    end: Standings
    places: dict[Key, int]
    penalties: dict[Key, int]
    sprints: dict[Key, int]
    leaders: frozenset[Key]
    page: int
    penalized: tuple[bool, bool] = (False, False)
    start: Standings | PreRace | None = None
    pen_from: float | None = None
    unveil: dict[Key, float] | None = None


def place_ink(place: str, leader: bool = True) -> QColor:
    """The leader's place in the accent, as on the podium page; the rest in full ink.

    ``leader`` is off for a "1" that leads nothing.
    """
    return t.ACCENT if leader and place in ("1", "1st") else t.TEXT


def ink_between(a: QColor, b: QColor, k: float) -> QColor:
    """The ink ``k`` of the way from ``a`` to ``b``."""
    return QColor(
        round(a.red() + (b.red() - a.red()) * k),
        round(a.green() + (b.green() - a.green()) * k),
        round(a.blue() + (b.blue() - a.blue()) * k),
    )


def between_layouts(a, b, k: float):
    """Table layout ``a`` ``k`` of the way to ``b``: each length between the two.

    A flag stands where either layout sets it, so a figure in a column
    that opens or closes draws through the glide and fades as its play
    says. Fonts and the rest are ``b``'s; the two looks of a table share
    them. At either end it is that layout itself, so a glide rests on
    exactly the board a fresh feed draws.
    """
    if k <= 0:
        return a
    if k >= 1:
        return b
    out = []
    for x, y in zip(a, b, strict=True):
        if isinstance(x, bool):
            out.append(x or y)
        elif isinstance(x, (int, float)):
            out.append(x + (y - x) * k)
        elif isinstance(x, tuple) and hasattr(x, "_fields"):
            out.append(between_layouts(x, y, k))
        else:
            out.append(y)
    return type(b)(*out)


def dip(k: float) -> tuple[float, float]:
    """The old and the new figure's opacities ``k`` of the way through a change in place.

    Laid over each other, a "9" turning to "10" reads "90", so the old
    figure is gone before the new one comes: it fades out over the first
    half on an ease-in and the new one fades in over the second on an
    ease-out. The cell is faint only briefly around the middle, and the
    two are never above FAINT at once.
    """
    return 1 - ease_in(phase(k, 0, 0.5)), ease_out(phase(k, 0.5, 0.5))


def shares(old, new, k: float) -> tuple[tuple[object, float], ...]:
    """Each value a cell shows ``k`` of the way from ``old`` to ``new``, with its opacity.

    A value that does not change stands at full strength. A figure
    coming from blank, or going to it, has nothing to misread against,
    so it fades in or out over the whole time; a change from one figure
    to another dips (``dip``).
    """
    if old == new:
        return ((new, 1.0),)
    if old in (0, None, ""):
        return ((new, k),)
    if new in (0, None, ""):
        return ((old, 1 - k),)
    gone, come = dip(k)
    return ((old, gone), (new, come))


def fade_figures(p: QPainter, k: float, pairs, figures) -> None:
    """A row's figures ``k`` of the way from each pair's old value to its new one.

    ``pairs`` are (old, new) in ``figures``' argument order, and
    ``figures`` draws a row's figures, leaving out a 0 or None. Each
    figure is drawn alone, as ``shares`` says; one that does not change
    is drawn once, at full strength, so it never dims through the change.
    """
    blank = [None if isinstance(new, str) else 0 for _old, new in pairs]
    for i, (old, new) in enumerate(pairs):
        for value, share in shares(old, new, k):
            if share <= 0:
                continue
            p.save()
            p.setOpacity(p.opacity() * share)
            figures(*blank[:i], value, *blank[i + 1 :])
            p.restore()


def row_key(row: StandingRow) -> Key:
    return tuple(row.entry.bibs)


def sprint_points(row: StandingRow) -> int:
    """A rider's sprint points so far, the figure under SPRINT PTS."""
    return sum(v for v in row.sprints if v)


class RiderTable(NamedTuple):
    """A rider table's layout, worked out once per payload and board size.

    A frame of a score change only reads it, so the motion never
    measures text. ``name_rect`` is the first row's name area and
    ``scale`` the names' shared fit. ``pen_k`` is the PENALTY heading's
    strength, 0 to 1, as its column glides (``rider_table``).
    """

    head_h: float
    rows_top: float
    rh: float
    band_h: float
    cols: RiderColumns
    name_rect: QRectF
    name_size: float
    scale: float
    place_f: QFont
    total_f: QFont
    num: QFont
    pad: float
    penalized: bool
    pen_k: float = 1.0


class TurnRow(NamedTuple):
    """A table row as the turn from the start list shows it, and the figures in view.

    ``place`` is 0 on the zero table, which shows no places.
    """

    row: StandingRow
    place: int
    laps: int
    penalty: int
    total: str
    sprints: int
    leader: bool


class Orders(NamedTuple):
    """The whole table's order before and after a change, and the page a play reads it on.

    ``lo`` is the index of the page's first row and ``rows`` the rows a page holds.
    """

    before: list[Key]
    after: list[Key]
    lo: int
    rows: int

    @property
    def shown_before(self) -> list[Key]:
        return self.before[self.lo : self.lo + self.rows]

    @property
    def shown_after(self) -> list[Key]:
        return self.after[self.lo : self.lo + self.rows]


def reorder_progress(play: Play, frame: Frame) -> float:
    """How far the rows have slid to their new order, 0 to 1; 0 for a play that keeps its order."""
    for k in play.before:
        i, j = play.slot_before(k), play.slot_after(k)
        if j != i:
            return (frame.rows[k] - i) / (j - i)
    return 0.0


def place_progress(play: Play, frame: Frame) -> float:
    """How far a play's places have turned from the old ones to the new, 0 to 1.

    They turn as the rows slide. A play that keeps its order (the first
    score, whose table comes in already in its new order) has no slide,
    so its places turn as its last total rises in and stand when it lands.
    """
    if play.reorders:
        return reorder_progress(play, frame)
    last = play.steps[-1]
    ms = frame.chips.get(last.key)
    if ms is None:
        return 1.0 if frame.totals.get(last.key) == last.new else 0.0
    return ease_out(phase(ms, scorebug.SWAP_AT_MS, scorebug.SWAP_MS))


def paint_order(play: Play) -> list[Key]:
    """``play``'s rows in the order they are painted, each whole over the ones before.

    Rows that stay first, then the rows falling, the largest fall first,
    then the rows rising, the largest rise last. Two rows crossing never
    show one's names through the other's, and the row the eye follows up
    the table passes over every row it crosses.
    """

    def rank(key: Key) -> tuple[int, int]:
        was = play.slot_before(key)
        move = (play.slot_after(key) if key in play.after else was) - was
        return (0 if move == 0 else 1 if move > 0 else 2), -move

    return sorted(play.before, key=rank)


def row_stripe(play: Play, key: Key, at: float) -> float:
    """The tone of ``key``'s band at slot ``at``: 0 for ROW, 1 for ROW_STRIPE.

    The stripe belongs to the slot on the page, odd slots light, so a
    row that lands takes its new slot's tone. A sliding row's tone moves
    from its old slot's to its new one's as far as it has slid, so
    neither end of the slide flashes. A slot above the page keeps the
    alternation, so a row coming over the top reads as the page's next.
    """
    i, j = play.slot_before(key), play.slot_after(key)
    if i == j:
        return i % 2
    k = min(1.0, max(0.0, (at - i) / (j - i)))
    return i % 2 + (j % 2 - i % 2) * k


class StandingsPage(Page):
    """Points race, madison and tempo standings: place, who, sprint points, laps, total.

    No per-sprint columns: riders read the board at speed for their
    place, their total and their laps, and on a TV the columns squeeze a
    long name and make the table too busy to parse. One SPRINT PTS
    column carries the sprint points so far and LAPS the laps alone
    ("+1"): a bare number under SPRINTS reads as a count of sprints, and
    "+1 (+20)" mixes laps with points. The Madison page drops SPRINT PTS
    and opens each team's row with its block of color and name, then its
    riders' surnames; with MADISON_ROTATES it also turns to a color view
    on a timer (``team_table``). With a clock, each score change plays
    on its rider's or team's TOTAL as a chip, then the rows reorder
    (``team_play``, ``rider_play``), and a change with no new scoring
    moves quietly, its figures crossfading as the rows slide
    (``_quiet_for``); the operator table and the results sheet keep
    every sprint. More than
    PAGE_ROWS rows (TEAM_PAGE_ROWS for teams) are shown a page at a time;
    ``advance`` turns the page, and a rotating Madison table turns its own
    pages with its rotation. A decided Points Race or Tempo Race turns from
    its table to its result (``Standings.result``) once its plays end, and
    back when it is no longer decided (``_result_from``, ``_leave_result``).
    """

    page = 0
    # Whether the last payload's scoring turned the table to another page,
    # so the board's pager starts its count over from the turn.
    turned_for_score = False

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # The Madison table's layout and what it was worked out for, so a
        # frame of the rotation measures nothing; the rider table's, so a
        # frame of a score change measures nothing.
        self._layout: tuple[tuple, TeamTable] | None = None
        self._rider_layout: tuple[tuple, RiderTable] | None = None
        # Each table's layouts at the looks its columns glide between (the
        # places as numbers or ordinals, the PENALTY column closed or open),
        # worked out once per payload and board size and kept by look; the
        # layouts above are the ones the last frame drew between them.
        self._team_looks: tuple[tuple, dict] | None = None
        self._rider_looks: tuple[tuple, dict] | None = None
        # The clock's time when the rotation last started: a new race
        # starts it over on the names view, and a sprint's new header
        # leaves it running, so the look in view never jumps.
        self._rotation_from = 0.0
        # Frames run only while a change between views moves; between
        # changes one timer waits for the next, so the board idles.
        self._ticker = Ticker(self, self._busy)
        # Precise, since a coarse timer may fire a few percent of its 10 s
        # late, and a change's first frame would land partway through it.
        self._wake = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self._wake.timeout.connect(self._wake_up)
        # The table's score changes, one play a scoring entry, and
        # what each play's frames draw beside its steps (``Scene``), by the
        # play's id.
        self._queue = ScoreQueue()
        self._scenes: dict[int, Scene] = {}
        # Milliseconds into the rotation when the playing sequence began:
        # the rotation holds that look until the queue is empty. None while
        # nothing plays.
        self._held: float | None = None
        # The turn from the start list until its plays join the queue, else None.
        self._turn: Turn | None = None
        # The turn whose plays the queue has taken while its rows may still
        # be coming in, and each row's slot in it by key: every row of a
        # play is drawn as far in as its row of the turn is (``_row_in``).
        self._coming: Turn | None = None
        self._coming_slots: dict[Key, int] = {}
        # How far the Madison's places read as ordinals, 0 for "1" and 1 for
        # "1st": a decided race words its places another way, in a wider
        # column. The place column holds its look while anything plays,
        # since turning it under a chip would move every row, then glides
        # (``_wording``): from ``_worded_from`` to ``_worded_to`` from
        # ``_worded_at``, or at rest on ``_worded_to`` while that is None.
        # ``_worded_from`` is None until the page has a table to word.
        self._worded_from: float | None = None
        self._worded_to = 0.0
        self._worded_at: float | None = None
        # The wording the newest payload asks for, and when it first asked.
        self._wording_wanted = 0.0
        self._wording_asked = 0.0
        # When the turn from the start list last ended with nothing to play
        # behind it, so a glide waiting on it starts from that moment.
        self._turn_ended = -math.inf
        # What the frame in paint draws: how far the places read as
        # ordinals, how far their suffixes have come in (``suffixed``), and
        # how far the PENALTY column has opened, 0 to 1.
        self._worded = 0.0
        self._suffix = 0.0
        self._pen_open = 0.0
        # A decided rider table's result (``Standings.result``), drawn by a
        # result page of its own that is never shown, so it is the page a
        # race placed at the line shows (``_paint_result``).
        self._result = FinishPage(self)
        self._result.hide()
        # When the board turns from the table to the result: None while
        # the table stands or its plays run, -inf for a result shown at
        # once. Worked out from when the plays ended (``_result_from``).
        self._result_start: float | None = None
        # When the result was first asked for with the table in view; None
        # when no turn waits.
        self._result_asked: float | None = None
        # The turn to the result: its start and the lines it brings in. It
        # clears the table live (``_table_at``), so it holds no picture.
        self._result_turn: Turn | None = None

    def now(self) -> float:
        return self.clock.now() if self.clock is not None else 0.0

    def set_data(self, data, prev=None) -> None:
        # The place column's look is brought up to this moment on the table
        # it showed, then asked for the new one's, so a board that paints
        # late glides when one that paints at once does.
        now = self.now()
        self._wording(now)
        try:
            self._take(data, prev, now)
        finally:
            self._wording(now)

    def _take(self, data, prev, now: float) -> None:
        """Take ``data``: the table's plays as they stand, and the turn to or from the result.

        A result in view stays up as the race stays decided, a status or
        a correction redrawn in place, so the table under it plays
        nothing. A race leaving the decided state with the result in view
        turns back to the table (``_leave_result``).
        """
        self._settle(now)
        self.turned_for_score = False
        fresh = prev is None or self.data is None or self.data.header.race_id != data.header.race_id
        if not fresh and self.clock is not None and self._result_in_view(now):
            if data.result is not None:
                self.stop_motion()
                super().set_data(data, prev)
                if self._result_turn is not None:
                    self._result_turn.rows = self._result_page().turn_rows(self.margin_rect())
            else:
                self._leave_result(data, prev, now)
            return
        self._take_table(data, prev, now)
        if data.result is None:
            self._result_start = self._result_asked = None
        elif fresh or self.clock is None or (self.outgoing is not None and not self.scoring_now()):
            # Another race, a board with no clock, or a page turned to with
            # nothing to play: there is no table in view to turn from.
            self._result_start, self._result_asked = -math.inf, None
        else:
            if self._result_asked is None:
                self._result_asked = now
            if self.scoring_now():
                # The turn waits on the plays now running, whenever they end.
                self._result_start = None
            self._ticker.poke()

    def _leave_result(self, data: Standings, prev, now: float) -> None:
        """Turn from the result in view back to the table, as the race is no longer decided.

        The page as it stands clears top to bottom and the table comes in
        at rest a row at a time, by the turn the start list turns by
        (``Turn``, ``rider_turn``); the stands never see the table that
        stood before the result.
        """
        picture = self.grab()
        self.stop_motion()
        super().set_data(data, prev)
        self._result_start = self._result_asked = None
        self._result_turn = None
        page, per_page = self.shown_page(), self.per_page()
        rows = len(data.rows[page * per_page : (page + 1) * per_page])
        self._held = self.since()
        self._turn = Turn(start=now, picture=picture, rows=rows, page=page)
        self._ticker.poke()

    def _take_table(self, data, prev, now: float) -> None:
        shown = self.shown_page() if self.data is not None else None
        if self.data is None or getattr(self.data, "header", None) != getattr(data, "header", None):
            # A change of status alone leaves the same table up, so the
            # page in view stays: its riders or teams are still reading it.
            if not self._redraw(data, self.data):
                self.page = 0
        fresh = prev is None or self.data is None or self.data.header.race_id != data.header.race_id
        if fresh:
            self.stop_motion()
            self._rotation_from = now
            # Another race's table is new to the stands: its places stand as it words them.
            self._worded_from = None
        else:
            before = (self.since(), self.per_page(), self.page_count())
        super().set_data(data, prev)
        if not fresh and self.rotates():
            self._rebase(now, *before)
        if self.clock is None:
            self.stop_motion()
            return
        same_race = (
            isinstance(prev, (Standings, PreRace)) and prev.header.race_id == data.header.race_id
        )
        if data.scored is not None and same_race:
            if isinstance(prev, PreRace):
                self._turn_from_start_list(data, prev, now)
            elif not self.rotates():
                # The entry plays on the page that holds the most of its
                # scorers, so the stands see their chips; the earlier page on
                # a tie. The page in view stays when it is that page.
                page = self._page_for(data, prev)
                if page is not None:
                    self.page = page
                    self.turned_for_score = shown is not None and page != shown
            # New scoring with nothing in view to play (every entrant that
            # scored is on another page, or no total changed) updates
            # quietly: it leaves what plays alone, and shows when that ends.
            built = self._play_for(data, prev)
            if built is not None:
                play, scene = built
                if self._quiet_now(now):
                    # The quiet move settles where it was going, and the scoring plays from there.
                    self.stop_motion()
                if self._held is None:
                    self._held = self.since()
                self._scenes[id(play)] = scene
                if self._turn is not None:
                    # Behind the turn, in the order the entries came.
                    self._turn.plays.append(play)
                    self._turn.joined = now
                else:
                    self._queue.push(play, now, self._glide_left(now))
                self._ticker.poke()
            return
        # A redraw (the scorer staging the next sprint's places, or Mark
        # Final, Reopen, or End Race changing the race's status alone)
        # leaves a running sequence alone, so the stands see the finish's
        # points arrive; any other quiet change stops it, so the board
        # never announces points that no longer stand.
        if self._redraw(data, prev):
            return
        # Mid-turn the stands have seen no table yet, so there is none to move from.
        turning = self._turn is not None
        seen = None if turning else self._on_screen(now)
        self.stop_motion()
        if fresh or turning or shown != self.shown_page():
            return
        # A change with no new scoring (an Undo, a correction) moves the table
        # there in one quiet move, from the table in view: the one the last
        # payload settled on, or the one a play it stops was showing.
        if seen is not None:
            built = self._quiet_for(data, *seen)
        else:
            built = self._quiet_for(data, prev)
        if built is not None:
            play, scene = built
            self._held = self.since()
            self._scenes[id(play)] = scene
            self._queue.push(play, now)
            self._ticker.poke()

    def _on_screen(
        self, now: float
    ) -> tuple[Standings, float, dict | None, dict[Key, float]] | None:
        """The table a scoring play shows at ``now``, how far its PENALTY column
        stands open, each row's slot while its reorder is partway, and the
        strength of each total a chip stands over (``total_change``).

        A quiet change that stops the play moves from here, since the
        stands never saw the table the play was going to. Each figure is
        the one in view: a total that has landed its new value, one under
        its chip still its old, and a row's other figures their new values
        once their crossfade is past halfway. The order and places are the
        play's starting ones until its reorder begins, and its ending ones
        after, each row starting from where it stands mid-slide. A chip on
        screen goes with the play, and the total under it comes back in
        from the strength it stood at. None while nothing
        scores, when the play started from the start list, or while a
        quiet move plays: a second quiet change moves on from where the
        first was going.
        """
        play = self._queue.playing(now)
        scene = self._scenes.get(id(play)) if play is not None else None
        if scene is None or play.quiet or not isinstance(scene.start, Standings):
            return None
        frame = self._queue.frame(now)
        starts = {row_key(r): r for r in scene.start.rows}
        steps = {st.key for st in play.steps}
        reordered = reorder_progress(play, frame) > 0
        turned = place_progress(play, frame) >= 0.5
        ends = {row_key(r): r for r in scene.end.rows}
        order = [row_key(r) for r in (scene.end if reordered else scene.start).rows]
        order = [k for k in order if k in ends] + [k for k in ends if k not in set(order)]
        rows = []
        for k in order:
            end = ends[k]
            was = starts.get(k, end)
            sides = end if k not in steps or frame.sides.get(k, 0.0) >= 0.5 else was
            rows.append(
                replace(
                    end,
                    rank=(end if turned else was).rank,
                    total=frame.totals.get(k, end.total),
                    laps=sides.laps,
                    penalty=sides.penalty,
                    sprints=list(sides.sprints),
                )
            )
        table = replace(scene.end, rows=rows, scored=None)
        # Mid-reorder each row stands between two slots and goes on from there.
        moving = any(not float(y).is_integer() for y in frame.rows.values())
        partway = dict(frame.rows) if moving else None
        unveil = {}
        for k, ms in frame.chips.items():
            if ms < scorebug.SWAP_AT_MS:
                shown = 1 - ease_out(phase(ms, 0, scorebug.OLD_OUT_MS))
            else:
                shown = ease_out(phase(ms, scorebug.SWAP_AT_MS, scorebug.SWAP_MS))
            if shown < 1:
                unveil[k] = shown
        return table, self._penalty_shown(None, play, frame, scene), partway, unveil

    def stop_motion(self) -> None:
        if self._held is not None:
            self._rotation_from = self.now() - rotation.resumed(self._held, self.per_page())
        self._queue.cancel()
        self._scenes.clear()
        self._held = None
        self._turn = None
        self._coming = None
        self._coming_slots = {}

    def _rebase(self, now: float, since: float, rows: int, pages: int) -> None:
        """Keep the rotation's view, its point in that view, and its page across new paging.

        A team leaving the running table or coming back changes the rows
        on a page, and with them the cycle the rotation is read against;
        without this the table would cut to another view or page with no
        change playing (``rotation.rebased``).
        """
        new_rows, new_pages = self.per_page(), self.page_count()
        if (new_rows, new_pages) == (rows, pages):
            return
        at = rotation.rebased(since, rows, pages, new_rows, new_pages)
        if self._held is not None:
            self._held = at
        else:
            self._rotation_from = now - at

    def _turn_from_start_list(self, data: Standings, prev: PreRace, now: float) -> None:
        """Start the turn from the start list in view to this table, before its first score.

        The Madison's table is new to the stands, so it starts on the names
        view of its first page. A rider table comes in on the page that holds the most of the first score's changes, the
        first such page on a tie, and the stands see those chips play.
        """
        self.stop_motion()
        self._rotation_from = now
        self._held = 0.0
        if not self.teams():
            self.page = self._page_for(data, prev) or 0
        page, per_page = self.shown_page(), self.per_page()
        rows = len(data.rows[page * per_page : (page + 1) * per_page])
        picture = self.start_list_picture()
        self._turn = Turn(start=now, picture=picture, rows=rows, page=page)
        self._ticker.poke()

    def _page_for(self, data: Standings, prev: Standings | PreRace) -> int | None:
        """The page whose rows, in ``prev``'s order, hold the most of the entry's
        changes, the earlier page on a tie; None when no page holds one."""
        counts = [self._steps_on(data, prev, pg) for pg in range(self.page_count())]
        best = max(range(len(counts)), key=counts.__getitem__)
        return best if counts[best] else None

    def _steps_on(self, data: Standings, prev: Standings | PreRace, page: int) -> int:
        """How many of the entry's changes would play on ``page``."""
        built = self._play_for(data, prev, page)
        return len(built[0].steps) if built is not None else 0

    def _release(self, now: float) -> None:
        """Once the turn reaches its release, the plays behind it join the queue at that moment."""
        turn = self._turn
        if turn is None:
            return
        release = turn.release
        if now < release:
            return
        self._turn = None
        # No rush while a row is still coming in: an entry made meanwhile
        # waits its turn at real time, so its chip finds its row in.
        self._queue.steady_until(turn.last_in)
        for play in turn.plays:
            self._queue.push(play, release)
        if turn.plays:
            self._coming, self._coming_slots = turn, turn.slots()
            return
        self._turn_ended = release
        if self._held is not None:
            # Nothing to play: the rotation goes on from the zero table.
            self._rotation_from = release - rotation.resumed(self._held, self.per_page())
            self._held = None

    def _row_in(self, key: Key) -> float:
        """How far ``key``'s row of the turn has come in, 0..1; 1 for every row once all are in."""
        turn = self._coming
        if turn is None or self.clock is None:
            return 1.0
        slot = self._coming_slots.get(key)
        if slot is None:
            return 1.0
        return scorebug.intro_row(turn.row_ms(self.clock.now()), slot)

    def _quiet_now(self, now: float) -> bool:
        """Whether a quiet play is moving."""
        play = self._queue.playing(now) if self._turn is None else None
        return play is not None and play.quiet

    def scoring_now(self) -> bool:
        """Whether the turn from the start list or a score change plays, or one waits to play."""
        if self.clock is None:
            return False
        now = self.clock.now()
        self._release(now)
        return self._turn is not None or self._queue.busy(now)

    def _settle(self, now: float) -> None:
        """Once the last play ends, the rotation goes on from the look it held.

        A table held on the names view starts its names hold over; one
        held anywhere else eases back to names first (``rotation.resumed``).
        It goes on from the moment the queue emptied, not from when this
        board next looks: the TV and the preview get the same calls but
        paint at their own times, and one hidden while the queue drains
        must still turn its views and pages with the other.
        """
        self._release(now)
        if self._held is None or self._turn is not None or self._queue.busy(now):
            return
        ended = self._queue.ended_at(now)
        resume = rotation.resumed(self._held, self.per_page())
        self._held = None
        self._scenes.clear()
        self._rotation_from = (ended if ended is not None else now) - resume

    @staticmethod
    def _redraw(data: Standings, prev) -> bool:
        """Whether ``data`` draws the same table ``prev`` did, the race's status aside.

        The same rows in the same order, with the same places, figures,
        and statuses, and the same entrants off the track. The status is
        the top bar's stamp; on the Madison's table it also words the
        places, which hold their look while anything plays (``_wording``).
        """

        def table(d: Standings) -> tuple:
            rows = [
                (row_key(r), r.rank, r.total, r.laps, r.penalty, sprint_points(r), r.status)
                for r in d.rows
            ]
            off = [row_key(r) for r in d.off_track]
            return replace(d.header, status=""), rows, off

        return isinstance(prev, Standings) and table(prev) == table(data)

    def _worded_at_time(self, t: float) -> float:
        """How far the places read as ordinals at ``t`` on the glide as it stands."""
        if self._worded_at is None or self._worded_from is None:
            return self._worded_to
        k = ease_in_out(phase(t, self._worded_at, scorebug.REORDER_MS))
        return self._worded_from + (self._worded_to - self._worded_from) * k

    def _wording(self, now: float) -> float:
        """How far the places read as ordinals at ``now``, 0 to 1.

        Only the Madison's table words a decided race's places as ordinals;
        the rider table's are numbers, decided or not. A change of wording
        waits while the turn, a play, or a quiet move runs, so the place
        column keeps its width under every chip and slide. It then glides
        over REORDER_MS, easing in and out, from GLIDE_BEAT_MS after the
        last of them ended or from when the status came, whichever is
        later: a glide starting in the frame the rows stop would read as a
        second reorder. With no clock the places stand as the payload
        words them.
        """
        if not isinstance(self.data, Standings):
            return self._worded_to
        wanted = 1.0 if self.teams() and self.ordinals(self.data) else 0.0
        if self.clock is None or self._worded_from is None:
            self._worded_from = self._worded_to = self._wording_wanted = wanted
            self._worded_at = None
            return wanted
        if wanted != self._wording_wanted:
            self._wording_wanted, self._wording_asked = wanted, now
        if wanted != self._worded_to:
            self._release(now)
            if self._turn is None and not self._queue.busy(now):
                ended = self._queue.ended_at(now)
                moved = max(self._turn_ended, -math.inf if ended is None else ended)
                start = max(self._wording_asked, moved + scorebug.GLIDE_BEAT_MS)
                self._worded_from = self._worded_at_time(start)
                self._worded_to, self._worded_at = wanted, start
        shown = self._worded_at_time(now)
        if self._worded_at is not None and now >= self._worded_at + scorebug.REORDER_MS:
            self._worded_from, self._worded_at = self._worded_to, None
        return shown

    def _glide_left(self, now: float) -> float:
        """How long a scoring play that starts at ``now`` waits for the place column.

        Nothing glides under a chip. A glide still waiting its beat gives
        way and starts over once the play ends; one already moving
        finishes first, on the table the play starts from, and the play's
        first chip waits for it and one frame more, so the frame that
        lands the column draws no chip. A play queued behind another
        waits for nothing more.
        """
        if self._worded_at is None or self._queue.busy(now):
            return 0.0
        if now < self._worded_at:
            self._worded_to, self._worded_at = self._worded_from, None
            return 0.0
        left = self._worded_at + scorebug.REORDER_MS - now
        return left + FRAME_MS if left > 0 else 0.0

    def _rewording(self, now: float) -> bool:
        """Whether the place column glides at ``now``, or starts to."""
        if self.clock is None:
            return False
        self._wording(now)
        return self._worded_at is not None

    def _penalty_shown(self, turn: Turn | None, play: Play | None, frame, scene) -> float:
        """How far the PENALTY column has opened in this frame, 0 to 1.

        It opens and closes with the motion that gives or takes the
        column's figure: over a scoring play's crossfade of the figures
        that change it (SIDE_FADE_MS from its step's start), or over a quiet
        move, as its figures crossfade. The turn from the start list shows
        the first play's table before it plays. Otherwise it stands as the
        payload says.
        """
        if turn is not None and turn.plays:
            scene = self._scenes.get(id(turn.plays[0]))
            return 1.0 if scene is not None and scene.penalized[0] else 0.0
        if scene is None or frame is None:
            return 1.0 if self.penalized() else 0.0
        was, now_open = scene.penalized
        if play.quiet and scene.pen_from is not None:
            return scene.pen_from + (float(now_open) - scene.pen_from) * frame.fade
        if was == now_open:
            return 1.0 if was else 0.0
        if play.quiet:
            k = frame.fade
        else:
            ends = {row_key(r): r for r in scene.end.rows}
            keys = [
                s.key
                for s in play.steps
                if s.key in ends and scene.penalties.get(s.key, 0) != ends[s.key].penalty
            ] or [play.steps[0].key]
            k = max(frame.sides.get(key, 0.0) for key in keys)
        return k if now_open else 1.0 - k

    @staticmethod
    def glide_layout(corner, worded: float, opened: float):
        """The layout ``worded`` of the way to ordinal places and ``opened`` to a PENALTY column.

        ``corner(decided, penalized)`` is the table's layout at one of the
        four looks. Only the lengths the looks differ in move (``between_layouts``),
        so a frame of a glide measures nothing.
        """

        def side(decided: bool):
            if 0 < opened < 1:
                return between_layouts(corner(decided, False), corner(decided, True), opened)
            return corner(decided, opened >= 1)

        if 0 < worded < 1:
            return between_layouts(side(False), side(True), worded)
        return side(worded >= 1)

    @staticmethod
    def suffixed(corner, worded: float, penalized: bool) -> float:
        """How far the places' suffixes have come in, ``worded`` of the way to ordinals.

        The place column glides over the whole of ``worded``, but a
        suffix drawn before the column holds it would lie under the team's
        block. So the suffixes come in only from the point of the glide
        where the column first holds the widest ordinal, and are whole as
        it ends; on the way back they are gone by that point, before the
        column closes over them. ``corner`` is the table's layout at a
        look (``glide_layout``); the column's width moves evenly with
        ``worded`` between its two.
        """
        if not 0 < worded < 1:
            return worded
        numbers, ordinals = corner(False, penalized), corner(True, penalized)
        opens = ordinals.rank_w - numbers.rank_w
        holds = (ordinals.ordinal_w - numbers.rank_w) / opens if opens > 0 else 0.0
        holds = min(max(holds, 0.0), 1.0)
        return phase(worded, holds, 1 - holds)

    def place(
        self, p: QPainter, rect: QRectF, rank: int, f: QFont, ink: QColor, suffix: float
    ) -> None:
        """A place, its number ("1") with its suffix ``suffix`` of the way in ("1st").

        Both words stand left-aligned in one spot, so the digits stand
        where both put them: they hold at full strength while the suffix
        alone fades in beside them (``suffixed``). A digit dipping out and
        back would blink the place the stands are reading. At rest only
        one word is drawn.
        """
        number, word = str(rank), ordinal(rank)
        if suffix <= 0 or suffix >= 1:
            t.text(p, rect, word if suffix >= 1 else number, f, ink)
            return
        # Wide enough that the ordinal is never elided as its suffix comes in.
        rect = QRectF(rect.x(), rect.y(), max(rect.width(), self.width()), rect.height())
        t.text(p, rect, number, f, ink)
        lead = t.text_width(number, f)
        p.save()
        p.setClipRect(
            QRectF(rect.x() + lead, rect.y(), rect.width() - lead, rect.height()),
            Qt.ClipOperation.IntersectClip,
        )
        p.setOpacity(p.opacity() * suffix)
        t.text(p, rect, word, f, ink)
        p.restore()

    def _play_for(
        self, data: Standings, prev: Standings | PreRace, page: int | None = None
    ) -> tuple[Play, Scene] | None:
        """The play from ``prev``'s table to ``data``'s, for the entrants on ``page``.

        ``page`` is the page in view unless given. The first score of a
        race plays from the start list: every rider or team at 0, already
        in the order the score leaves them, with no leader. One that
        scored on another page goes straight to its new values, and one
        whose total did not change has no step. None when no step is left.
        """
        olds, places, rows, order, page = self._orders(data, prev, page)
        shown_before = order.shown_before
        steps: list[Step] = []
        for k in dict.fromkeys(tuple(k) for k in data.scored.keys):
            row = rows.get(k)
            if row is None or row.status or k not in shown_before:
                continue
            old = olds.get(k)
            old_total, old_laps = (old.total, old.laps) if old is not None else (0, 0)
            if row.total != old_total:
                steps.append(Step(k, old_total, row.total, old_laps, row.laps))
        if not steps:
            return None
        return self._built(data, steps, olds, places, order, page, start=prev)

    def _quiet_for(
        self,
        data: Standings,
        prev,
        pen_from: float | None = None,
        from_rows: dict[Key, float] | None = None,
        unveil: dict[Key, float] | None = None,
    ) -> tuple[Play, Scene] | None:
        """The quiet play from ``prev``'s table to ``data``'s, on the page in view.

        Only for the same race with the same entrants, each in the same
        status: an entrant leaving or coming back shows at once. A change
        that also decides or reopens the race (the Undo of the sprint that
        decided it, End Race Early or Reopen with a correction) moves
        quietly too; the place column holds its wording through the move
        and glides after it (``_wording``). Each row in view whose figures
        changed has a step that crossfades them. ``pen_from`` is how far
        the PENALTY column stands open as the move begins, when a play it
        stops had it partway; the column goes on from there. ``from_rows``
        is each row's slot partway through the reorder of a play it
        stops; each row goes on from there. ``unveil`` is the strength of
        each total under a chip the move takes away; each comes back in
        from there over UNVEIL_MS. None when no figure in view, no row's
        place, not the column, no row partway, and no total under a chip changes.
        """
        if not isinstance(prev, Standings) or prev.header.race_id != data.header.race_id:
            return None

        def entrants(d: Standings) -> tuple:
            return {row_key(r): r.status for r in d.rows}, {row_key(r) for r in d.off_track}

        if entrants(prev) != entrants(data):
            return None
        olds, places, rows, order, page = self._orders(data, prev)
        steps = []
        for k in order.shown_before:
            row, old = rows[k], olds[k]
            figures = (row.total, row.laps, row.penalty, sprint_points(row))
            if figures != (old.total, old.laps, old.penalty, sprint_points(old)):
                steps.append(Step(k, old.total, row.total, old.laps, row.laps))
        opens = 1.0 if any(r.penalty for r in data.rows if not r.status) else 0.0
        if pen_from == opens:
            pen_from = None
        settled = from_rows is None and pen_from is None and not unveil
        if not steps and order.shown_before == order.shown_after and settled:
            return None
        play, scene = self._built(
            data, steps, olds, places, order, page, quiet=True, start=prev, pen_from=pen_from
        )
        if unveil:
            scene = scene._replace(unveil=unveil)
        if from_rows is not None:
            play = replace(play, from_rows=from_rows)
        return play, scene

    def _orders(self, data: Standings, prev: Standings | PreRace, page: int | None = None):
        """What a play from ``prev``'s table to ``data``'s reads, for the entrants on ``page``.

        ``prev``'s rows and places by key, ``data``'s rows by key, the
        table's order before and after (``Orders``), and the page (the one
        in view unless given). The first score of a race plays from the start
        list: every rider or team at 0, already in the order the score
        leaves them. The stands have seen no table yet, so a first look in
        one order and a reorder to another would read as two tables; the
        chips then run down the list from the top, and nothing slides.
        That table has no places: every entrant is level at 0, so there is
        no order to state, and each place is 0, the blank its first place
        fades in from (``shares``).
        """
        olds: dict[Key, StandingRow] = {}
        if isinstance(prev, PreRace):
            old_order = [row_key(r) for r in data.rows]
            places = dict.fromkeys(old_order, 0)
        else:
            olds = {row_key(r): r for r in prev.rows}
            old_order = list(olds)
            places = {row_key(r): r.rank for r in prev.rows}
        rows = {row_key(r): r for r in data.rows}
        new_order = list(rows)
        before = [k for k in old_order if k in rows]
        seen = set(before)
        before += [k for k in new_order if k not in seen]
        per_page = self.per_page()
        if page is None:
            page = self.shown_page()
        return olds, places, rows, Orders(before, new_order, page * per_page, per_page), page

    @staticmethod
    def _built(
        data: Standings,
        steps: list[Step],
        olds: dict[Key, StandingRow],
        places: dict[Key, str],
        order: Orders,
        page: int,
        quiet: bool = False,
        start: Standings | PreRace | None = None,
        pen_from: float | None = None,
    ) -> tuple[Play, Scene]:
        """The play of ``steps`` from the table ``start`` and its scene."""
        # Both orders hold every row drawn. A row that moves onto the page
        # comes from the side of the page it stood on: over the top from an
        # earlier page, from under the last row from a later one. A row that
        # leaves goes the way its new place lies, so a rise reads as a rise.
        shown_before, shown_after = order.shown_before, order.shown_after
        on_before, on_after = set(shown_before), set(shown_after)
        lo, hi = order.lo, order.lo + order.rows
        play = Play(
            steps=tuple(steps),
            before=(
                *(k for k in order.before[:lo] if k in on_after),
                *shown_before,
                *(k for k in order.before[hi:] if k in on_after),
            ),
            after=(
                *(k for k in order.after[:lo] if k in on_before),
                *shown_after,
                *(k for k in order.after[hi:] if k in on_before),
            ),
            quiet=quiet,
            above_before=sum(k in on_after for k in order.before[:lo]),
            above_after=sum(k in on_before for k in order.after[:lo]),
        )
        penalties = {k: r.penalty for k, r in olds.items()}
        sprints = {k: sprint_points(r) for k, r in olds.items()}
        leaders = frozenset(k for k, r in olds.items() if r.rank == 1 and not r.status)
        penalized = (
            any(r.penalty for r in olds.values() if not r.status),
            any(r.penalty for r in data.rows if not r.status),
        )
        scene = Scene(data, places, penalties, sprints, leaders, page, penalized, start, pen_from)
        return play, scene

    def teams(self) -> bool:
        return self.data is not None and any(r.entry.color for r in self.sized(self.data).rows)

    def rotates(self) -> bool:
        """Whether the table turns between its names and color views, and its pages, on its own."""
        return MADISON_ROTATES and self.clock is not None and self.teams()

    def page_most(self) -> int:
        return TEAM_PAGE_ROWS if self.teams() else PAGE_ROWS

    def per_page(self) -> int:
        return self.paging(self.data)[1] if self.data is not None else 1

    def penalized(self) -> bool:
        """Whether a PENALTY column stands: only while a row drawn carries one. A row off
        the track opens none, since the column would stand empty."""
        return any(r.penalty for r in self.data.rows if not r.status)

    def paging(self, d: Standings) -> tuple[int, int, int, bool]:
        """(pages, rows drawn per page, rows a page is sized for, room for the dots).

        A page is sized for the whole table, the rows off the track
        included, so a row leaving or coming back never steps the rows. The rows
        drawn are balanced over pages no fuller than that, so a table
        with rows away never leaves one rider alone on a last page. The
        dots keep their room whenever the whole table takes more than a
        page, so the rows do not give it up when the result needs them.
        """
        whole = len(self.sized(d).rows)
        sized_for = page_rows(whole, self.page_most())
        per_page = page_rows(len(d.rows), sized_for)
        pages = max(1, -(-len(d.rows) // per_page))
        return pages, per_page, max(1, min(whole, sized_for)), pages > 1 or whole > sized_for

    def page_count(self) -> int:
        return self.paging(self.data)[0] if self.data is not None else 1

    @staticmethod
    def sized(d: Standings) -> Standings:
        """The table the sizes are decided on: the rows drawn and the rows off the
        track, so the field that started sets the sizes however many have left."""
        return replace(d, rows=d.rows + d.off_track) if d.off_track else d

    def shown_page(self) -> int:
        """The page in view when nothing plays: the rotation's, or the one ``advance`` turned to."""
        pages = self.page_count()
        if self.rotates():
            return rotation.page_at(self.since(), self.per_page(), pages)
        return self.page % pages

    def ordinals(self, d: Standings) -> bool:
        """Whether the places read "1st", "2nd": once the officials have decided the race.

        A decided table is the result, worded as the result page words
        its places; while the race runs a bare number is a standing that
        can still change.
        """
        return d.header.status in DECIDED

    def advance(self) -> None:
        # A score change plays out on the page it began on; the page turns
        # on the pager's next tick after it. A decided table holds its page
        # until it turns to the result, which has one page.
        if self.page_count() > 1 and not self.scoring_now() and self.data.result is None:
            self.page = (self.page + 1) % self.page_count()
            self.update()

    # The rotation ------------------------------------------------------

    def since(self) -> float:
        """Milliseconds into the rotation; 0 with no clock, so the table rests on its names.

        Held while a score change plays, so the table keeps its look and
        its page under the slams.
        """
        if self._held is not None:
            return self._held
        return self.clock.now() - self._rotation_from if self.clock is not None else 0.0

    def moving_now(self) -> bool:
        """Whether a change between the names and color views is playing."""
        return self.rotates() and rotation.moving(self.since(), self.per_page())

    def wake_in(self) -> float | None:
        """Milliseconds the last paint set to wait for the next change; None while none waits.

        The delay as scheduled, not the time left on the wall clock, so a
        test reads it the same however long its own steps took.
        """
        return float(self._wake.interval()) if self._wake.isActive() else None

    def _busy(self) -> bool:
        now = self.now()
        return self.isVisible() and (
            self.scoring_now() or self.moving_now() or self._rewording(now) or self._resulting(now)
        )

    def _wake_up(self) -> None:
        if self.isVisible() and self.rotates():
            self._ticker.poke()
            self.update()

    def _schedule(self) -> None:
        """Frames while anything moves, else one timer for the next change's start."""
        now = self.now()
        if self._held is not None or self._rewording(now) or self._resulting(now):
            self._wake.stop()
            self._ticker.poke()
            return
        if not self.rotates():
            self._wake.stop()
            return
        since, rows = self.since(), self.per_page()
        if rotation.moving(since, rows):
            self._wake.stop()
            self._ticker.poke()
        else:
            self._wake.start(math.ceil(rotation.until_change(since, rows)) + 1)

    # The result ----------------------------------------------------------

    def _result_from(self, now: float) -> float | None:
        """When the board turns from the table to the result; None while the table stands.

        RESULT_BEAT_MS after the last play ends, or after the result was
        asked for if that is later (End Race Early plays nothing), so the
        stands see the final order and the new stamp settle before the
        table clears. From when the plays ended
        (``ScoreQueue.ended_at``), not from when a board paints, so the TV
        and the preview turn together and a board shown partway picks the
        turn up where it stands. -inf for a result shown at once.
        """
        d = self.data
        if not isinstance(d, Standings) or d.result is None:
            return None
        if self.clock is None:
            return -math.inf
        if self._result_asked is None:
            return -math.inf if self._result_start is None else self._result_start
        if self._result_start is None:
            self._release(now)
            if self._turn is not None or self._queue.busy(now):
                return None
            ended = self._queue.ended_at(now)
            moved = max(self._turn_ended, -math.inf if ended is None else ended)
            self._result_start = max(self._result_asked, moved) + scorebug.RESULT_BEAT_MS
        return self._result_start

    def _result_in_view(self, now: float) -> bool:
        """Whether the result, or the turn to it, is what the board shows at ``now``."""
        start = self._result_from(now)
        return start is not None and now >= start

    def _result_page(self) -> "FinishPage":
        """The result page, set as this board's own page is: its size, type, and riders' label."""
        page = self._result
        page.u, page.rider_label, page.texture = self.u, self.rider_label, self.texture
        if page.size() != self.size():
            page.resize(self.size())
        page.data = self.data.result
        return page

    def _resulting(self, now: float) -> bool:
        """Whether the board waits to turn to the result, or is turning to it."""
        if self.clock is None or not isinstance(self.data, Standings) or self.data.result is None:
            return False
        start = self._result_from(now)
        if start is None:
            return True
        if not math.isfinite(start):
            return False
        turn = self._result_turn
        rows = (
            turn.rows
            if turn is not None and turn.start == start
            else self._result_page().turn_rows(self.margin_rect())
        )
        return now < start + scorebug.INTRO_CLEAR_MS + scorebug.intro_ms(rows)

    def _paint_result(self, p: QPainter, area: QRectF, now: float, start: float) -> None:
        """The result, or the turn to it: the table at rest clearing top to bottom, then the
        result's lines coming in, the podium first, as the start list turns into the table."""
        page = self._result_page()
        if self.clock is None or not math.isfinite(start):
            page.paint(p, area)
            return
        turn = self._result_turn
        if turn is None or turn.start != start:
            turn = Turn(start=start, picture=None, rows=page.turn_rows(area), page=0)
            self._result_turn = turn
        if now >= turn.last_in:
            page.paint(p, area)
            return
        cleared = scorebug.intro_clear(now - start)
        if cleared < 1:
            # The table as it stood is drawn live, not from a picture taken of
            # it, so below the edge it is the very frame of the hold.
            self.clear_off(p, cleared, partial(self._table_at, area, now), self.devicePixelRatioF())
        page.arrival_ms = turn.row_ms(now)
        try:
            page.paint(p, area)
        finally:
            page.arrival_ms = None

    def _table_at(self, area: QRectF, now: float, p: QPainter, dy: float) -> None:
        """The table at ``now`` on its background, ``dy`` down the page."""
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.translate(0, dy)
        p.fillRect(QRectF(self.rect()), t.BG)
        self._paint_table(p, area, now)
        p.restore()

    def paint(self, p: QPainter, area: QRectF) -> None:
        now = self.now()
        self._settle(now)
        start = self._result_from(now)
        if start is not None and now >= start:
            self._paint_result(p, area, now, start)
        else:
            self._paint_table(p, area, now)
        self._schedule()

    def _paint_table(self, p: QPainter, area: QRectF, now: float) -> None:
        u = self.u
        if self._coming is not None and now >= self._coming.last_in:
            self._coming, self._coming_slots = None, {}
        d = self.data
        turn = self._turn if self.clock is not None else None
        play = self._queue.playing(now) if self.clock is not None else None
        scene = self._scenes.get(id(play)) if play is not None else None
        self._worded = self._wording(now)
        frame = self._queue.frame(now) if scene is not None else None
        self._pen_open = self._penalty_shown(turn, play, frame, scene)
        pages, per_page, n, dots = self.paging(d)
        if turn is not None:
            page = min(turn.page, pages - 1)
        elif scene is not None:
            page = min(scene.page, pages - 1)
        else:
            page = self.shown_page()
        rows = d.rows[page * per_page : (page + 1) * per_page]
        bottom = area.bottom() - (PAGE_DOTS_H * u if dots else 0)
        playing = None
        if scene is not None:
            playing = (play, frame, scene)
        if self.teams():
            self.team_table(p, area, d, page * per_page, rows, n, bottom, playing, turn)
        else:
            self.rider_table(p, area, d, rows, n, bottom, playing, turn)

        if pages > 1:
            p.save()
            # The start list clears from the board whole: the table's dots
            # come in with its last row, under the first play too.
            coming = turn if turn is not None else self._coming
            if coming is not None:
                p.setOpacity(scorebug.intro_row(coming.row_ms(now), coming.rows - 1))
            page_dots(p, area, pages, page, u)
            p.restore()

    def rider_table(
        self,
        p: QPainter,
        area: QRectF,
        d: Standings,
        rows: list,
        n: int,
        bottom: float,
        playing: tuple[Play, Frame, Scene] | None = None,
        turn: Turn | None = None,
    ) -> None:
        """The Points Race and Tempo Race page: a heading row, then a rider row per rider.

        The place stands left of the row, as on the Madison's table. The
        row is the Madison's, with a bar in the accent for the leader and
        none for the rest; every row's plate and name stand clear of the
        leader's bar at their largest (``bar_lead``), and
        RIDER stands over them. ``playing`` is a score change's play, its
        frame now, and its scene, drawn over the same layout
        (``rider_play``); ``turn`` is the turn from the start list
        (``rider_turn``).
        """
        u = self.u
        key = (area.x(), area.y(), area.width(), area.height(), bottom, u, self.rider_label, n, d)
        if self._rider_looks is None or self._rider_looks[0] != key:
            # A copy, so a payload changed where it stands is not taken for the one measured.
            self._rider_looks = ((*key[:-1], copy.deepcopy(d)), {})
        looks = self._rider_looks[1]

        def corner(_decided: bool, penalized: bool) -> RiderTable:
            if penalized not in looks:
                looks[penalized] = self.rider_table_layout(area, d, n, bottom, penalized)
            return looks[penalized]

        # The PENALTY heading stands only over an open column: LAPS slides
        # under where it stands, so the column opens first and the heading
        # then fades in, and on the way shut the heading fades out before
        # LAPS moves. Never elided and never under another heading.
        opened = phase(self._pen_open, 0, 1 - PENALTY_HEAD_SHARE)
        lay = self.glide_layout(corner, 0.0, opened)
        if 0 < self._pen_open < 1:
            heading = phase(self._pen_open, 1 - PENALTY_HEAD_SHARE, PENALTY_HEAD_SHARE)
            lay = lay._replace(pen_k=heading)
        self._rider_layout = (self._rider_looks[0], lay)
        cols = lay.cols
        if turn is not None:
            self.rider_turn(p, area, lay, rows, turn)
            return
        # The headings come in with the first row, which is in before any play starts.
        self.rider_headings(p, area, lay)
        if playing is not None:
            self.rider_play(p, area, lay, bottom, *playing)
            return
        for i, row in enumerate(rows):
            y = lay.rows_top + i * lay.rh
            place = str(row.rank)
            # The leader in the accent, as "1st" is on the result page; the
            # rest in full ink, not the row's dimmest text.
            t.text(
                p, QRectF(area.x(), y, cols.rank_w, lay.rh), place, lay.place_f, place_ink(place)
            )
            total = row.status or total_text(row.total)
            leader = row.rank == 1
            sprints = sprint_points(row)
            self.rider_row(
                p, area, lay, y, row, leader, sprints, row.laps, row.penalty, total, i % 2
            )

    def rider_headings(self, p: QPainter, area: QRectF, lay: RiderTable) -> None:
        """The rider table's heading row, RIDER over the plates and names."""
        u = self.u
        cols = lay.cols
        top = area.y()
        head_h = lay.head_h
        pad = lay.pad
        lab = t.label(u)
        # Room to the left for a heading wider than its column.
        reach = 120 * u
        name_x, name_w = lay.name_rect.x(), lay.name_rect.width()
        t.text(p, QRectF(area.x(), top, cols.rank_w, head_h), "#", lab, t.MUTED)
        t.text(p, QRectF(name_x, top, name_w, head_h), "RIDER", lab, t.MUTED)
        rect = QRectF(cols.sprints_x - reach, top, cols.sprints_w - pad + reach, head_h)
        t.text(p, rect, "SPRINT PTS", lab, t.MUTED, RIGHT)
        rect = QRectF(cols.laps_x, top, cols.laps_w - pad, head_h)
        t.text(p, rect, "LAPS", lab, t.MUTED, RIGHT)
        if lay.penalized and lay.pen_k > 0:
            rect = QRectF(cols.penalty_x - reach, top, cols.penalty_w - pad + reach, head_h)
            # The heading comes and goes with its column as the column glides open or shut.
            p.save()
            p.setOpacity(p.opacity() * lay.pen_k)
            t.text(p, rect, "PENALTY", lab, t.MUTED, RIGHT)
            p.restore()
        rect = QRectF(cols.total_x, top, cols.total_w - 20 * u, head_h)
        t.text(p, rect, "TOTAL", lab, t.TEXT, RIGHT)

    def rider_turn(
        self, p: QPainter, area: QRectF, lay: RiderTable, rows: list, turn: Turn
    ) -> None:
        """The start list clearing from the board, then the rider table coming in a row at a time.

        The table comes in in the order its first score leaves it, so its
        rows line up with none of the start list's, and a row crossing one
        would show two names at once: the start list clears
        first, top to bottom (``clear_picture``), and the table's rows
        then fade in from the right on the cleared board, the headings
        with the first. Only opacity and position move, and the rows
        stand as the first play starts from them.
        """
        now = self.now()
        self.clear_picture(p, turn, scorebug.intro_clear(now - turn.start))
        ms = turn.row_ms(now)
        for i, r in enumerate(self._turn_rows(rows, turn)):
            y = lay.rows_top + i * lay.rh
            k = scorebug.intro_row(ms, i)
            if k > 0:
                self.turn_arriving(p, k)
                if i == 0:
                    self.rider_headings(p, area, lay)
                if r.place:
                    place_rect = QRectF(area.x(), y, lay.cols.rank_w, lay.rh)
                    place = str(r.place)
                    t.text(p, place_rect, place, lay.place_f, place_ink(place, r.leader))
                self.rider_row(
                    p, area, lay, y, r.row, r.leader, r.sprints, r.laps, r.penalty, r.total, i % 2
                )
                p.restore()

    def rider_table_layout(
        self, area: QRectF, d: Standings, n: int, bottom: float, penalized: bool | None = None
    ) -> RiderTable:
        """The rider table's rows, columns and fonts for this payload on this board.

        ``penalized`` opens the PENALTY column; unless given, it stands as
        the payload says (``penalized``).
        """
        u = self.u
        head_h = RIDER_HEAD_H * u
        rows_top = area.y() + head_h + RIDER_HEAD_GAP * u
        # The feed leaves a status row off the board; a page given one
        # prints the status for a total and no figures, so a penalty on it
        # opens no column.
        if penalized is None:
            penalized = self.penalized()
        # Sized on the whole table, the rows off the track included, so
        # their return on the result never steps the page down.
        entries = [r.entry for r in self.sized(d).rows]
        fill = rider_row_fill(bottom - rows_top, n)
        # The entry takes nearly the whole row, so the bib plate keeps its
        # size in a dense table; the gaps between the rows carry the
        # separation.
        inset = RIDER_INSET

        def layout(g: float, reserve: bool = False):
            rh = min(fill, RIDER_ROW_FULL * g)
            cols = rider_columns(area, g, 24 * u, penalized or reserve)
            size = min(46 * g, rh * STANDINGS_NAME_SHARE)
            h = rh * (1 - 2 * inset)
            lead = self.bar_lead(rh - band_gap(rh, u), h, size)
            name_w = max(0.0, cols.name_w - lead)
            return rh, cols, QRectF(cols.name_x + lead, rows_top + rh * inset, name_w, h), size

        # The figures' unit: the page's for nine riders or more; for fewer,
        # as large as the rows allow while every name still fits whole, so
        # a small field's type and columns grow as one and no name gives
        # up its first name to the larger figures. The names are measured
        # beside a PENALTY column whether or not one stands, so the first
        # penalty given never steps the table down while it is read.
        g = u * max(1.0, fill / (RIDER_ROW_FULL * u))
        while g > u and not self.names_whole(entries, *layout(g, reserve=True)[2:]):
            g = max(u, g * 0.96)
        rh, cols, _rect, name_size = layout(g)
        # The names are fitted and drawn in the room a PENALTY column
        # leaves, so the first penalty given neither shrinks nor cuts them.
        name_rect = layout(g, reserve=True)[2]
        self.team_fill = 0.0
        # Measured over every row, not the page's, as the rank and total
        # columns are, so the names hold still as the page turns.
        scale = self.entry_scale(entries, name_rect, name_size, True)
        return RiderTable(
            head_h=head_h,
            rows_top=rows_top,
            rh=rh,
            band_h=rh - band_gap(rh, u),
            cols=cols,
            name_rect=name_rect,
            name_size=name_size,
            scale=scale,
            place_f=t.font(min(46 * g, rh * 0.7), t.BOLD, tabular=True),
            total_f=t.font(min(RIDER_TOTAL * g, rh * 0.84), t.HEAVY, tabular=True),
            # The figures keep pace with the names: at sixteen rows a sprint
            # value set at half the row would be 26 px, under the board's minimum.
            num=t.font(min(RIDER_FIGURE * g, rh * 0.7), t.BOLD, tabular=True),
            pad=24 * g,
            penalized=penalized,
            pen_k=1.0 if penalized else 0.0,
        )

    def rider_row(
        self,
        p: QPainter,
        area: QRectF,
        lay: RiderTable,
        y: float,
        row: StandingRow,
        leader: float,
        sprints: int,
        laps: int,
        penalty: int,
        total: str | None,
        stripe: float = 0.0,
    ) -> None:
        """One rider's row at ``y``: band, plate and name, and figures.

        ``sprints``, ``laps``, ``penalty`` and ``total`` are the figures in
        view, each left out when it is 0 or None; ``total`` is None while a
        score change plays on the cell, which then draws it
        (``total_change``). ``leader`` is the strength of the bar in the
        accent, 1 for the leader and 0 for the rest, and between while the
        lead changes hands. ``stripe`` is the band's tone, 0 for ROW and 1
        for ROW_STRIPE (``row_stripe``).
        """
        u = self.u
        cols = lay.cols
        band_y = y + (lay.rh - lay.band_h) / 2
        band = QRectF(cols.name_x, band_y, area.right() - cols.name_x, lay.band_h)
        # Only the leader's row has a bar; every name stands clear of it
        # all the same, so the names hold still as the lead changes hands.
        look = {
            "slant": t.SLANT,
            "texture": self.texture,
            "dpr": self.devicePixelRatioF(),
            "base": ink_between(t.ROW, t.ROW_STRIPE, stripe),
        }
        if 0 < leader < 1:
            # The bar fades in over the band, and the band at its own tone
            # drawn again under the fading bar leaves the band as it was.
            team_rows.paint_band(p, band, None, u, **look)
            p.save()
            p.setOpacity(p.opacity() * leader)
            team_rows.paint_band(p, band, t.ACCENT.name(), u, **look)
            p.restore()
        else:
            team_rows.paint_band(p, band, t.ACCENT.name() if leader else None, u, **look)
        name_rect = lay.name_rect.translated(0, y - lay.rows_top)
        self.entry_line(
            p, name_rect, row.entry, lay.name_size, two_line_names=True, scale=lay.scale
        )
        self.rider_figures(p, area, lay, y, row, sprints, laps, penalty, total)

    def rider_figures(
        self,
        p: QPainter,
        area: QRectF,
        lay: RiderTable,
        y: float,
        row: StandingRow,
        sprints: int,
        laps: int,
        penalty: int,
        total: str | None,
    ) -> None:
        """A rider row's figures at ``y``, each left out when it is 0 or None."""
        cols = lay.cols
        cell = QRectF(0, y, 0, lay.rh)
        pad = lay.pad
        # The sprint points so far, a plain number: a "+" here is the
        # laps chip's language and would read as a lap. Zero stays
        # blank so the TV stays quiet until a rider scores.
        if sprints and not row.status:
            rect = cell.adjusted(cols.sprints_x, 0, cols.sprints_x + cols.sprints_w - pad, 0)
            t.text(p, rect, str(sprints), lay.num, t.TEXT, RIGHT)
        if laps and not row.status:
            # The laps alone: the points they earn are the venue's
            # known value and are already in the total.
            rect = cell.adjusted(cols.laps_x, 0, cols.laps_x + cols.laps_w - pad, 0)
            t.text(p, rect, lap_text(laps), lay.num, t.GAIN if laps > 0 else t.LOSS, RIGHT)
        if lay.penalized and penalty and not row.status:
            # Written as a lap lost is, in the loss color: points taken.
            rect = cell.adjusted(cols.penalty_x, 0, cols.penalty_x + cols.penalty_w - pad, 0)
            t.text(p, rect, lap_text(penalty), lay.num, t.LOSS if penalty < 0 else t.GAIN, RIGHT)
        if total is not None:
            t.text(p, self.rider_total_cell(area, lay, y), total, lay.total_f, t.TEXT, RIGHT)

    def rider_total_cell(self, area: QRectF, lay: RiderTable, y: float) -> QRectF:
        """A rider row's TOTAL cell at ``y``: the total and its chip stand to its right edge."""
        return QRectF(lay.cols.total_x, y, area.right() - 20 * self.u - lay.cols.total_x, lay.rh)

    def rider_play(
        self,
        p: QPainter,
        area: QRectF,
        lay: RiderTable,
        bottom: float,
        play: Play,
        frame: Frame,
        scene: Scene,
    ) -> None:
        """A score change's frame on the rider table, as ``team_play`` draws the Madison's.

        Each row's SPRINT PTS, laps and penalty crossfade to their new values
        as its chip slams (``Frame.sides``), so only the total moves loudly.
        The accent bar stays with the leader the stands saw until the last
        total has risen in, then fades from that row to the new leader's
        as the places turn, so it never jumps from one row to another.
        A row still coming in from the start list is drawn as far in as
        it is, everything on it included (``_row_in``).
        """
        rows = {row_key(r): r for r in scene.end.rows}
        steps = {s.key: s for s in play.steps}
        turned = frame.fade if play.quiet else place_progress(play, frame)
        clip = len(play.before) > self.per_page()
        if clip:
            # A row moving onto the page or off it slides in over the top or
            # under the last row, as its place says, and stays inside the rows.
            p.save()
            p.setClipRect(QRectF(0, lay.rows_top, self.width(), bottom - lay.rows_top))
        for k in paint_order(play):
            row = rows.get(k)
            came = self._row_in(k)
            if row is None or came <= 0:
                continue
            self.turn_arriving(p, came)
            y = lay.rows_top + frame.rows[k] * lay.rh
            shown = frame.totals.get(k, row.total)
            total = None if k in frame.chips else (row.status or total_text(shown))
            was = float(k in scene.leaders)
            leader = was + (float(row.rank == 1) - was) * turned
            stripe = row_stripe(play, k, frame.rows[k])
            if not float(frame.rows[k]).is_integer():
                # A row between slots clears its whole pitch first, so a row
                # it passes over never shows in the gap under its band.
                left = lay.cols.name_x
                p.fillRect(QRectF(left, y, area.right() - left, lay.rh), t.BG)
            step = steps.get(k)
            figures = partial(self.rider_figures, p, area, lay, y, row)
            unveiled = self.unveiled(play, frame, scene, k, step)
            back, total = (total, None) if unveiled < 1 else (None, total)
            if step is None:
                laps, penalty = row.laps, row.penalty
                self.rider_row(
                    p, area, lay, y, row, leader, sprint_points(row), laps, penalty, total, stripe
                )
                self.unveil(p, unveiled, partial(figures, 0, 0, 0, back))
                p.restore()
                continue
            # Only the figures that changed fade; the row itself never dims.
            pairs = [
                (scene.sprints.get(k, 0), sprint_points(row)),
                (step.old_laps, step.new_laps),
                (scene.penalties.get(k, 0), row.penalty),
            ]
            crossfades = play.quiet and back is None
            if crossfades:
                # A quiet play has no chip, so its total crossfades with the rest.
                pairs.append((total_text(step.old), total_text(step.new)))
                total = None
            self.rider_row(p, area, lay, y, row, leader, 0, 0, 0, total, stripe)
            self.unveil(p, unveiled, partial(figures, 0, 0, 0, back))
            fade_figures(
                p, frame.sides[k], pairs, figures if crossfades else partial(figures, total=None)
            )
            p.restore()
        if clip:
            p.restore()
        x, w = area.x(), lay.cols.rank_w
        self.play_places(p, x, w, lay.rows_top, lay.rh, lay.rh, lay.place_f, play, frame, scene)
        for k, ms in frame.chips.items():
            cell = self.rider_total_cell(area, lay, lay.rows_top + frame.rows[k] * lay.rh)
            self.turn_arriving(p, self._row_in(k))
            self.total_change(p, cell, lay.total_f, steps[k], ms, self.u)
            p.restore()

    def play_places(
        self,
        p: QPainter,
        x: float,
        w: float,
        top: float,
        pitch: float,
        h: float,
        f: QFont,
        play: Play,
        frame: Frame,
        scene: Scene,
        worded: float = 0.0,
    ) -> None:
        """A play's places, each slot's old place turning to its new one as the rows slide.

        The places stay with their slots, ``pitch`` apart from ``top``,
        each ``w`` by ``h`` from ``x``; ``worded`` is how far their
        suffixes have come in (``place``). The first score's places fade in from the
        zero table's blanks.
        """
        rows = {row_key(r): r for r in scene.end.rows}
        # A quiet play's places turn with its figures, whether or not a row moves.
        moved = frame.fade if play.quiet else place_progress(play, frame)
        for slot in range(min(self.per_page(), len(play.before))):
            rect = QRectF(x, top + slot * pitch, w, h)
            after = rows.get(play.at_after(slot))
            new = after.rank if after else None
            new_ink = place_ink(str(new)) if new is not None else t.TEXT
            was = play.at_before(slot)
            old = scene.places.get(was)
            # A place the scene does not hold is drawn as it will stand.
            old_ink = place_ink(str(old), was in scene.leaders) if old is not None else new_ink
            # A slot's place comes in with the row that stood in it on the turn.
            self.turn_arriving(p, self._row_in(was))
            if old is None or old == new:
                if new is not None:
                    ink = ink_between(old_ink, new_ink, moved)
                    self.place(p, rect, new, f, ink, worded)
                p.restore()
                continue
            inks = {old: old_ink, new: new_ink}
            for rank, k in shares(old, new, moved):
                ink = inks[rank]
                if k > 0 and rank is not None:
                    p.save()
                    p.setOpacity(p.opacity() * k)
                    self.place(p, rect, rank, f, ink, worded)
                    p.restore()
            p.restore()

    def team_table(
        self,
        p: QPainter,
        area: QRectF,
        d: Standings,
        first: int,
        rows: list,
        n: int,
        bottom: float,
        playing: tuple[Play, Frame, Scene] | None = None,
        turn: Turn | None = None,
    ) -> None:
        """The Madison page: place, then each team's row, its block and riders, then its total.

        The row is the start list's: a square left end with the team's
        block flush against it, and the block's right edge, the fade's start,
        and the color view's moving edge at the score chip's slant
        (``theme.SLANT``). The figures sit on its dark right end: the
        laps in the gain or loss color, the penalty while one stands, and
        the total in white, the row's largest type. There is no heading
        row: the figures' colors and order say which is which. With
        MADISON_ROTATES the row turns on a timer to its color view, the name area solid in the team's
        color with the team's name on it, and back (design section 10). ``first`` is the
        payload index of the page's first row. ``playing`` is a score
        change's play, its frame now, and its scene, drawn over the same
        layout (``team_play``); ``turn`` is the turn from the start list
        (``team_turn``).
        """
        u = self.u
        key = (area.x(), area.y(), area.width(), area.height(), bottom, u, self.rider_label, n, d)
        if self._team_looks is None or self._team_looks[0] != key:
            # A copy, so a payload changed where it stands is not taken for the one measured.
            self._team_looks = ((*key[:-1], copy.deepcopy(d)), {})
        looks = self._team_looks[1]

        def corner(decided: bool, penalized: bool) -> TeamTable:
            if (decided, penalized) not in looks:
                looks[decided, penalized] = self.team_table_layout(
                    area, d, n, bottom, decided, penalized
                )
            return looks[decided, penalized]

        lay = self.glide_layout(corner, self._worded, self._pen_open)
        self._layout = (self._team_looks[0], lay)
        worded = self._suffix = self.suffixed(corner, self._worded, self._pen_open >= 1)
        if turn is not None:
            self.team_turn(p, area, lay, rows, turn)
            return
        if playing is not None:
            self.team_play(p, area, lay, bottom, *playing)
            return
        since, per_page = self.since(), self.per_page()
        for i, row in enumerate(rows):
            y = lay.rows_top + i * (lay.rh + lay.gap)
            look = rotation.look(since, i, per_page) if self.rotates() else rotation.NAMES
            # The leader in the accent, running or decided, as the winner
            # alone is on the podium page.
            rect = QRectF(area.x(), y, lay.rank_w, lay.rh)
            self.place(p, rect, row.rank, lay.place_f, place_ink(str(row.rank)), worded)
            total = row.status or total_text(row.total)
            label = lay.labels[first + i]
            self.team_row(p, area, lay, y, look, row, label, row.laps, row.penalty, total)

    def team_row(
        self,
        p: QPainter,
        area: QRectF,
        lay: TeamTable,
        y: float,
        look: rotation.RowLook,
        row: StandingRow,
        label: tuple[str, QFont] | None,
        laps: int,
        penalty: int,
        total: str | None,
    ) -> None:
        """One team's row at ``y``: band, riders or team name, and figures.

        ``laps``, ``penalty`` and ``total`` are the figures in view, each
        left out when it is 0 or None; ``total`` is None while a score
        change plays on the cell, which then draws it (``total_change``).
        """
        u = self.u
        e = row.entry
        band = QRectF(lay.row_x, y, area.right() - lay.row_x, lay.rh)
        team_rows.paint_band(
            p,
            band,
            e.color,
            u,
            sweep=look.sweep,
            zone_right=lay.zone_r,
            slant=t.SLANT,
            texture=self.texture,
            dpr=self.devicePixelRatioF(),
            swatch=lay.block_foot,
        )
        # The views' fades scale the painter's opacity, so a row fading in
        # whole (the turn from the start list) keeps its parts in step. The
        # block's name gives way as the color view's rises in.
        if e.color and look.label < 1:
            p.save()
            p.setOpacity(p.opacity() * (1 - look.label))
            ink = t.team_ink(QColor(e.color))
            team_rows.paint_block_name(p, band, lay.block_foot, e.team or "", lay.block_f, ink)
            p.restore()
        if look.names > 0:
            p.save()
            p.setOpacity(p.opacity() * look.names)
            self.team_riders(p, band, e, lay)
            p.restore()
        if look.label > 0 and label is not None:
            name, f = label
            rise = (1 - look.label) * 12 * u
            # Inside the color's square left end and its slanted right end
            # where it crosses the row's middle, so the name keeps its air
            # from both at every height.
            pad = team_rows.ROW_PAD * u
            right = lay.zone_r - team_rows.run(band, t.SLANT) / 2 - pad
            rect = QRectF(band.x() + pad, y + rise, right - band.x() - pad, lay.rh)
            p.save()
            p.setOpacity(p.opacity() * look.label)
            t.text(p, rect, name, f, t.team_ink(QColor(e.color)), CENTER)
            p.restore()
        self.team_figures(p, lay, y, row, laps, penalty, total)

    def team_figures(
        self,
        p: QPainter,
        lay: TeamTable,
        y: float,
        row: StandingRow,
        laps: int,
        penalty: int,
        total: str | None,
    ) -> None:
        """A team row's figures at ``y``, each left out when it is 0 or None."""
        cell = QRectF(0, y, 0, lay.rh)
        # A status row shows its status and no figures, laps included.
        if laps and not row.status:
            # The laps alone: the points they earn are in the total.
            rect = cell.adjusted(lay.laps_r - lay.laps_col, 0, lay.laps_r, 0)
            t.text(p, rect, team_laps_text(laps), lay.num, t.GAIN if laps > 0 else t.LOSS, RIGHT)
        if lay.penalized and penalty and not row.status:
            # Written as a lap lost is, in the loss color: points taken.
            rect = cell.adjusted(lay.pen_r - lay.pen_col, 0, lay.pen_r, 0)
            color = t.LOSS if penalty < 0 else t.GAIN
            t.text(p, rect, lap_text(penalty), lay.num, color, RIGHT)
        if total is not None:
            rect = cell.adjusted(lay.total_r - lay.total_col, 0, lay.total_r, 0)
            t.text(p, rect, total, lay.total_f, t.TEXT, RIGHT)

    def team_turn(self, p: QPainter, area: QRectF, lay: TeamTable, rows: list, turn: Turn) -> None:
        """The start list clearing from the board, then the table coming in a row at a time.

        As on the rider table (``rider_turn``): the table comes in in the
        order its first score leaves it, so a slot's team can differ from
        the start list's, and a row crossing another would show two teams
        in one place, or one team twice on the board. The start list
        clears first, top to bottom, and the table's rows then fade in from
        the right on the cleared board. The rows stand as the first play
        starts from them, so its first frame moves nothing but its chip.
        """
        now = self.now()
        self.clear_picture(p, turn, scorebug.intro_clear(now - turn.start))
        ms = turn.row_ms(now)
        pitch = lay.rh + lay.gap
        labels = {row_key(r): label for r, label in zip(self.data.rows, lay.labels, strict=True)}
        for i, r in enumerate(self._turn_rows(rows, turn)):
            y = lay.rows_top + i * pitch
            k = scorebug.intro_row(ms, i)
            if k > 0:
                self.turn_arriving(p, k)
                if r.place:
                    rect = QRectF(area.x(), y, lay.rank_w, lay.rh)
                    ink = place_ink(str(r.place), r.leader)
                    self.place(p, rect, r.place, lay.place_f, ink, self._suffix)
                label = labels.get(row_key(r.row))
                self.team_row(
                    p, area, lay, y, rotation.NAMES, r.row, label, r.laps, r.penalty, r.total
                )
                p.restore()

    def _turn_rows(self, rows: list, turn: Turn) -> list[TurnRow]:
        """The table's rows as the turn shows them.

        In the first play's starting order and figures, so the turn hands
        over to the play with nothing jumping; the page's rows as they
        stand when nothing plays.
        """
        if not turn.plays:
            return [
                TurnRow(
                    r,
                    r.rank,
                    r.laps,
                    r.penalty,
                    r.status or total_text(r.total),
                    sprint_points(r),
                    r.rank == 1,
                )
                for r in rows
            ]
        play = turn.plays[0]
        scene = self._scenes[id(play)]
        ends = {row_key(r): r for r in scene.end.rows}
        steps = {s.key: s for s in play.steps}
        out = []
        for slot in range(turn.rows):
            k = play.at_before(slot)
            if k is None:
                break
            row = ends[k]
            place = scene.places.get(k, row.rank)
            step = steps.get(k)
            if step is None:
                figures = (row.laps, row.penalty, row.status or total_text(row.total))
                sprints = sprint_points(row)
            else:
                figures = (step.old_laps, scene.penalties.get(k, 0), total_text(step.old))
                sprints = scene.sprints.get(k, 0)
            out.append(TurnRow(row, place, *figures, sprints, k in scene.leaders))
        return out

    def team_play(
        self,
        p: QPainter,
        area: QRectF,
        lay: TeamTable,
        bottom: float,
        play: Play,
        frame: Frame,
        scene: Scene,
    ) -> None:
        """A score change's frame: rows where the frame puts them, then the slams on their totals.

        The rows and their figures are the scene's: a waiting play was
        built against the play ahead, so the newest payload's totals are
        not yet the ones in view. The places stay with their slots and
        turn to the new places as the rows slide. A row still coming in
        from the start list is drawn as far in as it is, as on the rider
        table (``_row_in``).
        """
        u = self.u
        pitch = lay.rh + lay.gap
        rows = {row_key(r): r for r in scene.end.rows}
        labels = {row_key(r): label for r, label in zip(self.data.rows, lay.labels, strict=True)}
        steps = {s.key: s for s in play.steps}
        since, per_page = self.since(), self.per_page()
        clip = len(play.before) > per_page
        if clip:
            # A row moving onto the page or off it slides in over the top or
            # under the last row, as its place says, and stays inside the rows.
            p.save()
            p.setClipRect(QRectF(0, lay.rows_top, self.width(), bottom - lay.rows_top))
        for k in paint_order(play):
            row = rows.get(k)
            came = self._row_in(k)
            if row is None or came <= 0:
                continue
            self.turn_arriving(p, came)
            y = lay.rows_top + frame.rows[k] * pitch
            i = max(0, play.slot_before(k))
            if not float(frame.rows[k]).is_integer():
                # As on the rider table: a row between slots clears its
                # pitch, so a row it passes over never shows in the gaps.
                fill = QRectF(lay.row_x, y - lay.gap / 2, area.right() - lay.row_x, pitch)
                p.fillRect(fill, t.BG)
            look = rotation.look(since, i, per_page) if self.rotates() else rotation.NAMES
            shown = frame.totals.get(k, row.total)
            total = None if k in frame.chips else (row.status or total_text(shown))
            step = steps.get(k)
            figures = partial(self.team_figures, p, lay, y, row)
            unveiled = self.unveiled(play, frame, scene, k, step)
            back, total = (total, None) if unveiled < 1 else (None, total)
            if step is None:
                self.team_row(
                    p, area, lay, y, look, row, labels.get(k), row.laps, row.penalty, total
                )
                self.unveil(p, unveiled, partial(figures, 0, 0, back))
                p.restore()
                continue
            # As on the rider table: the laps and penalty crossfade as the
            # chip slams, and the row itself never dims.
            pairs = [
                (step.old_laps, step.new_laps),
                (scene.penalties.get(k, 0), row.penalty),
            ]
            crossfades = play.quiet and back is None
            if crossfades:
                pairs.append((total_text(step.old), total_text(step.new)))
                total = None
            self.team_row(p, area, lay, y, look, row, labels.get(k), 0, 0, total)
            self.unveil(p, unveiled, partial(figures, 0, 0, back))
            fade_figures(
                p, frame.sides[k], pairs, figures if crossfades else partial(figures, total=None)
            )
            p.restore()
        if clip:
            p.restore()
        x, w = area.x(), lay.rank_w
        self.play_places(
            p, x, w, lay.rows_top, pitch, lay.rh, lay.place_f, play, frame, scene, self._suffix
        )
        for k, ms in frame.chips.items():
            y = lay.rows_top + frame.rows[k] * pitch
            cell = QRectF(lay.total_r - lay.total_col, y, lay.total_col, lay.rh)
            self.turn_arriving(p, self._row_in(k))
            self.total_change(p, cell, lay.total_f, steps[k], ms, u)
            p.restore()

    @staticmethod
    def unveiled(play: Play, frame: Frame, scene: Scene, k: Key, step: Step | None) -> float:
        """How strong ``k``'s total stands in a quiet move that took its chip away, 0 to 1.

        It comes back in from the strength it stood at under the chip over
        UNVEIL_MS, on an ease-out. A total whose value the move changes
        dips as every other changing figure does, so it stands at 1 here.
        """
        if not play.quiet or not scene.unveil or k not in scene.unveil:
            return 1.0
        if step is not None and step.old != step.new:
            return 1.0
        was = scene.unveil[k]
        return was + (1 - was) * ease_out(phase(frame.ms, 0, UNVEIL_MS))

    @staticmethod
    def unveil(p: QPainter, k: float, total: Callable[[], None]) -> None:
        """Draw a total coming back from under its chip at strength ``k``; nothing at 1, where the row drew it."""
        if k >= 1:
            return
        p.save()
        p.setOpacity(p.opacity() * k)
        total()
        p.restore()

    def total_change(
        self, p: QPainter, cell: QRectF, f: QFont, step: Step, ms: float, u: float
    ) -> None:
        """A TOTAL ``cell`` ``ms`` into its step: the old total knocked out, the chip, the new total.

        The total and the chip stand to the cell's right edge, and the new
        total rises in clipped to the cell; ``f`` is the total's font.
        """
        rh = cell.height()
        y = cell.y()
        # Every opacity here is within the painter's own.
        base = p.opacity()
        out = ease_out(phase(ms, 0, scorebug.OLD_OUT_MS))
        if out < 1:
            p.save()
            p.setOpacity(base * (1 - out))
            t.text(
                p, cell.translated(0, out * OLD_DROP * rh), total_text(step.old), f, t.TEXT, RIGHT
            )
            p.restore()
        rise = ease_out(phase(ms, scorebug.SWAP_AT_MS, scorebug.SWAP_MS))
        if rise > 0:
            p.save()
            p.setClipRect(cell)
            p.setOpacity(base * rise)
            moved = cell.translated(0, (1 - rise) * NEW_RISE * rh)
            t.text(p, moved, total_text(step.new), f, t.TEXT, RIGHT)
            p.restore()
        chip_f = t.font(max(f.pixelSize() * CHIP_TYPE, t.MIN_PX * u), t.HEAVY, tabular=True)
        w = t.text_width(step.text, chip_f) + CHIP_PAD * f.pixelSize()
        h = CHIP_HEIGHT * rh
        rect = QRectF(cell.right() - w, y + (rh - h) / 2, w, h)
        # A gain in the accent, a loss (a lap lost, a penalty) in the loss red.
        fill, ink = (t.ACCENT, t.ACCENT_INK) if step.gain else (t.OUT, t.TEXT)
        score_chip(p, rect, step.text, chip_f, fill, ink, ms, rh, u)

    def team_riders(self, p: QPainter, band: QRectF, e: Entry, lay: TeamTable) -> None:
        """A team's two riders side by side, a quiet rule between them.

        Each is the surname, with Bibs and Names after the rider's plate,
        or with Bibs Only the plate alone. A rider with no bib yet keeps
        the plate's slot with Bibs and Names, so the surnames keep one
        column, and is named with Bibs Only, never shown an empty plate,
        as on the start list. The strings and their sizes are the
        layout's (``team_table_layout``), so a frame measures nothing.
        """
        u = self.u
        if lay.stacked and not self.bibs_only:
            self.stacked_riders(p, band, e, lay)
            return
        shown = self._shown_riders(e, lay)
        if len(shown) > 1:
            team_rows.paint_rider_rule(
                p, band, lay.names_x + lay.half - team_rows.RIDER_GAP * u / 2, u
            )
        for k, (last, f) in enumerate(shown):
            x = lay.names_x + k * lay.half
            room = max(0.0, lay.half - team_rows.RIDER_GAP * u)
            bib = e.bibs[k] if k < len(e.bibs) else ""
            if self.bibs_only and bib:
                ph = lay.plate_h
                t.plate(p, QRectF(x, band.center().y() - ph / 2, t.plate_width(ph), ph), bib)
                continue
            if lay.names_plate_h:
                ph = lay.names_plate_h
                pw = t.plate_width(ph)
                if bib:
                    t.plate(p, QRectF(x, band.center().y() - ph / 2, pw, ph), bib)
                x += pw + team_rows.PLATE_GAP * u
                room -= pw + team_rows.PLATE_GAP * u
            rect = QRectF(x, band.y(), room, band.height())
            t.text(p, rect, t.elide(last, room, f), f, t.TEXT)

    def stacked_riders(self, p: QPainter, band: QRectF, e: Entry, lay: TeamTable) -> None:
        """A tall row's two riders one above the other, each across the whole names area.

        Both lines stand on the baselines the table's surname size gives
        them, centered by their capitals, so a long surname shrunk alone
        sits on its neighbors' line; each plate is centered on its line's
        capitals.
        """
        u = self.u
        shown = self._shown_riders(e, lay)
        room = max(0.0, lay.zone_r - lay.names_x)
        fm = QFontMetricsF(lay.surname_f)
        box = QRectF(lay.names_x, band.y(), room, band.height())
        lines = t.stacked_lines(box, lay.surname_f, 2)
        for k, (last, f) in enumerate(shown):
            base = lines[k].y() + fm.ascent()
            x, w = lay.names_x, room
            bib = e.bibs[k] if k < len(e.bibs) else ""
            if lay.names_plate_h:
                ph = lay.names_plate_h
                pw = t.plate_width(ph)
                mid = base - fm.capHeight() / 2
                if bib:
                    t.plate(p, QRectF(x, mid - ph / 2, pw, ph), bib)
                x += pw + team_rows.PLATE_GAP * u
                w -= pw + team_rows.PLATE_GAP * u
            fk = QFontMetricsF(f)
            rect = QRectF(x, base - fk.ascent(), w, fk.height())
            t.text(p, rect, t.elide(last, w, f), f, t.TEXT)

    @staticmethod
    def _shown_riders(e: Entry, lay: TeamTable) -> list[tuple[str, QFont]]:
        """The row's surnames as the layout measured them, or plain for a row it did not."""
        shown = lay.riders.get(tuple(e.bibs))
        if shown is None:
            # A row the layout was not measured on (a play's older table).
            lasts = team_rows.entry_surnames(e.names, e.surnames)
            shown = [
                (team_rows.split_name(n, s)[1], lay.surname_f)
                for n, s in zip(e.names[:2], lasts, strict=False)
            ]
        return shown

    def team_table_layout(
        self,
        area: QRectF,
        d: Standings,
        n: int,
        bottom: float,
        decided: bool | None = None,
        penalized: bool | None = None,
    ) -> TeamTable:
        """The Madison table's rows, columns and fonts for this payload on this board.

        ``decided`` words the places as ordinals and ``penalized`` opens the
        PENALTY column; unless given, each stands as the payload says.

        The rows share the page down to TEAM_FILL_LEAST rows' worth, each
        page set for a full page's rows. Every column and size is measured
        over every row, not the page's, so nothing moves as the page
        turns, and the sizes are decided as though a lap, a penalty, and
        ordinal places stood, so the first lap gained, the first penalty
        given, or the race being decided never steps the totals or the
        surnames down while the riders read them. The total is sized from
        the row's height and its column's width alone; the names take
        what the place, the block, and the figures leave.
        """
        u = self.u
        # The rows take the page from its top: there is no heading row.
        rows_top = area.y()
        gap = team_rows.ROW_GAP * u
        rh = team_rows.stacked_row_h(bottom - rows_top, n, u, TEAM_FILL_LEAST)
        # A PENALTY column opens only while a placed row carries one, as on
        # the rider table, and a status row opens none.
        if penalized is None:
            penalized = self.penalized()
        ordinals = self.ordinals(d) if decided is None else decided
        # Sized on the whole table, the rows off the track included, so
        # their return on the result never steps the page down.
        whole = self.sized(d).rows
        floor = t.MIN_PX * u

        def widest(strings, f: QFont) -> float:
            return max((t.text_width(s, f) for s in strings if s), default=0.0)

        places = [ordinal(r.rank) if ordinals else str(r.rank) for r in whole]
        decided = [ordinal(r.rank) for r in whole]
        totals = [total_text(r.total) for r in whole if not r.status]
        fig_gap = FIGURE_GAP * u
        total_r = area.right() - TEAM_FIGURE_PAD * u

        # The total: TEAM_FIGURE_SHARE of the row, or smaller where its
        # widest sample would take more than TEAM_TOTAL_SHARE of the page.
        most_col = area.width() * TEAM_TOTAL_SHARE
        big_px = rh * TEAM_FIGURE_SHARE
        sample = widest(TOTAL_SAMPLES, t.font(big_px, t.HEAVY, tabular=True))
        if sample > most_col:
            big_px = big_px * most_col / sample
            # Text width is not exactly linear in pixel size (hinting).
            while widest(TOTAL_SAMPLES, t.font(big_px, t.HEAVY, tabular=True)) > most_col:
                big_px -= 1
        total_f = t.font(big_px, t.HEAVY, tabular=True)
        # The laps and penalty keep pace with the total, never under the
        # floor and never past TEAM_LAPS_MOST.
        laps_px = big_px * TEAM_LAPS_SHARE / TEAM_FIGURE_SHARE
        num = t.font(
            min(max(min(48 * u, rh * 0.7), laps_px), TEAM_LAPS_MOST * u), t.BOLD, tabular=True
        )
        # A column is as wide as its widest figure, the samples standing
        # in for a lap or a penalty not yet given. The feed leaves a
        # status row off the board; a page given one keeps the word clear
        # of the figures beside it.
        total_col = widest([*totals, *TOTAL_SAMPLES, *(r.status for r in whole)], total_f)
        shown_laps = [team_laps_text(r.laps) for r in whole if not r.status]
        shown_pens = [lap_text(r.penalty) for r in d.rows if not r.status]
        laps_col = widest([*shown_laps, *LAP_SAMPLES], num)
        pen_col = widest([*shown_pens, *PENALTY_SAMPLES], num)
        pen_r = total_r - total_col - fig_gap
        reserve_laps_r = pen_r - pen_col - fig_gap
        laps_r = reserve_laps_r if penalized else pen_r

        # The place matches the total's scale until its column would pass
        # TEAM_PLACE_SHARE of the page: a decided two-team field sets "2nd"
        # at a row's height, which would take the names' room. It is set
        # at the size its ordinals will take, so the race being decided
        # never steps it down.
        place_f = t.font(big_px * TEAM_PLACE_SCALE, t.HEAVY, tabular=True)
        most_place = area.width() * TEAM_PLACE_SHARE - 32 * u
        reserved = widest([*places, *decided], place_f)
        if reserved > most_place:
            place_f = t.font(place_f.pixelSize() * most_place / reserved, t.HEAVY, tabular=True)
            reserved = widest([*places, *decided], place_f)
        reserve_rank_w = max(80 * u, reserved + 32 * u)
        rank_w = max(80 * u, widest(places, place_f) + 32 * u)
        reserve_row_x = area.x() + reserve_rank_w
        row_x = area.x() + rank_w

        # The block keeps one width through the race: BLOCK_SHARE of the
        # row the decided places leave.
        foot = team_rows.block_foot(QRectF(0, 0, area.right() - reserve_row_x, rh))
        plated = not self.bibs_only and self.show_bibs
        zone_r = laps_r - laps_col - COLOR_ZONE_GAP * u
        reserve_zone_r = reserve_laps_r - laps_col - COLOR_ZONE_GAP * u

        # Each rider's surname as the row shows it.
        shared = team_rows.shared_surnames(r.entry for r in whole)
        shown = {
            row_key(r): [
                team_rows.row_surname(name, last, shared)
                for name, last in zip(
                    r.entry.names[:2],
                    team_rows.entry_surnames(r.entry.names, r.entry.surnames),
                    strict=False,
                )
            ]
            for r in whole
        }
        usual = [s for ss in shown.values() for s in ss if len(s) <= LONG_SURNAME]

        def plan(stacked: bool) -> tuple[float, float, float, float]:
            """(surname px, the names' lead past the row's left end, plate height, a name's room).

            Side by side, each rider has half the names' area; stacked,
            each has a line of all of it. The room is what a penalty and
            ordinal places would leave, so neither steps the surnames
            down when it comes. The block's right edge leans right as it
            rises, so a tall row's names and plates, at their largest,
            step right of it, and a short row's stay where they are.
            """
            most = min(rh * TEAM_SURNAME_SHARE, team_rows.START_SURNAME_MOST * u)
            if stacked:
                most = team_rows.START_SURNAME_MOST * u
                while most > floor and stack_tall(most) > rh * TEAM_STACK_HEIGHT:
                    most -= 1

            def plate(px: float) -> float:
                if not plated:
                    return 0.0
                ph = min(px * TEAM_PLATE_OVER_SURNAME, rh * team_rows.PLATE_SHARE)
                ph = min(ph, team_rows.PLATE_MOST * u)
                return min(ph, t.STACK_LEADING * px * TEAM_STACK_PLATE) if stacked else ph

            fm = QFontMetricsF(t.font(most, t.HEAVY))
            if stacked:
                rise = (fm.capHeight() + t.STACK_LEADING * most) / 2
                plate_top = t.STACK_LEADING * most / 2 + plate(most) / 2
            else:
                rise = fm.capHeight() - (fm.ascent() - fm.descent()) / 2
                plate_top = plate(most) / 2
            shift = team_rows.clearance(rh, max(rise, plate_top), u)
            if self.bibs_only:
                big = min(rh * team_rows.BIBS_ONLY_PLATE_SHARE, team_rows.BIBS_ONLY_PLATE_MOST * u)
                shift = max(shift, team_rows.clearance(rh, big / 2, u))
            lead = foot + team_rows.ROW_PAD * u + shift
            area_w = max(0.0, reserve_zone_r - reserve_row_x - lead)
            room = area_w if stacked else max(0.0, area_w / 2 - team_rows.RIDER_GAP * u)

            def need(px: float) -> float:
                w = widest(usual, t.font(px, t.HEAVY))
                if plated:
                    w += t.plate_width(plate(px)) + team_rows.PLATE_GAP * u
                return w

            px = max(floor, most)
            while px > floor and need(px) > room:
                px = max(floor, px - 1)
            names_room = room
            if plated:
                names_room -= t.plate_width(plate(px)) + team_rows.PLATE_GAP * u
            return px, lead, plate(px), names_room

        def stack_tall(px: float) -> float:
            """Two stacked surnames' height, first capitals to last descenders, at ``px``."""
            fm = QFontMetricsF(t.font(px, t.HEAVY))
            return fm.capHeight() + t.STACK_LEADING * px + fm.descent()

        def cut(p: tuple[float, float, float, float]) -> int:
            """How many surnames would be cut even at the floor."""
            f = t.font(floor, t.HEAVY)
            return sum(t.text_width(s, f) > p[3] for ss in shown.values() for s in ss)

        side = plan(False)
        stack = plan(True)
        # A row stacks its riders, one a line, where that sets them
        # TEAM_STACK_GAIN larger, a small field's tall rows, or where side
        # by side would cut most of the field's surnames and stacked cuts
        # fewer. One long surname never decides it: it shrinks alone.
        # Bibs Only's plates stay side by side, where they are already
        # large.
        side_cut, stack_cut = cut(side), cut(stack)
        riders = sum(len(ss) for ss in shown.values())
        stacked = not self.bibs_only and (
            stack[0] >= TEAM_STACK_GAIN * side[0]
            or (2 * side_cut > riders and stack_cut < side_cut)
        )
        surname_px, lead, names_plate_h, names_room = stack if stacked else side
        room = side[3] + (t.plate_width(side[2]) + team_rows.PLATE_GAP * u if plated else 0)
        surname_f = t.font(surname_px, t.HEAVY)
        names_x = row_x + lead
        half = max(0.0, (zone_r - names_x) / 2)

        # Each surname's size: the table's, or for a long one smaller,
        # alone, down to the floor.
        riders: dict[Key, list[tuple[str, QFont]]] = {}
        for k, strings in shown.items():
            sized = []
            for s in strings:
                f = surname_f
                w = t.text_width(s, f)
                if w > names_room > 0:
                    px = max(round(floor), math.floor(f.pixelSize() * names_room / w))
                    f = t.font(px, t.HEAVY)
                    # Text width is not exactly linear in pixel size (hinting).
                    while f.pixelSize() > round(floor) and t.text_width(s, f) > names_room:
                        f = t.font(f.pixelSize() - 1, t.HEAVY)
                sized.append((s, f))
            riders[k] = sized

        plate_most = min(
            rh * team_rows.BIBS_ONLY_PLATE_SHARE,
            team_rows.BIBS_ONLY_PLATE_MOST * u,
            room / t.plate_width(1.0),
        )
        # Every block's name at one size, the size the longest needs, never
        # larger than the surnames; with Bibs Only, whose plates stand in
        # for them, never larger than the surnames' share of the row.
        most = surname_px
        if self.bibs_only:
            most = min(rh * TEAM_SURNAME_SHARE, team_rows.START_SURNAME_MOST * u)
        block_px = team_rows.block_name_px(
            [r.entry.team or "" for r in whole], rh, foot, most, floor
        )
        block_f = t.font(block_px, team_rows.BLOCK_WEIGHT)

        # The color view's team name: as large as its share of the row
        # while it fits the area, then smaller down to the floor, then cut.
        # Like the surnames and the plates, it is sized for the area a
        # penalty and ordinal places would leave, and placed in the area
        # drawn, so neither steps it down when it comes. The room is
        # inside the color's square left end and its slanted right end
        # where it crosses the row's middle, as the name is placed
        # (``team_row``).
        run = t.SLANT * rh
        label_room = reserve_zone_r - reserve_row_x - 2 * team_rows.ROW_PAD * u - run / 2
        labels = []
        for r in d.rows:
            name = r.entry.team or ""
            f = t.font(rh * TEAM_LABEL_SHARE, t.HEAVY)
            w = t.text_width(name, f)
            if w > label_room > 0:
                f = t.font(max(floor, f.pixelSize() * label_room / w), t.HEAVY)
                # Text width is not exactly linear in pixel size (hinting).
                while f.pixelSize() > round(floor) and t.text_width(name, f) > label_room:
                    f = t.font(f.pixelSize() - 1, t.HEAVY)
            labels.append((name, f))
        return TeamTable(
            rows_top=rows_top,
            rh=rh,
            gap=gap,
            row_x=row_x,
            rank_w=rank_w,
            place_f=place_f,
            total_f=total_f,
            num=num,
            total_r=total_r,
            total_col=total_col,
            pen_r=pen_r,
            pen_col=pen_col,
            laps_r=laps_r,
            laps_col=laps_col,
            penalized=penalized,
            zone_r=zone_r,
            names_x=names_x,
            half=half,
            surname_f=surname_f,
            plate_h=plate_most,
            labels=labels,
            block_foot=foot,
            block_f=block_f,
            riders=riders,
            names_plate_h=names_plate_h,
            stacked=stacked,
            ordinal_w=widest(decided, place_f),
        )


# The closest the result's rows below the podium are set: a 72 px row
# keeps the bib plate's digits at the design's floor.
REST_PITCH = 72
# How the result makes room for a long field, in order: a smaller podium
# first, then a third column below it. Sixteen riders (a full field at
# 166 m) take the smaller podium; 24 (a 250 m track) the third column.
FINISH_PLANS = ((136, 2), (112, 2), (112, 3))
# The least result whose rows share the page: a smaller one is set as
# this many places would be, so a podium of three is not one huge band.
FINISH_FILL_LEAST = 5
# Between a place and its row on the result, as the table's place stands
# left of its row.
PLACE_GAP = 20
# The places the rows below the podium may show (FINISH_PLANS' last plan
# holds 24). Until a result is decided its place column is as wide as the
# widest of them, so the rows hold still while a Win-and-Out's bells
# decide its places; a decided result's places stand, so its column is as
# wide as they need.
REST_PLACES = range(4, 28)
# Between an entry and its row's rounded right end, as on a list's rows.
ROW_END_PAD = 18
# A row below the podium has no bar, so its entry has that room. Its
# place, its square end, and its entry sit this close, and a cut name
# runs nearly to its rounded end, so 24 places in three columns on a 4:3
# board show as much of each name as a plain column of names would.
REST_PLACE_GAP = 8
REST_LEAD = 8
REST_END_PAD = 6


# A total on the result stands this far in from its row's rounded end, as
# the rider table's TOTAL does, and this far right of the entry beside it.
TOTAL_END_PAD = 20
TOTAL_GAP = 32


class FinishPage(Page):
    """A race's result: a podium of three, the rest in columns.

    Every place is a rider row (design section 10), its place standing
    left of it as on the table: the podium's bars are the accent, as
    1st is. The rows below the podium have no bar, so their names have
    its room: a bar there would say nothing. A result that stands on
    points (a Points Race or a Tempo Race, shown from the standings page)
    gives each place its total at the row's end; the names give way to it.
    ``arrival_ms`` is how far its rows have come in on the board's turn
    to it (``scorebug.intro_row``), the podium first and then the rows
    below a line at a time; None draws the page at rest.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # The page's growth over its base sizes (``growth``): every size
        # on the page is its base times this, so the podium and the rows
        # below it keep their proportions as a small result fills the page.
        self.g = 1.0
        # The last growth and what it was worked out for, as on the start list.
        self._growth: tuple[tuple, float] | None = None
        # The places the rows below the podium measure their column by.
        self.rest_places: list[int] | range = REST_PLACES
        self.arrival_ms: float | None = None

    def plan(self, area: QRectF, d: Finish) -> tuple[float, int, list[Placing]]:
        """The podium's base row height, the columns below it, and the places they show.

        Below the podium every row keeps REST_PITCH, so the plates (what
        the stands match to the track) stay readable. A long result takes
        room from the podium, then opens a third column; only past that
        (more than 24 places) does it leave off its last places.
        """
        u = self.u
        rest = d.placings[3:]
        for big, cols in FINISH_PLANS:
            big_h = big * u
            room = area.bottom() - area.y() - 3 * big_h - 30 * u
            per_col = max(1, int(room // (REST_PITCH * u)))
            if math.ceil(len(rest) / cols) <= per_col:
                break
        return big, cols, rest[: cols * per_col]

    def turn_rows(self, area: QRectF) -> int:
        """The lines the result comes in by: each podium row, then each line of the rows below."""
        _big, cols, rest = self.plan(area, self.data)
        return len(self.data.placings[:3]) + math.ceil(len(rest) / cols)

    def _arriving(self, p: QPainter, slot: int) -> bool:
        """Whether line ``slot`` has begun to come in; when it has and is still coming,
        the painter is set for it (``turn_arriving``) and the caller restores it."""
        if self.arrival_ms is None:
            return True
        k = scorebug.intro_row(self.arrival_ms, slot)
        if k <= 0:
            return False
        self.turn_arriving(p, k)
        return True

    def _arrived(self, p: QPainter) -> None:
        if self.arrival_ms is not None:
            p.restore()

    def paint(self, p: QPainter, area: QRectF) -> None:
        d: Finish = self.data
        u = self.u
        podium = d.placings[:3]
        y = area.y()
        big, cols, rest = self.plan(area, d)
        decided = d.header.status in DECIDED
        self.rest_places = [pl.place for pl in rest] if decided and rest else REST_PLACES
        key = (area.width(), area.height(), u, self.rider_label, d)
        if self._growth is None or self._growth[0] != key:
            g = self.growth(area, d, podium, rest, big, cols)
            self._growth = ((*key[:-1], copy.deepcopy(d)), g)
        self.g = g = self._growth[1]
        big_h = big * u * g
        teams = any(pl.entry.color for pl in podium)
        totals = [pl.total for pl in podium]
        entry = self.podium_rect(area, y, big, g, teams, totals)
        self.team_fill = TEAM_FILL
        podium_scale = self.entry_scale(
            [pl.entry for pl in podium],
            entry,
            64 * u * g,
            False,
            laps=[pl.laps for pl in podium],
        )
        place_f = t.font(72 * u * g, t.HEAVY, tabular=True)
        dpr = self.devicePixelRatioF()
        for i, pl in enumerate(podium):
            if not self._arriving(p, i):
                y += big_h
                continue
            band = self.podium_band(area, y, big, g)
            bar = t.ACCENT.name()
            team_rows.paint_band(p, band, bar, u, slant=t.SLANT, texture=self.texture, dpr=dpr)
            color = t.ACCENT if pl.place == 1 else t.TEXT
            t.text(
                p,
                QRectF(area.x(), y, band.x() - area.x(), band.height()),
                ordinal(pl.place),
                place_f,
                color,
            )
            self.entry_line(
                p,
                entry.translated(0, y - area.y()),
                pl.entry,
                64 * u * g,
                two_line_names=False,
                scale=podium_scale,
                laps=pl.laps,
            )
            if pl.total:
                # In the podium's heavy type, the winner's in the accent as "1st" is.
                cell = band.adjusted(0, 0, -TOTAL_END_PAD * u * g, 0)
                t.text(p, cell, pl.total, place_f, color, RIGHT)
            self._arrived(p)
            y += big_h
        if not rest:
            return
        y += 30 * u * g
        per_col = math.ceil(len(rest) / cols)
        gap = (56 if cols == 2 else 40) * u
        col_w = (area.width() - gap * (cols - 1)) / cols
        rh = min(84 * u * g, (area.bottom() - y) / per_col)
        rest = self.blocks_alone(rest)
        teams = any(pl.entry.color for pl in rest)
        # Blocks alone in two columns: at their names, so the lap chips
        # sit beside them rather than at the far end of a bar.
        self.team_fill = 0.0
        scale = self.rest_scale(rest, QRectF(0, y, col_w, rh), teams)
        total_w = self.totals_w([pl.total for pl in rest], self._rest_total_font())
        for line in range(per_col):
            if not self._arriving(p, len(podium) + line):
                continue
            for c in range(cols):
                i = c * per_col + line
                if i < len(rest):
                    x = area.x() + c * (col_w + gap)
                    cell = QRectF(x, y + line * rh, col_w, rh)
                    self.small_placing(p, cell, rest[i], scale, teams, total_w)
            self._arrived(p)

    def podium_band(self, area: QRectF, y: float, big: float, g: float) -> QRectF:
        """A podium row at growth ``g``: from just past the widest podium place to the page's edge."""
        u = self.u
        f = t.font(72 * u * g, t.HEAVY, tabular=True)
        left = area.x() + max(t.text_width(ordinal(k), f) for k in (1, 2, 3)) + PLACE_GAP * u * g
        return QRectF(left, y, area.right() - left, (big - 14) * u * g)

    @staticmethod
    def totals_w(totals: list[str], f: QFont) -> float:
        """The widest of ``totals`` in ``f``; 0 for a result with none."""
        return max((t.text_width(s, f) for s in totals if s), default=0.0)

    def podium_rect(
        self,
        area: QRectF,
        y: float,
        big: float,
        g: float,
        teams: bool = False,
        totals: list[str] | None = None,
    ) -> QRectF:
        """A podium entry at growth ``g``: its row less a margin, clear of the bar at its largest.

        The entry fills its row less a margin, so the podium's plates are
        a size with the names beside them. With ``totals``, the entry ends
        TOTAL_GAP short of the widest of them, so a name gives way to a
        total and never the reverse.
        """
        u = self.u
        band = self.podium_band(area, y, big, g)
        h = (big - 28) * u * g
        lead = self.bar_lead(band.height(), h, 64 * u * g, teams)
        x = band.x() + lead
        right = band.right() - ROW_END_PAD * u
        total_w = self.totals_w(totals or [], t.font(72 * u * g, t.HEAVY, tabular=True))
        if total_w:
            right = band.right() - (TOTAL_END_PAD + TOTAL_GAP) * u * g - total_w
        return QRectF(x, y + 7 * u * g, max(0.0, right - x), h)

    def growth(
        self,
        area: QRectF,
        d: Finish,
        podium: list[Placing],
        rest: list[Placing],
        big: float,
        cols: int,
    ) -> float:
        """How much larger than its base sizes a small result is set, 1 for a full one.

        The podium and the rows below it share the page as a result of
        FINISH_FILL_LEAST places would, and grow as one while every name
        on the page fits whole at its size, beside its total, and the
        rows below the podium are no shorter than at the base sizes; a
        result that needs the smaller podium or a third column is set at
        its base sizes. Only a decided result grows: a Win-and-Out shows
        its places here as the bells decide them, and sized by the places
        so far it would step down with every bell.
        """
        u = self.u
        if (big, cols) != FINISH_PLANS[0] or d.header.status not in DECIDED:
            return 1.0
        rows = math.ceil(max(len(rest), FINISH_FILL_LEAST - 3) / cols)
        base = (3 * big + 30 + rows * REST_PITCH) * u
        g = area.height() / base
        gap = 56 * u
        col_w = (area.width() - gap * (cols - 1)) / cols
        alone = self.blocks_alone(rest)
        per_col = max(1, math.ceil(len(rest) / cols))
        teams = any(pl.entry.color for pl in podium)
        rest_teams = any(pl.entry.color for pl in alone)
        totals = [pl.total for pl in podium]

        def rest_h(g: float) -> float:
            below = area.bottom() - area.y() - (3 * big + 30) * u * g
            return min(84 * u * g, below / per_col)

        while g > 1.0:
            # The name's own rect, less its margin, as well as the band.
            if alone and rest_h(g) - 12 * u * g < rest_h(1.0) - 12 * u:
                g = max(1.0, g * 0.96)
                continue
            self.team_fill = TEAM_FILL
            whole = (
                self.entry_scale(
                    [pl.entry for pl in podium],
                    self.podium_rect(area, 0, big, g, teams, totals),
                    64 * u * g,
                    False,
                    laps=[pl.laps for pl in podium],
                )
                >= 1.0
            )
            if whole and alone:
                self.g = g
                self.team_fill = 0.0
                whole = self.rest_scale(alone, QRectF(0, 0, col_w, rest_h(g)), rest_teams) >= 1.0
            if whole:
                return g
            g = max(1.0, g * 0.96)
        return 1.0

    def blocks_alone(self, rest: list[Placing]) -> list[Placing]:
        # Teams below the podium are their color and name: the pair, at
        # this size, would be cut to fragments.
        return [
            replace(pl, entry=replace(pl.entry, names=[])) if pl.entry.color else pl for pl in rest
        ]

    def _rest_place_font(self) -> QFont:
        return t.font(38 * self.u * self.g, t.BOLD, tabular=True)

    def _rest_total_font(self) -> QFont:
        """A total below the podium: heavy, as the podium's are, at the rows' size."""
        return t.font(38 * self.u * self.g, t.HEAVY, tabular=True)

    def rest_band(self, r: QRectF) -> QRectF:
        """The row below the podium in the slot ``r``: past the widest place, to the column's end."""
        f = self._rest_place_font()
        place_w = max(t.text_width(ordinal(k), f) for k in self.rest_places)
        left = r.x() + place_w + REST_PLACE_GAP * self.u * self.g
        gap = band_gap(r.height(), self.u)
        return QRectF(left, r.y() + gap / 2, r.right() - left, r.height() - gap)

    def rest_scale(self, rest: list[Placing], r: QRectF, teams: bool) -> float:
        """One scale for the rows below the podium in slots like ``r``.

        A row tied onto the podium has a bar, so less room for its name;
        the scale suits it as well as the rows without one. Every name is
        measured beside the widest total below the podium.
        """
        u = self.u * self.g
        total_w = self.totals_w([pl.total for pl in rest], self._rest_total_font())
        scale = 1.0
        for barred in (False, True):
            rows = [pl for pl in rest if (pl.place <= 3) == barred]
            if rows:
                scale = min(
                    scale,
                    self.entry_scale(
                        [pl.entry for pl in rows],
                        self._small_name_rect(r, teams, barred, total_w),
                        38 * u,
                        False,
                        laps=[pl.laps for pl in rows],
                    ),
                )
        return scale

    def _small_name_rect(
        self, r: QRectF, teams: bool = False, barred: bool = False, total_w: float = 0.0
    ) -> QRectF:
        """A row's entry below the podium: clear of its bar when ``barred``.

        Without a bar the entry stands REST_LEAD from the row's square
        left end and runs to REST_END_PAD from its rounded right end. With
        a total ``total_w`` wide, it ends TOTAL_GAP short of the total.
        """
        u = self.u * self.g
        band = self.rest_band(r)
        h = r.height() - 12 * u
        if barred:
            x = band.x() + self.bar_lead(band.height(), h, 38 * u, teams)
            end = ROW_END_PAD * self.u
        else:
            x = band.x() + REST_LEAD * u
            end = REST_END_PAD * u
        if total_w:
            end = (TOTAL_END_PAD + TOTAL_GAP) * u + total_w
        return QRectF(x, r.y() + 6 * u, max(0.0, band.right() - end - x), h)

    def small_placing(
        self,
        p: QPainter,
        r: QRectF,
        pl: Placing,
        scale: float,
        teams: bool = False,
        total_w: float = 0.0,
    ) -> None:
        u = self.u * self.g
        band = self.rest_band(r)
        # A rider tied onto the podium below its first three rows is on
        # the podium, so takes its accent bar; the other rows have none.
        podium = pl.place <= 3
        team_rows.paint_band(
            p,
            band,
            t.ACCENT.name() if podium else None,
            self.u,
            slant=t.SLANT,
            texture=self.texture,
            dpr=self.devicePixelRatioF(),
        )
        t.text(
            p,
            QRectF(r.x(), r.y(), band.x() - r.x(), r.height()),
            ordinal(pl.place),
            self._rest_place_font(),
            t.MUTED,
        )
        self.entry_line(
            p,
            self._small_name_rect(r, teams, podium, total_w),
            pl.entry,
            38 * u,
            two_line_names=False,
            scale=scale,
            laps=pl.laps,
        )
        if pl.total:
            cell = QRectF(band.x(), r.y(), band.width() - TOTAL_END_PAD * u, r.height())
            ink = t.ACCENT if pl.place == 1 else t.TEXT
            t.text(p, cell, pl.total, self._rest_total_font(), ink, RIGHT)


# The closest the Between page sets two lines of names: the pitch of a
# ten-rider list, where a 40 px name and its plate still have air.
ROSTER_PITCH = 58


class BetweenPage(Page):
    def paint(self, p: QPainter, area: QRectF) -> None:
        d: Between = self.data
        u = self.u
        gap = 80 * u
        # With no result yet (the first race of the night) there is no
        # Last result column to keep: an empty half of the screen reads as
        # broken, so the next race takes the whole width.
        has_last = bool(d.last_title or d.last_placings)
        left_w = area.width() * 0.56 if has_last else area.width()
        left = QRectF(area.x(), area.y(), left_w, area.height())
        right = QRectF(left.right() + gap, area.y(), area.width() - left_w - gap, area.height())

        self.section_label(p, left.x(), left.y(), "Up next", t.ACCENT)
        y = left.y() + 50 * u
        t.text(
            p,
            QRectF(left.x(), y, left.width(), 110 * u),
            d.next_title,
            t.font(92 * u, t.HEAVY),
            t.TEXT,
            shrink=True,
        )
        y += 124 * u
        x = left.x()
        # The group and the kind of race at the board's minimum, like the
        # top bar's: sized from a 52 px chip the type would be 29 px.
        chip_h = lap_chip_height(u)
        if d.next_group:
            x += t.accent_chip(p, x, y, chip_h, d.next_group) + 24 * u
        if d.next_detail:
            t.text(
                p,
                QRectF(x, y, left.right() - x, chip_h),
                d.next_detail,
                t.font(t.MIN_PX * u, t.SEMI),
                t.MUTED,
            )
        y += 100 * u
        n = len(d.next_roster)
        if n:
            # Rows never closer than ROSTER_PITCH: a big field takes more
            # columns, and what still does not fit is left off rather than
            # drawn over itself (design section 10: drop, never shrink).
            col_gap = 48 * u
            avail = left.bottom() - y
            per_col = max(1, int(avail // (ROSTER_PITCH * u)))
            most_cols = 3 if not has_last else 2
            # Enough columns for full-pitch rows when the width allows,
            # since the plate grows with the row.
            roomy = max(1, int(avail // (96 * u)))
            cols = min(most_cols, max(-(-n // per_col), -(-n // roomy)))

            def grid(cols: int) -> tuple[int, float, float]:
                rows = min(per_col, -(-n // cols))
                rh = min(96 * u, avail / rows)
                return rows, rh, (left.width() - (cols - 1) * col_gap) / cols

            if any(e.color for e in d.next_roster):
                # A team list takes fewer, wider columns when a column
                # would cut a team name: eight long names in two columns
                # would cut "Hamtramck Velo Collective" with room below to spare.
                best = (-1, cols)
                for c in range(cols, 0, -1):
                    rows, rh, col_w = grid(c)
                    if rows * c < min(n, per_col * cols):
                        break
                    rect = QRectF(0, 0, col_w, rh - 10 * u)
                    best = max(best, (self.team_fit(d.next_roster, rect, 40 * u, False), c))
                cols = best[1]
            rows, rh, col_w = grid(cols)
            shown = d.next_roster[: rows * cols]
            first = QRectF(left.x(), y, col_w, rh - 10 * u)
            # Teams in narrow columns are their color and name, as below
            # the podium: "L. Ferreira ..." tells the stands nothing. The
            # list's layout leaves the riders off when they would be cut
            # (``team_layout``), and the block then has the column.
            scale = self.entry_scale(shown, first, 40 * u, False)
            for i, e in enumerate(shown):
                col, row = divmod(i, rows)
                x = left.x() + col * (col_w + col_gap)
                r = QRectF(x, y + row * rh, col_w, rh - 10 * u)
                self.entry_line(p, r, e, 40 * u, two_line_names=False, scale=scale)

        if not has_last:
            return
        p.setPen(QPen(t.RULE, 2 * u))
        p.drawLine(
            int(right.x() - gap / 2), int(area.y()), int(right.x() - gap / 2), int(area.bottom())
        )

        self.section_label(p, right.x(), right.y(), "Last result")
        y = right.y() + 50 * u
        t.text(
            p,
            QRectF(right.x(), y, right.width(), 80 * u),
            d.last_title,
            t.font(56 * u, t.BOLD),
            t.TEXT,
            shrink=True,
        )
        y += 88 * u
        if d.last_group:
            t.chip(p, right.x(), y, lap_chip_height(u), d.last_group, t.RULE, t.TEXT)
        y += 96 * u
        # The top of the last result, as many places as fit at a readable
        # pitch; the rest of it is on the sheet.
        fit = max(1, int((right.bottom() - y) // (ROSTER_PITCH * u)))
        placings = d.last_placings[:fit]
        n = len(placings)
        if n:
            rh = min(88 * u, (right.bottom() - y) / n)
            # Rows take most of their pitch, so a plate in a tight list
            # still shows its digits rather than a white sliver.
            vpad = rh * 0.08
            first = QRectF(right.x() + 106 * u, y + vpad, right.width() - 106 * u, rh - 2 * vpad)
            entries = [pl.entry for pl in placings]
            scale = self.entry_scale(entries, first, 36 * u, False)
            for i, pl in enumerate(placings):
                r = QRectF(right.x(), y + i * rh, right.width(), rh)
                t.text(
                    p,
                    QRectF(r.x(), r.y(), 100 * u, rh),
                    ordinal(pl.place),
                    t.font(36 * u, t.BOLD, tabular=True),
                    t.ACCENT if pl.place == 1 else t.MUTED,
                )
                self.entry_line(
                    p,
                    QRectF(r.x() + 106 * u, r.y() + vpad, r.width() - 106 * u, rh - 2 * vpad),
                    pl.entry,
                    36 * u,
                    two_line_names=False,
                    scale=scale,
                )


PAGES: dict[str, type[Page]] = {
    "pre_race": PreRacePage,
    "elimination": EliminationPage,
    "sprint_points": StandingsPage,
    "madison": StandingsPage,
    "finish": FinishPage,
    "between": BetweenPage,
}
