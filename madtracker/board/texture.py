"""The board's texture: one shape tiled in a staggered grid.

The scoreboard fades and solid fills carry a faint repeat of a shape (a
bundled pattern, or the venue's own SVG). The cell is an alpha mask, so any color tints
it, and it is cut to tile seamlessly so a brush anchored at one point shows
the same pattern under every row.
"""

import functools
import itertools
from importlib.resources import files
from xml.etree import ElementTree as _writer  # writes only; parsing is defusedxml's

from defusedxml import ElementTree
from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QTransform
from PySide6.QtSvg import QSvgRenderer

# The shape's height in board units; its width follows its aspect.
TILE_H = 32
# The grid's pitch as a multiple of the shape's width and height. Every
# second row shifts half a pitch, so shapes interlock as bricks do.
PITCH_X = 1.35
PITCH_Y = 0.92
# The texture's strength on a fade, as a share of the fade's own alpha.
FADE_SHARE = 1 / 3
# A solid color's texture: a veil of this alpha, in the color darkened by
# SOLID_DARKER (the QColor.darker factor).
SOLID_ALPHA = 0.12
SOLID_DARKER = 115
# A venue file larger than this is refused: a logo is a few kilobytes.
MAX_SVG_BYTES = 256 * 1024
# The cells and brushes a texture keeps, oldest dropped first. They are
# keyed by scale, and a preview being resized makes a new scale on every
# step, so only the few in use stay.
CACHE_KEPT = 8

# The bundled patterns, in the order the picker offers them: key and label.
PATTERNS: tuple[tuple[str, str], ...] = (
    ("slant", "Slant Strokes"),
    ("chevrons", "Chevrons"),
    ("dots", "Dots"),
    ("none", "None"),
)
DEFAULT_PATTERN = "slant"
_BUNDLED = ("slant", "chevrons", "dots")
# A bundled pattern's shape height as a share of TILE_H: dots are a fine
# grain and chevrons small Vs, so neither is as tall as a row's text.
# A venue's own shape is drawn at 1.0.
BASE_SCALE = {"slant": 1.0, "chevrons": 0.75, "dots": 0.28}
# How far a bundled pattern's shape leans over its height, as a share of
# its width: a slant stroke leans 18 of its 29 units. Each row of the grid
# sits half a pitch aside of the one above, so a leaning stroke joins the
# one below only when that half step is its lean over one row. A pattern
# named here takes that pitch in place of PITCH_X, and its strokes run as
# unbroken lines where the grid's pitch would leave a jog in each.
BASE_LEAN = {"slant": 18 / 29}

_SVG_NS = "http://www.w3.org/2000/svg"
_SHAPES = ("path", "polygon", "rect", "circle", "ellipse")

_writer.register_namespace("", _SVG_NS)
_writer.register_namespace("xlink", "http://www.w3.org/1999/xlink")


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


# Elements that draw. first_shape_svg keeps only the tagged one among them,
# so the document renders as the shape alone, transforms and all.
_DRAWS = (*_SHAPES, "line", "polyline", "text", "image", "use", "g", "switch")


# Containers whose shapes are never drawn where they stand: they are clips,
# masks, definitions, or styling, so a shape inside is not the logo.
_NOT_DRAWN = ("defs", "clipPath", "mask", "symbol", "pattern", "marker", "style")
# A shape wider or taller than this many times its other side cannot tile
# in a cell of a usable size, and would not read as a texture.
MAX_ASPECT = 8
# The backstop on a cell's side in pixels.
MAX_CELL_PX = 8192
# A shape whose ink covers this share of its own box or more fills its
# frame, as a logo's background rectangle does, and tiles as a grid of
# blocks. A round dot covers about 0.79 of its box, a pill twice as wide
# as it is tall about 0.89, and a rectangle with rounded corners 0.95 and
# more, so the line falls between the round shapes and the boxes.
FULL_BOX = 0.9


def _declared(el, name: str) -> str | None:
    """A presentation value from the element's inline style or attribute."""
    for part in (el.get("style") or "").split(";"):
        key, _, value = part.partition(":")
        if key.strip() == name and value.strip():
            return value.strip()
    value = el.get(name)
    return value.strip() if value else None


# How many shapes are rendered in the search for one with ink: each try
# is a render, and a hostile file could hold thousands that draw nothing.
MAX_SHAPE_TRIES = 16


def _filled_shapes(el, inherited: str | None, above: tuple = ()):
    """Each shape not declared unfilled, in document order, with its chain of (parent, child) pairs."""
    for child in el:
        tag = _local(child.tag)
        if tag in _NOT_DRAWN or _declared(child, "display") == "none":
            continue
        fill = _declared(child, "fill") or inherited
        chain = ((el, child), *above)
        if tag in _SHAPES and fill != "none":
            yield chain
        else:
            yield from _filled_shapes(child, fill, chain)


