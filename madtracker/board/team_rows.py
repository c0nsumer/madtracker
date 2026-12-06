"""A Madison team's row: its color as a solid block and a tint, its riders named side by side.

The team is findable at every moment (design section 10): a solid block
of the team's color, about a fifth of the row, opens the row and holds
the team's name in the ink its color needs, and an even tint of the
color carries it on to the row's right end, under the riders and the
total. The row's left end is square; the block's right edge and the
color view's moving edge lean at the board's slant (``theme.SLANT``),
the score chip's angle, on the start list and the standings table
alike. The venue's texture lies faint on the tint and tone on tone on
the solid color, fixed to the row's top left (design section 10). A
rider's row is the same row with a narrow bar for the block where the
bar means something (the leader, the podium, the rider just put out)
and none elsewhere, and the bar's color fades into the row. Every size
is in design units, multiplied by the page's ``u``.
"""

import functools
import itertools
import math
import weakref

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)

from madtracker.board import texture as tx
from madtracker.board import theme as t

LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

# A rider row's bar at the row's left edge, this wide at its foot; its
# slanted right edge widens it toward the row's top.
SWATCH_W = 26
# A team's block: the share of its row's width the solid color takes
# where its slanted edge crosses the row's middle. A fifth reads as a
# block of jersey color from the far side of the track; the riders' names
# give way to it, never it to them.
BLOCK_SHARE = 0.2
# Under this contrast with the board's background a block takes a light
# keyline, so Black and Brown read as blocks and not as a gap in the row:
# WCAG's 3:1 for a shape that has to be seen.
KEYLINE_CONTRAST = 3.0
KEYLINE = QColor(255, 255, 255, 150)
KEYLINE_W = 3
# The team's name in its block: up to BLOCK_LINES lines, taking at most
# this share of the row's height, so a long name keeps its size. Bold, a step
# under the surnames' Black: the name labels the color, and the riders'
# names stay the row's loudest type.
BLOCK_NAME_HEIGHT = 0.8
BLOCK_LINES = 3
BLOCK_WEIGHT = t.BOLD
# No line of a broken team name is shorter than this: "Team" over "3"
# reads as two labels, not one name.
BLOCK_LINE_LEAST = 3
# The quiet rule between a row's two riders, so two surnames never read
# as one name: its share of the row's height up to RIDER_RULE_MOST, so
# its lean stays clear of the names either side in RIDER_GAP, its width,
# and its ink.
RIDER_RULE_SHARE = 0.5
RIDER_RULE_MOST = 90
RIDER_RULE_W = 4
RIDER_RULE = QColor(255, 255, 255, 70)
# A rider row's fade: its opacity at the row's left edge and at
# FADE_MID_AT of its width; by FADE_END_AT the row is bare, so the bar
# reads as a mark on the row, not as a highlight.
FADE_EDGE = 0.42
FADE_MID = 0.22
FADE_MID_AT = 0.25
FADE_END_AT = 0.60
ROW_RADIUS = 14
# Between two team rows.
ROW_GAP = 14
# The start list's surname and first name as shares of the row's height.
# A surname past 96 px and a first name past 52 px only crowd a lone
# team's row; the first name is never set under the board's floor.
START_SURNAME_SHARE = 0.50
START_SURNAME_MOST = 96
START_FIRST_SHARE = 0.27
START_FIRST_MOST = 52
# A sweep of the color across the row leads with a soft light edge this
# wide, rising to this alpha, so the eye follows it to where it stops.
SWEEP_EDGE = 60
SWEEP_EDGE_ALPHA = 90
# Air inside the row: after the swatch, and before the row's right end.
ROW_PAD = 40
# Between the first rider's half and the second's, the rule in its middle.
RIDER_GAP = 56
# The least air between a slanted swatch and the top of the surnames'
# capitals, where the swatch leans nearest them.
SLANT_AIR = 20
# A rider's bib plate beside the stacked name, as a share of the row's
# height up to PLATE_MOST, with PLATE_GAP before the name.
PLATE_SHARE = 0.56
PLATE_MOST = 100
PLATE_GAP = 28
# With Bibs Only the plates stand alone, so they take the room the names
# leave, up to the plate grid's own largest.
BIBS_ONLY_PLATE_SHARE = 0.70
BIBS_ONLY_PLATE_MOST = 170
# Between the first name's baseline and the surname's capitals, in ems of
# the first name: clear of the first name's descenders, close enough that
# the two lines read as one rider.
STACK_GAP = 0.30
# A team's row carries its color past the block as an even tint to the
# row's right end, under the riders and the figures, so the eye runs
# from the team at the left to its total at the right on one color. The
# tint is the strongest opacity, up to TINT_MOST, at which white type
# keeps TINT_TEXT_CONTRAST on the tint's lightest pixel, where a texture
# shape lies on it: WCAG's 7:1 for text, so the names and the total read
# from the far seats as they do on the bare row. TINT_MOST keeps a dark
# color a tint, so the row never reads as a second block. TINT_STEP is
# how finely the opacity is sought.
TINT_MOST = 0.40
TINT_TEXT_CONTRAST = 7.0
TINT_STEP = 0.005
# The fade's textured layers a texture keeps: every team of a page in
# both the start list's and the table's row size, with room for a resize.
FADE_LAYERS_KEPT = 48

