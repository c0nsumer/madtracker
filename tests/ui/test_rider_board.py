"""Rider rows on the board: the Madison row with a neutral bar, the leader's in the accent."""

import copy
import math
from dataclasses import replace

import pytest
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QColor, QFontMetricsF, QImage

from madtracker.board import payloads as P
from madtracker.board import scorebug
from ui.board_helpers import (
    assert_dips,
    chips_leaving_over_the_row_above,
    faintest,
    live_field,
    record_looks,
    record_opacities,
    record_paint,
    render,
    strings,
    strongest,
)

# Invented riders: thirty distinct names of usual lengths, one surname long.
FIRSTS = ["Arlo", "Bexa", "Corin", "Dalia", "Emrys", "Fenna"]
LASTS = ["Quillan", "Yarrow", "Fallowby", "Vesk", "Oyelaran-Smith"]
# Surnames long enough that a list sets them by its room, not its rows.
LONG_LASTS = ["Vanderbilt-Rochester", "Montgomery-Blackwood", "Featherstonehaugh"]
START = P.Header(title="Points Race", group="Cat 1/2", status="Start list")
RUNNING = P.Header(title="Points Race", group="Cat 1/2", status="After Sprint 2 of 8")


def rider(i: int, long: bool = False) -> P.Entry:
    first, last = FIRSTS[i % 6], LASTS[(i + i // 6) % 5]
    if long:
        first, last = f"{first}ina", LONG_LASTS[(i + i // 6) % 3]
    return P.Entry(bibs=[str(10 + 3 * i)], names=[f"{first} {last}"])


def named(s: str, names) -> bool:
    """Whether ``s`` is one of ``names`` as the board sets it: whole, initialed, or cut."""
    from madtracker.board import theme as t

    for nm in names:
        for form in (nm, t.initialed(nm) or nm):
            if s == form or (s.endswith("…") and form.startswith(s[:-1])):
                return True
    return False


def start_list(n: int, laps: list[int] | None = None, long: bool = False) -> P.PreRace:
    roster = [rider(i, long) for i in range(n)]
    return P.PreRace(header=START, roster=roster, laps=laps or [])


def table(
    n: int, laps: int = 0, penalty: int = 0, header: P.Header = RUNNING, long: bool = False
) -> P.Standings:
    rows = [
        P.StandingRow(
            rank=i + 1,
            entry=rider(i, long),
            sprints=[max(0, 5 - i), None],
            laps=laps if i == 1 else 0,
            penalty=penalty if i == 2 else 0,
            total=60 - 2 * i,
        )
        for i in range(n)
    ]
    return P.Standings(header=header, sprint_count=8, rows=rows, current_sprint=2)


def record_bands(monkeypatch) -> list[dict]:
    """Every row ``team_rows.paint_band`` paints, with what it was given and the painter's opacity."""
    from madtracker.board import team_rows

    bands: list[dict] = []
    band = team_rows.paint_band

    def record(p, row, color, u, sweep=0.0, zone_right=None, slant=0.0, **kwargs):
        look = {"row": QRectF(row), "color": color, "slant": slant, "opacity": p.opacity()}
        bands.append({**look, **kwargs})
        return band(p, row, color, u, sweep, zone_right, slant, **kwargs)

    monkeypatch.setattr(team_rows, "paint_band", record)
    return bands


def record_plates(monkeypatch) -> list[QRectF]:
    from madtracker.board import theme as t

    plates: list[QRectF] = []
    plate = t.plate

    def record(p, r, bib, out=False):
        plates.append(QRectF(r))
        return plate(p, r, bib, out)

    monkeypatch.setattr(t, "plate", record)
    return plates


def record_chips(monkeypatch) -> list[tuple[QRectF, object]]:
    """Every chip drawn, with the device it was drawn on."""
    from madtracker.board import theme as t

    chips: list[tuple[QRectF, object]] = []
    chip = t.chip

    def record(p, x, y, h, s, *args, **kwargs):
        chips.append((QRectF(x, y, t.chip_width(h, s), h), p.device()))
        return chip(p, x, y, h, s, *args, **kwargs)

    monkeypatch.setattr(t, "chip", record)
    return chips


def swatch_air(row: QRectF, x: float, top: float, u: float) -> float:
    """The air between the bar's slanted right edge and ``x``, at the height ``top``."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    return x - (row.left() + team_rows.SWATCH_W * u + t.SLANT * (row.bottom() - top))


def _close(a: QColor, b: QColor, tol: int) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a.getRgb()[:3], b.getRgb()[:3], strict=True))


PAGES = [("pre_race", start_list(12)), ("sprint_points", table(9))]


@pytest.mark.parametrize(("layout", "data"), PAGES, ids=["start-list", "table"])
def test_rider_rows_take_the_madison_row_shape(qtbot, monkeypatch, layout, data):
    """Each rider row is painted by the Madison's own band: a square left
    end and a rounded right end. Only the table's leader has a bar, flush
    left with its right edge at the board's slant, with the texture; every
    other row is the plain row."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    w = render(qtbot, layout, data)
    page = w.pages[layout]
    u = page.u
    n = len(getattr(data, "roster", None) or data.rows)
    assert len(bands) == n
    bands.clear()
    img = page.grab().toImage()
    assert len(bands) == n
    plain = bands if layout == "pre_race" else bands[1:]
    assert {b["color"] for b in plain} == {None}
    for b in plain:
        row = b["row"]
        # The table's stripes give a row its own tone; the start list's rows are all ROW.
        tone = b.get("base") or t.ROW
        # The square top-left corner and the foot where a bar would stand are the row.
        corner = img.pixelColor(int(row.left() + 1), int(row.top() + 1))
        assert _close(corner, tone, 6), corner.name()
        foot = img.pixelColor(int(row.left() + team_rows.SWATCH_W * u / 2), int(row.bottom() - 3))
        assert _close(foot, tone, 6), foot.name()
        # The rounded right end leaves the page's ground in its corner.
        right = img.pixelColor(int(row.right() - 1), int(row.top() + 1))
        assert _close(right, t.BG, 6), right.name()
    if layout == "sprint_points":
        lead = bands[0]
        assert lead["color"] == t.ACCENT.name() and lead["slant"] == t.SLANT
        assert lead["texture"] is page.texture
        row = lead["row"]
        foot = img.pixelColor(int(row.left() + team_rows.SWATCH_W * u / 2), int(row.bottom() - 3))
        assert _close(foot, t.ACCENT, 24), foot.name()
        past = img.pixelColor(
            int(row.left() + team_rows.SWATCH_W * u + 6 * u), int(row.bottom() - 3)
        )
        assert not _close(past, t.ACCENT, 24)


def test_only_the_leaders_row_has_a_bar(qtbot, monkeypatch):
    """On the table the bar marks the leader, in the accent as the leader's
    place is, riders tied for the lead each with one; every other row has
    none. A start list has no leader, so no row has a bar."""
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    data = table(9)
    data.rows[1].rank = 1
    w = render(qtbot, "sprint_points", data)
    accent = t.ACCENT.name()
    assert [b["color"] for b in bands] == [accent, accent] + [None] * 7
    bands.clear()
    w.set_accent("#3d8bff")
    try:
        w.grab()
        assert bands[0]["color"] == t.ACCENT.name() != accent
    finally:
        w.set_accent(None)
    bands.clear()
    render(qtbot, "pre_race", start_list(9))
    assert {b["color"] for b in bands} == {None}


@pytest.mark.parametrize("label", ["bibs_names", "names"])
@pytest.mark.parametrize("n", [1, 5, 9, 16, 24])
@pytest.mark.parametrize("layout", ["pre_race", "sprint_points"])
def test_rider_names_plates_and_lap_chips_clear_the_bar(
    qtbot, drawn, monkeypatch, layout, n, label
):
    """However tall the row, every plate, name, and lap chip stands inside
    its own row. On the table every row's plate, name's capitals, and lap
    chip keep SLANT_AIR from where the leader's bar leans nearest them,
    barred or not, so the names stand in one column."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    plates = record_plates(monkeypatch)
    chips = record_chips(monkeypatch)
    laps = [1 if i % 3 == 0 else (-1 if i % 3 == 1 else 0) for i in range(n)]
    data = start_list(n, laps) if layout == "pre_race" else table(n, laps=1, penalty=-5)
    w = render(qtbot, layout, data, label=label)
    u = w.pages[layout].u
    air = team_rows.SLANT_AIR * u - 0.01
    rows = [b["row"] for b in bands]
    assert rows
    table_page = layout == "sprint_points"

    def clear(row: QRectF, x: float, top: float) -> bool:
        return swatch_air(row, x, top, u) >= air if table_page else x >= row.left()

    # The page's lap chips, not the top bar's group chip.
    page_chips = [c for c, device in chips if device is w.pages[layout]]
    entries = data.roster if layout == "pre_race" else data.rows
    names = {(e if layout == "pre_race" else e.entry).names[0] for e in entries}
    shown = [(r, px) for s, r, px, _c in drawn if named(s, names)]
    assert len(shown) == len(rows)
    for row in rows:
        mine = [r for r, _px in shown if row.contains(r.center())]
        assert len(mine) == 1, row
        for r, px in shown:
            if not row.contains(r.center()):
                continue
            fm = QFontMetricsF(t.font(px, t.SEMI))
            top = r.center().y() + (fm.ascent() - fm.descent()) / 2 - fm.capHeight()
            assert clear(row, r.left(), top)
            assert r.left() < row.right()
        for pl in [pl for pl in plates if row.contains(pl.center())]:
            assert clear(row, pl.left(), pl.top())
            assert row.top() <= pl.top() and pl.bottom() <= row.bottom()
        for c in [c for c in page_chips if row.contains(c.center())]:
            assert clear(row, c.left(), c.top())
            assert c.right() <= row.right()
    if table_page:
        assert len({round(r.left(), 3) for r, _px in shown}) == 1
    if label == "bibs_names":
        assert len(plates) == len(rows)
    if layout == "pre_race":
        assert page_chips


def _still(drawn, bands, names) -> tuple:
    """What a race must never move: the bands, the names' places, and the names' sizes and text.

    The text as shown, so a name cut or initialed further is a change.
    """
    texts = sorted(
        (round(r.x(), 2), round(r.y(), 2), px, s) for s, r, px, _c in drawn if named(s, names)
    )
    return (
        [b["row"].getRect() for b in bands],
        [(x, y) for x, y, _px, _s in texts],
        [(px, s) for _x, _y, px, s in texts],
    )


@pytest.mark.parametrize("long", [False, True], ids=["usual", "long"])
@pytest.mark.parametrize("label", ["bibs_names", "names"])
@pytest.mark.parametrize("n", [1, 3, 5, 9, 16])
@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (1024, 768), (1000, 900)])
def test_nothing_on_the_rider_pages_steps_down_through_a_lap_and_a_penalty(
    qtbot, drawn, monkeypatch, n, label, size, long
):
    """The first lap taken, the first penalty given, and the stamp never
    move a row, its bar, or its name, on the start list or the table,
    however much of its room a long name takes: a name keeps its size and
    is never cut or initialed further. A start list at its base sizes sets
    its names smaller for a lap chip, as it always has (design section
    10); a grown one keeps their size and text too."""
    bands = record_bands(monkeypatch)
    names = [e.names[0] for e in start_list(n, long=long).roster]
    pages: dict = {}

    def seen(layout, data):
        bands.clear()
        drawn.clear()
        pages[layout] = render(qtbot, layout, data, size=size, label=label).pages[layout]
        return _still(drawn, bands, names)

    first = seen("pre_race", start_list(n, long=long))
    _cols, _pitch, name_cap = pages["pre_race"]._layout[1]
    grown = name_cap > (56 if n <= 6 else 46)
    for laps in ([1] + [0] * (n - 1), [-1] * n):
        bars, places, sizes = seen("pre_race", start_list(n, laps, long))
        assert (bars, places) == first[:2]
        assert sizes == first[2] or not grown
    final = P.Header(title="Points Race", group="Cat 1/2", status="Final")
    states = [table(n, long=long), table(n, laps=1, long=long)]
    states.append(table(n, laps=1, penalty=-5, long=long))
    states.append(table(n, laps=-1, penalty=-20, header=final, long=long))
    first = seen("sprint_points", states[0])
    totals = None
    for data in states:
        assert seen("sprint_points", data) == first
        px = {px for s, _r, px, _c in drawn if s in {str(r.total) for r in data.rows}}
        assert totals is None or px == totals
        totals = px


def test_the_rider_table_keeps_its_headings_and_plain_laps(qtbot, drawn, monkeypatch):
    """The table keeps its heading row, with RIDER over the plates, and
    its laps as plain "+1" and "−1": the Madison's "L" is for a table
    with no headings."""
    from madtracker.board.payloads import lap_text

    plates = record_plates(monkeypatch)
    data = table(9, laps=1, penalty=-5)
    data.rows[4].laps = -1
    render(qtbot, "sprint_points", data)
    seen = strings(drawn)
    for heading in ("#", "RIDER", "SPRINT PTS", "LAPS", "PENALTY", "TOTAL"):
        assert heading in seen
    assert lap_text(1) in seen and lap_text(-1) in seen
    assert not [s for s in seen if s.endswith("L") and s[:1] in "+−"]
    rider = next(r for s, r, *_ in drawn if s == "RIDER")
    assert rider.left() == pytest.approx(min(pl.left() for pl in plates), abs=0.5)


# Names of a usual length and short names, as design section 10 measures them.
USUAL = ["Arlo Quillan", "Bexa Yarrow", "Corin Fallowby", "Dalia Vesk", "Emrys Dunhallow"]
SHORT = ["Ada Quill", "Bo Lin", "Cy Dorn", "Di Ash"]


def test_the_rider_sizes_design_section_10_states_at_1080(qtbot, drawn):
    """Five riders of a usual length set start list names of 100 px
    against the base list's 56; five short-name riders set table totals
    of 116 px and names of 74, nine riders 72 and 46, sixteen 44 and 36."""
    roster = [P.Entry(bibs=[str(i + 1)], names=[n]) for i, n in enumerate(USUAL)]
    render(qtbot, "pre_race", P.PreRace(header=START, roster=roster))
    assert {px for s, _r, px, _c in drawn if s in USUAL} == {100}
    for n, total_px, name_px in ((5, 116, 74), (9, 72, 46), (16, 44, 36)):
        rows = [
            P.StandingRow(
                rank=i + 1,
                entry=P.Entry(bibs=[str(500 + i)], names=[SHORT[i % 4]]),
                sprints=[10 + i, None],
                total=1000 + i,
            )
            for i in range(n)
        ]
        drawn.clear()
        render(qtbot, "sprint_points", P.Standings(RUNNING, 2, rows, current_sprint=1))
        totals = {px for s, _r, px, _c in drawn if s in {str(r.total) for r in rows}}
        assert totals == {total_px}, n
        assert {px for s, _r, px, _c in drawn if s in SHORT} == {name_px}, n


def rider_table_look(qtbot, s, size=(1920, 1080)) -> tuple:
    """What the feed's table for ``s`` is sized at: the row height, the
    total's and the names' sizes, the names' fit, and the rows a page is
    sized for."""
    from madtracker.control import board_feed as bf

    layout, payload = bf.board_for(s.view())
    assert layout == "sprint_points"
    w = render(qtbot, layout, payload, size=size)
    page = w.pages["sprint_points"]
    _key, lay = page._rider_layout
    look = (round(lay.rh), lay.total_f.pixelSize(), round(lay.name_size), round(lay.scale, 3))
    return look, page.paging(payload)[2]


@pytest.mark.parametrize("size", [(1920, 1080), (1024, 768)])
@pytest.mark.parametrize("riders", [6, 9, 17])
def test_a_rider_leaving_or_coming_back_never_resizes_the_table(qtbot, tmp_path, size, riders):
    """The running table is sized for the field that started, so a rider
    leaving (Did Not Finish, Disqualify, Withdrawn) or the Undo of it never
    steps the rows or the type, where a field of one fewer would take other
    sizes or fewer pages."""
    store, s, ids = live_field(tmp_path, riders, teams=False)
    try:
        for r in ids[:4]:
            assert s.click(r).ok
        assert s.record_sprint().ok
        start = rider_table_look(qtbot, s, size)
        for kind in ("dnf", "dq", "withdrawn"):
            assert s.act(ids[-1], kind).ok
            assert rider_table_look(qtbot, s, size) == start, kind
            assert s.undo().ok
            assert rider_table_look(qtbot, s, size) == start, kind
    finally:
        store.close()


# Elimination and the result -------------------------------------------------

# Invented riders, the second with a name long enough to set a list's size.
WIDE_NAMES = [
    "Ana Lee", "Maximiliana Vanderbilt-Rochester", "Ximena", "Dee Okonkwo", "Eli Brandvold",
    "Fay Pell", "Gus Szymanowski", "Hal Haddad", "Ivy Fairweather", "Jo Ng", "Kai Lindqvist",
    "Liv Delacroix-Moreau", "Max Mori", "Nia Calloway", "Oz Abernathy", "Pia Fox",
]  # fmt: skip


def wide_entry(i: int) -> P.Entry:
    return P.Entry(
        bibs=[str([7, 104, 12, 3, 88, 21, 9, 115][i % 8] + i // 8)], names=[WIDE_NAMES[i]]
    )


@pytest.mark.parametrize(("n", "px"), [(5, 85), (9, 45), (16, 45)])
def test_the_start_list_names_have_the_room_a_bar_would_take(qtbot, drawn, n, px):
    """A start list's rows have no bar, so a long name sets the list's
    names at the size a plain list of rows gives them at 1080p."""
    data = P.PreRace(header=START, roster=[wide_entry(i) for i in range(n)])
    render(qtbot, "pre_race", data, size=(1920, 1080))
    assert {s_px for s, _r, s_px, _c in drawn if s in WIDE_NAMES[:n]} == {px}


@pytest.mark.parametrize(("left", "px"), [(10, 39), (4, 52)])
def test_the_riders_still_in_have_the_room_a_bar_would_take(qtbot, drawn, left, px):
    """The riders still in have no bar, so their names have its room: at
    1080p ten left set their names at 39 px and four left at 52."""
    field = [wide_entry(i) for i in range(12)]
    data = P.Elimination(
        header=ELIM,
        remaining=field[12 - left :],
        last_eliminated=field[11 - left],
        eliminated=field[: 11 - left],
    )
    render(qtbot, "elimination", data, size=(1920, 1080))
    names = {e.names[0] for e in data.remaining}
    assert {s_px for s, _r, s_px, _c in drawn if s in names} == {px}


ELIM = P.Header(title="Elimination", group="Cat 1/2", status="3 of 12 out")
FINAL = P.Header(title="Scratch Race", group="Cat 1/2", status="Final")


def elimination(n: int, long: bool = False, out_before: int = 2) -> P.Elimination:
    es = [rider(i, long) for i in range(n + 1 + out_before)]
    return P.Elimination(
        header=ELIM, remaining=es[:n], last_eliminated=es[n], eliminated=es[n + 1 :]
    )


def result(n: int, long: bool = False, header: P.Header = FINAL) -> P.Finish:
    return P.Finish(header=header, placings=[P.Placing(i + 1, rider(i, long)) for i in range(n)])


def record_texts(monkeypatch) -> list[tuple]:
    """Every line of text: its ink's box from its capitals' top, its size, color and device.

    The ink's left edge follows the line's alignment, so a centered name
    is measured where it is drawn, not where its rect starts.
    """
    from PySide6.QtCore import Qt

    from madtracker.board import theme as t

    seen: list[tuple] = []
    text = t.text
    left_v = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

    def record(p, rect, s, f, color, align=left_v, *a, **k):
        used = text(p, rect, s, f, color, align, *a, **k)
        fm = QFontMetricsF(f)
        if align & Qt.AlignmentFlag.AlignHCenter:
            left = rect.center().x() - used / 2
        elif align & Qt.AlignmentFlag.AlignRight:
            left = rect.right() - used
        else:
            left = rect.left()
        top = rect.center().y() + (fm.ascent() - fm.descent()) / 2 - fm.capHeight()
        ink = QRectF(left, top, used, fm.capHeight())
        seen.append((s, ink, f.pixelSize(), QColor(color).name(), p.device()))
        return used

    monkeypatch.setattr(t, "text", record)
    return seen


ROW_PAGES = [("elimination", n) for n in (1, 3, 4, 6, 8, 14)] + [
    ("finish", n) for n in (3, 8, 16, 24)
]


def _row_data(layout: str, n: int, long: bool = False):
    return elimination(n, long) if layout == "elimination" else result(n, long)


@pytest.mark.parametrize("n", [1, 3, 4, 6, 8, 14])
def test_elimination_rows_and_cards_take_the_row_shape(qtbot, monkeypatch, n):
    """The riders still in, as cards or as rows, and the last-out card are
    each painted by the Madison's band: square left end, rounded right end.
    A rider still in has no bar, since an elimination has no leader; the
    last-out card's bar is the page's one bar."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    w = render(qtbot, "elimination", elimination(n))
    page = w.pages["elimination"]
    u = page.u
    assert len(bands) == n + 1
    assert [b["color"] for b in bands] == [None] * n + [t.OUT.name()]
    bands.clear()
    page.fresh = False
    img = page.grab().toImage()
    for b in bands[:n]:
        row = b["row"]
        corner = img.pixelColor(int(row.left() + 1), int(row.top() + 1))
        assert _close(corner, t.ROW, 6), corner.name()
        foot = img.pixelColor(int(row.left() + team_rows.SWATCH_W * u / 2), int(row.bottom() - 3))
        assert _close(foot, t.ROW, 6), foot.name()
        right = img.pixelColor(int(row.right() - 1), int(row.top() + 1))
        assert _close(right, t.BG, 6), right.name()


@pytest.mark.parametrize("fresh", [True, False], ids=["eliminated", "last-out"])
def test_the_eliminated_card_bar_is_the_out_color(qtbot, monkeypatch, drawn, fresh):
    """The last-out card is a rider row whose bar is the out color. While
    the bell's news is fresh the card keeps its red treatment, the red
    edge and the Eliminated label; settled, it reads Last out without
    the edge."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    w = render(qtbot, "elimination", elimination(4))
    page = w.pages["elimination"]
    page.fresh = fresh
    bands.clear()
    drawn.clear()
    img = page.grab().toImage()
    u = page.u
    card = bands[-1]
    assert card["color"] == t.OUT.name()
    assert card["slant"] == t.SLANT and card["texture"] is page.texture
    row = card["row"]
    foot = img.pixelColor(int(row.left() + team_rows.SWATCH_W * u / 2), int(row.bottom() - 4 * u))
    assert _close(foot, t.OUT, 24), foot.name()
    edge = img.pixelColor(int(row.right() - 3 * u), int(row.center().y()))
    assert _close(edge, t.OUT, 40) == fresh, edge.name()
    label = "ELIMINATED" if fresh else "LAST OUT"
    assert [c for s, _r, _px, c in drawn if s == label] == [(t.OUT if fresh else t.MUTED).name()]


def test_the_podium_bars_are_the_accent_and_the_rest_have_none(qtbot, monkeypatch):
    """Every place is a rider row; the podium's three bars are the accent,
    as 1st is, and the rows below it have no bar. A venue's accent follows."""
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    w = render(qtbot, "finish", result(8))
    page = w.pages["finish"]
    accent = t.ACCENT.name()
    assert [b["color"] for b in bands] == [accent] * 3 + [None] * 5
    assert {b["slant"] for b in bands} == {t.SLANT}
    assert all(b["texture"] is page.texture for b in bands)
    bands.clear()
    w.set_accent("#3d8bff")
    try:
        w.grab()
        assert [b["color"] for b in bands[:3]] == [t.ACCENT.name()] * 3 != [accent] * 3
    finally:
        w.set_accent(None)
    bands.clear()
    render(qtbot, "finish", result(24))
    assert len(bands) == 24
    # A rider tied for 3rd below the podium's rows is on the podium too.
    tied = result(8)
    tied.placings[3].place = 3
    bands.clear()
    render(qtbot, "finish", tied)
    assert [b["color"] for b in bands] == [accent] * 4 + [None] * 4


def test_the_result_sizes_design_section_10_states_at_1080(qtbot, drawn):
    """Three places of a usual length set their names at 112 px against
    the base 64, and six places at 98 and 58 against 64 and 38."""
    names = [*USUAL, "Fenna Tamsk"]
    for n, podium_px, rest_px in ((3, 112, None), (6, 98, 58)):
        data = P.Finish(
            header=FINAL,
            placings=[
                P.Placing(i + 1, P.Entry(bibs=[str(i + 1)], names=[names[i]])) for i in range(n)
            ],
        )
        drawn.clear()
        render(qtbot, "finish", data)
        assert {px for s, _r, px, _c in drawn if s in names[:3]} == {podium_px}, n
        if rest_px:
            assert {px for s, _r, px, _c in drawn if s in names[3:n]} == {rest_px}, n


def test_an_undecided_results_rows_hold_still_as_its_places_are_decided(qtbot, monkeypatch):
    """A Win-and-Out shows its places as the bells decide them: the rows
    below the podium keep one place column, so a tenth place decided
    never moves the rows before it."""
    bands = record_bands(monkeypatch)
    lefts = set()
    for n in range(4, 13):
        header = P.Header(title="Win-and-Out", group="Cat 1/2", status=f"{n} of 12 places")
        bands.clear()
        render(qtbot, "finish", result(n, header=header))
        lefts.add(round(bands[3]["row"].left(), 3))
    assert len(lefts) == 1


# Invented riders of every length, a few long enough that a full result
# cuts or initials them.
RESULT_NAMES = [
    "Arlo Quillan", "Maribel Vanterpool-Ashcombe", "Corin Fallowby", "Dov Okonjeru",
    "Emrys Brandquist", "Fenna Pell", "Gideon Szymczakowski", "Hale Haddington",
    "Ines Fairbrother", "Jory Ng", "Kestrel Lindqvaard", "Linnea Delacourt-Moreno",
    "Mace Mori", "Nell Callowhill", "Odile Abernethy-Cole", "Pip Fox", "Quinlan Kowalewski",
    "Rue Yoon", "Saffi Whitcombe", "Tamsin Duchesne", "Ugo Rahimova", "Vida Brookfield",
    "Wren Ostrowiecki", "Xavi Navarrete", "Yara Fischbach", "Zeke Gallardo",
    "Anouk Petrakova", "Bram Okafor", "Cleo Ferreirinha", "Dax Morrow", "Edda Szaboles",
    "Finn Quill", "Gail Trant", "Hux Vargason", "Isla Wunder", "Jules Zellweger",
]  # fmt: skip
# How many characters of each name below the podium a plain column of
# names sets at that board size (a name cut to "D. Okonje…" is 9): the
# least the rows below the podium show. At 1080 a full result shows its
# first 24 places.
COLUMN_CHARS_1024 = [9, 8, 10, 8, 8, 11, 7, 9, 9, 9, 9, 8, 7, 8, 8, 8, 8, 8, 9, 8, 9]
COLUMN_CHARS_1080 = [12, 16, 10, 16, 15, 16, 7, 18, 19, 9, 15, 17, 7, 18, 8, 15, 15, 12, 15, 16, 14]


@pytest.mark.parametrize(
    ("size", "n"),
    [
        ((1024, 768), 24),
        ((1920, 1080), 18),
        ((1920, 1080), 24),
        ((1920, 1080), 27),
        ((1920, 1080), 36),
    ],
)
def test_the_rows_below_the_podium_give_their_names_the_room(qtbot, drawn, size, n):
    """Below the podium a row has no bar, so each name there shows at
    least as many characters as a plain column of names would."""
    from madtracker.board import theme as t

    data = P.Finish(
        header=FINAL,
        placings=[
            P.Placing(i + 1, P.Entry(bibs=[str(10 + 3 * i)], names=[RESULT_NAMES[i]]))
            for i in range(n)
        ],
    )
    render(qtbot, "finish", data, size=size)
    least = COLUMN_CHARS_1024 if size[0] == 1024 else COLUMN_CHARS_1080
    for name, want in zip(RESULT_NAMES[3:n], least, strict=False):
        short = t.initialed(name)
        shown = [
            s
            for s, *_ in drawn
            if s in (name, short) or (s.endswith("…") and short.startswith(s[:-1]))
        ]
        assert len(shown) == 1, name
        got = len(shown[0]) - shown[0].endswith("…")
        assert got >= want, (name, shown[0])


@pytest.mark.parametrize("long", [False, True], ids=["usual", "long"])
@pytest.mark.parametrize("label", ["bibs_names", "names", "bibs"])
@pytest.mark.parametrize(("layout", "n"), ROW_PAGES)
@pytest.mark.parametrize("size", [(1920, 1080), (1440, 1080), (1000, 900)])
def test_the_result_and_elimination_names_clear_the_bar(
    qtbot, monkeypatch, layout, n, label, long, size
):
    """However tall the row or card, every plate, name, and lap chip on it
    keeps SLANT_AIR from the bar's slanted edge where it leans nearest,
    and stays inside it; a place stands left of its row, as on the table.
    A row or card with no bar (a result's row below the podium, a rider
    still in an elimination) keeps its entry inside its square left end."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    plates = record_plates(monkeypatch)
    chips = record_chips(monkeypatch)
    texts = record_texts(monkeypatch)
    w = render(qtbot, layout, _row_data(layout, n, long), size=size, label=label)
    page = w.pages[layout]
    u = page.u
    air = team_rows.SLANT_AIR * u - 0.01
    rows = [(b["row"], b["color"]) for b in bands]
    assert rows
    digits = {t.PLATE_TEXT.name(), t.PLATE_OUT_TEXT.name()}
    mine = [(s, ink) for s, ink, _px, c, dev in texts if dev is page and c not in digits]
    ordinals = {P.ordinal(i) for i in range(1, n + 1)}

    def clear(row: QRectF, color, x: float, top: float) -> bool:
        if color is None:
            return x >= row.left()
        return swatch_air(row, x, top, u) >= air

    for row, color in rows:
        for s, ink in mine:
            if s in ordinals:
                # Its own row's, not the next column's.
                if row.top() <= ink.center().y() <= row.bottom() and ink.center().x() < row.right():
                    assert ink.right() <= row.left(), s
                continue
            if not row.contains(ink.center()):
                continue
            assert clear(row, color, ink.left(), ink.top()), s
            assert ink.right() <= row.right(), s
        for pl in [pl for pl in plates if row.contains(pl.center())]:
            assert clear(row, color, pl.left(), pl.top())
            assert row.top() <= pl.top() and pl.bottom() <= row.bottom()
            assert pl.right() <= row.right()
        for c, dev in chips:
            if dev is page and row.contains(c.center()):
                assert clear(row, color, c.left(), c.top())
                assert c.right() <= row.right()


# Score changes on the rider table --------------------------------------------


def bib(i: int) -> str:
    return rider(i).bibs[0]


def name(i: int) -> str:
    return rider(i).names[0]


def scored(
    prev: P.Standings,
    changes: dict[int, int],
    kind: str = "sprint",
    laps: dict[int, int] | None = None,
    penalties: dict[int, int] | None = None,
    status: str | None = None,
) -> P.Standings:
    """``prev`` after ``changes`` to the riders' totals, by their index, ranked again.

    A sprint's points go in its next column, so SPRINT PTS rises with the total.
    """
    data = copy.deepcopy(prev)
    index = {bib(i): i for i in range(len(prev.rows))}
    for r in data.rows:
        i = index[r.entry.bibs[0]]
        gain = changes.get(i, 0)
        r.total += gain
        r.laps += (laps or {}).get(i, 0)
        r.penalty += (penalties or {}).get(i, 0)
        if kind == "sprint":
            r.sprints = [*(v for v in r.sprints if v is not None), gain]
    data.rows.sort(key=lambda r: -r.total)
    for i, r in enumerate(data.rows):
        r.rank = i + 1
    if status is not None:
        data.header = replace(data.header, status=status)
    data.scored = P.Scored(kind, [(bib(i),) for i in changes])
    return data


def playing(qtbot, prev, size=(1920, 1080)):
    """A clocked board showing ``prev``, the table a score change plays from."""
    from madtracker.board.motion import ManualClock

    w = render(qtbot, "sprint_points", prev, size=size)
    clock = ManualClock(0.0)
    w.set_clock(clock)
    return w, clock


def frame(w, clock, drawn, at: float) -> dict:
    """What the board draws ``at`` ms on its clock: each string's rect, size and color."""
    clock.advance(at - clock.now())
    drawn.clear()
    w.grab()
    return {s: (QRectF(r), px, c) for s, r, px, c in drawn}


def record_score_chips(monkeypatch) -> list[tuple[str, str, str, QRectF]]:
    """Every score chip drawn: its text, fill, ink and resting rect."""
    from madtracker.board import pages

    chips: list = []
    chip = pages.score_chip

    def record(p, rect, s, f, fill, ink, *args, **kwargs):
        chips.append((s, fill.name(), ink.name(), QRectF(rect)))
        return chip(p, rect, s, f, fill, ink, *args, **kwargs)

    monkeypatch.setattr(pages, "score_chip", record)
    return chips


def order(at: dict, indexes: list[int]) -> list[int]:
    """The riders ``indexes`` top to bottom as drawn."""
    return sorted((i for i in indexes if name(i) in at), key=lambda i: at[name(i)][0].center().y())


# Past the end of a two-rider play: both totals landed and the rows moved.
SETTLED = scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS + scorebug.SWAP_MS + scorebug.REORDER_MS + 50


def test_a_points_race_sprint_slams_each_riders_points_in_order_then_reorders(
    qtbot, drawn, monkeypatch
):
    from madtracker.board import scorebug
    from madtracker.board import theme as t

    chips = record_score_chips(monkeypatch)
    prev = table(9)
    # Rider 2 (56) takes the lead with 5; rider 4 (52) passes rider 3 (54) with 3.
    data = scored(prev, {2: 5, 4: 3}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    at = frame(w, clock, drawn, 100)
    assert "+5" in at and "+3" not in at and "61" not in at
    assert [c[:3] for c in chips] == [("+5", t.ACCENT.name(), t.ACCENT_INK.name())]
    # On rider 2's row, right-aligned to the TOTAL column.
    assert at["+5"][0].center().y() == pytest.approx(at[name(2)][0].center().y(), abs=1)
    assert chips[-1][3].right() == pytest.approx(at["60"][0].right(), abs=1)
    # The headings stand while it plays.
    for heading in ("#", "RIDER", "SPRINT PTS", "LAPS", "TOTAL"):
        assert heading in at
    # Rows hold their old order while the totals play.
    assert order(at, list(range(9))) == list(range(9))
    at = frame(w, clock, drawn, scorebug.STEP_GAP_MS + 100)
    assert "+5" in at and "+3" in at and "61" not in at
    at = frame(w, clock, drawn, scorebug.SWAP_AT_MS + 100)
    assert "+3" in at and "61" in at
    land = scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    held = frame(w, clock, drawn, land - 10)[name(2)][0].center().y()
    mid = frame(w, clock, drawn, land + scorebug.REORDER_MS / 2)[name(2)][0].center().y()
    at = frame(w, clock, drawn, SETTLED)
    assert at[name(2)][0].center().y() < mid < held
    assert "+5" not in at and "+3" not in at
    assert order(at, list(range(9))) == [2, 0, 1, 4, 3, 5, 6, 7, 8]
    assert not page.scoring_now()


def test_a_six_place_sprint_on_a_full_page_overlaps_its_chips_then_rests_as_a_fresh_board(
    qtbot, drawn, monkeypatch
):
    """On a page of short rows, chips a gap apart draw in sprint order, so
    a later chip lands over the one before; each total lands at its own
    step's time; the table at rest is the board a fresh feed draws."""
    chips = record_score_chips(monkeypatch)
    prev = table(16)
    # The last six riders (40 down to 30) score, the last the most.
    data = scored(prev, {15: 20, 14: 15, 13: 12, 12: 9, 11: 6, 10: 3}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    gap, land = scorebug.STEP_GAP_MS, scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    chips.clear()
    frame(w, clock, drawn, 2 * gap + 100)
    assert [c[0] for c in chips] == ["+20", "+15", "+12"]
    # Each chip rests on its own rider's row, one row apart up the table.
    ys = [c[3].center().y() for c in chips]
    assert ys[0] > ys[1] > ys[2]
    at = frame(w, clock, drawn, 2 * gap + scorebug.SWAP_AT_MS + 100)
    assert {"50", "47", "46"} <= set(at)
    held = frame(w, clock, drawn, 5 * gap + land - 10)
    assert order(held, list(range(16))) == list(range(16))
    frame(w, clock, drawn, 5 * gap + land + scorebug.REORDER_MS + 10)
    assert not page.scoring_now()
    fresh = render(qtbot, "sprint_points", copy.deepcopy(data))
    assert w.grab().toImage() == fresh.grab().toImage()


def accent_bars(w, clock, drawn, bands, at: float, n: int = 9) -> dict[int, float]:
    """The rows whose band has the accent bar ``at`` ms on the clock, each with the bar's opacity."""
    from madtracker.board import theme as t

    bands.clear()
    shown = frame(w, clock, drawn, at)
    bars = {}
    for b in bands:
        if b["color"] == t.ACCENT.name():
            mid = b["row"].center().y()
            i = min(range(n), key=lambda i: abs(shown[name(i)][0].center().y() - mid))
            bars[i] = b["opacity"]
    return bars


def test_the_leaders_bar_fades_to_the_new_leader_as_the_rows_slide(qtbot, drawn, monkeypatch):
    """The accent bar stays with the leader the stands see until the last
    total lands, then fades out on that row as it fades in on the new
    leader's while the rows slide. It never jumps from one row to another,
    and it is never at full strength on two rows at once."""
    from madtracker.board import scorebug

    bands = record_bands(monkeypatch)
    prev = table(9)
    data = scored(prev, {2: 5}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    frames = {at: accent_bars(w, clock, drawn, bands, at) for at in range(0, int(SETTLED), 16)}
    for at, bars in frames.items():
        assert sum(op == 1.0 for op in bars.values()) <= 1, (at, bars)
    reorder = scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    assert all(frames[at] == {0: 1.0} for at in frames if at <= reorder)
    mid = frames[16 * round((reorder + scorebug.REORDER_MS / 2) / 16)]
    assert set(mid) == {0, 2} and all(0 < op < 1 for op in mid.values())
    assert accent_bars(w, clock, drawn, bands, reorder + scorebug.REORDER_MS + 50) == {2: 1.0}


def test_a_tempo_race_chip_reads_plus_one(qtbot, drawn, monkeypatch):
    chips = record_score_chips(monkeypatch)
    prev = table(9)
    data = scored(prev, {3: 1}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    frame(w, clock, drawn, 100)
    assert [c[0] for c in chips] == ["+1"]


def test_a_points_race_lap_and_penalty_slam_and_corrections_stay_quiet(qtbot, drawn, monkeypatch):
    from madtracker.board import scorebug
    from madtracker.board import theme as t

    chips = record_score_chips(monkeypatch)
    prev = table(9)
    lapped = scored(prev, {5: 20}, kind="lap_gained", laps={5: 1})
    w, clock = playing(qtbot, prev)
    page = w.pages["sprint_points"]
    w.set_layout("sprint_points", lapped)
    at = frame(w, clock, drawn, 100)
    assert [c[:3] for c in chips] == [("+20", t.ACCENT.name(), t.ACCENT_INK.name())]
    # The lap figure crossfades in as the chip slams, before the new total.
    assert "+1" in at and "70" not in at
    at = frame(w, clock, drawn, 5000)
    assert "+1" in at and "70" in at and not page.scoring_now()
    chips.clear()
    penalized = scored(lapped, {1: -5}, kind="penalty", penalties={1: -5})
    w.set_layout("sprint_points", penalized)
    at = frame(w, clock, drawn, clock.now() + 100)
    assert [c[:3] for c in chips] == [("−5", t.OUT.name(), t.TEXT.name())]
    assert "53" not in at
    # A redraw leaves the play running; a correction stops it and moves
    # quietly to the figures that stand, with no chip.
    w.set_layout("sprint_points", replace(penalized, scored=None))
    assert page.scoring_now()
    lowered = copy.deepcopy(penalized)
    row = next(r for r in lowered.rows if r.entry.bibs[0] == bib(1))
    row.penalty, row.total = -2, row.total + 3
    lowered.scored = None
    chips.clear()
    w.set_layout("sprint_points", lowered)
    frame(w, clock, drawn, clock.now() + 100)
    assert page.scoring_now() and not chips
    at = frame(w, clock, drawn, clock.now() + scorebug.REORDER_MS)
    assert not page.scoring_now() and not chips
    assert "−2" in at and "56" in at and "53" not in at


@pytest.mark.parametrize("statuses", [["Final"], ["Final", "Provisional"]], ids=["final", "reopen"])
def test_a_status_change_mid_sequence_leaves_the_rider_play_running(
    qtbot, drawn, monkeypatch, statuses
):
    """Mark Final, and Reopen, as a Points Race's final sprint plays: the
    top bar takes each status at once, every chip still plays, and the
    table rests as a fresh board fed the last payload."""
    chips = record_score_chips(monkeypatch)
    prev = table(9)
    data = scored(prev, {2: 5, 4: 3, 6: 2, 8: 1}, status="Provisional")
    w, clock = playing(qtbot, prev)
    page = w.pages["sprint_points"]
    w.set_layout("sprint_points", data)
    frame(w, clock, drawn, 300)
    for i, status in enumerate(statuses):
        last = replace(copy.deepcopy(data), scored=None)
        last.header = replace(last.header, status=status)
        w.set_layout("sprint_points", last)
        at = frame(w, clock, drawn, 400 + 100 * i)
        assert w.top_bar.header.status == status and status.upper() in at
        assert page.scoring_now()
    frame(w, clock, drawn, 3 * scorebug.STEP_GAP_MS + 100)
    assert list(dict.fromkeys(c[0] for c in chips)) == ["+5", "+3", "+2", "+1"]
    frame(w, clock, drawn, 3 * scorebug.STEP_GAP_MS + SETTLED)
    assert not page.scoring_now()
    fresh = render(qtbot, "sprint_points", copy.deepcopy(last))
    assert w.grab().toImage() == fresh.grab().toImage()


def under(marks, heading: str, y: float, right: float | None = None) -> dict[str, float]:
    """The figures right-aligned under ``heading`` on the row through ``y``, each at its faintest.

    ``right`` is the heading's right edge, for a frame that does not draw it.
    """
    if right is None:
        right = next(r.right() for s, r, _op in marks if s == heading)
    return faintest(
        marks,
        lambda s, r: s != heading and abs(r.right() - right) < 1 and abs(r.center().y() - y) < 2,
    )


def painted_at(w, clock, marks, at: float) -> list:
    """What the board paints ``at`` ms on its clock, with each string's opacity."""
    clock.advance(at - clock.now())
    marks.clear()
    w.grab()
    return list(marks)


def row_y(marks, i: int) -> float:
    return next(r.center().y() for s, r, _op in marks if s == name(i))


def test_sprint_pts_crossfade_as_each_chip_slams(qtbot, monkeypatch):
    """A sprint's SPRINT PTS crossfade quietly in place as each row's chip
    slams, while its total is still under the chip; a later row keeps its
    old figure until its own step starts; a figure that does not change is
    never drawn faint; at rest the table is the board a fresh feed draws."""
    chips = record_score_chips(monkeypatch)
    marks = record_opacities(monkeypatch)
    gap, fade = scorebug.STEP_GAP_MS, scorebug.SIDE_FADE_MS
    prev = table(12, laps=1)
    # Riders 0 to 3 place; SPRINT PTS 5, 4, 3, 2 become 10, 7, 5, 3.
    data = scored(prev, {0: 5, 1: 3, 2: 2, 3: 1}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    at = painted_at(w, clock, marks, 100)
    first = under(at, "SPRINT PTS", row_y(at, 0))
    # The old figure fades out before the new one comes.
    assert set(first) == {"5"} and 0 < first["5"] < 1
    assert under(at, "SPRINT PTS", row_y(at, 3)) == {"2": 1.0}
    assert [c[0] for c in chips] == ["+5"]
    chips.clear()
    at = painted_at(w, clock, marks, fade)
    assert under(at, "SPRINT PTS", row_y(at, 0)) == {"10": 1.0}
    assert "+5" in [c[0] for c in chips] and "65" not in strings(at)
    at = painted_at(w, clock, marks, 3 * gap + 100)
    last = under(at, "SPRINT PTS", row_y(at, 3))
    assert set(last) == {"2"} and 0 < last["2"] < 1
    # Rider 1's lap stands through the play at full strength.
    for ms in (100, gap + 100, gap + fade, 3 * gap + 100):
        at = painted_at(w, clock, marks, ms)
        assert under(at, "LAPS", row_y(at, 1)) == {"+1": 1.0}
    painted_at(w, clock, marks, 6000)
    assert not w.pages["sprint_points"].scoring_now()
    fresh = render(qtbot, "sprint_points", copy.deepcopy(data))
    assert w.grab().toImage() == fresh.grab().toImage()


def test_a_lap_gained_crossfades_its_laps_figure_as_the_chip_slams(qtbot, monkeypatch):
    chips = record_score_chips(monkeypatch)
    marks = record_opacities(monkeypatch)
    prev = table(12)
    data = scored(prev, {5: 20}, kind="lap_gained", laps={5: 1})
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    at = painted_at(w, clock, marks, 100)
    laps = under(at, "LAPS", row_y(at, 5))
    assert set(laps) == {"+1"} and 0 < laps["+1"] < 1
    assert [c[0] for c in chips] == ["+20"]
    chips.clear()
    at = painted_at(w, clock, marks, scorebug.SIDE_FADE_MS)
    assert under(at, "LAPS", row_y(at, 5)) == {"+1": 1.0}
    assert chips and "70" not in strings(at)
    painted_at(w, clock, marks, 5000)
    assert not w.pages["sprint_points"].scoring_now()
    fresh = render(qtbot, "sprint_points", copy.deepcopy(data))
    assert w.grab().toImage() == fresh.grab().toImage()


def test_a_penalty_crossfades_its_figure_as_the_chip_slams(qtbot, monkeypatch):
    """The first penalty's figure fades in under its heading as its column glides open."""
    chips = record_score_chips(monkeypatch)
    marks = record_opacities(monkeypatch)
    prev = table(12)
    data = scored(prev, {1: -5}, kind="penalty", penalties={1: -5})
    fresh = render(qtbot, "sprint_points", copy.deepcopy(data))
    # The heading stands to one edge, and early in the opening it is not drawn yet.
    right = next(r.right() for s, r, _op in marks if s == "PENALTY")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    at = painted_at(w, clock, marks, 100)
    penalty = under(at, "PENALTY", row_y(at, 1), right)
    assert set(penalty) == {"−5"} and 0 < penalty["−5"] < 1
    assert [c[0] for c in chips] == ["−5"]
    at = painted_at(w, clock, marks, scorebug.SIDE_FADE_MS)
    assert under(at, "PENALTY", row_y(at, 1)) == {"−5": 1.0}
    assert "53" not in strings(at)
    painted_at(w, clock, marks, 5000)
    assert w.grab().toImage() == fresh.grab().toImage()


def heading_right(w, clock, drawn, at: float, heading: str = "SPRINT PTS") -> float:
    return frame(w, clock, drawn, at)[heading][0].right()


def heading_steps(w, clock, drawn, start: float, end: float) -> list[float]:
    """SPRINT PTS's right edge in each 16 ms frame from ``start`` to ``end``."""
    from madtracker.board.motion import FRAME_MS

    out, at = [], start
    while at <= end:
        out.append(heading_right(w, clock, drawn, at))
        at += FRAME_MS
    return out


def assert_glides(xs: list[float], start: float, end: float) -> None:
    """``xs``, one a frame, run from ``start`` to ``end``, some frame strictly
    between, and no frame more than a fifth of the way: neither ease moves
    a tenth of the way in 16 ms."""
    assert xs[0] == pytest.approx(start, abs=0.5) and xs[-1] == pytest.approx(end, abs=0.5)
    lo, hi = sorted((start, end))
    assert any(lo + 1 < x < hi - 1 for x in xs)
    assert max(abs(b - a) for a, b in zip(xs, xs[1:], strict=False)) < (hi - lo) / 5


def test_the_first_penalty_glides_its_column_open_and_an_undo_glides_it_shut(
    qtbot, drawn, monkeypatch
):
    """The first penalty opens its column over SIDE_FADE_MS from its step's
    start: SPRINT PTS and LAPS slide left, headings and figures together,
    never in one frame, as the PENALTY heading fades in. A second penalty
    moves nothing. The Undo of both closes it over the quiet move, the
    heading fading out. Each rests as a fresh board."""
    looks = record_looks(monkeypatch)
    prev = table(8)
    w, clock = playing(qtbot, prev)
    shut = heading_right(w, clock, drawn, 0)
    first = scored(prev, {1: -5}, kind="penalty", penalties={1: -5})
    w.set_layout("sprint_points", first)
    looks.clear()
    xs = heading_steps(w, clock, drawn, 0, scorebug.SIDE_FADE_MS + 32)
    assert any(0 < op < 1 for s, op, _dx in looks if s == "PENALTY")
    fresh = render(qtbot, "sprint_points", copy.deepcopy(first))
    drawn.clear()
    fresh.grab()
    opened = next(r.right() for s, r, *_ in drawn if s == "SPRINT PTS")
    assert opened < shut - 100
    assert_glides(xs, shut, opened)
    frame(w, clock, drawn, 5000)
    assert w.grab().toImage() == fresh.grab().toImage()

    second = scored(first, {3: -2}, kind="penalty", penalties={3: -2})
    w.set_layout("sprint_points", second)
    steps = heading_steps(w, clock, drawn, 5000, 5000 + scorebug.SIDE_FADE_MS + 32)
    assert set(steps) == {opened}

    frame(w, clock, drawn, 10000)
    w.set_layout("sprint_points", replace(copy.deepcopy(prev), scored=None))
    looks.clear()
    xs = heading_steps(w, clock, drawn, 10000, 10000 + scorebug.REORDER_MS + 16)
    assert_glides(xs, opened, shut)
    assert any(0 < op < 1 for s, op, _dx in looks if s == "PENALTY")
    frame(w, clock, drawn, 12000)
    fresh = render(qtbot, "sprint_points", copy.deepcopy(prev))
    assert w.grab().toImage() == fresh.grab().toImage()


def test_the_penalty_heading_is_never_cut_or_drawn_under_laps_as_its_column_glides(
    qtbot, monkeypatch
):
    """In every frame of the PENALTY column opening and closing, the heading
    is the whole word or not drawn, and while it and LAPS both show, their
    ink never meets. It fades in over the last part of the opening and out
    over the first part of the closing."""
    from PySide6.QtGui import QFontMetricsF

    from ui.board_helpers import ink

    marks = record_paint(monkeypatch)
    prev = table(8)
    w, clock = playing(qtbot, prev)
    first = scored(prev, {1: -5}, kind="penalty", penalties={1: -5})

    def heading(s: str):
        found = [(r, op, f) for t_, r, op, f, *_ in marks if t_ == s and op > 0]
        return found[0] if found else None

    def check(start: float, end: float) -> list[float]:
        strengths, at = [], start
        while at <= end:
            clock.advance(at - clock.now())
            marks.clear()
            w.grab()
            pen, laps = heading("PENALTY"), heading("LAPS")
            strengths.append(pen[1] if pen else 0.0)
            if pen is not None:
                rect, op, f = pen
                assert rect.width() >= QFontMetricsF(f).horizontalAdvance("PENALTY"), at
                if op > 0.02 and laps is not None:
                    assert not ink("PENALTY", rect, f).intersects(ink("LAPS", laps[0], laps[2]))
            at += 16
        return strengths

    w.set_layout("sprint_points", first)
    opening = check(0, scorebug.SIDE_FADE_MS + 32)
    assert opening[0] == 0 and opening[-1] == 1 and sum(0 < k < 1 for k in opening) >= 2
    # Not drawn over the first part of the opening, while LAPS still slides under it.
    assert opening[len(opening) // 3] == 0
    clock.advance(5000 - clock.now())
    w.grab()
    w.set_layout("sprint_points", replace(copy.deepcopy(prev), scored=None))
    closing = check(5000, 5000 + scorebug.REORDER_MS + 16)
    assert closing[0] == 1 and closing[-1] == 0 and sum(0 < k < 1 for k in closing) >= 2


def test_the_undo_of_the_sprint_that_decided_the_race_moves_quietly(qtbot, drawn, monkeypatch):
    """The rider table's Undo of its final sprint slides the rows back as
    any Undo does, never in one frame, and rests as a fresh board."""
    chips = record_score_chips(monkeypatch)
    prev = table(9)
    decided = scored(prev, {8: 30}, status="Provisional")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", decided)
    at = frame(w, clock, drawn, 6000)
    was = at[name(8)][0].center().y()
    chips.clear()
    w.set_layout("sprint_points", replace(copy.deepcopy(prev), scored=None))
    page = w.pages["sprint_points"]
    ys, ms = [], 6000.0
    while ms <= 6000 + scorebug.REORDER_MS + 16:
        ys.append(frame(w, clock, drawn, ms)[name(8)][0].center().y())
        ms += 16
    assert not chips
    fresh = render(qtbot, "sprint_points", copy.deepcopy(prev))
    drawn.clear()
    fresh.grab()
    back = next(r.center().y() for s, r, *_ in drawn if s == name(8))
    assert back > was + 100
    assert_glides(ys, was, back)
    assert not page.scoring_now()
    assert w.grab().toImage() == fresh.grab().toImage()


# Four riders place, and the sprint reorders once its last total lands.
SPRINT = {8: 30, 6: 20, 4: 9, 2: 1}
SPRINT_REORDER = 3 * scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS + scorebug.SWAP_MS


def undo_frames(qtbot, monkeypatch, prev, data, at: float):
    """A play of ``data`` from ``prev``, its Undo ``at`` ms in, and 16 ms frames to rest.

    Returns each rider's row y in the frame before the Undo, then each
    frame's rows, the strings drawn with their opacity, whether a chip
    was drawn, and the PENALTY column's open fraction, and the rows at rest.
    """
    chips = record_score_chips(monkeypatch)
    marks = record_opacities(monkeypatch)
    names = [r.entry.names[0] for r in prev.rows]
    fresh = render(qtbot, "sprint_points", copy.deepcopy(prev))
    rest = {s: r.center().y() for s, r, _op in marks if s in names}
    w, clock = playing(qtbot, prev)
    page = w.pages["sprint_points"]
    w.set_layout("sprint_points", data)

    def one(ms: float):
        clock.advance(ms - clock.now())
        chips.clear()
        marks.clear()
        w.grab()
        rows = {s: r.center().y() for s, r, _op in marks if s in names}
        return rows, strongest(marks, lambda s, r: True), bool(chips), page._pen_open

    before = one(at)
    w.set_layout("sprint_points", replace(copy.deepcopy(prev), scored=None))
    after, ms = [], at + 16
    while ms <= at + scorebug.REORDER_MS + 48:
        after.append(one(ms))
        ms += 16
    assert not page.scoring_now()
    assert w.grab().toImage() == fresh.grab().toImage()
    return before, after, rest


def assert_no_jump(before, after, rest) -> None:
    """In the frame after the Undo, no row moves more than a frame's slide."""
    first = after[0][0]
    for who, y in before[0].items():
        assert abs(first[who] - y) <= 0.1 * abs(rest[who] - y) + 1, (who, y, first[who])


@pytest.mark.parametrize("at", [300, 1000, SPRINT_REORDER + 100])
def test_an_undo_mid_sprint_moves_from_the_rider_table_on_screen(qtbot, monkeypatch, at):
    """An Undo as a sprint plays, before or during its reorder: no row
    jumps, the chips go at once, and the table rests as a fresh board."""
    prev = table(9)
    before, after, rest = undo_frames(qtbot, monkeypatch, prev, scored(prev, SPRINT), at)
    assert_no_jump(before, after, rest)
    assert not any(chip for _rows, _seen, chip, _pen in after)
    # Rider 8's 74 lands at SWAP_AT_MS and dips back; rider 2's 57 never lands before 1000.
    landed = [seen.get("74", 0.0) for _rows, seen, _chip, _pen in after]
    assert (0 < landed[0]) == (at >= scorebug.SWAP_AT_MS) and landed[-1] == 0
    if at <= 1000:
        assert not any(seen.get("57") for _rows, seen, _chip, _pen in after)


def test_an_undo_of_a_first_penalty_closes_the_rider_column_from_where_it_stood(qtbot, monkeypatch):
    prev = table(9)
    first = scored(prev, {1: -5}, kind="penalty", penalties={1: -5})
    before, after, rest = undo_frames(qtbot, monkeypatch, prev, first, 100)
    assert_no_jump(before, after, rest)
    opened = [before[3]] + [pen for *_x, pen in after]
    assert 0 < opened[0] < 1 and opened[-1] == 0
    assert all(b <= a + 1e-9 for a, b in zip(opened, opened[1:], strict=False)), opened


def test_a_headless_board_opens_the_penalty_column_at_once(qtbot, drawn):
    prev = table(8)
    w = render(qtbot, "sprint_points", prev)
    first = scored(prev, {1: -5}, kind="penalty", penalties={1: -5})
    w.set_layout("sprint_points", first)
    fresh = render(qtbot, "sprint_points", copy.deepcopy(first))
    assert w.grab().toImage() == fresh.grab().toImage()


def test_a_rider_scoring_off_the_shown_page_turns_the_table_to_them(qtbot, drawn, monkeypatch):
    chips = record_score_chips(monkeypatch)
    prev = table(18)
    w, clock = playing(qtbot, prev)
    page = w.pages["sprint_points"]
    assert page.page_count() == 2 and page.per_page() == 9
    # A lap on the second page while the first is in view.
    lapped = scored(prev, {17: 10}, kind="lap_gained", laps={17: 1})
    w.set_layout("sprint_points", lapped)
    at = frame(w, clock, drawn, 100)
    assert [c[0] for c in chips] == ["+10"] and page.scoring_now()
    assert name(17) in at and page.shown_page() == 1
    frame(w, clock, drawn, 5000)
    # A sprint with one rider on each page plays on the earlier page, and
    # the page does not turn while it plays.
    chips.clear()
    data = scored(lapped, {1: 5, 13: 3}, status="After Sprint 3 of 8")
    w.set_layout("sprint_points", data)
    frame(w, clock, drawn, clock.now() + 100)
    assert page.scoring_now()
    w._turn_page()
    at = frame(w, clock, drawn, clock.now() + 3000)
    assert {c[0] for c in chips} == {"+5"}
    assert name(13) not in at and name(1) in at


def to_page(w, page: int) -> None:
    for _ in range(page):
        w._turn_page()


def rest_on(qtbot, data, page: int) -> QImage:
    """The board a fresh feed of ``data`` draws on ``page``, with no clock."""
    fresh = render(qtbot, "sprint_points", copy.deepcopy(data))
    to_page(fresh, page)
    return fresh.grab().toImage()


def y_of(at: dict, i: int) -> float:
    return at[name(i)][0].center().y()


ONE_STEP = scorebug.SWAP_AT_MS + scorebug.SWAP_MS


def test_a_rider_rising_off_the_page_in_view_leaves_over_the_top(qtbot, drawn, monkeypatch):
    """Seen from the second page, a rider whose lap takes them to the lead
    slides up and off the top, under the headings, and the first page's last
    rider comes in over the top. The headings stand untouched throughout,
    and at rest the board is a fresh one."""
    chips = record_score_chips(monkeypatch)
    prev = table(18)
    data = scored(prev, {13: 40}, kind="lap_gained", laps={13: 1})
    w, clock = playing(qtbot, prev)
    page = w.pages["sprint_points"]
    to_page(w, 1)
    w.grab()
    heads = round(page._rider_layout[1].rows_top) - 1

    def headings() -> QImage:
        return page.grab().toImage().copy(0, 0, page.width(), heads)

    still = headings()
    w.set_layout("sprint_points", data)
    at = frame(w, clock, drawn, 100)
    assert [c[0] for c in chips] == ["+40"] and page.shown_page() == 1
    start, top = y_of(at, 13), y_of(at, 9)
    pitch = y_of(at, 10) - top
    assert y_of(at, 8) == pytest.approx(top - pitch, abs=1)
    mid = frame(w, clock, drawn, ONE_STEP + scorebug.REORDER_MS / 2)
    assert y_of(mid, 13) < start and top - pitch < y_of(mid, 8) < top
    assert headings() == still
    end = frame(w, clock, drawn, ONE_STEP + scorebug.REORDER_MS - 1)
    assert y_of(end, 13) < top - 0.9 * pitch
    assert y_of(end, 8) == pytest.approx(top, abs=2)
    assert headings() == still
    frame(w, clock, drawn, ONE_STEP + scorebug.REORDER_MS + 50)
    assert not page.scoring_now() and page.shown_page() == 1
    assert w.grab().toImage() == rest_on(qtbot, data, 1)
    # The Undo, quiet, brings the rider back over the top.
    w.set_layout("sprint_points", copy.deepcopy(prev))
    at = frame(w, clock, drawn, clock.now())
    assert y_of(at, 13) == pytest.approx(top - pitch, abs=1)
    mid = frame(w, clock, drawn, clock.now() + scorebug.REORDER_MS / 2)
    assert y_of(mid, 13) > top - pitch and y_of(mid, 8) < top
    assert headings() == still
    frame(w, clock, drawn, clock.now() + scorebug.REORDER_MS)
    assert w.grab().toImage() == rest_on(qtbot, prev, 1)


def test_a_rider_falling_onto_the_page_in_view_comes_in_over_the_top(qtbot, drawn):
    """A penalty moved quietly, seen from the second page: the rider who
    falls from the first page comes in from above, and the one who rises
    to the first page leaves over the top."""
    prev = table(18)
    penalized = scored(prev, {4: -40}, kind="penalty", penalties={4: -40})
    penalized.scored = None
    w, clock = playing(qtbot, prev)
    to_page(w, 1)
    w.set_layout("sprint_points", penalized)
    at = frame(w, clock, drawn, 0)
    top = y_of(at, 9)
    pitch = y_of(at, 10) - top
    assert y_of(at, 4) == pytest.approx(top - pitch, abs=1)
    mid = frame(w, clock, drawn, scorebug.REORDER_MS / 2)
    assert y_of(mid, 9) < top and y_of(mid, 4) > top - pitch
    frame(w, clock, drawn, scorebug.REORDER_MS + 50)
    assert w.grab().toImage() == rest_on(qtbot, penalized, 1)


def test_a_sprint_plays_on_the_page_that_holds_most_of_its_riders(qtbot, drawn, monkeypatch):
    chips = record_score_chips(monkeypatch)
    prev = table(18)
    data = scored(prev, {12: 5, 15: 3, 2: 2}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    page = w.pages["sprint_points"]
    w.set_layout("sprint_points", data)
    assert page.turned_for_score
    at = frame(w, clock, drawn, 100)
    assert name(12) in at and name(2) not in at
    frame(w, clock, drawn, scorebug.STEP_GAP_MS + 100)
    frame(w, clock, drawn, 2 * scorebug.STEP_GAP_MS + 100)
    assert {c[0] for c in chips} == {"+5", "+3"}
    frame(w, clock, drawn, 6000)
    assert page.shown_page() == 1
    assert w.grab().toImage() == rest_on(qtbot, data, 1)


def test_a_sprint_tied_across_pages_plays_on_the_earlier_one(qtbot, drawn, monkeypatch):
    """Three pages of eleven, the third in view: one rider scores on each
    of the second and third, and the sprint plays on the second."""
    chips = record_score_chips(monkeypatch)
    prev = table(33)
    w, clock = playing(qtbot, prev)
    page = w.pages["sprint_points"]
    assert page.page_count() == 3 and page.per_page() == 11
    to_page(w, 2)
    w.set_layout("sprint_points", scored(prev, {15: 5, 25: 3}, status="After Sprint 3 of 8"))
    assert page.shown_page() == 1
    frame(w, clock, drawn, 100)
    frame(w, clock, drawn, scorebug.STEP_GAP_MS + 100)
    assert {c[0] for c in chips} == {"+5"}


def test_a_sprint_plays_on_the_table_alone_clocked_or_at_rest(qtbot, drawn, monkeypatch):
    """The table plays a sprint itself: nothing over it names the sprint,
    while it plays or after, and a board with no clock shows the result."""
    prev = table(9)
    data = scored(prev, {2: 5, 4: 3}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    for at in (100, 1300, SETTLED, 12000):
        frame(w, clock, drawn, at)
        assert not [s for s, *_ in drawn if s.startswith("Sprint ") or s == "Final sprint"]
    # Headless, with no clock, the board shows where the play ends.
    rest = render(qtbot, "sprint_points", prev)
    chips = record_score_chips(monkeypatch)
    rest.set_layout("sprint_points", data)
    drawn.clear()
    rest.grab()
    assert not chips and "61" in strings(drawn) and "+5" not in strings(drawn)


def test_a_points_race_undo_slides_the_rows_back_and_crossfades_the_figures(
    qtbot, drawn, monkeypatch
):
    from madtracker.board import scorebug

    chips = record_score_chips(monkeypatch)
    looks = record_looks(monkeypatch)
    prev = table(9)
    data = scored(prev, {2: 5, 4: 3}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    page = w.pages["sprint_points"]
    w.set_layout("sprint_points", data)
    start = SETTLED
    was = frame(w, clock, drawn, start)[name(2)][0].center().y()
    w.set_layout("sprint_points", copy.deepcopy(prev))
    chips.clear()
    looks.clear()
    mid = frame(w, clock, drawn, start + scorebug.REORDER_MS / 2)[name(2)][0].center().y()
    assert page.scoring_now() and not chips
    seen = {s: op for s, op, _dx in looks}
    # Rider 2's 61 has gone and 56 is coming in, as rider 4's 55 and 52 are.
    assert "61" not in seen and "55" not in seen
    assert all(0 < seen[s] < 1 for s in ("56", "52"))
    at = frame(w, clock, drawn, start + scorebug.REORDER_MS + 10)
    assert was < mid < at[name(2)][0].center().y()
    assert order(at, list(range(9))) == list(range(9))
    assert not page.scoring_now() and not chips
    fresh = render(qtbot, "sprint_points", copy.deepcopy(prev))
    assert w.grab().toImage() == fresh.grab().toImage()


# The start list turning into the table ---------------------------------------


def zero_table(n: int) -> P.Standings:
    """The table a rider start list turns into: every rider at 0, in start-list order."""
    rows = [
        P.StandingRow(rank=i + 1, entry=e, sprints=[]) for i, e in enumerate(start_list(n).roster)
    ]
    header = replace(RUNNING, status="After Sprint 1 of 8")
    return P.Standings(header=header, sprint_count=8, rows=rows, current_sprint=1)


def turning(qtbot, n: int = 9, changes: dict[int, int] | None = None):
    """A clocked board on a rider start list, and the first sprint's payload."""
    from madtracker.board.motion import ManualClock

    w = render(qtbot, "pre_race", start_list(n))
    clock = ManualClock(0.0)
    w.set_clock(clock)
    return w, clock, scored(zero_table(n), changes or {2: 5, 4: 3})


def intro_end() -> float:
    """When the start list has cleared and the table's first row is in: the first score plays then, under the rows still coming in."""
    from madtracker.board import scorebug

    return scorebug.INTRO_CLEAR_MS + scorebug.INTRO_FADE_MS


def rows_in(rows: int = 9) -> float:
    """When the start list has cleared and the page's ``rows`` rows have all come in."""
    from madtracker.board import scorebug

    return scorebug.INTRO_CLEAR_MS + scorebug.intro_ms(rows)


def bare(img: QImage) -> QImage:
    """A board page of ``img``'s size with nothing on it."""
    from madtracker.board import theme as t

    out = QImage(img.size(), img.format())
    out.fill(t.BG)
    return out


def test_no_place_is_in_the_accent_until_the_first_score_has_made_a_leader(
    qtbot, drawn, monkeypatch
):
    """The table comes in from the start list at 0, with no places and no
    bar: nobody leads yet. The places, the leader's in the accent, and the
    leader's bar arrive as the last total rises in."""
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    w, clock, data = turning(qtbot)
    w.set_layout("sprint_points", data)

    def bars(at: float) -> list:
        bands.clear()
        shown = frame(w, clock, drawn, at)
        return shown, [b["color"] for b in bands]

    shown, colors = bars(intro_end() + 100)
    assert "1" not in shown and colors == [None] * len(colors) and colors
    shown, colors = bars(rows_in())
    assert "1" not in shown and colors == [None] * 9
    shown, colors = bars(rows_in() + 100)
    assert "1" not in shown and colors == [None] * 9
    at, colors = bars(intro_end() + SETTLED)
    assert at["1"][2] == t.ACCENT.name() and at["2"][2] == t.TEXT.name()
    assert colors.count(t.ACCENT.name()) == 1 and colors.count(None) == 8
    # Rider 2 took five points, the most: the bar is on its row.
    row = next(b["row"] for b in bands if b["color"] == t.ACCENT.name())
    assert row.contains(at[name(2)][0].center())
    assert not w.pages["sprint_points"].scoring_now()


def test_a_page_that_fails_to_paint_ends_its_painter(qtbot, monkeypatch):
    """A painter left open would fail every later frame, so the next
    payload draws as though nothing had happened."""
    w = render(qtbot, "sprint_points", table(9))
    page = w.pages["sprint_points"]
    picture = page.grab().toImage()

    def fail(*_args):
        raise RuntimeError("paint")

    with monkeypatch.context() as m:
        m.setattr(page, "paint", fail)
        with pytest.raises(RuntimeError):
            page.grab()
    assert not page.paintingActive()
    assert page.grab().toImage() == picture


def test_the_rider_start_list_clears_then_the_first_chip_plays_as_the_table_comes_in(
    qtbot, drawn, monkeypatch
):
    """The start list clears, then the table's rows come in top to bottom.
    The first chip starts as the first row is in, while the rows below it
    are still coming in, and every row is in, in its standings order, by
    the time the rows' turn ends."""
    from madtracker.board import scorebug
    from madtracker.board import theme as t

    chips = record_score_chips(monkeypatch)
    looks = record_looks(monkeypatch)
    bands = record_bands(monkeypatch)
    w, clock, data = turning(qtbot)
    picture = w.pages["pre_race"].grab().toImage()
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    # At once the page is still the start list, all of it, and no table.
    clock.advance(0)
    looks.clear()
    bands.clear()
    assert page.grab().toImage() == picture
    assert not looks and not bands and not chips and page.scoring_now()
    # Mid-wipe the board is bare above the soft edge and the start list
    # stands untouched below it, with no table row begun.
    clock.advance(scorebug.INTRO_CLEAR_MS / 2)
    img = page.grab().toImage()
    band = scorebug.INTRO_CLEAR_BAND * page.u
    top = -band + scorebug.intro_clear(clock.now()) * (img.height() + band)
    assert 0 < top < top + band < img.height()
    above = QRect(0, 0, img.width(), math.floor(top) - 1)
    below = QRect(0, math.ceil(top + band) + 1, img.width(), img.height())
    assert img.copy(above) == bare(img).copy(above)
    assert img.copy(below) == picture.copy(below)
    assert img.copy(below) != bare(img).copy(below)
    assert not looks and not bands
    # Just before the wipe ends, still no table row; once it ends, nothing
    # of the start list is left.
    clock.advance(scorebug.INTRO_CLEAR_MS - 1 - clock.now())
    page.grab()
    assert not looks and not bands
    clock.advance(1)
    img = page.grab().toImage()
    assert img == bare(img)
    # Partway, the rows come in top to bottom from the right, the
    # headings with the first; the last row has not begun. The rows stand
    # in the order the first sprint leaves them: riders 2 and 4, then the rest.
    looks.clear()
    frame(w, clock, drawn, scorebug.INTRO_CLEAR_MS + 4 * scorebug.INTRO_STAGGER_MS + 80)
    seen = {s: (op, dx) for s, op, dx in looks}
    first, last = seen[name(2)], seen[name(3)]
    assert first[0] > last[0] > 0
    assert 0 <= first[1] < last[1] <= scorebug.INTRO_DRIFT * page.u
    assert seen["TOTAL"] == pytest.approx(first)
    assert name(8) not in seen
    # Before the first chip, the first row is in at full strength and the
    # rows below it have begun, further in the higher they stand, in the
    # order the first sprint leaves them, with no leader and no chip.
    standing = [2, 4, 0, 1, 3, 5, 6, 7, 8]
    looks.clear()
    bands.clear()
    at = frame(w, clock, drawn, intro_end() - 1)
    begun = order(at, list(range(9)))
    assert not chips and begun == standing[: len(begun)] and len(begun) >= 7
    assert strings(drawn).count("0") == len(begun)
    seen = {s: op for s, op, _dx in looks}
    assert seen[name(2)] > 0.999 and seen[name(2)] > seen[name(1)] > seen[name(6)] > 0
    assert t.ACCENT.name() not in {b["color"] for b in bands}
    # The first chip plays while the lowest rows are still coming in.
    looks.clear()
    frame(w, clock, drawn, intro_end() + 50)
    assert [c[0] for c in chips] == ["+5"]
    seen = {s: op for s, op, _dx in looks}
    assert seen[name(2)] == 1.0 and 0 < seen[name(6)] < 1 and name(7) not in seen
    # Once the rows' turn ends, every row is in at full strength, in its
    # standings order, and nobody leads yet.
    looks.clear()
    bands.clear()
    at = frame(w, clock, drawn, rows_in())
    assert order(at, list(range(9))) == standing
    names = {name(i) for i in range(9)}
    assert {(op, dx) for s, op, dx in looks if s in names} == {(1.0, 0.0)}
    assert len(bands) == 9 and t.ACCENT.name() not in {b["color"] for b in bands}


def test_the_rider_transition_cancels_on_undo_and_survives_a_redraw(qtbot, drawn, monkeypatch):
    from madtracker.board import scorebug

    chips = record_score_chips(monkeypatch)
    # A redraw leaves it turning.
    w, clock, data = turning(qtbot)
    page = w.pages["sprint_points"]
    w.set_layout("sprint_points", data)
    frame(w, clock, drawn, 300)
    w.set_layout("sprint_points", replace(data, scored=None))
    frame(w, clock, drawn, 400)
    assert page.scoring_now() and not chips
    frame(w, clock, drawn, intro_end() + 50)
    assert [c[0] for c in chips] == ["+5"]
    # A second score waits behind it and the first.
    chips.clear()
    w, clock, data = turning(qtbot)
    w.set_layout("sprint_points", data)
    frame(w, clock, drawn, 300)
    w.set_layout("sprint_points", scored(data, {6: 2}))
    for ms in (50, scorebug.STEP_GAP_MS + 100, SETTLED):
        frame(w, clock, drawn, intro_end() + ms)
    assert list(dict.fromkeys(c[0] for c in chips)) == ["+5", "+3", "+2"]
    # Undo back to the start list.
    chips.clear()
    w, clock, data = turning(qtbot)
    page = w.pages["sprint_points"]
    w.set_layout("sprint_points", data)
    frame(w, clock, drawn, 300)
    w.set_layout("pre_race", start_list(9))
    at = frame(w, clock, drawn, 310)
    assert w.layout_name() == "pre_race" and "0" not in at and name(8) in at
    assert not page.scoring_now()
    # A switch to another race shows its table whole, with nothing to play.
    w, clock, data = turning(qtbot)
    page = w.pages["sprint_points"]
    w.set_layout("sprint_points", data)
    frame(w, clock, drawn, 300)
    w.set_layout("sprint_points", table(9, header=replace(RUNNING, race_id=2)))
    looks = record_looks(monkeypatch)
    at = frame(w, clock, drawn, 310)
    assert "60" in at and {op for _s, op, _dx in looks} == {1.0}
    assert not page.scoring_now()
    frame(w, clock, drawn, intro_end() + 50)
    assert not chips


def test_the_rider_transition_keeps_the_tv_and_preview_in_step(qtbot):
    from madtracker.board.motion import ManualClock
    from madtracker.board.window import ScoreboardWindow

    data = scored(zero_table(9), {2: 5, 4: 3})
    clock = ManualClock()
    boards = []
    for _ in range(2):
        w = ScoreboardWindow("Test Velodrome", "Test Event")
        qtbot.addWidget(w)
        w.resize(1920, 1080)
        w.set_clock(clock)
        w.set_layout("pre_race", start_list(9))
        w.grab()
        boards.append(w)
    for w in boards:
        w.set_layout("sprint_points", data)
    tv, preview = boards
    # The TV paints every step; the preview first paints partway.
    for at in (100, 200, 300, 450):
        clock.advance(at - clock.now())
        if at < 450:
            tv.grab()
    assert tv.grab().toImage() == preview.grab().toImage()
    clock.advance(intro_end() + 300 - clock.now())
    assert tv.grab().toImage() == preview.grab().toImage()


def test_headless_rider_boards_show_the_table_at_once(qtbot, drawn, monkeypatch):
    chips = record_score_chips(monkeypatch)
    w = render(qtbot, "pre_race", start_list(9))
    drawn.clear()
    w.set_layout("sprint_points", scored(zero_table(9), {2: 5, 4: 3}))
    w.grab()
    assert not chips and {"5", "3"} <= set(strings(drawn))
    assert not w.pages["sprint_points"].scoring_now()


def test_a_long_field_comes_in_on_the_page_that_holds_the_first_scorers(qtbot, drawn, monkeypatch):
    """Eighteen riders are two pages of nine. The table comes in in the
    order the first sprint leaves it, so its scorers from the start list's
    second half stand at the top of the first page, and the stands see
    every chip."""
    from madtracker.board import scorebug

    chips = record_score_chips(monkeypatch)
    w, clock, data = turning(qtbot, 18, {12: 5, 14: 3, 1: 2})
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    at = frame(w, clock, drawn, rows_in(9) - 1)
    assert order(at, list(range(18))) == [12, 14, 1, 0, 2, 3, 4, 5, 6]
    assert not {"1", "9", "18"} & set(at)
    for ms in (50, scorebug.STEP_GAP_MS + 100, 2 * scorebug.STEP_GAP_MS + 100, SETTLED):
        frame(w, clock, drawn, intro_end() + ms)
    assert list(dict.fromkeys(c[0] for c in chips)) == ["+5", "+3", "+2"]
    assert not page.scoring_now()


def test_a_first_lap_lost_brings_a_long_table_in_on_the_page_that_holds_it(
    qtbot, drawn, monkeypatch
):
    """A lap lost as the race's first entry puts its rider last, on the
    second page, so the table comes in there and the stands see the chip.
    The chip waits for its row, the page's last, to be all the way in."""
    chips = record_score_chips(monkeypatch)
    w, clock, _first = turning(qtbot, 18)
    data = scored(zero_table(18), {3: -20}, kind="lap_lost", laps={3: -1})
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    frame(w, clock, drawn, intro_end() + 50)
    assert not chips and page.scoring_now()
    at = frame(w, clock, drawn, rows_in(9) - 1)
    assert order(at, list(range(18))) == [*range(10, 18), 3]
    assert "18" not in at and not chips
    frame(w, clock, drawn, rows_in(9) + 50)
    assert [c[0] for c in chips] == ["−20"]
    frame(w, clock, drawn, rows_in(9) + SETTLED)
    assert not page.scoring_now()


def row_marks(seen, top: float, rh: float, slot: int) -> list[tuple[str, QRectF, float]]:
    """The marks drawn on the table's row ``slot``, by where they stand."""
    lo, hi = top + slot * rh, top + (slot + 1) * rh
    return [(s, r, op) for s, r, op, _size in seen if lo <= r.center().y() < hi and op > 0]


def test_the_first_chip_starts_as_the_first_row_is_in_under_the_rows_still_coming(
    qtbot, monkeypatch
):
    """The first score's plays join the queue as the table's first row is
    in. While the play paints, every row still coming in is drawn as far
    in as the turn has it, each of its marks at the row's strength and
    drift, and none of them at full strength before its time."""
    marks = record_marks(monkeypatch)
    chips = record_score_chips(monkeypatch)
    w, clock, data = turning(qtbot)
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    assert page._turn.release == intro_end()
    marks_at(w, clock, marks, intro_end() - 1)
    assert not chips
    at = intro_end() + 120
    seen = marks_at(w, clock, marks, at)
    assert page._turn is None and [c[0] for c in chips] == ["+5"]
    # Entries made while rows are still coming in never rush the queue,
    # so a waiting play's chip finds its row in.
    assert page._queue._steady_until == rows_in(9)
    lay = page._rider_layout[1]
    still = 0
    for slot in range(9):
        k = scorebug.intro_row(at - scorebug.INTRO_CLEAR_MS, slot)
        row = row_marks(seen, lay.rows_top, lay.rh, slot)
        if k <= 0:
            assert not row, slot
            continue
        assert row, slot
        if slot < 2:
            # The two riders whose chips play: their rows are all the way in.
            assert k == 1.0
            continue
        still += k < 1
        assert [op for _s, _r, op in row] == pytest.approx([k] * len(row)), slot
    assert still >= 3
    # The names drift in from the right as far as their rows have come.
    rest = render(qtbot, "sprint_points", copy.deepcopy(data))
    rest_seen = marks_at(rest, clock, marks, at)
    for slot in range(2, 9):
        k = scorebug.intro_row(at - scorebug.INTRO_CLEAR_MS, slot)
        if 0 < k < 1:
            played = row_marks(seen, lay.rows_top, lay.rh, slot)
            still_x = {s: r.x() for s, r, _op in row_marks(rest_seen, lay.rows_top, lay.rh, slot)}
            drift = scorebug.INTRO_DRIFT * page.u * (1 - k)
            for s, r, _op in played:
                if s in still_x and not s.isdigit():
                    assert r.x() == pytest.approx(still_x[s] + drift, abs=0.01), (slot, s)


def test_the_turn_hands_over_to_the_play_with_nothing_jumping(qtbot, monkeypatch):
    """The last frame the turn draws and the first the play draws are the
    same picture: the same marks, each where it stood and at the strength
    it had, moved only as the rows' turn moves them in a millisecond."""
    marks = record_marks(monkeypatch)
    w, clock, data = turning(qtbot)
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    release = page._turn.release
    before = marks_at(w, clock, marks, release - 1)
    assert page._turn is not None
    after = marks_at(w, clock, marks, release)
    assert page._turn is None and page.scoring_now()

    def shown(seen):
        return sorted((s, r.y(), r.x(), op) for s, r, op, _size in seen if op > 0)

    a, b = shown(before), shown(after)
    assert [m[:2] for m in a] == [m[:2] for m in b]
    for (s, _y, x0, op0), (_s, _y1, x1, op1) in zip(a, b, strict=True):
        assert abs(x1 - x0) < 0.25 and abs(op1 - op0) < 0.01, s


def test_a_first_penalty_waits_for_its_row_to_come_in_before_its_chip(qtbot, drawn, monkeypatch):
    """A penalty as the race's first entry puts its rider last on the page.
    Its chip waits for that row to be all the way in: the least wait that
    keeps the chip off a row still coming in. The table then rests as a
    fresh board."""
    chips = record_score_chips(monkeypatch)
    marks = record_marks(monkeypatch)
    w, clock, _first = turning(qtbot)
    data = scored(zero_table(9), {0: -5}, kind="penalty", penalties={0: -5})
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    # The rider's row is the ninth; it is in INTRO_STAGGER_MS a row after the first.
    assert page._turn.release == intro_end() + 8 * scorebug.INTRO_STAGGER_MS == rows_in(9)
    marks_at(w, clock, marks, intro_end() + 50)
    assert not chips and page.scoring_now()
    # The play's first frame is the turn's last, pixel for pixel, but for
    # the last row's own drift in that millisecond, a ten-millionth of a pixel.
    lay = page._rider_layout[1]
    clock.advance(rows_in(9) - 1 - clock.now())
    marks.clear()
    last = page.grab().toImage()
    was = sorted((s, r.x(), r.y(), op) for s, r, op, _size in marks if op > 0)
    assert not chips and page._turn is not None
    clock.advance(1)
    marks.clear()
    first = page.grab().toImage()
    now = sorted((s, r.x(), r.y(), op) for s, r, op, _size in marks if op > 0)
    assert page._turn is None
    assert [m[0] for m in was] == [m[0] for m in now]
    flat = [v for m in now for v in m[1:]]
    assert [v for m in was for v in m[1:]] == pytest.approx(flat, abs=1e-5)
    top = lay.rows_top + 8 * lay.rh
    above = QRect(0, 0, first.width(), math.floor(top))
    below = QRect(0, math.ceil(top + lay.rh), first.width(), first.height())
    assert first.copy(above) == last.copy(above) and first.copy(below) == last.copy(below)
    seen = marks_at(w, clock, marks, rows_in(9) + 50)
    assert list(dict.fromkeys(c[0] for c in chips)) == ["−5"]
    assert {op for s, _r, op in row_marks(seen, lay.rows_top, lay.rh, 8) if s == name(0)} == {1.0}
    frame(w, clock, drawn, rows_in(9) + SETTLED)
    assert not page.scoring_now()
    fresh = render(qtbot, "sprint_points", copy.deepcopy(data))
    assert w.grab().toImage() == fresh.grab().toImage()


def test_the_tv_and_preview_agree_while_the_first_chip_plays_under_the_rows(qtbot):
    """The preview's first frame comes partway through the first play,
    with rows still coming in, and is the TV's picture; so is a board
    hidden through the play and shown at rest."""
    from madtracker.board.motion import ManualClock
    from madtracker.board.window import ScoreboardWindow

    data = scored(zero_table(9), {2: 5, 4: 3})
    clock = ManualClock()
    boards = []
    for _ in range(3):
        w = ScoreboardWindow("Test Velodrome", "Test Event")
        qtbot.addWidget(w)
        w.resize(1920, 1080)
        w.set_clock(clock)
        w.set_layout("pre_race", start_list(9))
        w.grab()
        boards.append(w)
    for w in boards:
        w.set_layout("sprint_points", data)
    tv, preview, hidden = boards
    for at in range(0, int(intro_end()) + 121, 16):
        clock.advance(at - clock.now())
        tv.grab()
    assert tv.grab().toImage() == preview.grab().toImage()
    clock.advance(rows_in() + 40 - clock.now())
    assert tv.grab().toImage() == preview.grab().toImage()
    clock.advance(intro_end() + SETTLED - clock.now())
    assert tv.grab().toImage() == hidden.grab().toImage()


def test_the_first_sprint_comes_in_in_its_standings_order_and_plays_down_the_list(
    qtbot, drawn, monkeypatch
):
    """The table's first look is the order the first sprint leaves it in,
    every total at 0, so the stands never see one order and then another.
    The chips run down the list from the top, 1st first, no row moves,
    and the play ends as the last total lands. A second sprint reorders."""
    from madtracker.board import scorebug

    chips = record_score_chips(monkeypatch)
    w, clock, data = turning(qtbot, 9, {6: 5, 3: 3, 7: 2})
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    standing = [6, 3, 7, 0, 1, 2, 4, 5, 8]

    def ys(at: dict) -> dict[int, float]:
        return {i: at[name(i)][0].center().y() for i in range(9) if name(i) in at}

    # Each row stands on the line it rests on; one coming in only drifts
    # in from the right.
    fresh = render(qtbot, "sprint_points", copy.deepcopy(data))
    held = ys(frame(fresh, clock, drawn, 0))
    assert sorted(held, key=held.get) == standing
    # The rows come in in their standings order as the first chip starts.
    at = frame(w, clock, drawn, intro_end() - 1)
    begun = order(at, list(range(9)))
    assert begun == standing[: len(begun)] and not chips
    assert strings(drawn).count("0") == len(begun)
    assert ys(at).items() <= held.items()
    gap, land = scorebug.STEP_GAP_MS, scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    # Each chip on its own row, the top three rows in step order.
    for i, step in enumerate(("+5", "+3", "+2")):
        chips.clear()
        at = frame(w, clock, drawn, intro_end() + i * gap + 100)
        mine = [c for c in chips if c[0] == step]
        assert mine and mine[-1][3].center().y() == pytest.approx(held[standing[i]], abs=1)
        assert ys(at).items() <= held.items()
    assert ys(at) == held
    # The play ends when the last total lands, with nothing left to slide.
    end = intro_end() + 2 * gap + land
    assert ys(frame(w, clock, drawn, end - 1)) == held and page.scoring_now()
    at = frame(w, clock, drawn, end + 1)
    assert not page.scoring_now() and ys(at) == held
    fresh = render(qtbot, "sprint_points", copy.deepcopy(data))
    assert w.grab().toImage() == fresh.grab().toImage()
    # A later sprint plays from the order in view and reorders after.
    start = clock.now()
    w.set_layout("sprint_points", scored(data, {8: 9}))
    at = frame(w, clock, drawn, start + land + scorebug.REORDER_MS / 2)
    assert held[standing[0]] < at[name(8)][0].center().y() < held[8]
    at = frame(w, clock, drawn, start + land + scorebug.REORDER_MS + 10)
    assert order(at, list(range(9)))[0] == 8 and not page.scoring_now()


def test_the_first_sprints_places_fade_in_from_blank_as_its_last_total_lands(
    qtbot, drawn, monkeypatch
):
    """The zero table shows no places: every rider is level at 0, so there
    is no order to state. As the last total rises in, the places fade in
    from blank, all at one strength, the tie's two "1"s and never a "2",
    the leader's in the accent; then the table rests as a fresh board, its
    place column where it stood all along."""
    from madtracker.board import scorebug
    from madtracker.board import theme as t

    w, clock, data = turning(qtbot, 9, {6: 3, 3: 3})
    data.rows[1].rank = 1
    marks = record_paint(monkeypatch)
    fresh = render(qtbot, "sprint_points", copy.deepcopy(data))
    column = next(r for s, r, *_ in marks if s == "#")

    def places() -> list[tuple[str, float]]:
        return [
            (s, op)
            for s, r, op, *_ in marks
            if s != "#" and r.x() == column.x() and r.width() == column.width()
        ]

    rest = sorted(s for s, _op in places())
    assert rest == ["1", "1", "3", "4", "5", "6", "7", "8", "9"]
    w.set_layout("sprint_points", data)
    # The tie stands rider 3 above rider 6, the sprint's first step, so the
    # play waits a row for it to come in.
    release = w.pages["sprint_points"]._turn.release
    assert release == intro_end() + scorebug.INTRO_STAGGER_MS
    land = release + scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS
    strengths, at = [], 0.0
    while at <= land + scorebug.SWAP_MS + 16:
        clock.advance(at - clock.now())
        marks.clear()
        drawn.clear()
        w.grab()
        shown = places()
        if at <= land:
            assert not shown, at
        else:
            assert sorted(s for s, _op in shown) == rest, at
            assert len({op for _s, op in shown}) == 1, at
            strengths.append(shown[0][1])
            inks = {c for s, r, _px, c in drawn if s == "1" and r.x() == column.x()}
            assert inks == {t.ACCENT.name()}, at
        at += 16
    assert strengths == sorted(strengths) and 0 < strengths[0] < 0.5 and strengths[-1] == 1.0
    assert not w.pages["sprint_points"].scoring_now()
    assert w.grab().toImage() == fresh.grab().toImage()


# The elimination move ---------------------------------------------------------


def put_out(before: P.Elimination, i: int) -> P.Elimination:
    """``before`` with its ``i``th rider still in put out at the bell."""
    going = before.remaining[i]
    was = [before.last_eliminated] if before.last_eliminated is not None else []
    return P.Elimination(
        header=before.header,
        remaining=[e for e in before.remaining if e is not going],
        last_eliminated=going,
        eliminated=[*before.eliminated, *was],
    )


def eliminating(qtbot, before: P.Elimination, label: str = "bibs_names", size=(1920, 1080)):
    """A clocked board showing ``before``, the page a rider is put out from."""
    from madtracker.board.motion import ManualClock

    w = render(qtbot, "elimination", before, size=size, label=label)
    clock = ManualClock(0.0)
    w.set_clock(clock)
    return w, clock


def record_marks(monkeypatch) -> list[tuple[str, QRectF, float, float]]:
    """Every string and plate as it lands on the page: its text, its rect
    through the painter's transform, the painter's opacity, and its size
    (a plate's height, or the type's), the digits on a plate left out."""
    from madtracker.board import theme as t

    marks: list = []
    text, plate = t.text, t.plate

    def record_text(p, rect, s, *args, **kwargs):
        if not drawing_plate:
            size = args[0].pixelSize() * p.transform().m22()
            marks.append((s, p.transform().mapRect(QRectF(rect)), p.opacity(), size))
        return text(p, rect, s, *args, **kwargs)

    drawing_plate = False

    def record_plate(p, rect, bib, out=False):
        nonlocal drawing_plate
        mapped = p.transform().mapRect(QRectF(rect))
        marks.append((bib, mapped, p.opacity(), mapped.height()))
        drawing_plate = True
        try:
            return plate(p, rect, bib, out)
        finally:
            drawing_plate = False

    monkeypatch.setattr(t, "text", record_text)
    monkeypatch.setattr(t, "plate", record_plate)
    return marks


def marks_at(w, clock, marks, ms: float) -> list[tuple[str, QRectF, float, float]]:
    clock.advance(ms - clock.now())
    marks.clear()
    w.grab()
    return list(marks)


def mark(seen, s: str) -> tuple[QRectF, float]:
    """Where ``s`` is drawn whole, and its size: the one mark of it at full opacity."""
    found = [(r, size) for m, r, op, size in seen if m == s and op == 1.0]
    assert len(found) == 1, (s, found)
    return found[0]


def between(a: float, b: float, x: float) -> bool:
    return min(a, b) + 1 < x < max(a, b) - 1


def rest_ms() -> float:
    from madtracker.board import pages

    return pages.ELIM_LIFT_MS + scorebug.REORDER_MS + 10


def at_rest_as_fresh(qtbot, w, data: P.Elimination, label: str = "bibs_names") -> None:
    """The board at rest is the page a fresh feed of ``data`` draws, the bell's news still fresh."""
    size = w.size().toTuple()
    fresh = render(qtbot, "elimination", copy.deepcopy(data), size=size, label=label)
    fresh.pages["elimination"].fresh = w.pages["elimination"].fresh
    assert w.grab().toImage() == fresh.grab().toImage()


@pytest.mark.parametrize("label", ["bibs_names", "names", "bibs"])
def test_the_rider_put_out_lifts_then_travels_to_the_red_card(qtbot, monkeypatch, label):
    """The rider's plate, or name without one, is drawn in the grid
    through the lift, between the grid and the red card mid-travel,
    growing as it goes, and on the red card at rest."""
    from madtracker.board import pages

    marks = record_marks(monkeypatch)
    before = elimination(9)
    data = put_out(before, 6)
    going = before.remaining[6]
    look = going.names[0] if label == "names" else going.bibs[0]
    w, clock = eliminating(qtbot, before, label)
    page = w.pages["elimination"]
    w.set_layout("elimination", data)
    assert page.moving_now()
    cell, cell_size = mark(marks_at(w, clock, marks, pages.ELIM_LIFT_MS - 10), look)
    mid_ms = pages.ELIM_LIFT_MS + scorebug.REORDER_MS * 0.2
    mid = [(r, size) for s, r, op, size in marks_at(w, clock, marks, mid_ms) if s == look and op]
    card, card_size = mark(marks_at(w, clock, marks, rest_ms()), look)
    assert not page.moving_now()
    assert mid
    for r, size in mid:
        assert between(cell.center().x(), card.center().x(), r.center().x()), r
        assert between(cell.center().y(), card.center().y(), r.center().y()), r
        assert between(cell_size, card_size, size), (cell_size, size, card_size)


def test_a_remaining_rider_slides_to_its_new_place_while_the_shape_holds(qtbot, monkeypatch):
    """Nine rows to eight keep two columns of one row size, so the riders
    after the one put out slide up and over to their new places."""
    from madtracker.board import pages

    marks = record_marks(monkeypatch)
    before = elimination(9)
    data = put_out(before, 2)
    w, clock = eliminating(qtbot, before)
    page = w.pages["elimination"]
    old_shape = page._cells(before.remaining, *page._areas(page.margin_rect())[::2])[0]
    new_shape = page._cells(data.remaining, *page._areas(page.margin_rect())[::2])[0]
    assert old_shape == new_shape
    w.set_layout("elimination", data)
    moved = name(4)
    old = mark(marks_at(w, clock, marks, 0), moved)[0]
    mid = mark(marks_at(w, clock, marks, pages.ELIM_LIFT_MS + scorebug.REORDER_MS / 4), moved)[0]
    new = mark(marks_at(w, clock, marks, rest_ms()), moved)[0]
    assert old.topLeft() != new.topLeft()
    assert between(old.y(), new.y(), mid.y()) or between(old.x(), new.x(), mid.x())
    assert mid.size() == old.size() == new.size()


def test_the_count_leaves_with_the_lift_and_turns_to_the_new_number_as_the_card_lands(
    qtbot, monkeypatch
):
    from madtracker.board import pages

    looks = record_looks(monkeypatch)
    before = elimination(9)
    w, clock = eliminating(qtbot, before)
    w.set_layout("elimination", put_out(before, 6))
    lands = pages.ELIM_LIFT_MS + scorebug.REORDER_MS

    def count(ms: float) -> dict[str, float]:
        clock.advance(ms - clock.now())
        looks.clear()
        w.grab()
        return {s: op for s, op, _dx in looks if s in ("9", "8")}

    assert 0 < count(pages.ELIM_LIFT_MS / 2)["9"] < 1
    assert count(pages.ELIM_LIFT_MS) == {}
    assert count(lands - pages.ELIM_COUNT_MS - 1) == {}
    assert 0 < count(lands - pages.ELIM_COUNT_MS / 2)["8"] < 1
    assert count(lands + 10) == {"8": 1.0}


@pytest.mark.parametrize("label", ["bibs_names", "names", "bibs"])
@pytest.mark.parametrize(
    ("n", "i"), [(9, 6), (5, 3), (7, 2)], ids=["rows", "cards", "rows-to-cards"]
)
def test_the_move_rests_as_a_fresh_page(qtbot, n, i, label):
    before = elimination(n)
    data = put_out(before, i)
    w, clock = eliminating(qtbot, before, label)
    w.set_layout("elimination", data)
    for ms in (100, 300, 500):
        clock.advance(ms - clock.now())
        w.grab()
    clock.advance(rest_ms() - clock.now())
    assert not w.pages["elimination"].moving_now()
    at_rest_as_fresh(qtbot, w, data, label)


def test_a_change_of_shape_dips_from_the_old_list_to_the_new(qtbot, monkeypatch):
    """Seven rows to six cards: the riders still in fade out of the rows in
    place, then into the cards in place, never sliding and never both at
    once, and rest as the cards."""
    from madtracker.board import pages

    marks = record_marks(monkeypatch)
    before = elimination(7)
    data = put_out(before, 2)
    w, clock = eliminating(qtbot, before)
    page = w.pages["elimination"]
    old_shape = page._cells(before.remaining, *page._areas(page.margin_rect())[::2])[0]
    new_shape = page._cells(data.remaining, *page._areas(page.margin_rect())[::2])[0]
    assert old_shape[0] == "rows" and new_shape[0] == "cards"
    w.set_layout("elimination", data)
    stays = name(0)
    row = mark(marks_at(w, clock, marks, 0), stays)[0]
    early = marks_at(w, clock, marks, pages.ELIM_LIFT_MS + scorebug.REORDER_MS / 4)
    late = marks_at(w, clock, marks, pages.ELIM_LIFT_MS + scorebug.REORDER_MS * 3 / 4)
    card = mark(marks_at(w, clock, marks, rest_ms()), stays)[0]
    for seen, at in ((early, row), (late, card)):
        shown = [(r, op) for s, r, op, _size in seen if s == stays and op > 0]
        assert len(shown) == 1 and 0 < shown[0][1] < 1, shown
        assert shown[0][0].topLeft() == at.topLeft()
    at_rest_as_fresh(qtbot, w, data)


def test_an_undo_of_the_rider_put_out_shows_at_once(qtbot):
    before = elimination(9)
    w, clock = eliminating(qtbot, before)
    page = w.pages["elimination"]
    w.set_layout("elimination", put_out(before, 6))
    clock.advance(200)
    w.grab()
    w.set_layout("elimination", copy.deepcopy(before))
    assert not page.moving_now()
    at_rest_as_fresh(qtbot, w, before)
    assert not page.fresh


def test_a_second_rider_out_mid_move_settles_the_first_and_plays(qtbot, monkeypatch):
    """The first rider is on the red card at once, fading as the second
    arrives, and the board rests as the page after both."""
    from madtracker.board import pages

    marks = record_marks(monkeypatch)
    before = elimination(9)
    first = put_out(before, 6)
    second = put_out(first, 1)
    bib = first.last_eliminated.bibs[0]
    render(qtbot, "elimination", copy.deepcopy(first))
    card = mark(marks, bib)[0]
    w, clock = eliminating(qtbot, before)
    page = w.pages["elimination"]
    w.set_layout("elimination", first)
    clock.advance(pages.ELIM_LIFT_MS + 100)
    w.grab()
    assert page.moving_now()
    w.set_layout("elimination", second)
    assert page.moving_now()
    seen = marks_at(w, clock, marks, clock.now() + 10)
    assert [r for s, r, op, _size in seen if s == bib and op] == [card]
    assert second.last_eliminated.bibs[0] in [s for s, *_ in seen]
    clock.advance(rest_ms())
    at_rest_as_fresh(qtbot, w, second)


def test_the_same_payload_again_leaves_the_move_alone(qtbot):
    from madtracker.board import pages

    before = elimination(9)
    data = put_out(before, 6)
    w, clock = eliminating(qtbot, before)
    page = w.pages["elimination"]
    w.set_layout("elimination", data)
    clock.advance(pages.ELIM_LIFT_MS + 50)
    w.set_layout("elimination", copy.deepcopy(data))
    assert page.moving_now()
    w.set_rider_label("names")
    assert not page.moving_now()


def test_headless_the_rider_put_out_shows_at_once(qtbot):
    before = elimination(9)
    w = render(qtbot, "elimination", before)
    data = put_out(before, 6)
    w.set_layout("elimination", data)
    assert not w.pages["elimination"].moving_now()
    at_rest_as_fresh(qtbot, w, data)


def test_the_bells_news_still_lasts_its_five_seconds_from_the_entry(qtbot, drawn):
    from madtracker.board.window import ScoreboardWindow

    before = elimination(9)
    w, clock = eliminating(qtbot, before)
    page = w.pages["elimination"]
    w.set_layout("elimination", put_out(before, 6))
    assert w._highlight.isActive()
    assert w._highlight.interval() == ScoreboardWindow.ELIMINATION_HIGHLIGHT_MS == 5000
    for ms in (100, 400, rest_ms()):
        clock.advance(ms - clock.now())
        drawn.clear()
        w.grab()
        assert "ELIMINATED" in strings(drawn) and "LAST OUT" not in strings(drawn)
    assert w._highlight.isActive() and w._highlight.remainingTime() > 4000
    w._settle_elimination()
    drawn.clear()
    w.grab()
    assert "LAST OUT" in strings(drawn) and not page.moving_now()


# The first rider out --------------------------------------------------------


def first_out(n: int, i: int, race_id: int = 0) -> P.Elimination:
    """The race's first payload after the start list: the ``i``th rider put out."""
    roster = start_list(n).roster
    return P.Elimination(
        header=replace(ELIM, race_id=race_id),
        remaining=[e for e in roster if e is not roster[i]],
        last_eliminated=roster[i],
    )


def from_start_list(qtbot, n: int = 10, label: str = "bibs_names", size=(1920, 1080)):
    """A clocked board on a rider start list, and a picture of it."""
    from madtracker.board.motion import ManualClock

    w = render(qtbot, "pre_race", start_list(n), size=size, label=label)
    clock = ManualClock(0.0)
    w.set_clock(clock)
    return w, clock, w.pages["pre_race"].grab().toImage()


def turn_end(rows: int) -> float:
    """When the start list has cleared and the page's first row has come in: the first rider out moves then, whatever ``rows`` the page holds."""
    return scorebug.INTRO_CLEAR_MS + scorebug.INTRO_FADE_MS


def test_the_first_rider_out_clears_the_start_list_then_the_whole_field_comes_in(
    qtbot, monkeypatch
):
    """Mid-clear, nothing of the Elimination page is drawn under the start
    list. The riders then come in a row of the page at a time, the one put
    out among them, with the count of the whole field and no red card, and
    the move starts as the first row is in, under the rows still coming."""
    marks = record_marks(monkeypatch)
    bands = record_bands(monkeypatch)
    w, clock, picture = from_start_list(qtbot)
    data = first_out(10, 6)
    w.set_layout("elimination", data)
    page = w.pages["elimination"]
    # Ten riders are two columns of five rows; the move starts as the first is in.
    assert page.moving_now() and page._move.start == turn_end(5)
    marks.clear()
    bands.clear()
    clock.advance(scorebug.INTRO_CLEAR_MS / 2)
    img = page.grab().toImage()
    band = scorebug.INTRO_CLEAR_BAND * page.u
    top = -band + scorebug.intro_clear(clock.now()) * (img.height() + band)
    above = QRect(0, 0, img.width(), math.floor(top) - 1)
    below = QRect(0, math.ceil(top + band) + 1, img.width(), img.height())
    assert img.copy(above) == bare(img).copy(above)
    assert img.copy(below) == picture.copy(below) != bare(img).copy(below)
    assert not marks and not bands
    # Partway in, the first row is further in than the third, and the last
    # row has not begun.
    seen = marks_at(w, clock, marks, scorebug.INTRO_CLEAR_MS + 2 * scorebug.INTRO_STAGGER_MS + 40)
    shown = {s: op for s, _r, op, _size in seen}
    assert shown[name(0)] > shown[name(2)] > 0 and name(4) not in shown
    # Before the move, the first row is in at full strength and every row
    # below it has begun, the one put out too, further in the higher it
    # stands; the count is the whole field, and nothing is in the out color.
    bands.clear()
    seen = marks_at(w, clock, marks, turn_end(5) - 1)
    assert {name(k) for k in range(10)} <= {s for s, *_ in seen}
    shown = {s: op for s, _r, op, _size in seen}
    assert shown[name(0)] > 0.999 and shown[name(0)] > shown[name(2)] > shown[name(4)] > 0
    assert "10" in [s for s, *_ in seen] and "9" not in [s for s, *_ in seen]
    assert "ELIMINATED" not in [s for s, *_ in seen]
    assert len(bands) == 10 and {b["color"] for b in bands} == {None}


@pytest.mark.parametrize("label", ["bibs_names", "names", "bibs"])
def test_the_first_rider_out_then_travels_to_the_red_card(qtbot, monkeypatch, label):
    from madtracker.board import pages

    marks = record_marks(monkeypatch)
    w, clock, _picture = from_start_list(qtbot, label=label)
    data = first_out(10, 6)
    going = data.last_eliminated
    look = going.names[0] if label == "names" else going.bibs[0]
    w.set_layout("elimination", data)
    page = w.pages["elimination"]
    start = page._move.start
    # The rider's row is still coming in as the move starts, so its one
    # mark is not yet at full strength.
    ((cell, cell_size),) = [
        (r, size) for s, r, _op, size in marks_at(w, clock, marks, start - 1) if s == look
    ]
    mid_ms = start + pages.ELIM_LIFT_MS + scorebug.REORDER_MS * 0.2
    mid = [(r, size) for s, r, op, size in marks_at(w, clock, marks, mid_ms) if s == look and op]
    seen = marks_at(w, clock, marks, start + rest_ms())
    card, card_size = mark(seen, look)
    assert "9" in [s for s, *_ in seen] and not page.moving_now()
    assert mid
    for r, size in mid:
        assert between(cell.center().x(), card.center().x(), r.center().x()), r
        assert between(cell.center().y(), card.center().y(), r.center().y()), r
        assert between(cell_size, card_size, size), (cell_size, size, card_size)


@pytest.mark.parametrize("label", ["bibs_names", "names", "bibs"])
@pytest.mark.parametrize(
    ("n", "i", "size"),
    [(10, 6, (1920, 1080)), (6, 2, (1920, 1080)), (7, 2, (1024, 768)), (16, 12, (1024, 768))],
    ids=["rows", "cards", "rows-to-cards-1024", "three-columns-1024"],
)
def test_the_first_rider_out_rests_as_a_fresh_page(qtbot, n, i, size, label):
    w, clock, _picture = from_start_list(qtbot, n, label, size)
    data = first_out(n, i)
    w.set_layout("elimination", data)
    page = w.pages["elimination"]
    start = page._move.start
    for ms in (100, 400, start - 1, start + 300):
        clock.advance(ms - clock.now())
        w.grab()
    assert page.moving_now()
    clock.advance(start + rest_ms() - clock.now())
    assert not page.moving_now()
    fresh = render(qtbot, "elimination", copy.deepcopy(data), size=size, label=label)
    fresh.pages["elimination"].fresh = page.fresh
    assert w.grab().toImage() == fresh.grab().toImage()


def test_a_second_rider_out_mid_turn_settles_the_first_and_plays(qtbot, monkeypatch):
    marks = record_marks(monkeypatch)
    first = first_out(10, 6)
    second = put_out(first, 1)
    bib = first.last_eliminated.bibs[0]
    render(qtbot, "elimination", copy.deepcopy(first))
    card = mark(marks, bib)[0]
    w, clock, _picture = from_start_list(qtbot)
    page = w.pages["elimination"]
    w.set_layout("elimination", first)
    clock.advance(scorebug.INTRO_CLEAR_MS + 100)
    w.grab()
    w.set_layout("elimination", second)
    assert page.moving_now() and page._move.turn is None
    seen = marks_at(w, clock, marks, clock.now() + 10)
    assert [r for s, r, op, _size in seen if s == bib and op] == [card]
    clock.advance(rest_ms())
    at_rest_as_fresh(qtbot, w, second)


def test_an_undo_or_a_correction_mid_turn_settles_at_once(qtbot):
    # Undo of the first rider out: back to the start list.
    w, clock, picture = from_start_list(qtbot)
    page = w.pages["elimination"]
    w.set_layout("elimination", first_out(10, 6))
    clock.advance(scorebug.INTRO_CLEAR_MS / 2)
    w.grab()
    w.set_layout("pre_race", start_list(10))
    assert w.layout_name() == "pre_race" and not page.moving_now()
    assert w.pages["pre_race"].grab().toImage() == picture
    # A correction to another rider out.
    w, clock, _picture = from_start_list(qtbot)
    page = w.pages["elimination"]
    w.set_layout("elimination", first_out(10, 6))
    clock.advance(scorebug.INTRO_CLEAR_MS + 200)
    w.grab()
    fixed = first_out(10, 3)
    w.set_layout("elimination", fixed)
    assert not page.moving_now()
    at_rest_as_fresh(qtbot, w, fixed)


def test_headless_the_first_rider_out_shows_at_once(qtbot):
    w = render(qtbot, "pre_race", start_list(10))
    data = first_out(10, 6)
    w.set_layout("elimination", data)
    assert not w.pages["elimination"].moving_now()
    at_rest_as_fresh(qtbot, w, data)


def two_out(n: int) -> P.Elimination:
    data = first_out(n, 6)
    data.eliminated = [data.remaining.pop(0)]
    return data


def did_not_finish(n: int) -> P.Elimination:
    data = first_out(n, 6)
    data.remaining.pop(0)
    return data


@pytest.mark.parametrize(
    ("n", "data"),
    [(10, two_out(10)), (10, did_not_finish(10)), (10, first_out(10, 6, 2)), (2, first_out(2, 1))],
    ids=["two-out", "did-not-finish", "another-race", "one-left"],
)
def test_anything_but_one_rider_out_of_the_start_list_shows_at_once(qtbot, n, data):
    w, _clock, _picture = from_start_list(qtbot, n)
    w.set_layout("elimination", data)
    assert not w.pages["elimination"].moving_now()
    at_rest_as_fresh(qtbot, w, data)


def test_a_display_connected_mid_race_shows_the_first_rider_out_at_once(qtbot):
    from madtracker.board.motion import ManualClock
    from madtracker.board.window import ScoreboardWindow

    w = ScoreboardWindow("Test Velodrome", "Test Event")
    qtbot.addWidget(w)
    w.set_rider_label("bibs_names")
    w.resize(1920, 1080)
    w.set_clock(ManualClock(0.0))
    data = first_out(10, 6)
    w.set_layout("elimination", data)
    assert not w.pages["elimination"].moving_now()
    at_rest_as_fresh(qtbot, w, data)


def no_one_out_yet(n: int) -> P.Elimination:
    """The page a Did Not Finish brings up as the race's first entry: no red card, nobody out earlier."""
    roster = start_list(n + 1).roster
    return P.Elimination(header=ELIM, remaining=roster[1:])


@pytest.mark.parametrize("label", ["bibs_names", "names", "bibs"])
def test_the_first_rider_out_after_a_did_not_finish_travels_to_the_red_card(
    qtbot, monkeypatch, label
):
    from madtracker.board import pages

    marks = record_marks(monkeypatch)
    before = no_one_out_yet(9)
    data = put_out(before, 5)
    going = data.last_eliminated
    look = going.names[0] if label == "names" else going.bibs[0]
    w, clock = eliminating(qtbot, before, label)
    page = w.pages["elimination"]
    w.set_layout("elimination", data)
    assert page.moving_now() and page._move.turn is None
    cell, cell_size = mark(marks_at(w, clock, marks, pages.ELIM_LIFT_MS - 10), look)
    mid_ms = pages.ELIM_LIFT_MS + scorebug.REORDER_MS * 0.2
    seen = marks_at(w, clock, marks, mid_ms)
    mid = [(r, size) for s, r, op, size in seen if s == look and op]
    assert "OUT EARLIER" not in [s for s, *_ in seen]
    card, card_size = mark(marks_at(w, clock, marks, rest_ms()), look)
    assert mid
    for r, size in mid:
        assert between(cell.center().x(), card.center().x(), r.center().x()), r
        assert between(cell.center().y(), card.center().y(), r.center().y()), r
        assert between(cell_size, card_size, size), (cell_size, size, card_size)
    assert not page.moving_now()
    at_rest_as_fresh(qtbot, w, data, label)


@pytest.mark.parametrize("label", ["bibs_names", "names", "bibs"])
def test_the_first_rider_out_starts_moving_at_one_moment_on_every_canvas(qtbot, label):
    """The TV and the preview, of other shapes and so of other rows, start
    the move at one clock time for every field."""
    from madtracker.board.motion import ManualClock

    sizes = [(1024, 768), (1920, 1080), (242, 136)]
    boards = []
    for size in sizes:
        w = render(qtbot, "pre_race", start_list(3), size=size, label=label)
        w.set_clock(ManualClock(0.0))
        boards.append(w)
    for n in (3, 5, 7, 10, 16, 24):
        starts = []
        for w in boards:
            w.set_layout("pre_race", start_list(n))
            w.set_layout("elimination", first_out(n, n // 2))
            starts.append(w.pages["elimination"]._move.start)
        assert len(set(starts)) == 1, (n, starts)


def record_riders(monkeypatch, page) -> list[tuple[str, QRectF, float]]:
    """Each rider still in as the grid draws them: a plate by its bib, or a
    plain band, with its rect on the page and the painter's opacity."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    seen: list = []
    band, plate = team_rows.paint_band, t.plate

    def record_band(p, row, color, *args, **kwargs):
        seen.append((color, p.transform().mapRect(QRectF(row)), p.opacity()))
        return band(p, row, color, *args, **kwargs)

    def record_plate(p, rect, bib, out=False):
        if not out:
            seen.append((f"plate {bib}", p.transform().mapRect(QRectF(rect)), p.opacity()))
        return plate(p, rect, bib, out)

    monkeypatch.setattr(team_rows, "paint_band", record_band)
    monkeypatch.setattr(t, "plate", record_plate)
    return seen


def overlapping(a: QRectF, b: QRectF) -> bool:
    common = a.intersected(b)
    return common.width() > 0.5 and common.height() > 0.5


def wrapping_moves(qtbot, layout: str, size) -> list[tuple[P.Elimination, P.Elimination]]:
    """Riders put out where the shape holds and a rider still in changes its row or column."""
    label = "bibs" if layout == "plates" else "bibs_names"
    probe = render(qtbot, "elimination", elimination(9), size=size, label=label)
    page = probe.pages["elimination"]
    grid, _side, top = page._areas(page.margin_rect())
    moves = []
    for n in range(5, 25):
        before = elimination(n)
        data = put_out(before, 0)
        old_shape, old = page._cells(before.remaining, grid, top)
        new_shape, new = page._cells(data.remaining, grid, top)
        if old_shape != new_shape or old_shape[0] != layout:
            continue
        was = {c.key: c.rect for c in old}
        if any(
            was[c.key].x() != c.rect.x() and was[c.key].y() != c.rect.y()
            for c in new
            if c.key in was
        ):
            moves.append((before, data))
    return moves[:2]


@pytest.mark.parametrize("size", [(1920, 1080), (1024, 768)], ids=["1920", "1024"])
@pytest.mark.parametrize("layout", ["plates", "rows", "cards"])
def test_a_rider_changing_row_or_column_never_passes_over_another(qtbot, monkeypatch, layout, size):
    """Every frame of the move, no two riders still in are drawn over each
    other: those who change row or column fade, the rest slide."""
    from madtracker.board import theme as t

    moves = wrapping_moves(qtbot, layout, size)
    assert moves
    label = "bibs" if layout == "plates" else "bibs_names"
    for before, data in moves:
        w, clock = eliminating(qtbot, before, label, size)
        page = w.pages["elimination"]
        seen = record_riders(monkeypatch, page)
        w.set_layout("elimination", data)
        bibs = {e.bibs[0] for e in data.remaining}
        for ms in range(0, int(rest_ms()), 16):
            clock.advance(ms - clock.now())
            seen.clear()
            page.grab()
            out = [r for color, r, _op in seen if color == t.OUT.name()]
            plates = {f"plate {b}" for b in bibs}
            shown = [(what, r) for what, r, op in seen if op > 0.01]
            # A rider's plate sits on its own band, so bands meet bands
            # and plates meet plates.
            for riders in (
                [(what, r) for what, r in shown if what is None and r not in out],
                [(what, r) for what, r in shown if what in plates],
            ):
                for i, (what, r) in enumerate(riders):
                    for other, r2 in riders[i + 1 :]:
                        assert not overlapping(r, r2), (len(data.remaining), ms, what, other)
        clock.advance(rest_ms() - clock.now())
        at_rest_as_fresh(qtbot, w, data, label)
        monkeypatch.undo()


def record_cells(monkeypatch) -> list[tuple[tuple, QRectF, float]]:
    """Each rider still in as the grid draws them: the rider, the cell on the page, the opacity."""
    from madtracker.board.pages import EliminationPage

    seen: list = []
    draw = EliminationPage._draw_cell

    def record(self, p, cell):
        seen.append((cell.key, p.transform().mapRect(QRectF(cell.rect)), p.opacity()))
        return draw(self, p, cell)

    monkeypatch.setattr(EliminationPage, "_draw_cell", record)
    return seen


def move_frames(qtbot, monkeypatch, before, data, label, size=(1920, 1080), step=16):
    """Each frame of the move from ``before`` to ``data``: its time and the cells it draws."""
    w, clock = eliminating(qtbot, before, label, size)
    page = w.pages["elimination"]
    seen = record_cells(monkeypatch)
    w.set_layout("elimination", data)
    for ms in range(0, int(rest_ms()), step):
        clock.advance(ms - clock.now())
        seen.clear()
        page.grab()
        yield ms, list(seen)
    clock.advance(rest_ms() - clock.now())
    at_rest_as_fresh(qtbot, w, data, label)


@pytest.mark.parametrize(
    ("n", "i", "label", "shape"),
    [
        (7, 2, "names", True),
        (7, 2, "bibs_names", True),
        (5, 1, "bibs", True),
        (5, 0, "bibs_names", True),
        (4, 0, "bibs_names", False),
    ],
    ids=["7-6-names", "7-6-bibs-names", "5-4-bibs", "5-4-cards", "4-3-cards"],
)
def test_no_rider_still_in_is_drawn_twice_or_over_another(qtbot, monkeypatch, n, i, label, shape):
    """Every frame, whether the list changes shape or holds it, each rider
    still in is drawn above FAINT at most once and clear of the others: a
    change of shape dips, the old list gone before the new one comes."""
    from madtracker.board import pages

    before = elimination(n)
    data = put_out(before, i)
    probe = render(qtbot, "elimination", before, label=label)
    page = probe.pages["elimination"]
    grid, _side, top = page._areas(page.margin_rect())
    changes = (
        page._cells(before.remaining, grid, top)[0] != page._cells(data.remaining, grid, top)[0]
    )
    assert changes == shape
    for ms, seen in move_frames(qtbot, monkeypatch, before, data, label):
        strong = [(key, r) for key, r, op in seen if op > pages.FAINT]
        keys = [key for key, _r in strong]
        assert len(keys) == len(set(keys)), (ms, keys)
        for j, (key, r) in enumerate(strong):
            for other, r2 in strong[j + 1 :]:
                assert not overlapping(r, r2), (ms, key, other)


# The longest a rider who changes row or column may be under half. Its
# fade out (an ease-in) is under half for its last 1 - 0.5 ** (1 / 3) of
# ELIM_STEP, about a fifth, and its fade in (an ease-out) is over half
# after the same share. Between the two it waits at most one slide: the
# slide that clears its new cell starts no later than the fade out ends.
def absence_bound() -> float:
    from madtracker.board import pages

    fifth = 1 - 0.5 ** (1 / 3)
    return (pages.ELIM_SLIDE + 2 * fifth * pages.ELIM_STEP) * scorebug.REORDER_MS


@pytest.mark.parametrize(
    ("n", "label"),
    [(6, "bibs_names"), (4, "bibs_names"), (6, "names"), (7, "bibs"), (6, "bibs")],
    ids=["6-5-cards", "4-3-cards", "6-5-names", "7-6-plates", "6-5-plates"],
)
def test_a_rider_changing_row_or_column_is_gone_only_briefly(qtbot, monkeypatch, n, label):
    """A rider who fades out of one row and into another is under half
    opacity for at most one slide and the ends of its two fades, so the
    grid never reads as riders vanishing."""
    before = elimination(n)
    data = put_out(before, 0)
    keys = [(tuple(e.bibs), tuple(e.names)) for e in data.remaining]
    gone = dict.fromkeys(keys, 0)
    longest = dict.fromkeys(keys, 0)
    step = 4
    for _ms, seen in move_frames(qtbot, monkeypatch, before, data, label, step=step):
        shown: dict = {}
        for key, _r, op in seen:
            shown[key] = max(shown.get(key, 0.0), op)
        for key in keys:
            gone[key] = gone[key] + step if shown.get(key, 0.0) < 0.5 else 0
            longest[key] = max(longest[key], gone[key])
    assert max(longest.values()) > 0
    assert max(longest.values()) < absence_bound(), longest


def record_counts(monkeypatch) -> list[tuple[int, QRectF, float]]:
    """Each count of riders remaining the Elimination page draws: its number, its rect, its opacity."""
    from madtracker.board.pages import EliminationPage

    counts: list = []
    figure = EliminationPage._count_figure

    def record(self, p, side, y, n):
        # The figure's line, which the words share.
        rect = QRectF(side.x(), y, side.width(), 110 * self.u)
        counts.append((n, p.transform().mapRect(rect), p.opacity()))
        return figure(self, p, side, y, n)

    monkeypatch.setattr(EliminationPage, "_count_figure", record)
    return counts


def count_frames(qtbot, monkeypatch, n: int, label: str, size):
    """Every 16 ms frame of four moves, the first rider out and a later
    one, each from the top of the grid and its foot: the out-colored bands
    and the counts each frame draws."""
    bands = record_bands(monkeypatch)
    counts = record_counts(monkeypatch)
    cases = []
    for i in (0, n - 1):
        before = elimination(n)
        w, clock = eliminating(qtbot, before, label, size)
        w.set_layout("elimination", put_out(before, i))
        cases.append((w, clock, 0.0))
        w, clock, _picture = from_start_list(qtbot, n + 1, label, size)
        w.set_layout("elimination", first_out(n + 1, i))
        cases.append((w, clock, w.pages["elimination"]._move.start))
    for w, clock, start in cases:
        page = w.pages["elimination"]
        for ms in range(0, int(rest_ms()), 16):
            clock.advance(start + ms - clock.now())
            bands.clear()
            counts.clear()
            page.grab()
            yield ms, list(bands), [(c, r) for c, r, op in counts if op > 0.02]


COUNT_CASES = pytest.mark.parametrize(
    ("n", "label", "size"),
    [
        (n, label, size)
        for n in (5, 9, 14)
        for label in ("bibs_names", "bibs")
        for size in ((1920, 1080), (1024, 768))
    ],
    ids=lambda v: f"{v[0]}" if isinstance(v, tuple) else str(v),
)


@COUNT_CASES
def test_the_traveling_card_never_passes_over_the_count(qtbot, monkeypatch, n, label, size):
    from madtracker.board import theme as t

    for ms, bands, shown in count_frames(qtbot, monkeypatch, n, label, size):
        for b in bands:
            if b["color"] == t.OUT.name():
                for c, r in shown:
                    assert not overlapping(b["row"], r), (ms, c, b["row"], r)


@COUNT_CASES
def test_the_count_never_shows_two_numbers_at_once(qtbot, monkeypatch, n, label, size):
    for ms, _bands, shown in count_frames(qtbot, monkeypatch, n, label, size):
        assert len(shown) <= 1, (ms, shown)


# Stripes on the rider table ---------------------------------------------------


def band_tone(img: QImage, band: QRectF) -> str:
    """A band's own tone, sampled across its middle between the name and the figures."""
    return img.pixelColor(int(band.left() + band.width() / 2), int(band.center().y())).name()


@pytest.mark.parametrize("n", [5, 9, 16])
def test_every_other_row_of_the_rider_table_is_the_lighter_stripe(qtbot, drawn, monkeypatch, n):
    """The 1st, 3rd, 5th rows stand on the row tone and the 2nd, 4th, 6th
    on the lighter stripe, so a far seat follows a row from bib to total."""
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    w = render(qtbot, "sprint_points", table(n, laps=1, penalty=-2))
    bands.clear()
    img = w.pages["sprint_points"].grab().toImage()
    assert len(bands) == n
    # The leader's fade lies over its band's middle, so its tone is read as given.
    assert bands[0]["base"] == t.ROW
    tones = [band_tone(img, b["row"]) for b in bands[1:]]
    assert tones == [(t.ROW_STRIPE if i % 2 else t.ROW).name() for i in range(1, n)]


def test_the_stripe_follows_the_slot_so_a_reordered_table_rests_as_a_fresh_one(
    qtbot, drawn, monkeypatch
):
    """A row takes the tone of the slot it lands in: rider 3 starts on a
    light slot and rests on the top's base tone, and the table at rest is
    the board a fresh feed draws."""
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    prev = table(9)
    # Rider 3 (54) takes the lead with 7.
    data = scored(prev, {3: 7}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    at = frame(w, clock, drawn, SETTLED)
    assert order(at, list(range(9))) == [3, 0, 1, 2, 4, 5, 6, 7, 8]
    assert not w.pages["sprint_points"].scoring_now()
    bands.clear()
    img = w.pages["sprint_points"].grab().toImage()
    assert bands[0]["base"] == t.ROW
    tones = [band_tone(img, b["row"]) for b in bands[1:]]
    assert tones == [(t.ROW_STRIPE if i % 2 else t.ROW).name() for i in range(1, 9)]
    fresh = render(qtbot, "sprint_points", copy.deepcopy(data))
    assert w.grab().toImage() == fresh.grab().toImage()


def test_a_sliding_rows_tone_is_between_its_two_slots_tones(qtbot, drawn, monkeypatch):
    """Halfway through the slide, a row going from a light slot to a base
    one is drawn on a tone between the two, so neither end flashes."""
    from madtracker.board import scorebug
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    prev = table(9)
    data = scored(prev, {3: 7}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    land = scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    bands.clear()
    at = frame(w, clock, drawn, land + scorebug.REORDER_MS / 2)
    y = at[name(3)][0].center().y()
    moving = min(bands, key=lambda b: abs(b["row"].center().y() - y))
    tone = moving["base"]
    lo, hi = t.ROW.lightnessF(), t.ROW_STRIPE.lightnessF()
    assert lo < tone.lightnessF() < hi
    # A row that keeps its slot keeps its tone.
    still = next(b for b in bands if abs(b["row"].center().y() - at[name(5)][0].center().y()) < 1)
    assert still["base"] == t.ROW_STRIPE


def test_each_page_of_a_paged_rider_table_starts_on_the_base_tone(qtbot, drawn, monkeypatch):
    from madtracker.board import theme as t

    w = render(qtbot, "sprint_points", table(24))
    page = w.pages["sprint_points"]
    assert page.page_count() == 2
    page.advance()
    bands = record_bands(monkeypatch)
    img = page.grab().toImage()
    per = page.per_page()
    assert len(bands) == per and per % 2 == 0
    tones = [band_tone(img, b["row"]) for b in bands]
    assert tones == [(t.ROW_STRIPE if i % 2 else t.ROW).name() for i in range(per)]


def test_the_madison_tables_rows_take_no_stripe(qtbot, drawn, monkeypatch):
    """A team's row carries its color's tint, so the stripe's tone never
    reaches the Madison table: a board with a loud stripe draws it the same."""
    from madtracker.board import theme as t
    from madtracker.control import formats

    rows = [
        P.StandingRow(
            rank=i + 1,
            entry=P.Entry(
                bibs=[str(i + 1), str(i + 41)],
                names=[name(i), name(i + 6)],
                team=c,
                color=formats.TEAM_COLORS[c],
            ),
            sprints=[6 - i, None],
            total=30 - 4 * i,
        )
        for i, c in enumerate(list(formats.TEAM_COLORS)[:6])
    ]
    data = P.Standings(header=RUNNING, sprint_count=8, rows=rows)
    plain = render(qtbot, "madison", data).grab().toImage()
    monkeypatch.setattr(t, "ROW_STRIPE", QColor("#ff00ff"), raising=False)
    assert render(qtbot, "madison", copy.deepcopy(data)).grab().toImage() == plain


def test_the_stripe_keeps_the_figures_readable():
    """White, the gain green, and the loss red keep their floors on the lighter stripe."""
    from madtracker.board import theme as t

    assert t.contrast(t.TEXT, t.ROW_STRIPE) >= 7
    assert t.contrast(t.GAIN, t.ROW_STRIPE) >= 4.5
    assert t.contrast(t.LOSS, t.ROW_STRIPE) >= 4.5
    assert t.contrast(t.ROW_STRIPE, t.ROW) > 1.4


# How a score change reads frame by frame -------------------------------------


@pytest.mark.parametrize("size", [(1920, 1080), (1024, 768)], ids=["1080", "768"])
def test_a_leaving_chip_never_covers_the_row_above(qtbot, monkeypatch, size):
    """On the tightest rows the table uses, a chip lifting away from its
    total is under FAINT before it reaches the total or the chip on the
    row above, stepped in 16 ms frames."""
    from madtracker.board import pages

    marks = record_paint(monkeypatch)
    prev = table(16)
    # Rider 9's chip leaves under rider 8's, still standing; rider 8's
    # leaves under rider 7's total, and rider 13's under rider 12's.
    changes = {9: 3, 8: 2, 13: 5}
    data = scored(prev, changes, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev, size=size)
    w.set_layout("sprint_points", data)
    w.grab()
    lay = w.pages["sprint_points"]._rider_layout[1]
    gap = scorebug.STEP_GAP_MS
    starts = {f"+{v}": i * gap for i, v in enumerate(changes.values())}
    end = 2 * gap + scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    seen, met = chips_leaving_over_the_row_above(
        w, clock, marks, starts, lay.total_f.pixelSize(), lay.rh, end
    )
    assert seen >= 3 * (pages.CHIP_OUT_MS // 16) // 2
    assert not met


def test_the_first_leaders_bar_fades_in_as_the_places_turn(qtbot, drawn, monkeypatch):
    """The first score's leader takes the bar over the time its place
    turns, as the last total rises in: no frame cuts it on whole."""
    from madtracker.board import scorebug

    bands = record_bands(monkeypatch)
    w, clock, data = turning(qtbot)
    w.set_layout("sprint_points", data)
    # The second rider's step is the last; the places turn as its total rises in.
    swap = intro_end() + scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS
    assert accent_bars(w, clock, drawn, bands, swap - 10) == {}
    mid = accent_bars(w, clock, drawn, bands, swap + scorebug.SWAP_MS / 2)
    assert set(mid) == {2} and 0 < mid[2] < 1
    assert accent_bars(w, clock, drawn, bands, intro_end() + SETTLED) == {2: 1.0}


def names_in_paint_order(drawn, indexes: list[int]) -> list[int]:
    """The riders ``indexes`` in the order their names were painted."""
    first = {}
    for k, (s, *_rest) in enumerate(drawn):
        for i in indexes:
            if s == name(i):
                first.setdefault(i, k)
    return sorted(first, key=first.get)


def test_rows_that_stay_paint_first_then_rows_falling_then_rows_rising(qtbot, drawn):
    """Two swaps at once: every frame of the slide paints the rows that
    stay, then the falling rows, then the rising ones, so a row crossing
    another covers it whole."""
    from madtracker.board import scorebug

    prev = table(9)
    # Rider 1 passes rider 0 and rider 3 passes rider 2.
    data = scored(prev, {1: 3, 3: 3}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    reorder = scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    at = reorder
    while at <= reorder + scorebug.REORDER_MS:
        frame(w, clock, drawn, at)
        painted = names_in_paint_order(drawn, list(range(9)))
        assert painted[:5] == [4, 5, 6, 7, 8] and set(painted[5:7]) == {0, 2}, at
        assert set(painted[7:]) == {1, 3}, at
        at += 16


def cell_frames(w, clock, marks, ats, keep) -> list[dict[str, float]]:
    """For each time in ``ats``, the strings ``keep`` passes at their strongest."""
    out = []
    for at in ats:
        clock.advance(at - clock.now())
        marks.clear()
        w.grab()
        out.append(strongest(marks, keep))
    return out


def test_sprint_pts_a_penalty_and_a_place_dip_rather_than_overlap(qtbot, monkeypatch):
    """A figure changing in place fades out before its new value fades in,
    so "9" turning to "10" never reads "90": SPRINT PTS and PENALTY as a
    chip slams, a place as the last total rises in."""
    marks = record_opacities(monkeypatch)
    prev = table(12, penalty=-5)
    for r in prev.rows[8:]:
        r.rank, r.total = 9, 44
    # Rider 0's SPRINT PTS 5 become 10, rider 2's penalty −5 becomes −10,
    # and rider 8 breaks the tie for 9th, so the slot under it reads 10th.
    sprint = scored(prev, {0: 5, 8: 1}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", sprint)
    w.grab()
    at = painted_at(w, clock, marks, 0)
    y0, y9 = row_y(at, 0), row_y(at, 9)
    sprints = next(r.right() for s, r, _op in at if s == "SPRINT PTS")
    fade = range(0, scorebug.SIDE_FADE_MS + 16, 16)
    frames = cell_frames(
        w,
        clock,
        marks,
        fade,
        lambda s, r: abs(r.right() - sprints) < 1 and abs(r.center().y() - y0) < 2,
    )
    assert_dips(frames, "5", "10")
    turn = scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS
    places = range(turn - 16, turn + scorebug.SWAP_MS + 32, 16)
    frames = cell_frames(
        w, clock, marks, places, lambda s, r: s in ("9", "10") and abs(r.center().y() - y9) < 2
    )
    assert_dips(frames, "9", "10")
    w, clock = playing(qtbot, prev)
    penalized = scored(prev, {2: -5}, kind="penalty", penalties={2: -5})
    w.set_layout("sprint_points", penalized)
    at = painted_at(w, clock, marks, 0)
    y2 = row_y(at, 2)
    right = next(r.right() for s, r, _op in at if s == "PENALTY")
    frames = cell_frames(
        w,
        clock,
        marks,
        fade,
        lambda s, r: abs(r.right() - right) < 1 and abs(r.center().y() - y2) < 2,
    )
    assert_dips(frames, "−5", "−10")


def test_an_undo_dips_each_total_it_changes(qtbot, drawn, monkeypatch):
    """A quiet move's totals go from the old to the new as a dip, over the move."""
    marks = record_opacities(monkeypatch)
    prev = table(9)
    data = scored(prev, {2: 5}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    painted_at(w, clock, marks, SETTLED)
    start = clock.now()
    w.set_layout("sprint_points", copy.deepcopy(prev))
    ats = range(int(start), int(start + scorebug.REORDER_MS + 32), 16)
    assert_dips(cell_frames(w, clock, marks, ats, lambda s, r: s in ("61", "56")), "61", "56")


def test_a_row_between_slots_keeps_the_gap_under_its_band_clear(qtbot, drawn, monkeypatch):
    """Mid-slide, the gap under a rising row's band shows the board, not
    the row it passes over, so no sliver of that row reads between them."""
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    prev = table(9)
    data = scored(prev, {3: 3}, status="After Sprint 3 of 8")
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    reorder = scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    bands.clear()
    # Far enough on that the falling row lies under the gap below the rising one.
    at = frame(w, clock, drawn, reorder + scorebug.REORDER_MS / 3)
    img = w.pages["sprint_points"].grab().toImage()
    lay = w.pages["sprint_points"]._rider_layout[1]
    mid = at[name(3)][0].center().y()
    band = min((b["row"] for b in bands), key=lambda r: abs(r.center().y() - mid))
    gap = lay.rh - lay.band_h
    assert gap >= 4
    under = img.pixelColor(round(band.center().x()), round(band.bottom() + gap / 4))
    assert under == t.BG


@pytest.mark.parametrize(
    ("at", "kind", "hidden"),
    [(100, "penalty", "58"), (200, "penalty", "58"), (300, "sprint", "44")],
    ids=["100 ms into a first penalty", "200 ms into a first penalty", "300 ms into a sprint"],
)
def test_a_total_under_a_chip_an_undo_removes_fades_back_in(qtbot, monkeypatch, at, kind, hidden):
    """An Undo as a chip covers its total: the chip goes at once, and the
    total it hid comes back in over UNVEIL_MS from the strength it had,
    never at full strength in one frame. The table rests as a fresh board."""
    from madtracker.board.pages import UNVEIL_MS

    prev = table(9)
    if kind == "penalty":
        data = scored(prev, {1: -5}, kind="penalty", penalties={1: -5})
    else:
        data = scored(prev, SPRINT)
    _before, after, _rest = undo_frames(qtbot, monkeypatch, prev, data, at)
    shown = [seen.get(hidden, 0.0) for _rows, seen, _chip, _pen in after]
    assert 0 < shown[0] < 1, shown
    full = next(i for i, op in enumerate(shown) if op >= 1)
    assert (full + 1) * 16 <= UNVEIL_MS + 16, shown
    assert all(b >= a for a, b in zip(shown, shown[1:], strict=False)), shown


# A decided Points Race's result -------------------------------------------


def decided(data: P.Standings, status: str = "Provisional") -> P.Standings:
    """``data`` decided, carrying its result as the feed builds it: each place with its total."""
    header = replace(data.header, status=status)
    placings = [P.Placing(r.rank, r.entry, total=P.total_text(r.total)) for r in data.rows]
    return replace(data, header=header, result=P.Finish(header, placings))


def deciding(prev: P.Standings) -> P.Standings:
    """The final sprint, deciding the race: rider 2 takes the lead and rider 4 passes rider 3."""
    return decided(scored(prev, {2: 5, 4: 3}))


def result_shown(at: dict) -> bool:
    """Whether a frame draws the result page and not the table."""
    return "1st" in at and "TOTAL" not in at


def turned_at(page) -> float:
    """When the board turns from the decided table to its result: a beat after the plays end."""
    return page._queue.ended_at(page.clock.now()) + scorebug.RESULT_BEAT_MS


def result_end(page) -> float:
    """How long the turn to the result takes, from its start."""
    rows = page._result_page().turn_rows(page.margin_rect())
    return scorebug.INTRO_CLEAR_MS + scorebug.intro_ms(rows)


def frame_of(w, drawn) -> dict:
    drawn.clear()
    w.grab()
    return {s: (r, px, c) for s, r, px, c in drawn}


def test_the_result_gives_each_place_its_total_and_the_names_give_way(qtbot, monkeypatch):
    """Each place's total stands at its row's end, the winner's in the
    accent as "1st" is, and drawn whole; a name long enough to reach it is
    set smaller or cut first, so it ends clear of the total. The result
    shows the total alone, none of the table's other figures."""
    from madtracker.board import theme as t

    marks = record_paint(monkeypatch)
    data = decided(table(12, long=True))
    render(qtbot, "sprint_points", data)
    strings_drawn = [s for s, *_ in marks]
    assert {"TOTAL", "SPRINT PTS", "LAPS"}.isdisjoint(strings_drawn)
    for row in data.rows:
        total = P.total_text(row.total)
        names = [(s, r, f) for s, r, _o, f, *_ in marks if named(s, row.entry.names)]
        assert names, row.entry.names
        s, name_rect, name_f = names[0]
        # Its own row's total: on its line, the nearest to the right of the name.
        cells = [
            (r, f)
            for text, r, _o, f, *_ in marks
            if text == total
            and abs(r.center().y() - name_rect.center().y()) < 5
            and r.right() > name_rect.left()
        ]
        assert cells, total
        rect, f = min(cells, key=lambda c: c[0].right())
        ink_left = rect.right() - t.text_width(total, f)
        # The name's room, and so its ink, ends short of the total's ink.
        assert name_rect.left() + t.text_width(s, name_f) < ink_left, (s, total)
        assert name_rect.right() < ink_left, (s, total)


def test_the_winners_total_is_in_the_accent_and_the_rest_in_the_text_color(qtbot, drawn):
    from madtracker.board import theme as t

    data = decided(table(9))
    w = render(qtbot, "sprint_points", data)
    at = frame_of(w, drawn)
    totals = [pl.total for pl in data.result.placings]
    assert at[totals[0]][2] == t.ACCENT.name()
    assert at[totals[1]][2] == t.TEXT.name() and at[totals[-1]][2] == t.TEXT.name()


def test_a_result_without_totals_measures_its_names_as_before(qtbot):
    """A race placed at the line has no totals, so its entries have the room they always had."""
    from PySide6.QtCore import QRectF

    from madtracker.board.pages import FinishPage

    page = FinishPage()
    qtbot.addWidget(page)
    area = QRectF(0, 0, 1800, 900)
    for g in (1.0, 1.3):
        bare = page.podium_rect(area, 0, 136, g)
        assert page.podium_rect(area, 0, 136, g, totals=["", "", ""]) == bare
        assert page.podium_rect(area, 0, 136, g, totals=["15", "8", "8"]).right() < bare.right()
    r = QRectF(0, 0, 800, 72)
    assert page._small_name_rect(r) == page._small_name_rect(r, total_w=0.0)
    assert page._small_name_rect(r, total_w=40.0).right() < page._small_name_rect(r).right()


def test_the_final_sprint_plays_then_the_table_turns_to_the_result(qtbot, drawn):
    """The deciding sprint plays on the table as any sprint does; the
    table holds RESULT_BEAT_MS once it ends, clears top to bottom, and
    the result comes in a line at a time, the podium first. It rests as a
    fresh board of the same payload draws it."""
    prev = table(9)
    data = deciding(prev)
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    at = frame(w, clock, drawn, 100)
    assert "+5" in at and not result_shown(at)
    frame(w, clock, drawn, SETTLED)
    assert not page.scoring_now()
    start = turned_at(page)
    assert SETTLED - 50 <= start - scorebug.RESULT_BEAT_MS <= SETTLED
    held = frame(w, clock, drawn, start - 1)
    assert "TOTAL" in held and "1st" not in held
    held_img = w.grab().toImage()
    clock.advance(1)
    assert w.grab().toImage() == held_img, "the clear starts from the table as it held"
    # The table is gone, and the podium is coming in before the lines below it start.
    at = frame(w, clock, drawn, start + scorebug.INTRO_CLEAR_MS + 100)
    assert "1st" in at and "TOTAL" not in at and "4th" not in at
    frame(w, clock, drawn, start + result_end(page) + 16)
    assert not page._resulting(clock.now())
    fresh = render(qtbot, "sprint_points", copy.deepcopy(data))
    assert w.grab().toImage() == fresh.grab().toImage()


def test_the_tv_and_preview_turn_to_the_result_together(qtbot):
    """Both boards turn from the plays' end, not from when each paints: a
    board first painted partway through the turn shows the frame the
    other does."""
    from madtracker.board.motion import ManualClock
    from madtracker.board.window import ScoreboardWindow

    prev = table(9)
    clock = ManualClock()
    boards = []
    for _ in range(2):
        w = ScoreboardWindow("Test Velodrome", "Test Event")
        qtbot.addWidget(w)
        w.resize(1920, 1080)
        w.set_layout("sprint_points", prev)
        w.set_clock(clock)
        w.grab()
        boards.append(w)
    for w in boards:
        w.set_layout("sprint_points", deciding(prev))
    tv, preview = boards
    page = tv.pages["sprint_points"]
    for at in range(0, 2400, 16):
        clock.advance(at - clock.now())
        tv.grab()
    start = turned_at(page)
    for at in (start + 40, start + scorebug.INTRO_CLEAR_MS + 200, start + 900):
        clock.advance(at - clock.now())
        assert tv.grab().toImage() == preview.grab().toImage(), at
    clock.advance(start + result_end(page) + 50 - clock.now())
    assert tv.grab().toImage() == preview.grab().toImage()


def test_mark_final_mid_play_lets_the_play_end_then_turns_on_time(qtbot, drawn):
    """Mark Final 300 ms into the deciding play changes the stamp alone:
    every chip still plays, and the turn comes when it would have."""
    prev = table(9)
    data = deciding(prev)
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    frame(w, clock, drawn, 300)
    final = decided(replace(data, scored=None), "Final")
    w.set_layout("sprint_points", final)
    assert page.scoring_now()
    at = frame(w, clock, drawn, scorebug.STEP_GAP_MS + 100)
    assert "+3" in at and not result_shown(at)
    frame(w, clock, drawn, SETTLED)
    start = turned_at(page)
    assert SETTLED - 50 <= start - scorebug.RESULT_BEAT_MS <= SETTLED
    assert "TOTAL" in frame(w, clock, drawn, start - 1)
    frame(w, clock, drawn, start + result_end(page) + 16)
    fresh = render(qtbot, "sprint_points", copy.deepcopy(final))
    assert w.grab().toImage() == fresh.grab().toImage()


def test_a_status_change_on_the_result_redraws_it_in_place(qtbot, drawn):
    """Mark Final, or Reopen to Provisional, with the result up changes its stamp alone."""
    prev = table(9)
    data = deciding(prev)
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    page = w.pages["sprint_points"]
    frame(w, clock, drawn, 8000)
    for status in ("Final", "Provisional"):
        w.set_layout("sprint_points", decided(replace(data, scored=None), status))
        at = frame(w, clock, drawn, clock.now() + 16)
        assert result_shown(at) and not page._resulting(clock.now())
        assert w.top_bar.header.status == status


def test_the_undo_of_the_deciding_sprint_turns_the_result_back_to_the_table(qtbot, drawn):
    """The result clears and the running table comes in at rest, by the
    turn the start list turns by; it rests as a fresh board of the table."""
    prev = table(9)
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", deciding(prev))
    page = w.pages["sprint_points"]
    frame(w, clock, drawn, 8000)
    # The page alone: the top bar's status changes with the Undo, as it should.
    shown = page.grab().toImage()
    back = replace(copy.deepcopy(prev), scored=None)
    w.set_layout("sprint_points", back)
    assert page.grab().toImage() == shown, "the turn starts from the result as it stood"
    at = frame(w, clock, drawn, 8000 + scorebug.INTRO_CLEAR_MS + scorebug.INTRO_FADE_MS)
    assert "TOTAL" in at and "1st" not in at
    frame(w, clock, drawn, 8000 + scorebug.INTRO_CLEAR_MS + scorebug.intro_ms(9) + 16)
    assert not page.scoring_now()
    fresh = render(qtbot, "sprint_points", copy.deepcopy(back))
    assert w.grab().toImage() == fresh.grab().toImage()


def test_a_correction_with_the_result_up_redraws_the_result(qtbot, drawn):
    """A decided race corrected and still decided shows its new result at once, with no table."""
    prev = table(9)
    data = deciding(prev)
    w, clock = playing(qtbot, prev)
    w.set_layout("sprint_points", data)
    frame(w, clock, drawn, 8000)
    fixed = copy.deepcopy(replace(data, scored=None, result=None))
    fixed.rows[0].total += 1
    fixed = decided(fixed)
    w.set_layout("sprint_points", fixed)
    at = frame(w, clock, drawn, 8016)
    assert result_shown(at) and fixed.result.placings[0].total in at
    fresh = render(qtbot, "sprint_points", copy.deepcopy(fixed))
    assert w.grab().toImage() == fresh.grab().toImage()


def test_a_decided_race_shows_its_result_at_once_headless_or_switched_to(qtbot, drawn):
    """No clock, or a race the board turns to already decided, has no table in view to turn from."""
    from madtracker.board.motion import ManualClock

    data = decided(table(9))
    w = render(qtbot, "sprint_points", data)
    assert result_shown(frame_of(w, drawn))
    w = render(qtbot, "pre_race", start_list(9))
    w.set_clock(ManualClock(1000.0))
    w.set_layout("sprint_points", replace(data, header=replace(data.header, race_id=7)))
    assert result_shown(frame_of(w, drawn))