def _reduced(root, chain) -> bytes:
    """The document with the chain's shape tagged ``id="tile"`` and nothing else that draws."""
    tile = chain[0][1]
    keep = {id(el) for pair in chain for el in pair}
    for parent, _ in chain:
        for child in list(parent):
            if id(child) not in keep and _local(child.tag) in _DRAWS:
                parent.remove(child)
    # A filter costs a render of its own on every cell, and the mask is
    # the shape's outline alone, so none is kept.
    for el in list(root.iter()):
        for child in list(el):
            if _local(child.tag) == "filter":
                el.remove(child)
        el.attrib.pop("filter", None)
        style = el.get("style")
        if style:
            kept = [d for d in style.split(";") if d.partition(":")[0].strip() != "filter"]
            el.set("style", ";".join(kept))
    tile.set("id", "tile")
    return _writer.tostring(root, encoding="utf-8")


def first_shape_svg(data: bytes) -> bytes | None:
    """The SVG reduced to its first shape that draws, tagged ``id="tile"``, or None.

    Hostile input is refused: an oversize file, malformed XML, an entity
    bomb or external entity (defusedxml raises), or no filled shape. The
    shape keeps its ancestors' transforms; everything else that draws is
    dropped, so the renderer's measure of the document is the shape's.

    A drawing program often writes an unseen rectangle the size of the
    page before the artwork, unfilled by a style rule, a transparent
    fill, or no opacity. Whether a shape draws is the renderer's answer,
    so a shape that leaves no ink is passed over for the next.
    """
    if len(data) > MAX_SVG_BYTES:
        return None
    for n in range(MAX_SHAPE_TRIES):
        # Parsed again for each try: reducing the document to one shape
        # removes the others.
        try:
            root = ElementTree.fromstring(data)
        except Exception:
            return None
        if _local(root.tag) != "svg":
            return None
        shapes = _filled_shapes(root, _declared(root, "fill"))
        chain = next(itertools.islice(shapes, n, None), None)
        if chain is None:
            return None
        out = _reduced(root, chain)
        renderer = QSvgRenderer(QByteArray(out))
        if renderer.isValid() and _ink_bounds(renderer) is not None:
            return out if _measure(out) is not None else None
    return None


def _measure(svg: bytes) -> tuple[QSvgRenderer, QRectF] | None:
    """The renderer and the shape's box, or None when it cannot tile."""
    renderer = QSvgRenderer(QByteArray(svg))
    ink = _ink_bounds(renderer) if renderer.isValid() else None
    if ink is None:
        return None
    ratio = ink.width() / ink.height()
    if ratio > MAX_ASPECT or ratio < 1 / MAX_ASPECT:
        return None
    return renderer, ink


def _render_alpha(renderer: QSvgRenderer) -> tuple[bytes, int, int, float] | None:
    """The document's alpha channel at 1024 pixels on its long side, its size, and scale."""
    view = renderer.viewBoxF()
    if view.width() <= 0 or view.height() <= 0:
        return None
    scale = 1024 / max(view.width(), view.height())
    w, h = max(1, round(view.width() * scale)), max(1, round(view.height() * scale))
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    renderer.render(p, QRectF(0, 0, w, h))
    p.end()
    return bytes(image.constBits())[3::4], w, h, scale


def _ink_box(alpha: bytes, w: int, h: int) -> tuple[int, int, int, int] | None:
    """The pixel box the ink covers: left, top, right, and bottom, exclusive."""
    rows = [y for y in range(h) if any(alpha[y * w : (y + 1) * w])]
    if not rows:
        return None
    cols = [x for x in range(w) if any(alpha[x::w])]
    return cols[0], rows[0], cols[-1] + 1, rows[-1] + 1


def _ink_bounds(renderer: QSvgRenderer) -> QRectF | None:
    """The rectangle, in the document's units, that the drawing covers.

    QSvgRenderer.boundsOnElement ignores the transforms of the element's
    parent groups, so the shape is measured from a render instead.
    """
    rendered = _render_alpha(renderer)
    if rendered is None:
        return None
    alpha, w, h, scale = rendered
    box = _ink_box(alpha, w, h)
    if box is None:
        return None
    left, top, right, bottom = box
    view = renderer.viewBoxF()
    return QRectF(
        view.x() + left / scale,
        view.y() + top / scale,
        (right - left) / scale,
        (bottom - top) / scale,
    )


def fills_its_box(svg: bytes) -> bool:
    """True when the shape's ink covers FULL_BOX or more of its own box.

    Any ink counts, however faint, because the tile keeps a faint fill's
    alpha and still draws the box. A document that does not render is
    not judged here; first_shape_svg refuses it.
    """
    renderer = QSvgRenderer(QByteArray(svg))
    rendered = _render_alpha(renderer) if renderer.isValid() else None
    if rendered is None:
        return False
    alpha, w, h, _ = rendered
    box = _ink_box(alpha, w, h)
    if box is None:
        return False
    left, top, right, bottom = box
    width = right - left
    inked = sum(width - alpha[y * w + left : y * w + right].count(0) for y in range(top, bottom))
    return inked >= FULL_BOX * width * (bottom - top)