# Each texture's fade layers, keyed by row size, color, scale and slant;
# a venue's new texture starts with none.
_fade_layers: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def split_name(full: str, surname: str | None = None) -> tuple[str, str]:
    """A name as first name and surname, split where the rider's stored surname starts.

    ``surname`` is the rider's stored last name, so a two-word first name
    ("Mary Ann") stays whole and a multi-word surname ("van der Berg") does
    too. A rider with one name has it as the surname: it is the name the
    stands match, so it takes the surname's size. A name sent without its
    surname (None) is split after its first word.
    """
    full = full.strip()
    if surname is not None:
        surname = surname.strip()
        if not surname or surname == full:
            return "", full
        if full.endswith(surname):
            first = full[: len(full) - len(surname)].strip()
            if first:
                return first, surname
    first, sep, rest = full.partition(" ")
    rest = rest.strip()
    if not sep or not rest:
        return "", first
    return first, rest


def entry_surnames(names: list[str], surnames: list[str]) -> list[str | None]:
    """Each name's stored surname, or None for a name sent without one."""
    return [surnames[k] if k < len(surnames) else None for k in range(len(names))]


def shared_surnames(entries) -> frozenset[str]:
    """The surnames, casefolded, that two or more riders of ``entries`` share."""
    seen: dict[str, int] = {}
    for e in entries:
        for name, surname in zip(e.names[:2], entry_surnames(e.names, e.surnames), strict=False):
            last = split_name(name, surname)[1].casefold()
            if last:
                seen[last] = seen.get(last, 0) + 1
    return frozenset(s for s, n in seen.items() if n > 1)


def row_surname(full: str, surname: str | None, shared: frozenset[str]) -> str:
    """A rider's surname as a team row shows it: "A. Lee" when another rider in the field is a Lee.

    A rider with one name has no initial to give, so it stands alone.
    """
    first, last = split_name(full, surname)
    if first and last.casefold() in shared:
        return f"{first[0]}. {last}"
    return last


def _tinted(color: QColor, alpha: float) -> QColor:
    out = QColor(color)
    out.setAlphaF(alpha)
    return out


def _over(base: QColor, color: QColor, alpha: float) -> QColor:
    """``color`` at ``alpha`` laid over the opaque ``base``, rounded as the screen shows it."""
    return QColor(
        *(
            round(255 * (b * (1 - alpha) + c * alpha))
            for b, c in zip(base.getRgbF()[:3], color.getRgbF()[:3], strict=True)
        )
    )


def tint_of(color: QColor) -> QColor:
    """A team's tint as it lies on the bare row, texture aside."""
    return _over(t.ROW, color, tint_alpha(color))


def tint_lightest(color: QColor, alpha: float) -> QColor:
    """The lightest pixel of a team's row tinted at ``alpha``: the tint, or a texture shape on it.

    A shape lies on the tint in the row's color at the texture's share of
    the tint's alpha, so it is lighter where the color is lighter than
    the row and darker where it is darker. The pixel is taken a level
    lighter in each channel, as the screen's 8-bit blending can show it.
    """
    tint = _over(t.ROW, color, alpha)
    shape = _over(tint, color, alpha * tx.FADE_SHARE)
    light = max(tint, shape, key=t.luminance)
    return QColor(*(min(255, v + 1) for v in light.getRgb()[:3]))