@functools.cache
def pattern_svg(key: str) -> bytes | None:
    """A bundled pattern's SVG reduced to its shape, or None for any other key."""
    if key not in _BUNDLED:
        return None
    raw = (files("madtracker.assets") / "textures" / f"{key}.svg").read_bytes()
    return first_shape_svg(raw)


def _keep(cache: dict, key, value) -> None:
    """Store ``value`` under ``key``, dropping the oldest entry past CACHE_KEPT."""
    if len(cache) >= CACHE_KEPT:
        del cache[next(iter(cache))]
    cache[key] = value


class Texture:
    """A shape and its staggered cell, cached per scale.

    ``builtin`` marks a bundled pattern. A shape that cannot tile falls
    back to the default pattern, so a texture always draws something.
    """

    def __init__(
        self, svg: bytes, *, builtin: bool = False, scale: float = 1.0, lean: float | None = None
    ):
        measured = _measure(svg)
        if measured is None:
            fallback = pattern_svg(DEFAULT_PATTERN)
            measured = _measure(fallback) if fallback is not None else None
            builtin = True
        assert measured is not None
        renderer, ink = measured
        # The view box is the shape's own box, so the render below fills
        # the bounds it is given.
        renderer.setViewBox(ink)
        self._renderer = renderer
        self._aspect = ink.width() / ink.height()
        self._builtin = builtin
        self._scale = scale
        self._lean = lean
        self._cells: dict[tuple[float, float], QImage] = {}
        self._brushes: dict[tuple[float, float, int], QBrush] = {}

    @property
    def builtin(self) -> bool:
        return self._builtin

    def _draw_shape(self, p: QPainter, x: float, y: float, w: float, h: float) -> None:
        self._renderer.render(p, QRectF(x, y, w, h))

    def cell(self, u: float, dpr: float) -> QImage:
        key = (u, dpr)
        if key in self._cells:
            return self._cells[key]
        h = TILE_H * self._scale * u * dpr
        w = h * self._aspect
        pitch_x = PITCH_X if self._lean is None else 2 * PITCH_Y * self._lean
        width = min(MAX_CELL_PX, max(1, round(pitch_x * w)))
        height = min(MAX_CELL_PX, max(1, round(2 * PITCH_Y * h)))
        if self._lean is not None:
            # The cell is whole pixels, so the shape is drawn a hair wider
            # or narrower: its lean down the cell is then the cell's width
            # exactly, and the lines meet at every size.
            w = width * h / (self._lean * height)
        image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("white"))
        for ox, oy in ((0.0, 0.0), (width / 2, height / 2)):
            for dx in (-width, 0, width):
                for dy in (-height, 0, height):
                    self._draw_shape(p, ox + dx, oy + dy, w, h)
        # The shape's own colors are dropped; only its alpha is the mask.
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        p.fillRect(image.rect(), QColor("white"))
        p.end()
        image.setDevicePixelRatio(dpr)
        _keep(self._cells, key, image)
        return image

    def brush(self, u: float, dpr: float, color: QColor, origin: QPointF) -> QBrush:
        key = (u, dpr, color.rgba())
        tinted_brush = self._brushes.get(key)
        if tinted_brush is None:
            # A copy of the mask, pixel for pixel: drawing the mask onto a
            # fresh image would scale it by its pixel ratio.
            tinted = self.cell(u, dpr).copy()
            p = QPainter(tinted)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            p.fillRect(tinted.rect(), color)
            p.end()
            tinted.setDevicePixelRatio(dpr)
            tinted_brush = QBrush(tinted)
            _keep(self._brushes, key, tinted_brush)
        brush = QBrush(tinted_brush)
        # Anchored at the row's origin, so the pattern stays fixed to the row.
        brush.setTransform(QTransform.fromTranslate(origin.x(), origin.y()))
        return brush


def make_texture(pattern: str, venue_svg: bytes | None) -> Texture | None:
    """The texture for a stored choice, or None when nothing is to be drawn.

    ``none`` draws nothing. ``venue`` is the venue's own shape, the default
    pattern without one or with one past the size Settings accepts; a key
    that is not offered gives the default pattern.
    """
    if pattern == "none":
        return None
    if pattern == "venue" and venue_svg and len(venue_svg) <= MAX_SVG_BYTES:
        return Texture(venue_svg)
    svg = pattern_svg(pattern) or pattern_svg(DEFAULT_PATTERN)
    assert svg is not None
    key = pattern if pattern in BASE_SCALE else DEFAULT_PATTERN
    return Texture(svg, builtin=True, scale=BASE_SCALE[key], lean=BASE_LEAN.get(key))