@functools.cache
def _tint_alpha(rgb: int) -> float:
    color = QColor.fromRgb(rgb)
    steps = round(TINT_MOST / TINT_STEP)
    for k in range(steps, 0, -1):
        alpha = k * TINT_STEP
        if t.contrast(t.TEXT, tint_lightest(color, alpha)) >= TINT_TEXT_CONTRAST:
            return alpha
    return 0.0


def tint_alpha(color: QColor) -> float:
    """The opacity of ``color``'s tint on a team's row (TINT_MOST, TINT_TEXT_CONTRAST)."""
    return _tint_alpha(color.rgb())


def run(row: QRectF, slant: float) -> float:
    """How far a ``slant`` edge leans across ``row``'s height, its top right of its bottom."""
    return slant * row.height()


def between(row: QRectF, left: float, right: float, slant: float) -> QPolygonF:
    """The part of ``row`` between two edges leaning at ``slant``.

    Each edge is given by where it crosses the row's middle, so a run
    shared by both leaves the part's width the same at every height.
    """
    half = run(row, slant) / 2
    top, bottom = row.top(), row.bottom()
    right = max(left, right)
    return QPolygonF(
        [
            QPointF(left - half, bottom),
            QPointF(left + half, top),
            QPointF(right + half, top),
            QPointF(right - half, bottom),
        ]
    )


def upto(row: QRectF, right: float, slant: float) -> QPolygonF:
    """The part of ``row`` from its square left end to an edge leaning at ``slant``.

    The edge is given by where it crosses the row's middle.
    """
    half = run(row, slant) / 2
    left, top, bottom = row.left(), row.top(), row.bottom()
    return QPolygonF(
        [
            QPointF(left, bottom),
            QPointF(left, top),
            QPointF(max(left, right + half), top),
            QPointF(max(left, right - half), bottom),
        ]
    )


def band_shape(row: QRectF, u: float) -> QPainterPath:
    """A team row's outline: its left end square, its right end rounded.

    The swatch stands flush with the square end, so the color's left
    edge is the row's.
    """
    r = min(ROW_RADIUS * u, row.height() / 2, row.width() / 2)
    left, top, right, bottom = row.left(), row.top(), row.right(), row.bottom()
    shape = QPainterPath()
    shape.moveTo(left, top)
    shape.lineTo(right - r, top)
    shape.arcTo(QRectF(right - 2 * r, top, 2 * r, 2 * r), 90, -90)
    shape.lineTo(right, bottom - r)
    shape.arcTo(QRectF(right - 2 * r, bottom - 2 * r, 2 * r, 2 * r), 0, -90)
    shape.lineTo(left, bottom)
    shape.closeSubpath()
    return shape


def block_foot(row: QRectF, slant: float = t.SLANT) -> float:
    """A team block's width at its foot: BLOCK_SHARE of ``row`` across its middle."""
    return max(0.0, BLOCK_SHARE * row.width() - run(row, slant) / 2)


def clearance(rh: float, rise: float, u: float) -> float:
    """How far right past ROW_PAD a name or plate stands to keep clear of the swatch or block.

    The swatch's right edge leans right as it rises, so on a tall row it
    crowds whatever starts ROW_PAD after its foot; ``rise`` is how far
    above the row's middle that thing's top stands. It moves only as far
    as keeps SLANT_AIR there, so a short row's names stay where they are.
    """
    lean = t.SLANT * (rh / 2 + rise)
    return max(0.0, lean - (ROW_PAD - SLANT_AIR) * u)


def bar_clear(row: QRectF, top: float, u: float) -> float:
    """The least x a plate or a line of type whose top is at ``top`` starts at on ``row``.

    SLANT_AIR right of the swatch's slanted edge at that height, where it
    leans nearest. A card's content is set centered, not after ROW_PAD,
    so a short name stays on the card's axis and only a long one keeps
    to this edge.
    """
    return row.left() + (SWATCH_W + SLANT_AIR) * u + t.SLANT * (row.bottom() - top)


def slant_shift(rh: float, surname_px: float, u: float) -> float:
    """How far right the surnames stand to keep their capitals clear of the swatch.

    Measured at ``surname_px``, the largest the surnames may be set.
    """
    fm = QFontMetricsF(t.font(surname_px, t.HEAVY))
    # A line set centered on the row puts its capitals' top this far above the middle.
    caps = fm.capHeight() - (fm.ascent() - fm.descent()) / 2
    return clearance(rh, caps, u)


def stack_rise(first_px: float, last_px: float) -> float:
    """How far above the row's middle a stacked name's first-name capitals stand."""
    ff = t.font(first_px, t.SEMI)
    fmf = QFontMetricsF(ff)
    fml = QFontMetricsF(t.font(last_px, t.HEAVY))
    return (fmf.capHeight() + STACK_GAP * ff.pixelSize() + fml.capHeight()) / 2


def swatch_edge(row: QRectF, u: float, slant: float, swatch: float | None = None) -> float:
    """Where the swatch's slanted right edge crosses the row's middle.

    Its foot is ``swatch`` from the row's left edge, SWATCH_W units when
    None (a rider row's bar), so the swatch is never narrower than that.
    """
    foot = SWATCH_W * u if swatch is None else swatch
    return row.left() + foot + run(row, slant) / 2


def swatch_shape(
    row: QRectF, u: float, slant: float = 0.0, swatch: float | None = None
) -> QPainterPath:
    """The swatch: flush with the row's square left end, its right edge leaning at ``slant``."""
    return fill_shape(row, u, slant=slant, swatch=swatch)


def _lead(
    row: QRectF,
    u: float,
    sweep: float,
    zone_right: float | None,
    slant: float,
    swatch: float | None = None,
) -> float:
    """Where the solid color ends across the row's middle: past the swatch by ``sweep``.

    At a full sweep the end's top corner is at ``zone_right``, so the
    color leans no further right than the zone.
    """
    swatch_right = swatch_edge(row, u, slant, swatch)
    sweep = min(1.0, max(0.0, sweep))
    end = (row.right() if zone_right is None else zone_right) - run(row, slant) / 2
    return swatch_right + (end - swatch_right) * sweep


def fill_shape(
    row: QRectF,
    u: float,
    sweep: float = 0.0,
    zone_right: float | None = None,
    slant: float = 0.0,
    swatch: float | None = None,
) -> QPainterPath:
    """The solid color: the swatch, swept ``sweep`` of the way to ``zone_right``.

    Its left end is the row's square end and its right end leans at
    ``slant``, so the color opens and closes along the swatch's edge.
    """
    lead = _lead(row, u, sweep, zone_right, slant, swatch)
    return _part(row, u, upto(row, lead, slant))


def _part(row: QRectF, u: float, part: QPolygonF) -> QPainterPath:
    # The part drawn as its own polygon, held short of the row's rounded
    # right end so it needs no cut against the outline: Qt's path
    # intersection misreads edges the two shapes share (the row's square
    # end, its top and bottom) and can return the whole row or the rest
    # of it instead of the part.
    r = min(ROW_RADIUS * u, row.height() / 2, row.width() / 2)
    left, right = row.left(), row.right() - r
    held = QPolygonF([QPointF(min(max(pt.x(), left), right), pt.y()) for pt in part])
    path = QPainterPath()
    path.addPolygon(held)
    path.closeSubpath()
    return path


def _across(row: QRectF, x: float, length: float, slant: float) -> QLinearGradient:
    """A gradient ``length`` long along the row from ``x`` at its middle, its lines at ``slant``.

    The gradient runs square to the slanted edges, so each of its colors
    lies along a line parallel to them, and ``length`` is measured along
    the row.
    """
    y = row.center().y()
    k = length / (1 + slant * slant)
    return QLinearGradient(x, y, x + k, y + k * slant)


def _fade(
    row: QRectF,
    color: QColor,
    u: float,
    slant: float,
    share: float = 1.0,
) -> QLinearGradient:
    """A rider row's fade from its bar's edge, its alphas scaled by ``share``.

    It starts at the bar's edge and is gone FADE_END_AT of the row's
    width from its left end, measured across its middle.
    """
    start = swatch_edge(row, u, slant)
    length = max(1.0, row.width() * FADE_END_AT - (start - row.left()))
    mid = (row.width() * FADE_MID_AT - (start - row.left())) / length
    fade = _across(row, start, length, slant)
    fade.setColorAt(0, _tinted(color, FADE_EDGE * share))
    fade.setColorAt(min(max(mid, 0.0), 1.0), _tinted(color, FADE_MID * share))
    fade.setColorAt(1, _tinted(color, 0.0))
    return fade


def _wash(
    row: QRectF,
    color: QColor,
    u: float,
    slant: float,
    share: float = 1.0,
    swatch: float | None = None,
) -> QBrush:
    """The color past the swatch, its alpha scaled by ``share``.

    A team's row (``swatch`` given) takes the even tint to its right end;
    a rider row takes the fade.
    """
    if swatch is None:
        return QBrush(_fade(row, color, u, slant, share))
    return QBrush(_tinted(color, tint_alpha(color) * share))


def _build_fade_layer(
    texture: tx.Texture,
    w: float,
    h: float,
    color: QColor,
    u: float,
    dpr: float,
    slant: float,
    swatch: float | None = None,
) -> QImage:
    """The texture in ``color`` over a ``w`` by ``h`` row's fade or tint, at FADE_SHARE of its alpha.

    The layer's top left is the row's, and it reaches as far right as the
    fade does at the row's top, or across the row under a tint.
    """
    row = QRectF(0, 0, w, h)
    reach = QRectF(0, 0, min(w, w * FADE_END_AT + run(row, slant) / 2), h)
    if swatch is not None:
        reach = row
    image = QImage(
        max(1, math.ceil(reach.width() * dpr)),
        max(1, math.ceil(h * dpr)),
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.setDevicePixelRatio(dpr)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.fillRect(reach, texture.brush(u, dpr, color, QPointF(0, 0)))
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    p.fillRect(reach, _wash(row, color, u, slant, tx.FADE_SHARE, swatch))
    p.end()
    return image


def _fade_layer(
    texture: tx.Texture,
    row: QRectF,
    color: QColor,
    u: float,
    dpr: float,
    slant: float,
    swatch: float | None = None,
) -> QImage:
    layers = _fade_layers.setdefault(texture, {})
    key = (row.width(), row.height(), color.rgba(), u, dpr, slant, swatch)
    layer = layers.get(key)
    if layer is None:
        if len(layers) >= FADE_LAYERS_KEPT:
            del layers[next(iter(layers))]
        layer = _build_fade_layer(texture, row.width(), row.height(), color, u, dpr, slant, swatch)
        layers[key] = layer
    return layer


def paint_band(
    p: QPainter,
    row: QRectF,
    color: str | None,
    u: float,
    sweep: float = 0.0,
    zone_right: float | None = None,
    slant: float = 0.0,
    texture: tx.Texture | None = None,
    dpr: float = 1.0,
    swatch: float | None = None,
    base: QColor | None = None,
) -> None:
    """A row: the band, the solid swatch, and the color past it.

    ``swatch`` is the solid color's width at its foot: a team's block
    (``block_foot``), whose color carries on as an even tint to the row's
    right end (``tint_alpha``), or a rider row's bar of SWATCH_W units
    when None, whose color fades into the row. ``sweep`` fills the color
    solid from the swatch toward ``zone_right`` (the row's right end
    when None), 0 none and 1 all of it; while it is partway the fill
    leads with a soft light edge. The row's left end is square; ``slant``
    leans the swatch's right edge, the fade's start, the fill's end, and
    its light edge at one angle, and the fill's end leans no further
    right than ``zone_right``. A color under KEYLINE_CONTRAST against the
    board takes a light keyline, so a Black or Brown team still reads as
    a block: around a rider bar's solid color, and around a team's whole
    row and along its block's edge, since the tint carries the team to
    the row's end.

    ``texture`` lies on the fade or the tint in the row's color, at a
    share of its strength, and on the solid color one tone darker; it is
    fixed to the row's top left, so a sweep reveals it and never moves
    it. ``dpr`` is the display's pixel ratio, so it draws pixel for pixel.
    ``base`` is the band's own tone, ROW when None.
    """
    shape = band_shape(row, u)
    sweep = min(1.0, max(0.0, sweep))
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(t.ROW if base is None else base)
    p.drawPath(shape)
    if color:
        c = QColor(color)
        start = swatch_edge(row, u, slant, swatch)
        p.setBrush(_wash(row, c, u, slant, swatch=swatch))
        p.drawPath(shape)
        if texture is not None:
            p.drawImage(row.topLeft(), _fade_layer(texture, row, c, u, dpr, slant, swatch))

        # As ``fill_shape`` draws it, from the outline already made.
        lead = _lead(row, u, sweep, zone_right, slant, swatch)
        fill = _part(row, u, upto(row, lead, slant))
        p.setBrush(c)
        p.drawPath(fill)
        if texture is not None:
            tone = c.darker(tx.SOLID_DARKER)
            tone.setAlphaF(tx.SOLID_ALPHA)
            p.setBrush(texture.brush(u, dpr, tone, row.topLeft()))
            p.drawPath(fill)
        if 0 < sweep < 1:
            edge = SWEEP_EDGE * u
            light = _across(row, lead - edge, edge, slant)
            light.setColorAt(0, QColor(255, 255, 255, 0))
            light.setColorAt(1, QColor(255, 255, 255, SWEEP_EDGE_ALPHA))
            p.setBrush(QBrush(light))
            near = max(start, lead - edge)
            p.drawPath(_part(row, u, between(row, near, lead, slant)))
        if t.contrast(c, t.BG) < KEYLINE_CONTRAST:
            # Inside the row, so the line never reaches the next row.
            w = KEYLINE_W * u
            inner = row.adjusted(w / 2, w / 2, 0, -w / 2)
            line = _part(row, u, upto(inner, lead - w / 2, slant))
            if swatch is not None:
                # The row's outline and the block's slanted edge, each
                # drawn once, so no stretch of the line is doubled brighter.
                foot, head = line.elementAt(3), line.elementAt(2)
                line = band_shape(row.adjusted(w / 2, w / 2, -w / 2, -w / 2), u)
                line.moveTo(foot.x, foot.y)
                line.lineTo(head.x, head.y)
            p.setBrush(Qt.BrushStyle.NoBrush)
            pen = QPen(KEYLINE, w)
            pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            p.setPen(pen)
            p.drawPath(line)
    p.restore()


def paint_rider_rule(p: QPainter, row: QRectF, x: float, u: float) -> None:
    """The quiet rule between a row's two riders, crossing the row's middle at ``x``.

    It leans at the board's slant, as the block's edge does, so it reads
    as part of the row and not as a column line.
    """
    h = min(row.height() * RIDER_RULE_SHARE, RIDER_RULE_MOST * u)
    mid = row.center().y()
    lean = t.SLANT * h / 2
    p.save()
    p.setPen(QPen(RIDER_RULE, RIDER_RULE_W * u, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    p.drawLine(QPointF(x - lean, mid + h / 2), QPointF(x + lean, mid - h / 2))
    p.restore()


def block_room(row_h: float, foot: float, f: QFont, lines: int) -> float:
    """How wide a team name's ``lines`` at ``f`` may run in a block ``foot`` wide at its foot.

    Measured where the block's slanted edge comes nearest the type, at
    its lowest ink, with TEAM_PAD ems of air each side.
    """
    fm = QFontMetricsF(f)
    # The lines are centered by their capitals (``theme.stacked_lines``).
    low = row_h / 2 - (block_tall(f, lines) - fm.descent()) / 2 - fm.descent()
    return foot + t.SLANT * max(0.0, low) - 2 * f.pixelSize() * t.TEAM_PAD


def block_tall(f: QFont, lines: int) -> float:
    """``lines`` of a team name at ``f``, first capitals to last descenders."""
    fm = QFontMetricsF(f)
    return fm.capHeight() + (lines - 1) * t.STACK_LEADING * f.pixelSize() + fm.descent()


def _broken(name: str, f: QFont, lines: int) -> list[str] | None:
    """``name`` as ``lines`` lines broken at the spaces that leave the widest line narrowest."""
    words = name.split()
    if len(words) < lines:
        return None
    fm = QFontMetricsF(f)
    best = None
    for cuts in itertools.combinations(range(1, len(words)), lines - 1):
        bounds = (0, *cuts, len(words))
        parts = [" ".join(words[a:b]) for a, b in itertools.pairwise(bounds)]
        if min(len(s) for s in parts) < BLOCK_LINE_LEAST:
            continue
        wide = max(fm.horizontalAdvance(s) for s in parts)
        if best is None or wide < best[0]:
            best = (wide, parts)
    return best[1] if best is not None else None


def block_lines(name: str, f: QFont, row_h: float, foot: float) -> list[str] | None:
    """``name`` as the fewest lines, up to BLOCK_LINES, that fit its block at ``f``; None if none do.

    More than one line is taken only while the lines keep inside
    BLOCK_NAME_HEIGHT of the row.
    """
    fm = QFontMetricsF(f)
    for n in range(1, BLOCK_LINES + 1):
        if n > 1 and block_tall(f, n) > BLOCK_NAME_HEIGHT * row_h:
            return None
        lines = [name] if n == 1 else _broken(name, f, n)
        if lines is None:
            return None
        room = block_room(row_h, foot, f, n)
        if all(fm.horizontalAdvance(s) <= room for s in lines):
            return lines
    return None


def _filled(name: str, f: QFont, row_h: float, foot: float) -> list[str]:
    """A name too long for its block at ``f``: as many lines as the row holds, each filled, the last cut."""
    fm = QFontMetricsF(f)
    n = 1
    while n < BLOCK_LINES and block_tall(f, n + 1) <= BLOCK_NAME_HEIGHT * row_h:
        n += 1
    words = name.split()
    room = block_room(row_h, foot, f, n)
    lines: list[str] = []
    while words and len(lines) < n - 1:
        k = 1
        while k < len(words) and fm.horizontalAdvance(" ".join(words[: k + 1])) <= room:
            k += 1
        lines.append(" ".join(words[:k]))
        words = words[k:]
    if words:
        lines.append(" ".join(words))
    return lines


def block_name_px(names, row_h: float, foot: float, most: float, floor: float) -> int:
    """The one size every team name of a table takes in its block.

    The largest, up to ``most``, at which every name fits on up to
    BLOCK_LINES lines; never under ``floor``, where a name too long even
    there is cut.
    """
    least = max(1, round(floor))
    names = [s for s in names if s]
    for px in range(max(least, math.floor(most)), least, -1):
        f = t.font(px, BLOCK_WEIGHT)
        if all(block_lines(s, f, row_h, foot) for s in names):
            return px
    return least


def paint_block_name(
    p: QPainter, row: QRectF, foot: float, name: str, f: QFont, ink: QColor
) -> None:
    """A team's name on its block, centered by its capitals, on as few lines as fit.

    A name that fits no way at ``f`` (the table's size is at the floor)
    fills each line the row's height allows with as many words as fit,
    and is cut on the last.
    """
    if not name:
        return
    lines = block_lines(name, f, row.height(), foot)
    if lines is None:
        lines = _filled(name, f, row.height(), foot)
    room = max(0.0, block_room(row.height(), foot, f, len(lines)))
    pad = f.pixelSize() * t.TEAM_PAD
    box = QRectF(row.left() + pad, row.top(), room, row.height())
    for line, s in zip(t.stacked_lines(box, f, len(lines)), lines, strict=True):
        t.text(p, line, t.elide(s, room, f), f, ink, Qt.AlignmentFlag.AlignCenter)


def paint_stacked(
    p: QPainter,
    rect: QRectF,
    full: str,
    first_px: float,
    last_px: float,
    floor_px: float = t.MIN_PX,
    surname: str | None = None,
) -> None:
    """A rider's first name small above the surname large, centered by capitals in ``rect``.

    The surname is what the stands read, so a long one shrinks first, to
    ``floor_px``, and is cut only past that; a first name is cut and
    never shrunk, so it stays one size down the list. Both keep the
    baselines their full sizes give, so a shrunk surname sits on its
    neighbors' line. A one-word name is set alone as a surname.
    ``surname`` is where ``split_name`` splits the name.
    """
    first, last = split_name(full, surname)
    ff, lf = t.font(first_px, t.SEMI), t.font(last_px, t.HEAVY)
    fmf, fml = QFontMetricsF(ff), QFontMetricsF(lf)
    if first:
        gap = STACK_GAP * ff.pixelSize()
        block = fmf.capHeight() + gap + fml.capHeight()
        first_base = rect.center().y() - block / 2 + fmf.capHeight()
        last_base = first_base + gap + fml.capHeight()
        # Full ink: a dimmer white falls under 3:1 on a pale team's tint,
        # so the surname's size and weight alone set it apart.
        line = QRectF(rect.x(), first_base - fmf.ascent(), rect.width(), fmf.height())
        t.text(p, line, t.elide(first, rect.width(), ff), ff, t.TEXT, LEFT)
    else:
        last_base = rect.center().y() + fml.capHeight() / 2
    if not last:
        return
    width = fml.horizontalAdvance(last)
    if width > rect.width() > 0:
        least = max(1, round(floor_px))
        px = max(least, int(lf.pixelSize() * rect.width() / width))
        lf = t.font(px, t.HEAVY)
        # A name's width does not scale exactly with its size, so the
        # size is stepped down until the name measures inside the room.
        while px > least and QFontMetricsF(lf).horizontalAdvance(last) > rect.width():
            px -= 1
            lf = t.font(px, t.HEAVY)
        fml = QFontMetricsF(lf)
    line = QRectF(rect.x(), last_base - fml.ascent(), rect.width(), fml.height())
    t.text(p, line, t.elide(last, rect.width(), lf), lf, t.TEXT, LEFT)


def start_name_px(row_h: float, u: float) -> tuple[float, float]:
    """The start list's first-name and surname sizes in a row ``row_h`` tall."""
    last_px = min(START_SURNAME_SHARE * row_h, START_SURNAME_MOST * u)
    first_px = min(max(START_FIRST_SHARE * row_h, t.MIN_PX * u), START_FIRST_MOST * u)
    return first_px, last_px


def stacked_row_h(room_h: float, n: int, u: float, least: int) -> float:
    """One of ``n`` team rows sharing ``room_h`` with ROW_GAP between them.

    The rows share the room down to ``least`` rows' worth, so a lone team
    takes a share of the page, not all of it.
    """
    gap = ROW_GAP * u
    return (room_h - (n - 1) * gap) / max(n, least)


def paint_start_riders(
    p: QPainter,
    row: QRectF,
    bibs: list[str],
    names: list[str],
    first_px: float,
    last_px: float,
    u: float,
    rider_label: str,
    surnames: list[str] | None = None,
    swatch: float | None = None,
) -> None:
    """A team's two riders side by side on its start list row, one half of the row each.

    Each half holds the rider's plate when the venue's rider label calls
    for one, then the stacked name. The plate's slot stays when a rider
    has no bib yet, so the names keep one column down the list; with
    Bibs Only such a rider is named, never shown an empty plate. The
    halves start clear of the swatch's slanted edge for whatever the
    label may put first in them, so every row on the page keeps one
    column. ``surnames`` holds each rider's stored surname, parallel to
    ``names``; ``swatch`` is the team block's foot (``block_foot``). A
    quiet rule stands between the halves.
    """
    rh = row.height()
    lasts = entry_surnames(names, surnames or [])
    lone_ph = min(rh * BIBS_ONLY_PLATE_SHARE, BIBS_ONLY_PLATE_MOST * u)
    ph = min(rh * PLATE_SHARE, PLATE_MOST * u)
    pw = t.plate_width(ph)
    stacked = clearance(rh, stack_rise(first_px, last_px), u)
    if rider_label == "bibs":
        shift = max(clearance(rh, lone_ph / 2, u), stacked)
    elif rider_label == "names":
        shift = stacked
    else:
        # The stacked name stands a plate's width further right.
        shift = max(clearance(rh, ph / 2, u), stacked - pw - PLATE_GAP * u)
    foot = SWATCH_W * u if swatch is None else swatch
    x0 = row.left() + foot + ROW_PAD * u + shift
    half = (row.right() - ROW_PAD * u - x0) / 2
    floor = t.MIN_PX * u
    if len(names) > 1:
        paint_rider_rule(p, row, x0 + half - RIDER_GAP * u / 2, u)
    for k, name in enumerate(names[:2]):
        bib = bibs[k] if k < len(bibs) else ""
        x = x0 + k * half
        room = half - RIDER_GAP * u
        if rider_label == "bibs" and bib:
            plate = QRectF(x, row.center().y() - lone_ph / 2, t.plate_width(lone_ph), lone_ph)
            t.plate(p, plate, bib)
            continue
        if rider_label != "names":
            if bib:
                t.plate(p, QRectF(x, row.center().y() - ph / 2, pw, ph), bib)
            x += pw + PLATE_GAP * u
            room -= pw + PLATE_GAP * u
        paint_stacked(
            p, QRectF(x, row.top(), room, row.height()), name, first_px, last_px, floor, lasts[k]
        )
