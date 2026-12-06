"""The Madison on the board: the start list names its riders, each team a swatch and fade."""

import copy
import math
from dataclasses import replace

import pytest
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from madtracker.board import payloads as P
from madtracker.board import sample, scorebug
from madtracker.control import formats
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

NAMES = dict(sample.GROUP_A + sample.GROUP_B)
# Color word, then the two riders' bibs, as the demo pairs them.
TEAMS = [
    ("Blue", "3", "24"),
    ("Red", "5", "36"),
    ("Orange", "8", "27"),
    ("Yellow", "11", "21"),
    ("Black", "14", "31"),
    ("Green", "17", "42"),
    ("Purple", "4", "7"),
    ("White", "9", "12"),
    ("Pink", "19", "22"),
    ("Silver", "33", "38"),
    ("Brown", "45", "51"),
    ("Tan", "60", "61"),
]
NAMES |= {"60": "Ines Calloway", "61": "Theo Brandvold"}
HEADER = P.Header(title="2 Mile Madison", group="Group A", status="Start list")


@pytest.fixture
def rotating(monkeypatch):
    """The Madison table's names-and-color rotation switched on, for the tests of it."""
    from madtracker.board import pages

    monkeypatch.setattr(pages, "MADISON_ROTATES", True)


def team(color: str, a: str, b: str) -> P.Entry:
    return P.Entry(
        bibs=[a, b], names=[NAMES[a], NAMES[b]], team=color, color=formats.TEAM_COLORS[color]
    )


def start_list(teams: int) -> P.PreRace:
    return P.PreRace(header=HEADER, roster=[team(*t) for t in TEAMS[:teams]])


def surname(name: str) -> str:
    return name.partition(" ")[2]


def sizes(drawn, words) -> set[int]:
    """The sizes ``words`` are drawn at, a bib plate's digits left out."""
    from madtracker.board import theme as t

    plate = t.PLATE_TEXT.name()
    return {px for s, _r, px, c in drawn if s in set(words) and not (c == plate and s.isdigit())}


def test_split_name_takes_the_first_word_and_keeps_the_rest_together(qapp):
    from madtracker.board import team_rows

    assert team_rows.split_name("Marcus Delgado") == ("Marcus", "Delgado")
    assert team_rows.split_name("Jan van der Berg") == ("Jan", "van der Berg")
    assert team_rows.split_name("  Cher ") == ("", "Cher")


def test_split_name_splits_where_the_stored_surname_starts(qapp):
    from madtracker.board import team_rows

    split = team_rows.split_name
    assert split("Mary Ann Kowalski", "Kowalski") == ("Mary Ann", "Kowalski")
    assert split("Jan van der Berg", "van der Berg") == ("Jan", "van der Berg")
    # One name set, first or last, is the surname.
    assert split("Cher", "Cher") == ("", "Cher")
    assert split("Mary Ann", "") == ("", "Mary Ann")
    # Sent without its surname, a name splits after its first word.
    assert split("Mary Ann Kowalski") == ("Mary", "Ann Kowalski")


# A field whose riders' names do not split after their first word.
ODD_NAMES = [
    ("Mary Ann Kowalski", "Kowalski"),
    ("Jan van der Berg", "van der Berg"),
    ("Cher", "Cher"),
    ("Rosa Lind Quist", ""),
]


def odd_team(entry: P.Entry) -> P.Entry:
    return replace(
        entry,
        names=[ODD_NAMES[0][0], ODD_NAMES[1][0]],
        surnames=[ODD_NAMES[0][1], ODD_NAMES[1][1]],
    )


def second_odd_team(entry: P.Entry) -> P.Entry:
    return replace(
        entry,
        names=[ODD_NAMES[2][0], ODD_NAMES[3][0]],
        surnames=[ODD_NAMES[2][1], ODD_NAMES[3][1]],
    )


def test_the_start_list_splits_each_name_at_its_stored_surname(qtbot, drawn):
    data = start_list(5)
    data.roster[3] = odd_team(data.roster[3])
    data.roster[4] = second_odd_team(data.roster[4])
    render(qtbot, "pre_race", data)
    s = strings(drawn)
    assert {"Mary Ann", "Kowalski", "Jan", "van der Berg", "Cher", "Rosa Lind Quist"} <= set(s)
    assert not {"Mary", "Ann Kowalski", "Rosa", "Lind Quist"} & set(s)
    # Each surname at the surname's size, a long one smaller alone, and
    # each first name at the first name's.
    [base] = sizes(drawn, ["Delgado"])
    assert sizes(drawn, ["Kowalski", "Cher"]) == {base}
    assert max(sizes(drawn, ["van der Berg", "Rosa Lind Quist"])) <= base
    assert sizes(drawn, ["Mary Ann", "Jan"]) == sizes(drawn, ["Marcus"])


def test_the_table_draws_and_measures_each_stored_surname(qtbot, drawn, monkeypatch):
    from madtracker.board import theme as t

    measured: list[str] = []
    width = t.text_width

    def record(s, f):
        measured.append(s)
        return width(s, f)

    monkeypatch.setattr(t, "text_width", record)
    data = standings(5)
    data.rows[0].entry = odd_team(data.rows[0].entry)
    data.rows[1].entry = second_odd_team(data.rows[1].entry)
    render(qtbot, "madison", data)
    s = set(strings(drawn))
    assert {"Kowalski", "van der Berg", "Cher", "Rosa Lind Quist"} <= s
    assert not {"Ann Kowalski", "Lind Quist"} & s
    assert {"Kowalski", "van der Berg", "Rosa Lind Quist"} <= set(measured)
    assert not {"Ann Kowalski", "Lind Quist"} & set(measured)


def test_the_feed_carries_each_riders_stored_surname_to_the_board(qtbot, drawn, tmp_path):
    """End to end: riders made in the store, a Madison built from them,
    and the board painting the feed's start list and table."""
    from madtracker.control import board_feed as bf
    from madtracker.control.race import LiveRace
    from madtracker.scoring import rules as R
    from madtracker.store.store import Store

    store = Store.open(tmp_path / "names.sqlite")
    try:
        event = store.add_event("Test Race Night", "2026-10-10")
        riders = [
            ("Mary Ann", "Kowalski"),
            ("Jan", "van der Berg"),
            ("Cher", ""),
            ("Priya", "Okafor"),
        ]
        ids = []
        for bib, (first, last) in enumerate(riders, start=1):
            rider = store.add_rider(first, last)
            store.add_entry(event.event_id, rider.rider_id, bib)
            ids.append(rider.rider_id)
        rules = R.SprintPointsRules(sprint_count=4, scored_unit="team")
        race = store.add_race(event.event_id, "Madison", "madison", rules=rules.to_dict())
        for rid in ids:
            store.add_race_entry(race.race_id, rid)
        for color, members in (("White", ids[:2]), ("Blue", ids[2:])):
            team_ = store.add_team(race.race_id, color, color=color)
            for rid in members:
                store.add_team_member(team_.team_id, rid)
        s = LiveRace(store, race.race_id)

        layout, payload = bf.board_for(s.view())
        assert layout == "pre_race"
        render(qtbot, layout, payload)
        shown = set(strings(drawn))
        assert {"Mary Ann", "Kowalski", "Jan", "van der Berg", "Cher", "Okafor"} <= shown
        assert not {"Mary", "Ann Kowalski"} & shown

        teams = {s.name(t): t for t in s.roster.ids}
        assert s.click(teams["White"]).ok and s.click(teams["Blue"]).ok
        assert s.record_sprint().ok
        layout, payload = bf.board_for(s.view())
        assert layout == "madison"
        drawn.clear()
        render(qtbot, layout, payload)
        shown = set(strings(drawn))
        assert {"Kowalski", "van der Berg", "Cher", "Okafor"} <= shown
        assert "Ann Kowalski" not in shown
    finally:
        store.close()


def block_words(drawn) -> set[str]:
    """Every word set on a team block, in a team ink, on whichever line it stands."""
    from madtracker.board import theme as t

    inks = {t.TEXT.name(), t.PLATE_TEXT.name()}
    return {w for s, _r, _px, c in drawn if c in inks for w in s.split()}


def test_a_team_start_list_names_each_team_on_its_block_and_no_count(qtbot, drawn):
    """Each row opens with its team's name, or the color word of a team with
    no name of its own; there is no "5 TEAMS"."""
    data = start_list(teams=5)
    data.roster[1].team = "Corktown Cyclery Racing"
    render(qtbot, "pre_race", data)
    s = strings(drawn)
    assert not any(x.lower().endswith("teams") for x in s)
    assert {"Corktown", "Cyclery", "Racing", "Blue", "Orange", "Yellow", "Black"} <= block_words(
        drawn
    )
    assert "Red" not in s
    assert {"Delgado", "Mori", "Marcus", "Kenji"} <= set(s)


@pytest.mark.parametrize("teams, last, first", [(5, 83, 45), (8, 49, 36)])
def test_start_list_name_sizes_at_1080(qtbot, drawn, teams, last, first):
    """Design section 10: 5 teams set surnames of 83 px and first names of
    45 px; 8 teams set 49 and 36."""
    data = start_list(teams)
    render(qtbot, "pre_race", data)
    names = [n for e in data.roster for n in e.names]
    [got_last] = sizes(drawn, [surname(n) for n in names])
    [got_first] = sizes(drawn, [n.partition(" ")[0] for n in names])
    assert abs(got_last - last) <= 1 and abs(got_first - first) <= 1


@pytest.mark.parametrize("teams", [1, 2])
def test_a_lone_team_takes_half_the_page_and_surnames_stop_at_96(qtbot, drawn, teams):
    from madtracker.board import team_rows

    w = render(qtbot, "pre_race", start_list(teams))
    u = w.pages["pre_race"].u
    lasts = sizes(drawn, [surname(NAMES[b]) for _c, *bibs in TEAMS[:teams] for b in bibs])
    assert lasts == {round(team_rows.START_SURNAME_MOST * u)}
    firsts = sizes(drawn, [NAMES[b].split()[0] for _c, *bibs in TEAMS[:teams] for b in bibs])
    assert firsts == {round(team_rows.START_FIRST_MOST * u)}


def test_a_teams_two_riders_sit_side_by_side_in_one_row(qtbot, drawn):
    w = render(qtbot, "pre_race", start_list(5))
    page = w.pages["pre_race"]
    rects = {s: r for s, r, *_ in drawn}
    one, two = rects["Delgado"], rects["Mori"]
    assert one.center().y() == pytest.approx(two.center().y(), abs=0.5)
    assert two.left() > page.margin_rect().center().x() > one.left()
    # The first name stands above its surname, in the same column.
    assert rects["Marcus"].left() == pytest.approx(one.left())
    assert rects["Marcus"].center().y() < one.center().y()
    # The next team is a row below.
    assert rects["Okafor"].top() > one.bottom() - 1


@pytest.mark.parametrize("teams", [1, 2, 3, 4, 5, 8, 12])
@pytest.mark.parametrize("size", [(1920, 1080), (1920, 1200), (1280, 720)])
def test_each_teams_riders_stand_inside_its_own_row(qtbot, drawn, monkeypatch, teams, size):
    """However few teams share the page, a rider's ink, first name's
    capitals to surname's descenders, and plate stay inside the team's
    row: no line reaches the next team's."""
    from PySide6.QtGui import QFontMetricsF

    from madtracker.board import team_rows
    from madtracker.board import theme as t

    rows: list[QRectF] = []
    plates: list[QRectF] = []
    band, plate = team_rows.paint_band, t.plate

    def record_band(p, row, *args, **kwargs):
        rows.append(QRectF(row))
        return band(p, row, *args, **kwargs)

    def record_plate(p, r, bib, out=False):
        plates.append(QRectF(r))
        return plate(p, r, bib, out)

    monkeypatch.setattr(team_rows, "paint_band", record_band)
    monkeypatch.setattr(t, "plate", record_plate)
    w = render(qtbot, "pre_race", start_list(teams), size=size)
    area = w.pages["pre_race"].margin_rect()
    assert rows and all(area.adjusted(0, 0, 0, 0.5).contains(r) for r in rows)
    for a, b in zip(rows, rows[1:], strict=False):
        assert b.top() >= a.bottom()
    seen = {s: (r, px) for s, r, px, _c in drawn}
    for k, row in enumerate(rows):
        _color, *bibs = TEAMS[k]
        for bib in bibs:
            first, last = NAMES[bib].split(" ", 1)
            fr, fpx = seen[first]
            lr, lpx = seen[last]
            ff = QFontMetricsF(t.font(fpx, t.SEMI))
            lf = QFontMetricsF(t.font(lpx, t.HEAVY))
            assert row.top() <= fr.y() + ff.ascent() - ff.capHeight()
            assert lr.y() + lf.ascent() + lf.descent() <= row.bottom()
            assert row.left() < fr.left() and lr.right() <= row.right()
    assert all(any(row.contains(pl) for row in rows) for pl in plates)


def test_the_first_name_is_in_the_surnames_full_ink(qtbot, drawn, monkeypatch):
    """A dimmer first name falls under 3:1 on a pale team's fade, so the
    surname's size and weight alone set it apart."""
    from madtracker.board import theme as t

    pens: dict[str, int] = {}
    text = t.text

    def record(p, rect, s, f, color, *args, **kwargs):
        pens[s] = QColor(color).rgba()
        return text(p, rect, s, f, color, *args, **kwargs)

    monkeypatch.setattr(t, "text", record)
    render(qtbot, "pre_race", start_list(8))
    assert pens["Marcus"] == pens["Delgado"] == QColor(t.TEXT).rgba()
    assert pens["Marcus"] >> 24 == 255
    assert sizes(drawn, ["Marcus"]) != sizes(drawn, ["Delgado"])


def test_a_long_surname_shrinks_to_the_floor_then_is_cut(qtbot, drawn):
    from madtracker.board import theme as t

    data = start_list(8)
    data.roster[0].names = [
        "Ada Featherstonehaugh-Rae",
        "Bo Montgomery-Blackwood-Oyelaran-Smith",
    ]
    w = render(qtbot, "pre_race", data)
    u = w.pages["pre_race"].u
    base = next(px for s, _r, px, _c in drawn if s == "Okafor")
    shrunk = [(s, r, px) for s, r, px, _c in drawn if s.startswith("Featherstonehaugh")]
    cut = [(s, r, px) for s, r, px, _c in drawn if s.startswith("Montgomery")]
    # Whole, smaller than the rest, never under the floor, and inside its half.
    [(s, r, px)] = shrunk
    assert s == "Featherstonehaugh-Rae" and round(t.MIN_PX * u) <= px < base
    assert t.text_width(s, t.font(px, t.HEAVY)) <= r.width() + 0.5
    # Too long even at the floor: set at the floor and cut.
    [(s, r, px)] = cut
    assert px == round(t.MIN_PX * u) and s.endswith("…")
    # The first names are never shrunk.
    assert sizes(drawn, ["Ada", "Bo"]) == sizes(drawn, ["Priya"])


def test_a_long_first_name_is_cut_not_shrunk(qtbot, drawn):
    data = start_list(8)
    data.roster[0].names = ["Maximilianaannelieseevangelina" * 2 + " Quill", NAMES["24"]]
    render(qtbot, "pre_race", data)
    first = [(s, px) for s, _r, px, _c in drawn if s.startswith("Maximiliana")]
    [(s, px)] = first
    assert s.endswith("…") and {px} == sizes(drawn, ["Priya"])


def test_a_rider_with_one_name_shows_it_as_a_surname(qtbot, drawn):
    data = start_list(5)
    data.roster[0].names = ["Cher", NAMES["24"]]
    render(qtbot, "pre_race", data)
    assert sizes(drawn, ["Cher"]) == sizes(drawn, ["Mori"])
    assert "" not in strings(drawn)


def test_twelve_teams_show_as_two_pages_of_six_with_dots(qtbot, drawn, monkeypatch):
    dots: list[QRectF] = []
    ellipse = QPainter.drawEllipse

    def record(self, *args):
        dots.append(args[0])
        return ellipse(self, *args)

    monkeypatch.setattr(QPainter, "drawEllipse", record)
    data = start_list(12)
    w = render(qtbot, "pre_race", data)
    page = w.pages["pre_race"]
    assert page.page_count() == 2 and len(dots) == 2
    lasts = [surname(NAMES[b]) for _c, *bibs in TEAMS for b in bibs]
    first_page = [s for s in strings(drawn) if s in lasts]
    assert first_page == lasts[:12]
    px = sizes(drawn, lasts)
    drawn.clear()
    page.advance()
    w.grab()
    assert [s for s in strings(drawn) if s in lasts] == lasts[12:]
    # The pages share one size, so a turn never steps the names.
    assert sizes(drawn, lasts) == px
    page.advance()
    assert page.page == 0


def test_eight_teams_are_one_page_and_the_pager_leaves_them(qtbot, drawn):
    w = render(qtbot, "pre_race", start_list(8))
    page = w.pages["pre_race"]
    assert page.page_count() == 1
    page.advance()
    assert page.page == 0


def test_bibs_only_shows_two_plates_and_no_names(qtbot, drawn, monkeypatch):
    from madtracker.board import theme as t

    plates: list[str] = []
    plate = t.plate
    monkeypatch.setattr(
        t, "plate", lambda p, r, bib, out=False: plates.append(bib) or plate(p, r, bib)
    )
    data = start_list(5)
    render(qtbot, "pre_race", data, label="bibs")
    assert plates == [b for e in data.roster for b in e.bibs]
    words = {w for s in strings(drawn) for w in s.split()}
    assert not words & {w for e in data.roster for n in e.names for w in n.split()}


@pytest.mark.parametrize("label, plated", [("names", False), ("bibs_names", True)])
def test_names_only_drops_the_plates(qtbot, drawn, monkeypatch, label, plated):
    from madtracker.board import theme as t

    plates: list[str] = []
    plate = t.plate
    monkeypatch.setattr(
        t, "plate", lambda p, r, bib, out=False: plates.append(bib) or plate(p, r, bib)
    )
    data = start_list(5)
    render(qtbot, "pre_race", data, label=label)
    assert bool(plates) is plated
    assert {"Delgado", "Mori"} <= set(strings(drawn))


@pytest.mark.parametrize("label", ["names", "bibs_names", "bibs"])
@pytest.mark.parametrize("teams", [1, 5, 8, 12])
def test_nothing_on_a_team_start_list_is_under_the_floor(qtbot, drawn, label, teams):
    from madtracker.board import theme as t

    render(qtbot, "pre_race", start_list(teams), label=label)
    plates = {t.PLATE_TEXT.name()}
    assert min(px for _s, _r, px, color in drawn if color not in plates) >= t.MIN_PX


# The band --------------------------------------------------------------------

ROW = QRectF(20, 20, 800, 100)
RED = formats.TEAM_COLORS["Red"]


def _band(**kwargs) -> QImage:
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    img = QImage(840, 140, QImage.Format.Format_RGB32)
    img.fill(t.BG)
    p = QPainter(img)
    team_rows.paint_band(p, ROW, RED, 1.0, **kwargs)
    p.end()
    return img


def _close(a: QColor, b: QColor, tol: int = 6) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a.getRgb()[:3], b.getRgb()[:3], strict=True))


def test_a_band_is_a_swatch_then_a_fade_that_is_gone_by_sixty_percent(qapp):
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    img = _band()
    y = int(ROW.center().y())
    assert _close(img.pixelColor(int(ROW.left() + team_rows.SWATCH_W / 2), y), QColor(RED))

    # The fade: strong at the left, weaker at a quarter, the bare row past 60%.
    def strength(share: float) -> int:
        c = img.pixelColor(int(ROW.left() + ROW.width() * share), y)
        return abs(c.red() - t.ROW.red())

    assert strength(0.05) > strength(team_rows.FADE_MID_AT) > strength(0.5) > 0
    assert _close(img.pixelColor(int(ROW.left() + ROW.width() * 0.65), y), t.ROW, 2)


def test_a_full_sweep_fills_the_color_to_the_zone_edge(qapp):
    from madtracker.board import theme as t

    zone = ROW.left() + 500
    img = _band(sweep=1.0, zone_right=zone)
    y = int(ROW.center().y())
    for x in (ROW.left() + 60, ROW.left() + 300, zone - 3):
        assert _close(img.pixelColor(int(x), y), QColor(RED)), x
    assert _close(img.pixelColor(int(zone + 3), y), t.ROW, 2)


def test_a_partial_sweep_stops_partway_with_a_light_leading_edge(qapp):
    from madtracker.board import team_rows

    zone = ROW.left() + 700
    img = _band(sweep=0.5, zone_right=zone)
    y = int(ROW.center().y())
    start = ROW.left() + team_rows.SWATCH_W
    lead = start + (zone - start) * 0.5
    solid = img.pixelColor(int(start + 20), y)
    edge = img.pixelColor(int(lead - 3), y)
    assert _close(solid, QColor(RED))
    assert edge.lightness() > solid.lightness() + 10
    assert not _close(img.pixelColor(int(lead + 40), y), QColor(RED), 30)


def _block(color: str, swatch: float = 160.0) -> QImage:
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    img = QImage(840, 140, QImage.Format.Format_RGB32)
    img.fill(t.BG)
    p = QPainter(img)
    team_rows.paint_band(p, ROW, formats.TEAM_COLORS[color], 1.0, slant=t.SLANT, swatch=swatch)
    p.end()
    return img


@pytest.mark.parametrize("color, keyline", [("Black", True), ("Brown", True), ("Red", False)])
def test_a_dark_teams_block_takes_a_light_keyline(qapp, color, keyline):
    """Under 3:1 against the board, a block is outlined light, so Black and
    Brown read as blocks; the line stays inside the row."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    img = _block(color)
    fill = QColor(formats.TEAM_COLORS[color])
    y = int(ROW.top()) + 1
    edge = team_rows.swatch_edge(ROW, 1.0, t.SLANT, 160.0)
    top = [img.pixelColor(x, y).lightness() for x in range(int(ROW.left()) + 4, int(edge))]
    lit = max(top) > max(fill.lightness(), t.ROW.lightness()) + 40
    assert lit is keyline
    # Past the block, the row's top edge is lit only by a keyline.
    run = t.SLANT * ROW.height()
    past = range(int(edge + run / 2) + 4, int(ROW.right()) - 20)
    assert (max(img.pixelColor(x, y).lightness() for x in past) > 120) is keyline
    # Nothing light outside the row.
    assert img.pixelColor(int(ROW.center().x()), int(ROW.top()) - 2) == QColor(t.BG)
    assert team_rows.KEYLINE_CONTRAST == 3.0
    assert (t.contrast(fill, t.BG) < team_rows.KEYLINE_CONTRAST) is keyline


def test_a_dark_teams_keyline_surrounds_its_whole_row(qapp):
    """The tint carries a team to its row's right end, so Black's keyline
    runs around the whole row, not around the block alone."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    img = _block("Black")
    lit = t.ROW.lightness() + 60
    edge = team_rows.swatch_edge(ROW, 1.0, t.SLANT, 160.0)
    mid_x, mid_y = int((edge + ROW.right()) / 2), int(ROW.center().y())
    assert img.pixelColor(mid_x, int(ROW.top()) + 1).lightness() > lit
    assert img.pixelColor(mid_x, int(ROW.bottom()) - 2).lightness() > lit
    assert img.pixelColor(int(ROW.right()) - 2, mid_y).lightness() > lit
    assert img.pixelColor(int(ROW.left()) + 1, mid_y).lightness() > lit
    # Inside the line, the row's tint.
    assert img.pixelColor(mid_x, mid_y).lightness() < lit


def test_a_block_is_a_sixth_of_its_row_across_the_middle(qapp):
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    foot = team_rows.block_foot(ROW)
    middle = team_rows.swatch_edge(ROW, 1.0, t.SLANT, foot) - ROW.left()
    assert middle == pytest.approx(team_rows.BLOCK_SHARE * ROW.width())
    img = _block("Red", foot)
    y = int(ROW.center().y())
    assert _close(img.pixelColor(int(ROW.left() + middle - 4), y), QColor(RED))
    assert not _close(img.pixelColor(int(ROW.left() + middle + 6), y), QColor(RED), 20)


def test_a_teams_color_carries_on_as_an_even_tint_to_its_rows_right_end(qapp):
    """Past the block the row is one tint of the team's color, out to the
    row's rounded end; a rider row's bar still fades and is gone by 60%."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    img = _block("Red")
    y = int(ROW.center().y())
    tint = team_rows.tint_of(QColor(RED))
    edge = team_rows.swatch_edge(ROW, 1.0, t.SLANT, 160.0) + t.SLANT * ROW.height()
    for x in range(int(edge) + 2, int(ROW.right()) - team_rows.ROW_RADIUS, 37):
        assert _close(img.pixelColor(x, y), tint, 2), x
    assert not _close(tint, t.ROW, 20)


@pytest.mark.parametrize("color", list(formats.TEAM_COLORS))
def test_white_type_keeps_seven_to_one_on_every_teams_textured_tint(qapp, color):
    """The tint is as strong as it may be while white keeps WCAG's 7:1 on
    its lightest pixel, where a texture shape lies on it."""
    from madtracker.board import team_rows, texture
    from madtracker.board import theme as t

    tex = texture.make_texture("slant", None)
    img = QImage(840, 140, QImage.Format.Format_RGB32)
    img.fill(t.BG)
    p = QPainter(img)
    hexv = formats.TEAM_COLORS[color]
    team_rows.paint_band(p, ROW, hexv, 1.0, slant=t.SLANT, texture=tex, swatch=160.0)
    p.end()
    edge = team_rows.swatch_edge(ROW, 1.0, t.SLANT, 160.0) + t.SLANT * ROW.height()
    keyline = team_rows.KEYLINE_W + 2
    worst = min(
        t.contrast(t.TEXT, img.pixelColor(x, y))
        for x in range(int(edge) + 2, int(ROW.right()) - team_rows.ROW_RADIUS)
        for y in range(int(ROW.top()) + keyline, int(ROW.bottom()) - keyline)
    )
    assert worst >= team_rows.TINT_TEXT_CONTRAST == 7.0
    alpha = team_rows.tint_alpha(QColor(hexv))
    assert 0 < alpha <= team_rows.TINT_MOST
    # As strong as it may be: a step more would pass under 7:1, or the cap.
    more = team_rows.tint_lightest(QColor(hexv), alpha + team_rows.TINT_STEP)
    assert alpha == team_rows.TINT_MOST or t.contrast(t.TEXT, more) < 7.0


def _corners(path, row: QRectF) -> tuple[list[float], list[float]]:
    """The x of a path's points on ``row``'s top edge and on its bottom edge."""
    points = list(path.toFillPolygon())
    top = sorted({round(q.x(), 3) for q in points if abs(q.y() - row.top()) < 1e-6})
    bottom = sorted({round(q.x(), 3) for q in points if abs(q.y() - row.bottom()) < 1e-6})
    return top, bottom


def test_a_band_has_a_square_left_end_and_a_swatch_slanted_on_its_right(qapp):
    """The row's left end is square, top and bottom, and its right end
    keeps its rounded corners. The swatch is flush with the square end:
    its left edge is vertical, its right edge leans at the slant, and it
    is SWATCH_W wide at its foot, wider toward the top."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    run = t.SLANT * ROW.height()
    shape = team_rows.band_shape(ROW, 1.0)
    top, bottom = _corners(shape, ROW)
    assert top[0] == pytest.approx(ROW.left()) and bottom[0] == pytest.approx(ROW.left())
    # Both left corners are right angles: the left edge runs straight
    # from the top to the bottom, with no point inside a rounding.
    left = [q for q in shape.toFillPolygon() if q.x() < ROW.left() + team_rows.ROW_RADIUS]
    assert {round(q.x(), 3) for q in left} == {ROW.left()}
    r = team_rows.ROW_RADIUS
    assert top[-1] == pytest.approx(ROW.right() - r, abs=0.5)
    assert bottom[-1] == pytest.approx(ROW.right() - r, abs=0.5)
    top, bottom = _corners(team_rows.swatch_shape(ROW, 1.0, t.SLANT), ROW)
    w = team_rows.SWATCH_W
    assert top == pytest.approx([ROW.left(), ROW.left() + w + run])
    assert bottom == pytest.approx([ROW.left(), ROW.left() + w])


def test_a_slanted_sweep_ends_along_the_slant_short_of_the_zone(qapp):
    """The color's left end is the row's square end; its right end leans
    as the swatch's does, its top corner at the zone's edge at a full
    sweep, so the color opens and closes along the slant."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    zone = ROW.left() + 500
    run = t.SLANT * ROW.height()
    top, bottom = _corners(team_rows.fill_shape(ROW, 1.0, 1.0, zone, t.SLANT), ROW)
    assert top == pytest.approx([ROW.left(), zone])
    assert bottom == pytest.approx([ROW.left(), zone - run])
    # Partway, the leading edge leans the same way.
    top, bottom = _corners(team_rows.fill_shape(ROW, 1.0, 0.5, zone, t.SLANT), ROW)
    assert top[-1] - bottom[-1] == pytest.approx(run)
    assert ROW.left() + team_rows.SWATCH_W < bottom[-1] < zone - run


@pytest.mark.parametrize("height", range(400, 2200, 7))
def test_the_color_is_the_part_left_of_its_edge_on_every_row_of_every_board(qapp, height):
    """The solid color always runs from the row's square left end to its
    slanted edge, never the rest of the row: Qt's path intersection
    misreads the edges a part shares with the row, and on some board
    sizes would fill a team's figures instead of its name."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    u = height / 1080
    for n in (2, 3, 5, 8):
        rh = (height - 188 * u - (n - 1) * team_rows.ROW_GAP * u) / max(n, 2)
        for i in range(n):
            row = QRectF(130 * u, 164 * u + i * (rh + team_rows.ROW_GAP * u), 1750 * u, rh)
            zone = row.right() - 420 * u
            for sweep in (0.0, 0.5, 1.0):
                box = team_rows.fill_shape(row, u, sweep, zone, t.SLANT).boundingRect()
                assert box.left() == pytest.approx(row.left(), abs=0.5), (height, n, i, sweep)
                assert box.right() <= zone + 0.5, (height, n, i, sweep)


# The texture -------------------------------------------------------------------


def _diff(a: QImage, b: QImage, x0: float, x1: float, rows: QRectF = ROW) -> list[int]:
    """How far apart two renders are at each pixel of columns ``x0`` to ``x1`` of ``rows``."""
    return [
        sum(
            abs(p - q)
            for p, q in zip(
                a.pixelColor(x, y).getRgb()[:3], b.pixelColor(x, y).getRgb()[:3], strict=True
            )
        )
        for x in range(int(x0), int(x1))
        for y in range(int(rows.top()), int(rows.bottom()))
    ]


def _follows(img: QImage, tex, x0: float, x1: float, color: QColor) -> int:
    """How many pixels of the fill, columns ``x0`` to ``x1``, show ``tex``'s shapes.

    Asserts the shapes are darker than ``color``, the bare fill is
    ``color``, and both fall where the texture's cell, anchored at the
    row's top left, puts them.
    """
    cell = tex.cell(1.0, 1.0)
    dark = 0
    for x in range(int(x0), int(x1)):
        for y in range(int(ROW.top()) + 1, int(ROW.bottom()) - 1):
            a = cell.pixelColor(
                int(x - ROW.left()) % cell.width(), int(y - ROW.top()) % cell.height()
            )
            c = img.pixelColor(x, y)
            if a.alpha() == 0:
                assert _close(c, color, 1), (x, y)
            elif a.alpha() == 255:
                assert c.lightness() < color.lightness(), (x, y)
                dark += 1
    return dark


def test_the_texture_shows_on_the_fade_and_fades_with_it(qapp):
    from madtracker.board import team_rows, texture
    from madtracker.board import theme as t

    plain = _band(slant=t.SLANT)
    tex = texture.make_texture("slant", None)
    img = _band(slant=t.SLANT, texture=tex)
    run = t.SLANT * ROW.height()
    span = tex.cell(1.0, 1.0).width() * 2
    near_x = ROW.left() + team_rows.SWATCH_W + run + 2
    near = _diff(img, plain, near_x, near_x + span)
    half_x = ROW.left() + ROW.width() * 0.5
    half = _diff(img, plain, half_x, half_x + span)
    # Shapes, not a tint: between them the fade is as it was.
    assert max(near) > max(half) > 0 and min(near) == 0
    past = ROW.left() + ROW.width() * team_rows.FADE_END_AT + run / 2 + 1
    assert max(_diff(img, plain, past, ROW.right())) == 0


def test_the_texture_shows_tone_on_tone_on_solid_color(qapp):
    from madtracker.board import team_rows, texture
    from madtracker.board import theme as t

    tex = texture.make_texture("slant", None)
    zone = ROW.left() + 600
    img = _band(sweep=1.0, zone_right=zone, slant=t.SLANT, texture=tex)
    # The swatch, then the color view's fill, short of its slanted end.
    x0 = ROW.left() + 1
    x1 = zone - t.SLANT * ROW.height() - team_rows.SWEEP_EDGE
    assert _follows(img, tex, x0, x1, QColor(RED)) > 200


def test_the_texture_stays_fixed_while_the_color_sweeps(qapp):
    from madtracker.board import team_rows, texture
    from madtracker.board import theme as t

    tex = texture.make_texture("slant", None)
    zone = ROW.left() + 700
    part = _band(sweep=0.5, zone_right=zone, slant=t.SLANT, texture=tex)
    more = _band(sweep=0.9, zone_right=zone, slant=t.SLANT, texture=tex)
    start = ROW.left() + team_rows.SWATCH_W
    lead = start + (zone - start) * 0.5
    x1 = lead - t.SLANT * ROW.height() - team_rows.SWEEP_EDGE
    # Covered at both sweeps: the same shapes at the same places.
    assert _follows(part, tex, start, x1, QColor(RED)) > 100
    assert max(_diff(part, more, start, x1)) == 0


@pytest.mark.usefixtures("rotating")
def test_a_venue_shape_replaces_the_builtin_stroke(qtbot):
    from madtracker.board import texture
    from madtracker.board import theme as t
    from ui.test_texture import CHEVRON

    w = render(qtbot, "madison", standings(5))
    clocked(w, color_view_ms())
    builtin = w.grab().toImage()
    w.set_texture("venue", texture.first_shape_svg(CHEVRON))
    page = w.pages["madison"]
    assert not page.texture.builtin
    venue = w.grab().toImage()
    assert builtin != venue
    zone = 400
    img = _band(sweep=1.0, zone_right=ROW.left() + zone, slant=t.SLANT, texture=page.texture)
    assert _follows(img, page.texture, ROW.left() + 1, ROW.left() + zone / 2, QColor(RED)) > 200


@pytest.mark.usefixtures("rotating")
@pytest.mark.parametrize("view", ["names", "color"])
def test_the_texture_runs_under_the_figures_with_the_tint(qtbot, view):
    """The place reads on the bare board; the laps, penalty, and total
    stand on the team's textured tint, as the riders do."""
    from PySide6.QtCore import QPoint

    data = standings(5)
    data.rows[0].penalty = -2
    w = render(qtbot, "madison", data)
    clocked(w, color_view_ms() if view == "color" else 0)
    page = w.pages["madison"]
    on = w.grab().toImage()
    page.texture = None
    off = w.grab().toImage()
    lay = page._layout[1]
    at = page.mapTo(w, QPoint(0, 0))
    rows = QRectF(0, at.y() + lay.rows_top, w.width(), 5 * (lay.rh + lay.gap))
    assert max(_diff(on, off, 0, at.x() + lay.row_x, rows)) == 0
    assert max(_diff(on, off, at.x() + lay.zone_r + 1, w.width(), rows)) > 0
    assert max(_diff(on, off, at.x() + lay.row_x, at.x() + lay.zone_r, rows)) > 0


def _tint_beside_total(w, page: str, row: QRectF) -> QColor:
    """The pixel just left of the total's column, near the top of ``row`` (page coordinates)."""
    from PySide6.QtCore import QPoint

    at = w.pages[page].mapTo(w, QPoint(0, 0))
    lay = w.pages["madison"]._layout[1]
    img = w.grab().toImage()
    return img.pixelColor(
        int(at.x() + lay.total_r - lay.total_col) - 3, int(at.y() + row.top()) + 8
    )


@pytest.mark.parametrize("color", ["Red", "Blue", "Yellow", "White"])
def test_the_total_stands_on_the_teams_tint(qtbot, monkeypatch, color):
    """The team's color runs under its total, so the eye goes from the
    block to the score on one color."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    data = standings(8)
    k = next(i for i, r in enumerate(data.rows) if r.entry.team == color)
    w = render(qtbot, "madison", data)
    w.pages["madison"].texture = None
    bands.clear()
    w.grab()
    tint = team_rows.tint_of(QColor(formats.TEAM_COLORS[color]))
    beside = _tint_beside_total(w, "madison", bands[k][0])
    assert _close(beside, tint, 2)
    assert not _close(beside, t.ROW, 10)


def test_a_start_list_row_carries_the_tint_its_table_row_does(qtbot, monkeypatch):
    """The row keeps its look when the start list turns into the table."""
    from PySide6.QtCore import QPoint

    from madtracker.board import team_rows

    bands = record_bands(monkeypatch)
    data = standings(5)
    table = render(qtbot, "madison", data)
    table.pages["madison"].texture = None
    bands.clear()
    table.grab()
    rows = [r for r, *_ in bands]
    roster = [r.entry for r in data.rows]
    start = render(qtbot, "pre_race", P.PreRace(header=HEADER, roster=roster))
    start.pages["pre_race"].texture = None
    bands.clear()
    start.grab()
    starts = [r for r, *_ in bands]
    at = start.pages["pre_race"].mapTo(start, QPoint(0, 0))
    lay = table.pages["madison"]._layout[1]
    shown = start.grab().toImage()
    for k, e in enumerate(roster):
        tint = team_rows.tint_of(QColor(e.color))
        a = _tint_beside_total(table, "madison", rows[k])
        # The start list has no total: the same spot, as far in from the row's right end.
        inset = rows[k].right() - (lay.total_r - lay.total_col) + 3
        b = shown.pixelColor(
            int(at.x() + starts[k].right() - inset), int(at.y() + starts[k].top()) + 8
        )
        assert _close(a, tint, 2) and _close(b, tint, 2), e.team


@pytest.mark.usefixtures("rotating")
def test_texture_layers_are_built_once_per_row_size_and_color(qtbot, monkeypatch):
    from madtracker.board import pages, rotation, team_rows

    # The shared default keeps layers earlier tests built; a fresh one counts them.
    monkeypatch.setattr(pages, "_default_texture", None)
    built: list[tuple] = []
    build = team_rows._build_fade_layer

    def record(texture, w, h, color, *args):
        built.append((round(w, 3), round(h, 3), QColor(color).name()))
        return build(texture, w, h, color, *args)

    monkeypatch.setattr(team_rows, "_build_fade_layer", record)
    w = render(qtbot, "madison", standings(5))
    clock = clocked(w)
    step = rotation.cycle_ms(5) / 30
    for _ in range(30):
        clock.advance(step)
        w.grab()
    assert built and len(built) == len(set(built)) <= 5


# The standings table -----------------------------------------------------------

# The design's example: color word, laps, total, in place order.
TABLE = [("Red", 1, 28), ("Blue", 0, 17), ("Orange", 0, 11), ("Yellow", 0, 6), ("Black", -1, -14)]


def standings(teams: int = 5, status: str = "After Sprint 2 of 4") -> P.Standings:
    bibs = {c: (a, b) for c, a, b in TEAMS}
    first = [c for c, *_ in TABLE]
    order = first + [c for c, *_ in TEAMS if c not in first]
    figures = {c: (laps, total) for c, laps, total in TABLE}
    rows = []
    for i, color in enumerate(order[:teams]):
        laps, total = figures.get(color, (0, 5 - i))
        entry = team(color, *bibs[color])
        rows.append(P.StandingRow(rank=i + 1, entry=entry, sprints=[], laps=laps, total=total))
    header = P.Header("2 Mile Madison", "Group A", status)
    return P.Standings(header=header, sprint_count=4, rows=rows, current_sprint=2)


def surnames(data: P.Standings) -> list[str]:
    return [surname(n) for r in data.rows for n in r.entry.names]


def clocked(w, at: float = 0.0):
    """Give the board a clock ``at`` ms into the rotation."""
    from madtracker.board.motion import ManualClock

    clock = ManualClock(0.0)
    w.set_clock(clock)
    clock.advance(at)
    return clock


def color_view_ms(rows: int = 5) -> float:
    from madtracker.board import rotation

    return rotation.NAMES_MS + rotation.change_ms(rows) + 10


def record_bands(monkeypatch, slants: list[float] | None = None):
    """Every team row the page paints: its rect, sweep and color zone's right edge.

    ``slants``, when given, collects each row's slant.
    """
    from madtracker.board import team_rows

    bands: list[tuple[QRectF, float, float | None]] = []
    band = team_rows.paint_band

    def record(p, row, color, u, sweep=0.0, zone_right=None, slant=0.0, **kwargs):
        bands.append((QRectF(row), sweep, zone_right))
        if slants is not None:
            slants.append(slant)
        return band(p, row, color, u, sweep, zone_right, slant, **kwargs)

    monkeypatch.setattr(team_rows, "paint_band", record)
    return bands


def test_the_madison_table_names_each_team_on_its_block_beside_its_surnames(qtbot, drawn):
    """The block carries the team's name, or its color word, in the ink the
    color needs; the riders show by surname, never their first names."""
    from PySide6.QtGui import QColor

    from madtracker.board import theme as t

    data = standings(5)
    data.rows[1].entry.team = "Stars and Stripes"
    render(qtbot, "madison", data)
    s = strings(drawn)
    assert {"Okafor", "Haddad", "Delgado", "Mori"} <= set(s)
    assert "TEAM" not in s and "SPRINT PTS" not in s
    assert {"Stars", "Stripes", "Red", "Orange", "Yellow", "Black"} <= block_words(drawn)
    assert "Blue" not in s
    inks = {s: c for s, _r, _px, c in drawn}
    assert inks["Yellow"] == t.team_ink(QColor(formats.TEAM_COLORS["Yellow"])).name()
    assert inks["Black"] == t.team_ink(QColor(formats.TEAM_COLORS["Black"])).name()
    firsts = {n.partition(" ")[0] for r in data.rows for n in r.entry.names}
    assert not set(s) & firsts


@pytest.mark.parametrize(
    "teams, row_px, total, surname_px",
    [(1, 446, 190, 72), (2, 439, 190, 69), (5, 167, 140, 62), (8, 99, 83, 44)],
)
def test_madison_table_sizes_at_1080(qtbot, drawn, monkeypatch, teams, row_px, total, surname_px):
    """Design section 10, with Bibs and Names: 8 teams give rows of 99 px,
    totals of 83 px, and surnames of 44 px; 5 teams 167, 140 and 62; 2
    teams 439, 190 and 69; a lone team 446, 190 and 72. The rows start at
    the page's top, the place is 0.85 of the total, and the laps are
    under it."""
    from madtracker.board import pages, team_rows

    bands = record_bands(monkeypatch)
    data = standings(teams)
    for i, r in enumerate(data.rows):
        # Totals no place can be mistaken for.
        r.total = 90 - i
    w = render(qtbot, "madison", data)
    rows = [r for r, *_ in bands]
    assert {round(r.height()) for r in rows} == {row_px}
    assert rows[0].top() == pytest.approx(w.pages["madison"].margin_rect().top())
    for a, b in zip(rows, rows[1:], strict=False):
        assert b.top() - a.bottom() == pytest.approx(team_rows.ROW_GAP)
    assert sizes(drawn, [P.total_text(r.total) for r in data.rows]) == {total}
    # The surnames are fitted to their names' measured widths, and a
    # platform's text shaping may measure a name a fraction wider.
    [surname] = sizes(drawn, surnames(data))
    assert surname == pytest.approx(surname_px, abs=1)
    [place] = sizes(drawn, ["1", "2", "3", "4", "5"])
    # A decided field's ordinals hold the place to its share of the page.
    assert place <= total * pages.TEAM_PLACE_SCALE + 1
    if teams > 5:
        assert place == pytest.approx(total * pages.TEAM_PLACE_SCALE, abs=1)
    [laps] = sizes(drawn, ["+1L", "−1L"])
    assert laps < total


def table_sizes(qtbot, drawn, data: P.Standings) -> tuple[int, int]:
    """The total's and the surnames' pixel sizes on a 1080p board showing ``data``."""
    drawn.clear()
    render(qtbot, "madison", data)
    totals = [P.total_text(r.total) for r in data.rows if not r.status]
    [total] = sizes(drawn, totals)
    [surname_px] = sizes(drawn, surnames(data))
    return total, surname_px


@pytest.mark.parametrize("teams", [1, 2])
def test_a_small_table_never_sets_its_totals_or_surnames_smaller_than_five_teams(
    qtbot, drawn, teams
):
    """Fewer rows get larger type: the totals and the surnames give way to
    each other in a tall row, but never below the five-team table's, and
    the usual surnames stand whole."""
    five = table_sizes(qtbot, drawn, standings(5))
    data = standings(teams)
    total, surname_px = table_sizes(qtbot, drawn, data)
    assert total >= five[0] and surname_px >= five[1]
    assert set(surnames(data)) <= set(strings(drawn))
    # LAPS stops at its cap, under the total.
    [laps] = sizes(drawn, ["+1L"])
    assert laps <= 96 and laps < total


def test_a_long_surname_shrinks_alone_and_leaves_the_totals(qtbot, drawn):
    """The total is sized from the row and its column alone, so a long
    surname costs no total its size; it shrinks alone, never under the
    floor, and the other surnames keep theirs."""
    from madtracker.board import theme as t

    def table(teams: int) -> P.Standings:
        # Totals no place can be mistaken for.
        d = standings(teams)
        for i, r in enumerate(d.rows):
            r.total = 90 - i
        return d

    for teams in (2, 8):
        short = table(teams)
        total, surname_px = table_sizes(qtbot, drawn, short)
        data = table(teams)
        data.rows[0].entry.names = ["Ada Featherstonehaugh-Rochester", NAMES["36"]]
        drawn.clear()
        render(qtbot, "madison", data)
        assert sizes(drawn, [P.total_text(r.total) for r in data.rows]) == {total}
        assert sizes(drawn, surnames(short)[2:]) == {surname_px}
        [(s, px)] = [(s, px) for s, _r, px, _c in drawn if s.startswith("Featherstone")]
        assert round(t.MIN_PX) <= px < surname_px


def test_a_surname_two_riders_share_takes_each_riders_initial(qtbot, drawn):
    """Two Lees in the field read "A. Lee" and "T. Lee", measured as drawn;
    a lone Lee, or a rider with one name, stands alone."""
    from madtracker.board import pages

    data = standings(5)
    data.rows[0].entry.names = ["Ann Lee", NAMES["36"]]
    data.rows[0].entry.surnames = ["Lee", "Haddad"]
    data.rows[2].entry.names = ["Tess Lee", "Cher"]
    data.rows[2].entry.surnames = ["Lee", "Cher"]
    w = render(qtbot, "madison", data)
    s = set(strings(drawn))
    assert {"A. Lee", "T. Lee", "Cher", "Haddad"} <= s and "Lee" not in s
    measured = [x for k in w.pages["madison"]._layout[1].riders.values() for x, _f in k]
    assert {"A. Lee", "T. Lee"} <= set(measured) and "Lee" not in measured
    drawn.clear()
    data.rows[2].entry.names = ["Tess Brook", "Cher"]
    data.rows[2].entry.surnames = ["Brook", "Cher"]
    render(qtbot, "madison", data)
    assert "Lee" in strings(drawn) and "A. Lee" not in strings(drawn)
    assert pages.LONG_SURNAME == 12


@pytest.mark.parametrize("teams", [5, 8])
def test_a_quiet_rule_stands_between_a_rows_two_riders(qtbot, monkeypatch, teams):
    """Side by side, a dim rule between the halves keeps two surnames from
    reading as one name; stacked, the lines keep them apart."""
    from madtracker.board import team_rows

    rules: list[float] = []
    rule = team_rows.paint_rider_rule

    def record(p, row, x, u):
        rules.append(x)
        return rule(p, row, x, u)

    monkeypatch.setattr(team_rows, "paint_rider_rule", record)
    w = render(qtbot, "madison", standings(teams))
    lay = w.pages["madison"]._layout[1]
    assert lay.stacked is (teams == 5)
    assert len(rules) == (0 if lay.stacked else teams)
    rules.clear()
    render(qtbot, "pre_race", start_list(teams))
    assert len(rules) == teams


LONG_TEAM = "Corktown and Woodbridge Wheelmen"


def race_states(teams: int) -> list[P.Standings]:
    """One table as a race goes on: no lap, a first lap, a first penalty, the stamp."""

    def data(laps=0, penalty=0, status="After Sprint 2 of 4"):
        d = standings(teams, status=status)
        for r in d.rows:
            r.laps = 0
        d.rows[0].laps, d.rows[-1].penalty = laps, penalty
        d.rows[0].entry.team = LONG_TEAM
        return d

    return [data(), data(laps=1), data(laps=1, penalty=-20), data(1, -20, "Final")]


@pytest.mark.parametrize("teams", [1, 2, 5])
def test_the_first_lap_penalty_and_stamp_never_step_the_table_down(qtbot, drawn, teams):
    """The sizes are decided as though a lap, a penalty, and ordinal places
    stood, so none of them steps the totals or the surnames down."""
    seen = [table_sizes(qtbot, drawn, d) for d in race_states(teams)]
    assert all(s == seen[0] for s in seen)


def team_table_look(qtbot, s, size) -> tuple:
    """What the feed's table for ``s`` is sized at on a ``size`` board:
    the row height, the total's and the surnames' pixel sizes, the
    stacked riders, and the rows a page is sized for."""
    from madtracker.control import board_feed as bf

    layout, payload = bf.board_for(s.view())
    assert layout == "madison"
    w = render(qtbot, layout, payload, size=size)
    page = w.pages["madison"]
    _key, lay = page._layout
    look = (round(lay.rh), lay.total_f.pixelSize(), lay.surname_f.pixelSize(), lay.stacked)
    return look, page.paging(payload)[2]


SIZES = [(1920, 1080), (1024, 768)]


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("teams, out", [(9, 1), (10, 2), (11, 3), (12, 4), (8, 1)])
def test_a_team_leaving_or_coming_back_never_resizes_the_table(qtbot, tmp_path, size, teams, out):
    """The running table is sized for the field that started, so a team
    leaving (Did Not Finish, Disqualify, Withdrawn) or the Undo of it
    never steps the rows, the totals, or the surnames up or down, even
    where the rows left would fit on fewer pages."""
    store, s, ids = live_field(tmp_path, teams, teams=True)
    try:
        for t in ids[:4]:
            assert s.click(t).ok
        assert s.record_sprint().ok
        start = team_table_look(qtbot, s, size)
        kinds = ["dnf", "dq", "withdrawn"]
        for i, t in enumerate(ids[-out:]):
            assert s.act(t, kinds[i % 3]).ok
            assert team_table_look(qtbot, s, size) == start, kinds[i % 3]
        for _ in range(out):
            assert s.undo().ok
            assert team_table_look(qtbot, s, size) == start
        for kind in kinds:
            assert s.act(ids[-1], kind).ok
            assert team_table_look(qtbot, s, size) == start, kind
            assert s.undo().ok
            assert team_table_look(qtbot, s, size) == start, kind
    finally:
        store.close()


def test_nine_teams_with_one_out_show_two_pages_of_four(qtbot, tmp_path):
    """The rows left share the pages at the sizes nine teams have; a page
    that would be empty is not shown."""
    from madtracker.control import board_feed as bf

    store, s, ids = live_field(tmp_path, 9, teams=True)
    try:
        for t in ids[:4]:
            assert s.click(t).ok
        assert s.record_sprint().ok
        assert s.act(ids[-1], "dnf").ok
        w = render(qtbot, *bf.board_for(s.view()))
        page = w.pages["madison"]
        assert page.paging(page.data)[:3] == (2, 4, 5)
        for t in ids[4:8]:
            assert s.act(t, "dq").ok
        w = render(qtbot, *bf.board_for(s.view()))
        page = w.pages["madison"]
        assert page.paging(page.data)[:3] == (1, 4, 5)
    finally:
        store.close()


def test_a_team_out_keeps_the_sizes_once_the_race_is_decided(qtbot, tmp_path):
    """The decided table is sized for the same field the running one was,
    so the result never steps the table up or down."""
    store, s, ids = live_field(tmp_path, 9, teams=True, sprints=2)
    try:
        for t in ids[:4]:
            assert s.click(t).ok
        assert s.record_sprint().ok
        assert s.act(ids[-1], "dnf").ok
        assert s.act(ids[-2], "withdrawn").ok
        running = team_table_look(qtbot, s, SIZES[0])
        for t in ids[:-2]:
            assert s.click(t).ok
        if s.state != "provisional":
            assert s.record_sprint().ok
        assert s.state == "provisional"
        assert team_table_look(qtbot, s, SIZES[0]) == running
    finally:
        store.close()


HEADINGS = {"#", "LAPS", "PENALTY", "TOTAL"}


@pytest.mark.usefixtures("rotating")
def test_the_table_draws_no_column_headings(qtbot, drawn):
    """No heading row: the place, the colors, and the figures' order say
    which column is which, so the rows take the page from its top. Not
    while a lap and a penalty stand, not once decided, not in the color view."""
    for data in race_states(5):
        drawn.clear()
        w = render(qtbot, "madison", data)
        assert not HEADINGS & set(strings(drawn)), data.header.status
    assert {"+1L", "−20", "1st"} <= set(strings(drawn))
    clocked(w, color_view_ms())
    drawn.clear()
    w.grab()
    assert LONG_TEAM in strings(drawn) and not HEADINGS & set(strings(drawn))


@pytest.mark.usefixtures("rotating")
@pytest.mark.parametrize("teams", [1, 2, 5])
def test_the_color_name_and_bib_plates_hold_their_size_through_a_race(
    qtbot, drawn, monkeypatch, teams
):
    """The color view's team name and the Bibs Only plates are sized for the
    room a penalty and ordinal places would leave, as the surnames are, so
    a long team name never steps down as the race goes on."""
    from madtracker.board import theme as t

    heights: list[float] = []
    plate = t.plate

    def record(p, r, bib, out=False):
        heights.append(round(r.height(), 3))
        return plate(p, r, bib, out)

    monkeypatch.setattr(t, "plate", record)

    def looks(data: P.Standings) -> tuple[int, set[float]]:
        w = render(qtbot, "madison", data)
        clocked(w, color_view_ms(teams))
        drawn.clear()
        w.grab()
        [label] = {px for s, _r, px, _c in drawn if s == LONG_TEAM}
        heights.clear()
        render(qtbot, "madison", data, label="bibs")
        return label, set(heights)

    seen = [looks(d) for d in race_states(teams)]
    assert all(s == seen[0] for s in seen) and len(seen[0][1]) == 1


def test_the_wake_timer_is_precise(qtbot):
    """A coarse timer may fire a few percent of its 10 s late, and the
    change's first frame would land partway through it."""
    from PySide6.QtCore import Qt

    w = render(qtbot, "madison", standings(5))
    assert w.pages["madison"]._wake.timerType() == Qt.TimerType.PreciseTimer


def test_the_table_puts_place_names_and_figures_in_their_columns(qtbot, drawn, monkeypatch):
    """The leader's place in the accent; the laps in the gain or loss color
    and the total in white on the dark row, each column right-aligned to
    one edge."""
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    w = render(qtbot, "madison", standings(5))
    at = {s: (r, c) for s, r, _px, c in drawn}
    assert at["1"][1] == t.ACCENT.name() and at["2"][1] == t.TEXT.name()
    assert at["+1L"][1] == t.GAIN.name() and at["−1L"][1] == t.LOSS.name()
    assert at["28"][1] == at["−14"][1] == t.TEXT.name()
    assert at["28"][0].right() == pytest.approx(at["−14"][0].right())
    assert at["+1L"][0].right() == pytest.approx(at["−1L"][0].right())
    assert at["+1L"][0].right() < at["28"][0].right()
    # The place left of the row, the names on it, the figures at its right end.
    row = bands[0][0]
    assert row.right() == pytest.approx(w.pages["madison"].margin_rect().right())
    assert at["1"][0].right() <= row.left()
    okafor, haddad = at["Okafor"][0], at["Haddad"][0]
    laps_ink = at["+1L"][0].right() - t.text_width(
        "+1L", t.font(sizes(drawn, ["+1L"]).pop(), t.BOLD, tabular=True)
    )
    # Five teams' rows are tall enough to stack a team's riders: the
    # first above the row's middle, the second below it, in one column.
    assert row.left() < okafor.left() == pytest.approx(haddad.left())
    assert max(okafor.right(), haddad.right()) < laps_ink
    assert okafor.center().y() < row.center().y() < haddad.center().y()


@pytest.mark.parametrize("teams", [2, 3, 5])
def test_the_places_keep_their_size_when_the_race_is_decided(qtbot, drawn, teams):
    """The places are set at the size their ordinals take, so "1" turning
    to "1st" never steps the place down."""

    def place_sizes(status: str, words) -> set[int]:
        data = standings(teams, status=status)
        # Totals no place can be mistaken for, and surnames short enough
        # that the figures keep their full size, where the ordinals'
        # column reaches its share of the page.
        short = ["Arlo Vesk", "Bexa Rendt"]
        rows = [
            replace(r, entry=replace(r.entry, names=short), laps=0, total=30 - 6 * i)
            for i, r in enumerate(data.rows)
        ]
        drawn.clear()
        render(qtbot, "madison", replace(data, rows=rows))
        return sizes(drawn, [words(r.rank) for r in rows])

    [before] = place_sizes("After Sprint 2 of 4", str)
    [after] = place_sizes("Provisional", P.ordinal)
    assert before == after


@pytest.mark.usefixtures("rotating")
def test_the_color_view_shows_the_team_name_in_its_ink(qtbot, drawn, monkeypatch):
    from PySide6.QtGui import QColor

    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    data = standings(5)
    data.rows[1].entry.team = "Stars and Stripes"
    w = render(qtbot, "madison", data)
    clocked(w, color_view_ms())
    drawn.clear()
    bands.clear()
    w.grab()
    colors = {s: c for s, _r, _px, c in drawn}
    assert colors["Red"] == t.team_ink(QColor(formats.TEAM_COLORS["Red"])).name()
    assert colors["Yellow"] == t.team_ink(QColor(formats.TEAM_COLORS["Yellow"])).name()
    assert "Stars and Stripes" in colors and "Blue" not in colors
    assert not set(colors) & set(surnames(data))
    # The color fills the name area solid, short of the LAPS column.
    laps = next(r for s, r, *_ in drawn if s == "+1L")
    assert {sweep for _r, sweep, _z in bands} == {1.0}
    assert all(z < laps.left() for _r, _s, z in bands)
    # The name is centered on the area, across the row's middle.
    row, _sweep, zone = bands[0]
    red = next(r for s, r, *_ in drawn if s == "Red")
    middle = zone - t.SLANT * row.height() / 2
    assert red.center().x() == pytest.approx((row.left() + middle) / 2, abs=1)
    assert red.center().y() == pytest.approx(row.center().y(), abs=1)


def surname_clearance(drawn, bands, data, u: float) -> float:
    """The least air between a row's slanted swatch and its surnames' capitals."""
    from PySide6.QtGui import QFontMetricsF

    from madtracker.board import team_rows
    from madtracker.board import theme as t

    at = {s: (r, px) for s, r, px, _c in drawn}
    least = float("inf")
    for (row, _sweep, _zone), r in zip(bands, data.rows, strict=True):
        for name in r.entry.names:
            rect, px = at[surname(name)]
            fm = QFontMetricsF(t.font(px, t.HEAVY))
            top = rect.center().y() + (fm.ascent() - fm.descent()) / 2 - fm.capHeight()
            # The swatch's right edge at the top of the capitals, where it is nearest.
            edge = row.left() + team_rows.SWATCH_W * u + t.SLANT * (row.bottom() - top)
            least = min(least, rect.left() - edge)
    return least


@pytest.mark.parametrize("teams", [1, 2, 5, 8])
def test_the_surnames_stand_clear_of_the_slanted_swatch(qtbot, drawn, monkeypatch, teams):
    """However tall the row, and so however far the swatch leans, the
    surnames' capitals keep SLANT_AIR from it, as a race goes on too."""
    from madtracker.board import team_rows

    slants: list[float] = []
    bands = record_bands(monkeypatch, slants)
    for data in race_states(teams):
        bands.clear()
        drawn.clear()
        w = render(qtbot, "madison", data)
        u = w.pages["madison"].u
        assert surname_clearance(drawn, bands, data, u) >= team_rows.SLANT_AIR * u - 0.01
    from madtracker.board import theme as t

    assert set(slants) == {t.SLANT}


@pytest.mark.usefixtures("rotating")
@pytest.mark.parametrize("teams", [1, 2, 5, 8])
def test_the_team_name_stands_inside_the_slanted_color(qtbot, drawn, monkeypatch, teams):
    """The color view's name, as wide as its room, keeps clear of the
    color's square left end and of its slanted right end at the bottom of
    its line."""
    from PySide6.QtGui import QFontMetricsF

    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    data = race_states(teams)[-1]
    w = render(qtbot, "madison", data)
    clocked(w, color_view_ms(teams))
    bands.clear()
    drawn.clear()
    w.grab()
    row, sweep, zone = bands[0]
    assert sweep == 1.0
    rect, px = next((r, px) for s, r, px, _c in drawn if s == LONG_TEAM)
    h = QFontMetricsF(t.font(px, t.HEAVY)).height()
    bottom = rect.center().y() + h / 2
    # The color's right end where it meets the line's bottom: the nearest it comes.
    right = zone - t.SLANT * (bottom - row.top())
    assert row.left() < rect.left() and rect.right() < right


def test_the_chip_and_the_rows_share_one_slant(qtbot, drawn, monkeypatch):
    """The chip is sheared and the rows are cut by the one slant, leaning
    the same way: a different slant moves both."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QTransform

    from madtracker.board import theme as t

    monkeypatch.setattr(t, "SLANT", 0.3)
    shears: list[tuple[float, float]] = []
    shear = QPainter.shear

    def record(self, sh, sv):
        shears.append((sh, sv))
        return shear(self, sh, sv)

    monkeypatch.setattr(QPainter, "shear", record)
    slants: list[float] = []
    record_bands(monkeypatch, slants)
    prev = standings(5)
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", scored(prev, {"Red": 5}))
    frame(w, clock, drawn, 100)
    assert set(slants) == {0.3} and set(shears) == {(-0.3, 0)}
    # The chip's sides lean as the row's left end does: the top right of the bottom.
    tilt = QTransform().shear(*shears[0])
    top, bottom = tilt.map(QPointF(0, 0)), tilt.map(QPointF(0, 1))
    assert top.x() - bottom.x() == pytest.approx(0.3)


def test_the_start_list_rows_take_the_tables_slant(qtbot, monkeypatch):
    """The start list's swatch is the table's, so the turn from one to
    the other crossfades like for like."""
    from madtracker.board import theme as t

    slants: list[float] = []
    record_bands(monkeypatch, slants)
    render(qtbot, "pre_race", start_list(5))
    assert set(slants) == {t.SLANT}


def swatch_air(row: QRectF, x: float, top: float, u: float) -> float:
    """The air between the swatch's slanted right edge and ``x``, at the height ``top``."""
    from madtracker.board import team_rows
    from madtracker.board import theme as t

    return x - (row.left() + team_rows.SWATCH_W * u + t.SLANT * (row.bottom() - top))


def record_plates(monkeypatch) -> list[QRectF]:
    from madtracker.board import theme as t

    plates: list[QRectF] = []
    plate = t.plate

    def record(p, r, bib, out=False):
        plates.append(QRectF(r))
        return plate(p, r, bib, out)

    monkeypatch.setattr(t, "plate", record)
    return plates


def first_plate_air(bands, plates, u: float) -> float:
    """The least air between a row's swatch and the plate nearest it."""
    least = float("inf")
    for row, *_ in bands:
        mine = [pl for pl in plates if row.contains(pl.center())]
        if mine:
            near = min(mine, key=lambda pl: pl.left())
            least = min(least, swatch_air(row, near.left(), near.top(), u))
    return least


@pytest.mark.parametrize("label", ["names", "bibs_names", "bibs"])
@pytest.mark.parametrize("teams", [1, 2, 5, 8])
def test_the_start_list_names_and_plates_stand_clear_of_the_swatch(
    qtbot, drawn, monkeypatch, teams, label
):
    """However tall the row, and so however far the swatch's top leans,
    the first rider's plate and the capitals of the stacked name keep
    SLANT_AIR from its slanted right edge."""
    from PySide6.QtGui import QFontMetricsF

    from madtracker.board import team_rows
    from madtracker.board import theme as t

    bands = record_bands(monkeypatch)
    plates = record_plates(monkeypatch)
    data = start_list(teams)
    if teams > 1:
        # A rider with no bib is named with Bibs Only, so the stacked name
        # stands where the plate would.
        data.roster[-1].bibs = ["", data.roster[-1].bibs[1]]
    w = render(qtbot, "pre_race", data, label=label)
    u = w.pages["pre_race"].u
    air = team_rows.SLANT_AIR * u - 0.01
    if label != "names":
        assert plates and first_plate_air(bands, plates, u) >= air
    at = {s: (r, px) for s, r, px, _c in drawn}
    for (row, *_), e in zip(bands, data.roster, strict=True):
        if label == "bibs" and e.bibs[0]:
            continue
        first, last = e.names[0].split(" ", 1)
        for word, weight in ((first, t.SEMI), (last, t.HEAVY)):
            rect, px = at[word]
            fm = QFontMetricsF(t.font(px, weight))
            top = rect.y() + fm.ascent() - fm.capHeight()
            assert swatch_air(row, rect.left(), top, u) >= air, (word, teams, label)


@pytest.mark.parametrize("teams", [1, 2, 5, 8])
def test_the_tables_bib_plates_stand_clear_of_the_swatch(qtbot, monkeypatch, teams):
    """With Bibs Only the plates stand where the surnames would, and keep
    SLANT_AIR from the swatch's slanted edge at their largest, as a race
    goes on too."""
    from madtracker.board import team_rows

    bands = record_bands(monkeypatch)
    plates = record_plates(monkeypatch)
    for data in race_states(teams):
        bands.clear()
        plates.clear()
        w = render(qtbot, "madison", data, label="bibs")
        u = w.pages["madison"].u
        assert first_plate_air(bands, plates, u) >= team_rows.SLANT_AIR * u - 0.01


@pytest.mark.usefixtures("rotating")
def test_a_long_team_name_shrinks_to_the_floor_then_is_cut(qtbot, drawn):
    from madtracker.board import theme as t

    data = standings(8)
    longest = "The Grand Corktown and Woodbridge Racing"
    data.rows[0].entry.team = longest
    data.rows[2].entry.team = "Stars and Stripes"
    w = render(qtbot, "madison", data, size=(900, 768))
    clocked(w, color_view_ms(8))
    drawn.clear()
    w.grab()
    u = w.pages["madison"].u
    px = {s: (r, px) for s, r, px, _c in drawn}
    rect, size = px[longest]
    assert size == round(t.MIN_PX * u)
    assert t.elide(longest, rect.width(), t.font(size, t.HEAVY)).endswith("…")
    rect, size = px["Stars and Stripes"]
    assert size >= round(t.MIN_PX * u)
    assert t.text_width("Stars and Stripes", t.font(size, t.HEAVY)) <= rect.width()


@pytest.mark.usefixtures("rotating")
def test_totals_and_laps_hold_still_across_the_rotation(qtbot, drawn):
    from madtracker.board import rotation

    w = render(qtbot, "madison", standings(5))
    clock = clocked(w)
    frames = []
    for at in (0, rotation.NAMES_MS + 200, color_view_ms() - 10, color_view_ms()):
        clock.advance(at - clock.now())
        drawn.clear()
        w.grab()
        held = ("28", "+1L", "1", "−14")
        frames.append({s: (QRectF(r), px) for s, r, px, _c in drawn if s in held})
    assert all(f == frames[0] for f in frames) and len(frames[0]) == 4


@pytest.mark.usefixtures("rotating")
def test_a_change_moves_down_the_table_a_row_at_a_time(qtbot, drawn, monkeypatch):
    """Partway through the change each row is a little behind the one above."""
    from madtracker.board import rotation

    bands = record_bands(monkeypatch)
    w = render(qtbot, "madison", standings(5))
    clocked(w, rotation.NAMES_MS + 330)
    bands.clear()
    w.grab()
    sweeps = [s for _r, s, _z in bands]
    assert len(sweeps) == 5
    assert all(a > b for a, b in zip(sweeps, sweeps[1:], strict=False))
    assert 0 < sweeps[-1] and sweeps[0] < 1


@pytest.mark.usefixtures("rotating")
def test_twelve_teams_turn_a_page_after_each_names_and_color_cycle(qtbot, drawn):
    from madtracker.board import rotation

    data = standings(12)
    w = render(qtbot, "madison", data)
    clock = clocked(w)
    names = surnames(data)

    def shown() -> list[str]:
        drawn.clear()
        w.grab()
        return [s for s in strings(drawn) if s in names]

    assert shown() == names[:12]
    # The canvas's page clock leaves a rotating table to its rotation.
    w._turn_page()
    assert shown() == names[:12]
    clock.advance(rotation.cycle_ms(6))
    assert shown() == names[12:]
    clock.advance(rotation.cycle_ms(6))
    assert shown() == names[:12]


def test_the_shipped_table_rests_on_its_names_and_never_rotates(qtbot, drawn, monkeypatch):
    """Each row's block carries the team at every moment, so a clocked
    table never turns to the color view: no sweep, no frames, no wake."""
    from madtracker.board import pages, rotation

    assert pages.MADISON_ROTATES is False
    bands = record_bands(monkeypatch)
    w = render(qtbot, "madison", standings(5))
    w.show()
    page = w.pages["madison"]
    clock = clocked(w)
    for at in (0, rotation.NAMES_MS + 300, color_view_ms(), 3 * rotation.cycle_ms(5)):
        bands.clear()
        frame(w, clock, drawn, at)
        assert {sweep for _r, sweep, _z in bands} == {0.0}
        assert not page.rotates() and not page.moving_now() and page.wake_in() is None


def test_a_paged_table_turns_its_pages_on_the_boards_pager(qtbot, drawn):
    """Twelve teams turn their two pages every PAGE_MS on the board's pager,
    as a rider table does, clock or no clock."""
    from madtracker.board.window import ScoreboardWindow

    data = standings(12)
    w = render(qtbot, "madison", data)
    clock = clocked(w)
    names = surnames(data)

    def shown() -> list[str]:
        drawn.clear()
        w.grab()
        return [s for s in strings(drawn) if s in names]

    assert ScoreboardWindow.PAGE_MS == 6000 and w._pager.interval() == 6000
    assert w._pager.isActive()
    assert shown() == names[:12]
    clock.advance(30000)
    assert shown() == names[:12]
    w._turn_page()
    assert shown() == names[12:]
    w._turn_page()
    assert shown() == names[:12]


@pytest.mark.parametrize("status", ["Provisional", "Final"])
def test_a_decided_table_is_at_rest(qtbot, drawn, status):
    """A Provisional or Final table draws the same picture whenever it is
    photographed: nothing moves and nothing waits to."""
    w = render(qtbot, "madison", standings(5, status=status))
    w.show()
    page = w.pages["madison"]
    clock = clocked(w)
    first = page.grab().toImage()
    for at in (5000, 12000, 15000, 60000):
        clock.advance(at - clock.now())
        assert page.grab().toImage() == first
        assert not page.moving_now() and page.wake_in() is None
        assert not page._ticker._timer.isActive()


def without_last(data: P.Standings) -> P.Standings:
    """The table with its last team gone, as Did Not Finish or Disqualify leaves it."""
    return replace(data, rows=data.rows[:-1])


def where(page) -> tuple[int, list]:
    """The page in view and each of its rows' looks."""
    from madtracker.board import rotation

    rows = page.per_page()
    return page.shown_page(), [rotation.look(page.since(), i, rows) for i in range(rows)]


# Points in a cycle: the names hold, partway through the change to color,
# the color hold, and partway through the change back.
CYCLE_POINTS = [9000, 10400, 12000, 15600]


@pytest.mark.usefixtures("rotating")
@pytest.mark.parametrize("at", CYCLE_POINTS)
@pytest.mark.parametrize("cycles", [0, 10, 40])
@pytest.mark.parametrize("leaving", [True, False])
def test_a_team_leaving_or_returning_keeps_the_view_in_sight(qtbot, drawn, at, cycles, leaving):
    """The rows still on the table hold the look they had: no cut between
    the names and color views, and a change partway goes on from where
    it stood."""
    from madtracker.board import rotation

    whole = standings(5)
    first, then = (whole, without_last(whole)) if leaving else (without_last(whole), whole)
    w = render(qtbot, "madison", first)
    page = w.pages["madison"]
    clocked(w, cycles * rotation.cycle_ms(len(first.rows)) + at)
    _page, before = where(page)
    w.set_layout("madison", then)
    _page, after = where(page)
    assert after[:4] == before[:4]


@pytest.mark.usefixtures("rotating")
@pytest.mark.parametrize("at", CYCLE_POINTS)
@pytest.mark.parametrize("cycles", [1, 11, 41])
@pytest.mark.parametrize("leaving", [True, False])
def test_a_long_table_keeps_its_page_when_a_team_leaves_or_returns(
    qtbot, drawn, at, cycles, leaving
):
    """Eleven teams show six and five; ten show five and five. The page in
    view and its view hold as the rows per page change."""
    from madtracker.board import rotation

    whole = standings(11)
    first, then = (whole, without_last(whole)) if leaving else (without_last(whole), whole)
    w = render(qtbot, "madison", first)
    page = w.pages["madison"]
    clocked(w, cycles * rotation.cycle_ms(page.per_page()) + at)
    shown, before = where(page)
    assert shown == cycles % 2
    w.set_layout("madison", then)
    assert page.per_page() != len(before)
    shown_after, after = where(page)
    assert shown_after == shown
    assert after[:5] == before[:5]


@pytest.mark.usefixtures("rotating")
def test_a_table_that_fits_one_page_again_shows_it(qtbot, drawn):
    from madtracker.board import rotation

    data = standings(9)
    w = render(qtbot, "madison", data)
    page = w.pages["madison"]
    clocked(w, rotation.cycle_ms(page.per_page()) + 9000)
    assert page.shown_page() == 1
    w.set_layout("madison", without_last(data))
    assert page.page_count() == 1 and page.shown_page() == 0
    assert where(page)[1][0] == rotation.NAMES


@pytest.mark.usefixtures("rotating")
def test_the_tv_and_the_preview_agree_after_a_team_leaves(qtbot, drawn):
    """Both boards get the same calls, each painting at its own time."""
    from madtracker.board import rotation
    from madtracker.board.motion import ManualClock

    data = standings(11)
    clock = ManualClock(0.0)
    boards = [render(qtbot, "madison", data), render(qtbot, "madison", data, size=(1024, 768))]
    for w in boards:
        w.set_clock(clock)
    clock.advance(7 * rotation.cycle_ms(6) + 10500)
    boards[0].grab()
    for w in boards:
        w.set_layout("madison", without_last(data))
    clock.advance(2500)
    boards[1].grab()
    looks = [where(w.pages["madison"]) for w in boards]
    assert looks[0] == looks[1]
    assert looks[0][0] == 1


def test_a_headless_table_never_rotates(qtbot, drawn):
    data = standings(12)
    w = render(qtbot, "madison", data)
    page = w.pages["madison"]
    assert page.clock is None and not page.rotates()
    assert {"Okafor", "Haddad"} <= set(strings(drawn))
    # Headless, the canvas's page clock turns the pages.
    drawn.clear()
    w._turn_page()
    w.grab()
    assert page.page == 1
    assert set(strings(drawn)) & set(surnames(data)) == set(surnames(data)[12:])


def test_bibs_only_shows_the_riders_plates_in_place_of_surnames(qtbot, drawn, monkeypatch):
    from madtracker.board import theme as t

    plates: list[str] = []
    plate = t.plate
    monkeypatch.setattr(
        t, "plate", lambda p, r, bib, out=False: plates.append(bib) or plate(p, r, bib)
    )
    data = standings(5)
    render(qtbot, "madison", data, label="bibs")
    assert plates == [b for r in data.rows for b in r.entry.bibs]
    assert not set(strings(drawn)) & set(surnames(data))
    plates.clear()
    drawn.clear()
    render(qtbot, "madison", data, label="bibs_names")
    # Bibs and Names means the same here as on the start list: each plate,
    # then the surname.
    assert plates == [b for r in data.rows for b in r.entry.bibs]
    assert {"Okafor", "Haddad"} <= set(strings(drawn))
    plates.clear()
    drawn.clear()
    render(qtbot, "madison", data, label="names")
    assert not plates and {"Okafor", "Haddad"} <= set(strings(drawn))


@pytest.mark.usefixtures("rotating")
@pytest.mark.parametrize("label", ["names", "bibs_names", "bibs"])
@pytest.mark.parametrize("teams", [1, 2, 5, 8, 12])
@pytest.mark.parametrize("view", ["names", "color"])
def test_nothing_on_the_madison_table_is_under_the_floor(qtbot, drawn, label, teams, view):
    from madtracker.board import theme as t

    data = standings(teams)
    data.rows[0].entry.names = ["Ada Featherstonehaugh-Rochester-Montgomery", NAMES["36"]]
    data.rows[-1].entry.team = "The Grand Corktown and Woodbridge Racing"
    w = render(qtbot, "madison", data, label=label)
    if view == "color":
        clocked(w, color_view_ms(min(teams, 6 if teams > 8 else teams)))
        drawn.clear()
        w.grab()
    plates = {t.PLATE_TEXT.name()}
    assert min(px for _s, _r, px, color in drawn if color not in plates) >= t.MIN_PX


@pytest.mark.usefixtures("rotating")
def test_between_changes_the_table_waits_with_no_frames(qtbot):
    """Frames run only while a change moves; between changes one timer
    waits for the next change and nothing repaints."""
    from madtracker.board import rotation

    w = render(qtbot, "madison", standings(5))
    w.show()
    page = w.pages["madison"]
    clock = clocked(w)
    w.grab()
    assert not page.moving_now()
    assert page.wake_in() == pytest.approx(rotation.NAMES_MS, abs=1)
    clock.advance(rotation.NAMES_MS + 100)
    w.grab()
    assert page.moving_now() and page.wake_in() is None
    clock.advance(rotation.change_ms(5))
    w.grab()
    assert not page.moving_now()
    assert page.wake_in() == pytest.approx(rotation.COLOR_MS - 100, abs=1)


# Score changes -------------------------------------------------------------------


def key(color: str) -> tuple[str, ...]:
    _c, a, b = next(x for x in TEAMS if x[0] == color)
    return (a, b)


def scored(
    prev: P.Standings,
    changes: dict[str, int],
    kind: str = "sprint",
    laps: dict[str, int] | None = None,
    status: str | None = None,
) -> P.Standings:
    """``prev`` after ``changes`` to the named teams' totals, ranked again, as new scoring."""
    data = copy.deepcopy(prev)
    for r in data.rows:
        r.total += changes.get(r.entry.team, 0)
        r.laps += (laps or {}).get(r.entry.team, 0)
    data.rows.sort(key=lambda r: -r.total)
    for i, r in enumerate(data.rows):
        r.rank = i + 1
    if status is not None:
        data.header.status = status
    data.scored = P.Scored(kind, [key(c) for c in changes])
    return data


def quiet(data: P.Standings) -> P.Standings:
    return replace(data, scored=None)


def playing(qtbot, prev, layout: str = "madison", size=(1920, 1080)):
    """A clocked board showing ``prev``, the table a score change plays from."""
    w = render(qtbot, layout, prev, size=size)
    return w, clocked(w)


def frame(w, clock, drawn, at: float) -> dict[str, tuple[QRectF, int, str]]:
    """What the board draws ``at`` ms on its clock: each string's rect, size and color."""
    from madtracker.board import theme as t

    clock.advance(at - clock.now())
    drawn.clear()
    w.grab()
    plate = t.PLATE_TEXT.name()
    return {s: (QRectF(r), px, c) for s, r, px, c in drawn if not (c == plate and s.isdigit())}


def record_chips(monkeypatch) -> list[tuple[str, str, str]]:
    """Every score chip drawn: its text, fill and ink."""
    from madtracker.board import pages

    chips: list[tuple[str, str, str]] = []
    chip = pages.score_chip

    def record(p, rect, s, f, fill, ink, *args, **kwargs):
        chips.append((s, fill.name(), ink.name()))
        return chip(p, rect, s, f, fill, ink, *args, **kwargs)

    monkeypatch.setattr(pages, "score_chip", record)
    return chips


def order(at: dict, names: list[str]) -> list[str]:
    """``names`` top to bottom as drawn."""
    return sorted((n for n in names if n in at), key=lambda n: at[n][0].center().y())


RIDERS = ["Okafor", "Delgado", "Kowalczyk", "Whitfield", "Ferreira"]
# Past the end of a two-team play: both totals landed and the rows moved.
SETTLED = scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS + scorebug.SWAP_MS + scorebug.REORDER_MS + 50


def test_a_sprint_slams_each_teams_points_in_order_then_reorders(qtbot, drawn, monkeypatch):
    from madtracker.board import scorebug
    from madtracker.board import theme as t

    chips = record_chips(monkeypatch)
    prev = standings(5)
    prev.rows[1].total = 12
    data = scored(prev, {"Red": 5, "Orange": 3}, status="After Sprint 3 of 4")
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    at = frame(w, clock, drawn, 100)
    assert "+5" in at and "+3" not in at and "33" not in at
    assert chips == [("+5", t.ACCENT.name(), t.ACCENT_INK.name())]
    # On Red's row, right-aligned to the total.
    assert at["+5"][0].center().y() == pytest.approx(at["Red"][0].center().y(), abs=1)
    assert at["+5"][0].right() == pytest.approx(at["28"][0].right(), abs=1)
    # Rows hold their old order while the totals play.
    assert order(at, RIDERS) == RIDERS
    # Orange's chip comes in a gap after Red's, with Red's still on its total.
    at = frame(w, clock, drawn, scorebug.STEP_GAP_MS + 100)
    assert "+5" in at and "+3" in at and "33" not in at
    at = frame(w, clock, drawn, scorebug.SWAP_AT_MS + 100)
    assert "+3" in at and "33" in at
    # The reorder: Orange slides up past Blue after the last total lands.
    land = scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    held = frame(w, clock, drawn, land - 10)["Kowalczyk"][0].center().y()
    mid = frame(w, clock, drawn, land + scorebug.REORDER_MS / 2)["Kowalczyk"][0].center().y()
    at = frame(w, clock, drawn, SETTLED)
    assert at["Kowalczyk"][0].center().y() < mid < held
    assert "+5" not in at and "+3" not in at
    assert order(at, RIDERS) == ["Okafor", "Kowalczyk", "Delgado", "Whitfield", "Ferreira"]
    assert not w.pages["madison"].scoring_now()


def test_a_four_place_sprint_overlaps_its_chips_then_rests_as_a_fresh_board(
    qtbot, drawn, monkeypatch
):
    """Each team's chip starts a gap after the one before, so several stand
    at once, drawn in sprint order; each total lands at its own step's
    time; the rows reorder once the last has landed; the table at rest is
    the board a fresh feed of the final table draws."""
    chips = record_chips(monkeypatch)
    prev = standings(5)
    # Red 28, Yellow 26, Blue 22, Orange 21, Black 16.
    data = scored(prev, {"Black": 30, "Yellow": 20, "Orange": 10, "Blue": 5})
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    gap, land = scorebug.STEP_GAP_MS, scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    chips.clear()
    at = frame(w, clock, drawn, 2 * gap + 100)
    assert [c for c, *_ in chips] == ["+30", "+20", "+10"]
    assert "16" not in at and "-14" not in at
    at = frame(w, clock, drawn, scorebug.SWAP_AT_MS + 100)
    assert "16" in at and "26" not in at
    at = frame(w, clock, drawn, gap + scorebug.SWAP_AT_MS + 100)
    assert "26" in at and "21" not in at
    held = frame(w, clock, drawn, 3 * gap + land - 10)
    assert order(held, RIDERS) == RIDERS
    mid = frame(w, clock, drawn, 3 * gap + land + scorebug.REORDER_MS / 2)
    assert held["Whitfield"][0].center().y() > mid["Whitfield"][0].center().y()
    frame(w, clock, drawn, 3 * gap + land + scorebug.REORDER_MS + 10)
    assert not w.pages["madison"].scoring_now()
    fresh = render(qtbot, "madison", copy.deepcopy(data))
    assert w.grab().toImage() == fresh.grab().toImage()


def test_the_chip_shows_the_change_to_the_total(qtbot, drawn, monkeypatch):
    from madtracker.board import theme as t

    chips = record_chips(monkeypatch)
    prev = standings(5)
    prev.rows[4].laps, prev.rows[4].total = 0, 6
    data = scored(prev, {"Black": -20}, kind="lap_lost", laps={"Black": -1})
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    at = frame(w, clock, drawn, 100)
    assert chips[-1] == ("−20", t.OUT.name(), t.TEXT.name())
    # The lap figure crossfades in as the chip slams, before the new total.
    assert "−1L" in at and "−14" not in at
    at = frame(w, clock, drawn, SETTLED)
    # Black's old 6 is gone; Yellow's 6 stays.
    assert "−14" in at and "−1L" in at and strings(drawn).count("6") == 1


def painted_at(w, clock, marks, at: float) -> list:
    """What the board paints ``at`` ms on its clock, with each string's opacity."""
    clock.advance(at - clock.now())
    marks.clear()
    w.grab()
    return list(marks)


def figures(marks, team: str, total: bool = False) -> dict[str, float]:
    """The figures on ``team``'s row left of its total, each at its faintest.

    With ``total``, the strings in the TOTAL cell instead. The row's name, laps, and penalty share its middle; the total, its
    chip, and the old total stand to the row's right edge.
    """
    name = next(r for s, r, _op in marks if s == team)
    y = name.center().y()
    row = [(s, r) for s, r, _op in marks if abs(r.center().y() - y) < 2]
    right = max(r.right() for _s, r in row)

    def keep(s: str, r: QRectF) -> bool:
        # The place stands left of the name.
        if r.left() <= name.right() or abs(r.center().y() - y) >= 2:
            return False
        return (abs(r.right() - right) < 1) == total

    return faintest(marks, keep)


@pytest.mark.parametrize(
    "team,old,new",
    [("Orange", None, "+1L"), ("Black", "−1L", None)],
)
def test_a_lap_gained_crossfades_the_laps_figure_as_the_chip_slams(
    qtbot, monkeypatch, team, old, new
):
    """The laps figure fades from its old value to its new one in place as
    the chip slams, a figure from blank only fading in and one going to
    blank only fading out, while the total is still under the chip; the
    other teams' laps stand at full strength; rest is a fresh board."""
    chips = record_chips(monkeypatch)
    marks = record_opacities(monkeypatch)
    prev = standings(5)
    data = scored(prev, {team: 20}, kind="lap_gained", laps={team: 1})
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    at = painted_at(w, clock, marks, 100)
    row = figures(at, team)
    assert set(row) == {old, new} - {None} and all(0 < op < 1 for op in row.values())
    assert [c for c, *_ in chips] == ["+20"]
    # Red's lap does not change and never dims.
    assert figures(at, "Red") == {"+1L": 1.0}
    chips.clear()
    at = painted_at(w, clock, marks, scorebug.SIDE_FADE_MS)
    assert figures(at, team) == ({new: 1.0} if new else {})
    # The total is still under its chip.
    assert chips
    total = next(r.total for r in data.rows if r.entry.team == team)
    assert P.total_text(total) not in figures(at, team, total=True)
    painted_at(w, clock, marks, SETTLED)
    assert not w.pages["madison"].scoring_now()
    assert at_rest_as(qtbot, w, copy.deepcopy(data))


def test_a_penalty_crossfades_its_figure_as_the_chip_slams(qtbot, monkeypatch):
    chips = record_chips(monkeypatch)
    marks = record_opacities(monkeypatch)
    prev = standings(5)
    data = scored(prev, {"Yellow": -5}, kind="penalty")
    next(r for r in data.rows if r.entry.team == "Yellow").penalty = -5
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    at = painted_at(w, clock, marks, 100)
    row = figures(at, "Yellow")
    assert set(row) == {"−5"} and 0 < row["−5"] < 1
    assert [c for c, *_ in chips] == ["−5"]
    at = painted_at(w, clock, marks, scorebug.SIDE_FADE_MS)
    assert figures(at, "Yellow") == {"−5": 1.0}
    assert "1" not in figures(at, "Yellow", total=True)
    painted_at(w, clock, marks, SETTLED)
    assert at_rest_as(qtbot, w, copy.deepcopy(data))


def zero_table(teams: int = 5) -> P.Standings:
    """The table a Madison's start list turns into: every team at 0, in start-list order."""
    roster = start_list(teams).roster
    rows = [P.StandingRow(rank=i + 1, entry=e, sprints=[]) for i, e in enumerate(roster)]
    header = replace(HEADER, status="After Sprint 1 of 4")
    return P.Standings(header=header, sprint_count=4, rows=rows, current_sprint=1)


def turn_ms() -> float:
    """When the start list has cleared and the table's first row is in: the first score plays then, under the rows still coming in."""
    from madtracker.board import scorebug

    return scorebug.INTRO_CLEAR_MS + scorebug.INTRO_FADE_MS


def rows_in(teams: int = 5) -> float:
    """When the start list has cleared and the page's ``teams`` rows have all come in."""
    from madtracker.board import scorebug

    return scorebug.INTRO_CLEAR_MS + scorebug.intro_ms(teams)


def test_the_first_sprint_plays_from_a_zero_table_in_its_standings_order(qtbot, drawn):
    prev = start_list(5)
    data = scored(zero_table(5), {"Red": 5, "Orange": 3})
    w, clock = playing(qtbot, prev, layout="pre_race")
    w.set_layout("madison", data)
    at = frame(w, clock, drawn, turn_ms() + 100)
    # Every total reads 0, Red's old one too as it is knocked down.
    assert strings(drawn).count("0") == 5
    assert order(at, RIDERS) == ["Okafor", "Kowalczyk", "Delgado", "Whitfield", "Ferreira"]
    at = frame(w, clock, drawn, turn_ms() + SETTLED)
    assert order(at, RIDERS) == ["Okafor", "Kowalczyk", "Delgado", "Whitfield", "Ferreira"]
    assert {"5", "3"} <= set(at)


# The turn from the start list -----------------------------------------------------


@pytest.mark.parametrize("teams", range(1, 9))
def test_the_start_list_and_the_table_stand_their_rows_on_the_same_bands(
    qtbot, drawn, monkeypatch, teams
):
    """The start list and the table set their rows on the same bands, so nothing changes size or place."""
    bands = record_bands(monkeypatch)
    w = render(qtbot, "pre_race", start_list(teams))
    start = [(r.top(), r.bottom()) for r, _s, _z in bands]
    bands.clear()
    w.set_layout("madison", zero_table(teams))
    w.grab()
    assert [(r.top(), r.bottom()) for r, _s, _z in bands] == start
    assert len(start) == teams


def bare(img: QImage) -> QImage:
    """A board page of ``img``'s size with nothing on it."""
    from madtracker.board import theme as t

    out = QImage(img.size(), img.format())
    out.fill(t.BG)
    return out


def turning(qtbot, teams: int = 5):
    """A clocked board on a Madison's start list, and the first sprint's payload."""
    prev = start_list(teams)
    w, clock = playing(qtbot, prev, layout="pre_race")
    return w, clock, prev, scored(zero_table(teams), {"Red": 5, "Orange": 3})


def test_the_first_score_turns_the_start_list_into_the_table_row_by_row(qtbot, drawn, monkeypatch):
    from madtracker.board import scorebug

    chips = record_chips(monkeypatch)
    looks = record_looks(monkeypatch)
    bands = record_bands(monkeypatch)
    w, clock, _prev, data = turning(qtbot)
    picture = w.pages["pre_race"].grab().toImage()
    w.set_layout("madison", data)
    page = w.pages["madison"]
    # At once the page is still the start list, every row of it, and no total.
    clock.advance(0)
    looks.clear()
    assert page.grab().toImage() == picture
    assert not looks and not chips and page.scoring_now()
    # Mid-wipe the board is bare above the soft edge and the start list
    # stands untouched below it, with no table row begun.
    clock.advance(scorebug.INTRO_CLEAR_MS / 2)
    img = page.grab().toImage()
    edge = -scorebug.INTRO_CLEAR_BAND * page.u
    top = edge + scorebug.intro_clear(clock.now()) * (img.height() - edge)
    above = QRect(0, 0, img.width(), math.floor(top) - 1)
    below = QRect(0, math.ceil(top - edge) + 1, img.width(), img.height())
    assert img.copy(above) == bare(img).copy(above)
    assert img.copy(below) == picture.copy(below)
    assert not chips and not [s for s, *_ in looks if s in RIDERS]
    # Once it has cleared, nothing of the start list is left, and no table row has begun.
    clock.advance(scorebug.INTRO_CLEAR_MS - clock.now())
    img = page.grab().toImage()
    assert img == bare(img)
    # Partway, the rows come in top to bottom on the cleared board: the
    # first nearly in, the last still fading in from the right, and the
    # rows not yet begun bare, with no start list under them.
    looks.clear()
    bands.clear()
    frame(w, clock, drawn, scorebug.INTRO_CLEAR_MS + 3 * scorebug.INTRO_STAGGER_MS + 80)
    seen = {s: (op, dx) for s, op, dx in looks}
    first, last = seen["Okafor"], seen["Whitfield"]
    assert first[0] > last[0] > 0
    assert 0 <= first[1] < last[1] <= scorebug.INTRO_DRIFT * page.u
    assert "Ferreira" not in seen
    assert len(bands) == 4
    img = page.grab().toImage()
    foot = math.ceil(max(r.bottom() for r, *_ in bands)) + 1
    below = QRect(0, foot, img.width(), img.height() - foot)
    assert img.copy(below) == bare(img).copy(below)
    # No chip until the first row is in. Every row has begun by then, and
    # the lower rows are still coming in, further in the higher they stand.
    looks.clear()
    frame(w, clock, drawn, turn_ms() - 1)
    assert not chips and strings(drawn).count("0") == 5
    seen = {s: op for s, op, _dx in looks}
    assert seen["Okafor"] > 0.999 and seen["Okafor"] > seen["Whitfield"] > seen["Ferreira"] > 0
    # The first chip plays while the last row is still coming in.
    looks.clear()
    frame(w, clock, drawn, turn_ms() + 50)
    assert [s for s, *_ in chips] == ["+5"]
    seen = {s: op for s, op, _dx in looks}
    assert seen["Okafor"] == 1.0 and 0 < seen["Ferreira"] < 1


def test_the_first_sprint_comes_in_in_its_standings_order_and_plays_down_the_list(
    qtbot, drawn, monkeypatch
):
    """The table's first look is the order the first sprint leaves it in,
    every total at 0, so the stands never see one order and then another.
    Each slot's start list row gives way to the team the sprint puts
    there. The chips run down the list from the top, 1st first, no row
    moves, and the play ends as the last total lands. A second sprint
    reorders."""
    from madtracker.board import scorebug

    chips = record_chips(monkeypatch)
    w, clock, _prev, _first = turning(qtbot)
    data = scored(zero_table(5), {"Black": 5, "Orange": 3, "Blue": 2, "Red": 1})
    w.set_layout("madison", data)
    page = w.pages["madison"]
    standing = ["Ferreira", "Kowalczyk", "Delgado", "Okafor", "Whitfield"]

    def ys(at: dict) -> dict[str, float]:
        return {n: at[n][0].center().y() for n in RIDERS}

    at = frame(w, clock, drawn, turn_ms() - 1)
    assert order(at, RIDERS) == standing
    assert strings(drawn).count("0") == 5 and not chips
    held = ys(at)
    gap, land = scorebug.STEP_GAP_MS, scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    # Each chip on its own row, the top four rows in step order: each
    # stands as far from its team's first surname as the others do.
    offsets = []
    for i, step in enumerate(("+5", "+3", "+2", "+1")):
        at = frame(w, clock, drawn, turn_ms() + i * gap + 100)
        offsets.append(at[step][0].center().y() - held[standing[i]])
        assert ys(at) == held
    assert offsets == pytest.approx([offsets[0]] * 4, abs=1)
    assert list(dict.fromkeys(c for c, *_ in chips)) == ["+5", "+3", "+2", "+1"]
    # The play ends when the last total lands, with nothing left to slide.
    end = turn_ms() + 3 * gap + land
    assert ys(frame(w, clock, drawn, end - 1)) == held and page.scoring_now()
    at = frame(w, clock, drawn, end + 1)
    assert not page.scoring_now() and ys(at) == held
    assert at_rest_as(qtbot, w, copy.deepcopy(data))
    # A later sprint plays from the order in view and reorders after.
    start = clock.now()
    w.set_layout("madison", scored(data, {"Yellow": 9}))
    at = frame(w, clock, drawn, start + land + scorebug.REORDER_MS / 2)
    assert held["Ferreira"] < at["Whitfield"][0].center().y() < held["Whitfield"]
    at = frame(w, clock, drawn, start + land + scorebug.REORDER_MS + 10)
    assert order(at, RIDERS)[0] == "Whitfield" and not page.scoring_now()


def test_a_redraw_mid_turn_leaves_it_turning(qtbot, drawn, monkeypatch):
    chips = record_chips(monkeypatch)
    w, clock, _prev, data = turning(qtbot)
    w.set_layout("madison", data)
    frame(w, clock, drawn, 300)
    w.set_layout("madison", quiet(data))
    frame(w, clock, drawn, 400)
    assert w.pages["madison"].scoring_now() and not chips
    frame(w, clock, drawn, turn_ms() + 50)
    assert [s for s, *_ in chips] == ["+5"]


def test_a_status_change_mid_turn_leaves_it_turning(qtbot, drawn, monkeypatch):
    """A one-sprint race marked final as its start list turns into the table."""
    chips = record_chips(monkeypatch)
    w, clock, _prev, data = turning(qtbot)
    data.header = replace(data.header, status="Provisional")
    w.set_layout("madison", data)
    frame(w, clock, drawn, 300)
    w.set_layout("madison", replace(data, header=replace(data.header, status="Final"), scored=None))
    frame(w, clock, drawn, 400)
    assert w.pages["madison"].scoring_now() and not chips
    frame(w, clock, drawn, turn_ms() + 50)
    assert [s for s, *_ in chips] == ["+5"]


def test_a_second_score_mid_turn_plays_after_the_first(qtbot, drawn, monkeypatch):
    chips = record_chips(monkeypatch)
    w, clock, _prev, data = turning(qtbot)
    w.set_layout("madison", data)
    frame(w, clock, drawn, 300)
    w.set_layout("madison", scored(data, {"Blue": 4}))
    frame(w, clock, drawn, turn_ms() + 50)
    assert [s for s, *_ in chips] == ["+5"]
    chips.clear()
    frame(w, clock, drawn, turn_ms() + SETTLED)
    assert [s for s, *_ in chips] == ["+4"]


def test_an_undo_mid_turn_shows_the_current_state_at_once(qtbot, drawn, monkeypatch):
    chips = record_chips(monkeypatch)
    # Back to the start list.
    w, clock, prev, data = turning(qtbot)
    w.set_layout("madison", data)
    frame(w, clock, drawn, 300)
    w.set_layout("pre_race", prev)
    at = frame(w, clock, drawn, 310)
    assert w.layout_name() == "pre_race" and "0" not in at and "Kowalczyk" in at
    assert not w.pages["madison"].scoring_now()
    # To another table: it shows whole, with nothing left to play.
    w, clock, _prev, data = turning(qtbot)
    w.set_layout("madison", data)
    frame(w, clock, drawn, 300)
    other = scored(zero_table(5), {"Blue": 2})
    w.set_layout("madison", quiet(other))
    looks = record_looks(monkeypatch)
    at = frame(w, clock, drawn, 310)
    assert {"2", "1"} <= set(at) and {op for _s, op, _dx in looks} == {1.0}
    assert not w.pages["madison"].scoring_now()
    frame(w, clock, drawn, turn_ms() + 50)
    assert not chips


def test_the_tv_and_the_preview_turn_together_when_one_paints_late(qtbot):
    from madtracker.board.motion import ManualClock
    from madtracker.board.window import ScoreboardWindow

    prev = start_list(5)
    data = scored(zero_table(5), {"Red": 5, "Orange": 3})
    clock = ManualClock()
    boards = []
    for _ in range(3):
        w = ScoreboardWindow("Test Velodrome", "Test Event")
        qtbot.addWidget(w)
        w.resize(1920, 1080)
        w.set_clock(clock)
        w.set_layout("pre_race", prev)
        w.grab()
        boards.append(w)
    for w in boards:
        w.set_layout("madison", data)
    tv, preview, late = boards
    # The TV paints every step; the preview first paints partway.
    for at in (100, 200, 300, 350):
        clock.advance(at - clock.now())
        if at < 350:
            tv.grab()
    assert tv.grab().toImage() == preview.grab().toImage()
    # A board that first paints as the first chip plays under the rows
    # still coming in draws what the TV does.
    clock.advance(turn_ms() + 120 - clock.now())
    assert tv.grab().toImage() == late.grab().toImage()
    clock.advance(turn_ms() + 300 - clock.now())
    assert tv.grab().toImage() == preview.grab().toImage()


def test_a_first_penalty_waits_for_its_teams_row_to_come_in(qtbot, drawn, monkeypatch):
    """A penalty as the race's first entry puts its team last. Its chip
    waits for that row to be all the way in, and the play takes over from
    the turn with the picture unchanged; the table then rests as a fresh
    board."""
    chips = record_chips(monkeypatch)
    w, clock, _prev, _first = turning(qtbot)
    data = scored(zero_table(5), {"Blue": -5}, kind="penalty")
    next(r for r in data.rows if r.entry.team == "Blue").penalty = -5
    w.set_layout("madison", data)
    page = w.pages["madison"]
    assert page._turn.release == turn_ms() + 4 * scorebug.INTRO_STAGGER_MS == rows_in(5)
    frame(w, clock, drawn, turn_ms() + 50)
    assert not chips and page.scoring_now()
    # The play's first frame is the turn's last, pixel for pixel, but for
    # the last row's own drift in that millisecond, a ten-millionth of a pixel.
    clock.advance(rows_in(5) - 1 - clock.now())
    last = page.grab().toImage()
    assert not chips and page._turn is not None
    clock.advance(1)
    first = page.grab().toImage()
    assert page._turn is None
    lay = page._layout[1]
    top = lay.rows_top + 4 * (lay.rh + lay.gap)
    above = QRect(0, 0, first.width(), math.floor(top))
    below = QRect(0, math.ceil(top + lay.rh), first.width(), first.height())
    assert first.copy(above) == last.copy(above) and first.copy(below) == last.copy(below)
    frame(w, clock, drawn, rows_in(5) + 50)
    assert list(dict.fromkeys(s for s, *_ in chips)) == ["−5"]
    frame(w, clock, drawn, rows_in(5) + SETTLED)
    assert not page.scoring_now()
    assert at_rest_as(qtbot, w, copy.deepcopy(data))


def test_a_first_entry_with_nothing_on_the_first_page_ends_the_turn_as_its_last_row_is_in(
    qtbot, drawn, monkeypatch
):
    """Twelve teams are two pages of six. A penalty as the first entry puts
    its team on the second page, so the first page, where the table comes
    in, has no chip to play: the turn ends as its last row is in, the page
    dots with it, and nothing plays."""
    chips = record_chips(monkeypatch)
    w, clock = playing(qtbot, start_list(12), layout="pre_race")
    data = scored(zero_table(12), {"Blue": -5}, kind="penalty")
    next(r for r in data.rows if r.entry.team == "Blue").penalty = -5
    w.set_layout("madison", data)
    page = w.pages["madison"]
    assert page._turn is not None and not page._turn.plays
    assert page._turn.release == rows_in(6)
    frame(w, clock, drawn, rows_in(6) - 1)
    assert page.scoring_now()
    frame(w, clock, drawn, rows_in(6))
    assert not page.scoring_now() and not chips
    assert at_rest_as(qtbot, w, copy.deepcopy(data))


def test_a_headless_board_turns_to_the_table_at_once(qtbot, drawn, monkeypatch):
    chips = record_chips(monkeypatch)
    w = render(qtbot, "pre_race", start_list(5))
    drawn.clear()
    w.set_layout("madison", scored(zero_table(5), {"Red": 5, "Orange": 3}))
    w.grab()
    assert not chips and {"5", "3"} <= set(strings(drawn))
    assert not w.pages["madison"].scoring_now()


def test_a_race_coming_back_to_the_board_shows_its_table_without_a_turn(qtbot, drawn, monkeypatch):
    chips = record_chips(monkeypatch)
    looks = record_looks(monkeypatch)
    w, clock, _prev, data = turning(qtbot)
    other = standings(5)
    other.header.race_id = 2
    w.set_layout("madison", other)
    frame(w, clock, drawn, 100)
    w.set_layout("madison", data)
    looks.clear()
    at = frame(w, clock, drawn, 110)
    assert {"5", "3"} <= set(at) and not chips
    assert {op for _s, op, _dx in looks} == {1.0}
    assert not w.pages["madison"].scoring_now()


def fades(looks) -> dict[str, float]:
    """Each string's faintest painter opacity, so a bib plate's digits never hide a total's."""
    seen: dict[str, float] = {}
    for s, op, _dx in looks:
        seen[s] = min(op, seen.get(s, op))
    return seen


def at_rest_as(qtbot, w, data) -> bool:
    """Whether ``w`` looks pixel for pixel as a fresh board fed ``data`` alone."""
    fresh = render(qtbot, "madison", data)
    return w.grab().toImage() == fresh.grab().toImage()


def after_a_sprint(qtbot, drawn):
    """A clocked board that has played Red's 5 and Orange's 3, Orange passing Blue, to rest.

    Also the table before the sprint, which an Undo of it sends again.
    """
    prev = standings(5)
    prev.rows[1].total = 12
    data = scored(prev, {"Red": 5, "Orange": 3}, status="After Sprint 3 of 4")
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    frame(w, clock, drawn, SETTLED)
    return w, clock, prev


def test_an_undo_slides_the_rows_back_and_crossfades_the_totals(qtbot, drawn, monkeypatch):
    from madtracker.board import scorebug

    chips = record_chips(monkeypatch)
    looks = record_looks(monkeypatch)
    w, clock, prev = after_a_sprint(qtbot, drawn)
    page = w.pages["madison"]
    start = clock.now()
    was = frame(w, clock, drawn, start)["Kowalczyk"][0].center().y()
    w.set_layout("madison", copy.deepcopy(prev))
    chips.clear()
    looks.clear()
    at = frame(w, clock, drawn, start + scorebug.REORDER_MS / 2)
    mid = at["Kowalczyk"][0].center().y()
    assert page.scoring_now() and not chips
    # Each changed total goes from the figure on screen to the one that
    # stands, the old gone before the new comes; Yellow's 6 does not
    # change and never dims.
    seen = fades(looks)
    assert "33" not in seen and 0 < seen["28"] < 1
    assert seen["6"] == 1.0
    at = frame(w, clock, drawn, start + scorebug.REORDER_MS + 10)
    assert was < mid < at["Kowalczyk"][0].center().y()
    assert order(at, RIDERS) == ["Okafor", "Delgado", "Kowalczyk", "Whitfield", "Ferreira"]
    assert not page.scoring_now() and not chips
    assert at_rest_as(qtbot, w, copy.deepcopy(prev))


def test_an_undo_mid_sequence_stops_the_play_and_moves_from_what_the_stands_see(
    qtbot, drawn, monkeypatch
):
    """The board never goes on announcing points that no longer stand: the
    play stops, its chips go at once, and the table moves quietly from the
    one on screen. Red's 33 had landed, so it dips back to 28; Orange's 15
    was still under its chip, so it never shows."""
    from madtracker.board import scorebug

    chips = record_chips(monkeypatch)
    looks = record_looks(monkeypatch)
    prev = standings(5)
    data = scored(prev, {"Red": 5, "Orange": 4})
    w, clock = playing(qtbot, prev)
    page = w.pages["madison"]
    w.set_layout("madison", data)
    assert "33" in frame(w, clock, drawn, 900)
    w.set_layout("madison", quiet(standings(5)))
    chips.clear()
    looks.clear()
    # Red's 33, the total on screen, goes out first, then 28 comes in.
    frame(w, clock, drawn, 900 + scorebug.REORDER_MS / 10)
    seen = fades(looks)
    assert 0 < seen["33"] < 1 and "28" not in seen and "15" not in seen
    looks.clear()
    frame(w, clock, drawn, 900 + scorebug.REORDER_MS / 2)
    assert page.scoring_now() and not chips
    seen = fades(looks)
    assert "33" not in seen and 0 < seen["28"] < 1 and "15" not in seen
    at = frame(w, clock, drawn, 900 + scorebug.REORDER_MS + 10)
    assert {"28", "17", "11", "6", "−14"} <= set(at) and "33" not in at
    assert not page.scoring_now()
    frame(w, clock, drawn, SETTLED)
    assert not chips
    assert at_rest_as(qtbot, w, quiet(standings(5)))


# A four-step sprint that reorders once its last total lands: Black 26,
# Yellow 21, Orange 20, Blue 18 under Red's 28. Its reorder starts here.
FOUR = {"Black": 40, "Yellow": 15, "Orange": 9, "Blue": 1}
FOUR_REORDER = 3 * scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS + scorebug.SWAP_MS


def undo_frames(qtbot, drawn, monkeypatch, prev, data, at: float):
    """A play of ``data`` from ``prev``, its Undo ``at`` ms in, and 16 ms frames to rest.

    Returns each team's row y in the frame before the Undo, each frame's
    rows, the totals drawn in the TOTAL column with their opacity, whether
    a chip was drawn, and the PENALTY column's open fraction from the
    Undo on, the rows at rest, and the board.
    """
    chips = record_chips(monkeypatch)
    marks = record_paint(monkeypatch)
    teams = [r.entry.team for r in prev.rows]
    fresh = render(qtbot, "madison", copy.deepcopy(prev))
    right = max(r.right() for s, r, *_ in marks if s == "28")
    rest = {s: r.center().y() for s, r, *_ in marks if s in teams}
    w, clock = playing(qtbot, prev)
    page = w.pages["madison"]
    w.set_layout("madison", data)

    def one(ms: float):
        clock.advance(ms - clock.now())
        chips.clear()
        marks.clear()
        w.grab()
        rows = {s: r.center().y() for s, r, *_ in marks if s in teams}
        totals: dict[str, float] = {}
        for s, r, op, *_ in marks:
            if abs(r.right() - right) < 1:
                totals[s] = max(op, totals.get(s, 0.0))
        return rows, totals, bool(chips), page._pen_open

    before = one(at)
    w.set_layout("madison", quiet(copy.deepcopy(prev)))
    after, ms = [], at + 16
    while ms <= at + scorebug.REORDER_MS + 48:
        after.append(one(ms))
        ms += 16
    assert not page.scoring_now()
    assert w.grab().toImage() == fresh.grab().toImage()
    return before, after, rest


def assert_no_jump(before, after, rest) -> None:
    """In the frame after the Undo, no row moves more than a frame's slide.

    The quiet move eases out over REORDER_MS, so its first 16 ms carry a
    row under a tenth of the way to where it rests.
    """
    first = after[0][0]
    for team, y in before[0].items():
        assert abs(first[team] - y) <= 0.1 * abs(rest[team] - y) + 1, (team, y, first[team])


@pytest.mark.parametrize("at", [100, 300, 600, 1000])
def test_an_undo_mid_sprint_moves_from_the_table_on_screen(qtbot, drawn, monkeypatch, at):
    """An Undo as a sprint plays, before its reorder: no row jumps, the
    chips go at once, a total that had landed dips from the landed value,
    and one still under its chip never shows its new value. The table
    rests as a fresh board fed the Undo's payload."""
    prev = standings(5)
    data = scored(prev, FOUR)
    before, after, rest = undo_frames(qtbot, drawn, monkeypatch, prev, data, at)
    assert_no_jump(before, after, rest)
    assert not any(chip for _rows, _totals, chip, _pen in after)
    new = {"Black": "26", "Yellow": "21", "Orange": "20", "Blue": "18"}
    for i, team in enumerate(FOUR):
        landed = at - i * scorebug.STEP_GAP_MS >= scorebug.SWAP_AT_MS
        shown = [totals.get(new[team], 0.0) for _rows, totals, _chip, _pen in after]
        if landed:
            assert 0 < shown[0] <= 1 and shown[-1] == 0, team
        else:
            assert not any(shown), team


def test_an_undo_in_the_sprints_reorder_moves_on_from_where_the_rows_stand(
    qtbot, drawn, monkeypatch
):
    """An Undo once the reorder has begun: each row starts back from where
    it stands mid-slide, so none jumps."""
    prev = standings(5)
    data = scored(prev, FOUR)
    before, after, rest = undo_frames(qtbot, drawn, monkeypatch, prev, data, FOUR_REORDER + 100)
    assert_no_jump(before, after, rest)


@pytest.mark.parametrize("at", [100, 200])
def test_an_undo_of_a_first_penalty_closes_its_column_from_where_it_stood(
    qtbot, drawn, monkeypatch, at
):
    """The first penalty, then its Undo as the column opens: the row stays
    where it stands, and the PENALTY column closes from the fraction it
    had reached, never opening further after the Undo."""
    prev = standings(8)
    first = penalized(prev, "Blue", -5)
    before, after, rest = undo_frames(qtbot, drawn, monkeypatch, prev, first, at)
    assert_no_jump(before, after, rest)
    opened = [before[3]] + [pen for *_x, pen in after]
    assert 0 < opened[0] < 1 and opened[-1] == 0
    assert all(b <= a + 1e-9 for a, b in zip(opened, opened[1:], strict=False)), opened


def test_an_undo_right_after_the_entry_rests_at_once(qtbot, drawn, monkeypatch):
    """Nothing had landed or moved, so the chips go and the table on screen
    is already the one that stands."""
    chips = record_chips(monkeypatch)
    prev = standings(5)
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", scored(prev, FOUR))
    frame(w, clock, drawn, 0)
    w.set_layout("madison", quiet(copy.deepcopy(prev)))
    chips.clear()
    frame(w, clock, drawn, 16)
    assert not w.pages["madison"].scoring_now() and not chips
    assert at_rest_as(qtbot, w, copy.deepcopy(prev))


def test_a_correction_mid_sprint_moves_from_the_order_on_screen(qtbot, drawn, monkeypatch):
    """A different result for the sprint as it plays: the rows start from
    the order on screen, not from the order the play was going to."""
    prev = standings(5)
    corrected = quiet(scored(prev, {"Orange": 9, "Blue": 1}))
    chips = record_chips(monkeypatch)
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", scored(prev, FOUR))
    was = frame(w, clock, drawn, 300)
    w.set_layout("madison", corrected)
    chips.clear()
    at = frame(w, clock, drawn, 316)
    teams = ["Red", "Blue", "Orange", "Yellow", "Black"]
    for team in teams:
        assert abs(at[team][0].center().y() - was[team][0].center().y()) < 30, team
    assert not chips
    frame(w, clock, drawn, 300 + scorebug.REORDER_MS + 32)
    assert not w.pages["madison"].scoring_now()
    assert at_rest_as(qtbot, w, copy.deepcopy(corrected))


def test_a_second_undo_mid_move_moves_on_from_where_the_first_was_going(qtbot, drawn, monkeypatch):
    from madtracker.board import scorebug

    looks = record_looks(monkeypatch)
    w, clock, prev = after_a_sprint(qtbot, drawn)
    page = w.pages["madison"]
    start = clock.now()
    w.set_layout("madison", copy.deepcopy(prev))
    frame(w, clock, drawn, start + scorebug.REORDER_MS / 2)
    earlier = copy.deepcopy(prev)
    earlier.rows[0].total = 20
    w.set_layout("madison", earlier)
    looks.clear()
    frame(w, clock, drawn, start + scorebug.REORDER_MS * 0.6)
    # From the first move's end, 28, and never from the 33 it left.
    seen = fades(looks)
    assert 0 < seen["28"] < 1 and "33" not in seen
    looks.clear()
    frame(w, clock, drawn, start + scorebug.REORDER_MS)
    seen = fades(looks)
    assert 0 < seen["20"] < 1 and "28" not in seen and "33" not in seen
    assert page.scoring_now()
    frame(w, clock, drawn, start + 2 * scorebug.REORDER_MS)
    assert not page.scoring_now()
    assert at_rest_as(qtbot, w, earlier)


def test_new_scoring_mid_move_settles_it_and_plays(qtbot, drawn, monkeypatch):
    from madtracker.board import scorebug

    chips = record_chips(monkeypatch)
    w, clock, prev = after_a_sprint(qtbot, drawn)
    start = clock.now()
    w.set_layout("madison", copy.deepcopy(prev))
    frame(w, clock, drawn, start + scorebug.REORDER_MS / 2)
    chips.clear()
    w.set_layout("madison", scored(prev, {"Yellow": 2}))
    at = frame(w, clock, drawn, start + scorebug.REORDER_MS / 2 + 100)
    assert [s for s, *_ in chips] == ["+2"]
    # The table it plays on is the one the move was going to.
    assert {"28", "12", "11"} <= set(at) and "33" not in at


def test_a_team_coming_back_on_an_undo_shows_at_once(qtbot, drawn, monkeypatch):
    """An entrant leaving or returning changes the rows themselves, so the
    table shows its new rows at once, as it does with no clock."""
    looks = record_looks(monkeypatch)
    w, clock, prev = after_a_sprint(qtbot, drawn)
    page = w.pages["madison"]
    gone = without_last(scored(prev, {"Red": 5, "Orange": 3}, status="After Sprint 3 of 4"))
    w.set_layout("madison", quiet(gone))
    frame(w, clock, drawn, clock.now() + 2000)
    w.set_layout("madison", copy.deepcopy(prev))
    looks.clear()
    frame(w, clock, drawn, clock.now() + 10)
    assert not page.scoring_now()
    assert {op for _s, op, _dx in looks} == {1.0}
    assert at_rest_as(qtbot, w, copy.deepcopy(prev))


def test_a_headless_undo_leaves_nothing_to_move(qtbot, drawn):
    prev = standings(5)
    w = render(qtbot, "madison", prev)
    w.set_layout("madison", scored(prev, {"Red": 5, "Orange": 13}))
    w.set_layout("madison", quiet(standings(5)))
    page = w.pages["madison"]
    assert not page.scoring_now() and page._queue.playing(0.0) is None
    assert at_rest_as(qtbot, w, quiet(standings(5)))


def test_a_redraw_mid_sequence_leaves_it_playing(qtbot, drawn):
    """A staging click redraws the board with the same table; the sprint keeps playing."""
    from madtracker.board import scorebug

    prev = standings(5)
    data = scored(prev, {"Red": 5, "Orange": 3})
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    frame(w, clock, drawn, 500)
    w.set_layout("madison", quiet(data))
    at = frame(w, clock, drawn, 600)
    assert "+5" in at and w.pages["madison"].scoring_now()
    assert "+3" in frame(w, clock, drawn, scorebug.STEP_GAP_MS + 100)


def status_only(data: P.Standings, status: str) -> P.Standings:
    """``data`` with only the race's status changed, as Mark Final, Reopen, or End Race sends it."""
    out = quiet(copy.deepcopy(data))
    out.header = replace(out.header, status=status)
    return out


@pytest.mark.parametrize("statuses", [["Final"], ["Final", "Provisional"]], ids=["final", "reopen"])
def test_a_status_change_mid_sequence_leaves_it_playing(qtbot, drawn, monkeypatch, statuses):
    """Mark Final, and Reopen, as the final sprint plays: the top bar takes
    each status at once, every chip still plays, and the table rests as a
    fresh board fed the last payload."""
    chips = record_chips(monkeypatch)
    prev = standings(5)
    data = scored(prev, {"Red": 5, "Orange": 3, "Yellow": 2}, status="Provisional")
    w, clock = playing(qtbot, prev)
    page = w.pages["madison"]
    w.set_layout("madison", data)
    frame(w, clock, drawn, 300)
    for i, status in enumerate(statuses):
        last = status_only(data, status)
        w.set_layout("madison", last)
        at = frame(w, clock, drawn, 400 + 100 * i)
        assert w.top_bar.header.status == status and status.upper() in at
        assert page.scoring_now()
    frame(w, clock, drawn, 2 * scorebug.STEP_GAP_MS + 100)
    assert [s for s, *_ in dict.fromkeys(chips)] == ["+5", "+3", "+2"]
    frame(w, clock, drawn, 2 * scorebug.STEP_GAP_MS + SETTLED)
    assert not page.scoring_now()
    assert at_rest_as(qtbot, w, last)


def test_an_undo_after_a_reopen_mid_sequence_rests_on_the_table_before_the_sprint(
    qtbot, drawn, monkeypatch
):
    """The Undo of the sprint that decided the race, after a Reopen, before
    any of its totals land: the chips go, and the table on screen is the
    one that stands, so nothing moves but the totals the chips hid, which
    come back in over UNVEIL_MS."""
    from madtracker.board.pages import UNVEIL_MS

    chips = record_chips(monkeypatch)
    prev = standings(5)
    data = scored(prev, {"Red": 5, "Orange": 3}, status="Provisional")
    w, clock = playing(qtbot, prev)
    page = w.pages["madison"]
    w.set_layout("madison", data)
    frame(w, clock, drawn, 200)
    w.set_layout("madison", status_only(data, "Final"))
    w.set_layout("madison", status_only(data, "Provisional"))
    at = frame(w, clock, drawn, 300)
    assert page.scoring_now()
    w.set_layout("madison", copy.deepcopy(prev))
    chips.clear()
    # Nothing had landed or moved, so the table on screen is the one that stands.
    after = frame(w, clock, drawn, 316)
    assert not chips
    assert all(after[name][0] == at[name][0] for name in RIDERS)
    frame(w, clock, drawn, 300 + UNVEIL_MS + 16)
    assert not chips
    assert at_rest_as(qtbot, w, prev)
    frame(w, clock, drawn, 300 + scorebug.REORDER_MS + 16)
    assert not page.scoring_now()
    assert at_rest_as(qtbot, w, prev)


def test_a_status_change_with_a_correction_mid_sequence_moves_quietly_then_glides(
    qtbot, drawn, monkeypatch
):
    """Mark Final with a correction as the deciding sprint plays: the play
    stops and the table moves quietly, its places held as numbers, and the
    place column glides to ordinals a beat after the move ends."""
    chips = record_chips(monkeypatch)
    prev = standings(5)
    data = scored(prev, {"Red": 5, "Orange": 3}, status="Provisional")
    w, clock = playing(qtbot, prev)
    page = w.pages["madison"]
    w.set_layout("madison", data)
    frame(w, clock, drawn, 200)
    final = status_only(data, "Final")
    final.rows[-1].total += 1
    w.set_layout("madison", final)
    assert page.scoring_now() and page._queue.playing(clock.now()).quiet
    chips.clear()
    at = frame(w, clock, drawn, 200 + scorebug.REORDER_MS / 2)
    assert not chips and not ORDINALS & set(at)
    moved = 200 + scorebug.REORDER_MS
    at = frame(w, clock, drawn, moved + scorebug.GLIDE_BEAT_MS - 16)
    assert not ORDINALS & set(at)
    frame(w, clock, drawn, moved + scorebug.GLIDE_BEAT_MS + scorebug.REORDER_MS + 16)
    assert at_rest_as(qtbot, w, final)


def test_a_status_change_mid_move_leaves_it_moving(qtbot, drawn, monkeypatch):
    """An Undo moving quietly as the race is marked final moves on to its end."""
    looks = record_looks(monkeypatch)
    prev = standings(5, status="Provisional")
    w, clock = playing(qtbot, prev)
    page = w.pages["madison"]
    lowered = quiet(copy.deepcopy(prev))
    lowered.rows[0].total = 20
    w.set_layout("madison", lowered)
    frame(w, clock, drawn, scorebug.REORDER_MS / 4)
    final = status_only(lowered, "Final")
    w.set_layout("madison", final)
    looks.clear()
    frame(w, clock, drawn, scorebug.REORDER_MS / 2)
    seen = fades(looks)
    assert page.scoring_now() and "28" not in seen and 0 < seen["20"] < 1
    frame(w, clock, drawn, 2 * scorebug.REORDER_MS)
    assert not page.scoring_now()
    assert at_rest_as(qtbot, w, final)


def test_a_status_change_that_decides_the_race_mid_sequence_holds_the_places_until_it_ends(
    qtbot, drawn, monkeypatch
):
    """End Race as a sprint plays: the stamp shows at once, while the places
    stay numbers and the rows hold still until the play ends; the table then
    rests as a fresh board fed the decided payload."""
    chips = record_chips(monkeypatch)
    prev = standings(5)
    data = scored(prev, {"Red": 5, "Orange": 3, "Yellow": 2}, status="After Sprint 3 of 4")
    w, clock = playing(qtbot, prev)
    page = w.pages["madison"]
    w.set_layout("madison", data)
    before = frame(w, clock, drawn, 300)
    ended = status_only(data, "Provisional")
    w.set_layout("madison", ended)
    at = frame(w, clock, drawn, 400)
    assert "PROVISIONAL" in at and page.scoring_now()
    assert "1" in at and "1st" not in at
    for name in RIDERS:
        assert at[name][0].x() == before[name][0].x()
    frame(w, clock, drawn, 2 * scorebug.STEP_GAP_MS + 100)
    assert "+2" in {s for s, *_ in chips}
    frame(w, clock, drawn, 2 * scorebug.STEP_GAP_MS + SETTLED)
    assert not page.scoring_now()
    assert at_rest_as(qtbot, w, ended)


ORDINALS = {"1st", "2nd", "3rd", "4th", "5th"}
# A three-team sprint that keeps the order: its last total lands here, and the play ends.
THREE_LAND = 2 * scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS + scorebug.SWAP_MS


def frames_through(w, clock, drawn, chips, start: float, end: float) -> list[tuple]:
    """Each 16 ms frame from ``start`` to ``end``: what it draws, and whether a chip
    shows or anything plays in it."""
    from madtracker.board.motion import FRAME_MS

    page = w.pages[w.layout_name()]
    out = []
    at = start
    while at <= end:
        chips.clear()
        seen = frame(w, clock, drawn, at)
        out.append((at, seen, bool(chips), page.scoring_now()))
        at += FRAME_MS
    return out


def assert_glides(xs: list[float], start: float, end: float) -> None:
    """``xs``, one a frame, run from ``start`` to ``end`` with no cut.

    Some frame stands strictly between the two, and no frame moves more
    than a fifth of the way: the reorder's ease moves at most three
    times its mean pace, under a tenth of the way in 16 ms of a 500 ms
    glide, and the side fade's at most one and a half times, under a
    tenth of 300 ms.
    """
    assert xs[0] == pytest.approx(start, abs=0.5) and xs[-1] == pytest.approx(end, abs=0.5)
    lo, hi = sorted((start, end))
    assert any(lo + 1 < x < hi - 1 for x in xs)
    assert max(abs(b - a) for a, b in zip(xs, xs[1:], strict=False)) < (hi - lo) / 5


def name_x(seen: dict) -> float:
    return seen["Okafor"][0].x()


@pytest.mark.parametrize(
    "decided_by", ["end_race", "final_sprint"], ids=["end race early", "the final sprint"]
)
def test_a_race_decided_mid_sprint_holds_its_place_column_then_glides_it_to_ordinals(
    qtbot, drawn, monkeypatch, decided_by
):
    """End Race Early as a sprint plays, or the final sprint itself: under
    every chip and while the play runs the places stay numbers and every
    row's left end holds still. Once the play ends the rows' left end, block
    and names slide right over REORDER_MS as each place crossfades from its
    number to its ordinal, never in one frame, and the table rests as a
    fresh board fed the decided payload."""
    chips = record_chips(monkeypatch)
    prev = standings(5)
    changes = {"Red": 5, "Orange": 3, "Yellow": 2}
    w, clock = playing(qtbot, prev)
    page = w.pages["madison"]
    before = name_x(frame(w, clock, drawn, 0))
    if decided_by == "final_sprint":
        decided = scored(prev, changes, status="Provisional")
        w.set_layout("madison", decided)
        start = 0
    else:
        w.set_layout("madison", scored(prev, changes, status="After Sprint 3 of 4"))
        frame(w, clock, drawn, 300)
        decided = status_only(scored(prev, changes, status="After Sprint 3 of 4"), "Provisional")
        w.set_layout("madison", decided)
        start = 300
    end = THREE_LAND + scorebug.GLIDE_BEAT_MS + scorebug.REORDER_MS + 16
    frames = frames_through(w, clock, drawn, chips, start, end)
    assert not page.scoring_now()
    assert any(chip for _ms, _seen, chip, _playing in frames)
    for ms, seen, chip, playing_now in frames:
        if chip or playing_now:
            assert not ORDINALS & set(seen), ms
            assert name_x(seen) == before, ms
    xs = [name_x(seen) for _ms, seen, *_ in frames]
    fresh = render(qtbot, "madison", copy.deepcopy(decided))
    drawn.clear()
    fresh.grab()
    after = next(r.x() for s, r, *_ in drawn if s == "Okafor")
    column = next(r.width() for s, r, *_ in drawn if s == "2nd")
    assert after > before + 100
    assert_glides(xs, before, after)
    # Each place crossfades in its spot: midway both words stand, and an
    # ordinal always has the room it has at rest, so none is cut.
    assert any({"1", "1st"} <= set(seen) for _ms, seen, *_ in frames)
    for _ms, seen, *_ in frames:
        assert all(seen[o][0].width() >= column for o in ORDINALS & set(seen))
    assert at_rest_as(qtbot, w, copy.deepcopy(decided))


@pytest.mark.parametrize("status", ["Provisional", "Final"])
def test_a_reopened_race_glides_its_place_column_back_to_numbers(qtbot, drawn, monkeypatch, status):
    """Reopen, or Undo of End Race, with nothing playing: the glide back to
    numbers starts at once and takes REORDER_MS, and rests as a fresh board."""
    chips = record_chips(monkeypatch)
    decided = standings(5, status=status)
    w, clock = playing(qtbot, decided)
    before = name_x(frame(w, clock, drawn, 0))
    running = status_only(decided, "After Sprint 4 of 4")
    w.set_layout("madison", running)
    frames = frames_through(w, clock, drawn, chips, 0, scorebug.REORDER_MS + 16)
    xs = [name_x(seen) for _ms, seen, *_ in frames]
    assert xs[1] < before
    fresh = render(qtbot, "madison", copy.deepcopy(running))
    drawn.clear()
    fresh.grab()
    after = next(r.x() for s, r, *_ in drawn if s == "Okafor")
    assert_glides(xs, before, after)
    assert any({"1", "1st"} <= set(seen) for _ms, seen, *_ in frames)
    assert at_rest_as(qtbot, w, copy.deepcopy(running))


def test_the_undo_of_the_sprint_that_decided_the_race_moves_quietly_then_glides_back(
    qtbot, drawn, monkeypatch
):
    """The Undo of the final sprint: the rows slide back and the totals dip
    to the ones that stand, with no frame a cut, while the places keep
    their ordinals and the place column holds still. A beat after the move
    ends, the place column glides back to numbers, and the table rests as
    a fresh board fed the Undo's payload."""
    chips = record_chips(monkeypatch)
    marks = record_opacities(monkeypatch)
    prev = standings(5, status="After Sprint 3 of 4")
    decided = scored(prev, {"Orange": 10, "Yellow": 8}, status="Provisional")
    w, clock = playing(qtbot, prev)
    page = w.pages["madison"]
    w.set_layout("madison", decided)
    at = frame(w, clock, drawn, 10000)
    assert not page.scoring_now() and "2nd" in at
    was_y, was_x = at["Kowalczyk"][0].center().y(), name_x(at)
    total_right = at["21"][0].right()
    start = clock.now()
    w.set_layout("madison", copy.deepcopy(prev))
    moved = start + scorebug.REORDER_MS
    end = moved + scorebug.GLIDE_BEAT_MS + scorebug.REORDER_MS
    ys, xs, totals, at_ms = [], [], [], start
    while at_ms <= end + 16:
        chips.clear()
        marks.clear()
        seen = frame(w, clock, drawn, at_ms)
        assert not chips, at_ms
        if at_ms <= moved + 16:
            ys.append(seen["Kowalczyk"][0].center().y())
            keep = lambda s, r: s in ("21", "11") and abs(r.right() - total_right) < 1  # noqa: E731
            totals.append(strongest(marks, keep))
        if at_ms <= moved + scorebug.GLIDE_BEAT_MS:
            assert name_x(seen) == was_x and "2nd" in seen, at_ms
        xs.append(name_x(seen))
        at_ms += 16
    fresh = render(qtbot, "madison", copy.deepcopy(prev))
    drawn.clear()
    fresh.grab()
    back_y = next(r.center().y() for s, r, *_ in drawn if s == "Kowalczyk")
    back_x = next(r.x() for s, r, *_ in drawn if s == "Okafor")
    assert back_y > was_y + 100
    assert_glides(ys, was_y, back_y)
    assert_dips(totals, "21", "11")
    assert back_x < was_x - 100
    assert_glides(xs, was_x, back_x)
    assert not page.scoring_now()
    assert at_rest_as(qtbot, w, copy.deepcopy(prev))


def test_the_place_column_glides_a_beat_after_the_play_and_eases_in(qtbot, drawn, monkeypatch):
    """The final sprint, with no reorder: the place column holds still for
    GLIDE_BEAT_MS after the last total lands, then glides, its first frames
    slower than its middle ones, and reaches the decided look inside a second."""
    chips = record_chips(monkeypatch)
    prev = standings(5)
    decided = scored(prev, {"Red": 5, "Orange": 3, "Yellow": 2}, status="Provisional")
    w, clock = playing(qtbot, prev)
    before = name_x(frame(w, clock, drawn, 0))
    w.set_layout("madison", decided)
    glide = THREE_LAND + scorebug.GLIDE_BEAT_MS
    frames = frames_through(w, clock, drawn, chips, 0, glide + scorebug.REORDER_MS + 16)
    xs = {ms: name_x(seen) for ms, seen, *_ in frames}
    assert all(x == before for ms, x in xs.items() if ms <= glide)
    moving = [xs[ms + 16] - xs[ms] for ms in xs if glide <= ms and ms + 16 in xs]
    steps = [abs(d) for d in moving]
    mid = len(steps) // 2
    assert steps[0] < steps[mid] / 4 and steps[1] < steps[mid] / 2
    assert steps[-1] < steps[mid] / 4
    assert glide + scorebug.REORDER_MS - THREE_LAND < 1000
    assert at_rest_as(qtbot, w, copy.deepcopy(decided))


def test_a_play_that_comes_while_the_place_column_glides_waits_for_it(qtbot, drawn, monkeypatch):
    """End Race Early, its Undo 200 ms in, and a sprint 100 ms after that:
    the place column finishes its glide back before the sprint's first
    chip, so no column moves in a frame that draws a chip; the chip waits
    only for the rest of the glide (here 400 ms of it). The table rests as
    a fresh board."""
    chips = record_chips(monkeypatch)
    prev = standings(5)
    w, clock = playing(qtbot, prev)
    frame(w, clock, drawn, 0)
    w.set_layout("madison", status_only(prev, "Provisional"))
    frame(w, clock, drawn, 200)
    w.set_layout("madison", status_only(prev, "After Sprint 2 of 4"))
    frame(w, clock, drawn, 300)
    data = scored(prev, {"Black": 40, "Orange": 9}, status="After Sprint 3 of 4")
    w.set_layout("madison", data)
    frames = frames_through(w, clock, drawn, chips, 300, 300 + 4000)
    first = next(ms for ms, _seen, chip, _p in frames if chip)
    assert first - 300 <= scorebug.REORDER_MS
    xs = [name_x(seen) if "Okafor" in seen else None for _ms, seen, *_ in frames]
    for i, (ms, _seen, chip, _p) in enumerate(frames):
        if chip and i:
            assert xs[i] == xs[i - 1], ms
    assert not w.pages["madison"].scoring_now()
    assert at_rest_as(qtbot, w, copy.deepcopy(data))


@pytest.mark.parametrize("kind", ["sprint", "lap_gained"])
def test_the_first_scores_places_fade_in_from_blank_as_its_last_total_lands(
    qtbot, drawn, monkeypatch, kind
):
    """The zero table shows no places, since every team is level at 0. As
    the last total rises in, the places fade in from blank, all at one
    strength, the leader's in the accent, in the column the table keeps at
    rest; then the table rests as a fresh board."""
    from madtracker.board import theme as t

    w, clock, _prev, data = turning(qtbot)
    if kind == "lap_gained":
        data = scored(zero_table(5), {"Red": 20}, kind="lap_gained", laps={"Red": 1})
    marks = record_paint(monkeypatch)
    fresh = render(qtbot, "madison", copy.deepcopy(data))
    column = min((r for s, r, *_ in marks if s == "1"), key=lambda r: r.x())

    def places() -> list[tuple[str, float]]:
        return [
            (s, op) for s, r, op, *_ in marks if r.x() == column.x() and r.width() == column.width()
        ]

    rest = sorted(s for s, _op in places())
    assert rest == ["1", "2", "3", "4", "5"]
    w.set_layout("madison", data)
    steps = len(data.scored.keys)
    land = turn_ms() + (steps - 1) * scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS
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
    assert not w.pages["madison"].scoring_now()
    assert w.grab().toImage() == fresh.grab().toImage()


def test_a_headless_board_words_a_decided_race_at_once(qtbot, drawn):
    w = render(qtbot, "madison", standings(5))
    decided = status_only(standings(5), "Provisional")
    w.set_layout("madison", decided)
    assert at_rest_as(qtbot, w, copy.deepcopy(decided))


def laps_right(seen: dict) -> float:
    """The right edge of Red's laps figure, the column left of PENALTY."""
    return seen["+1L"][0].right()


def penalized(prev: P.Standings, team: str, points: int) -> P.Standings:
    data = scored(prev, {team: points}, kind="penalty")
    row = next(r for r in data.rows if r.entry.team == team)
    row.penalty += points
    return data


def test_the_first_penalty_glides_its_column_open_and_an_undo_glides_it_shut(
    qtbot, drawn, monkeypatch
):
    """The first penalty opens its column over SIDE_FADE_MS from its step's
    start, as its figure fades in: the laps to its left slide, never in one
    frame. A second penalty moves nothing. The Undo of both closes it over
    the quiet move as the figure fades out. Each rests as a fresh board."""
    chips = record_chips(monkeypatch)
    looks = record_looks(monkeypatch)
    prev = standings(5)
    w, clock = playing(qtbot, prev)
    shut = laps_right(frame(w, clock, drawn, 0))
    first = penalized(prev, "Yellow", -5)
    w.set_layout("madison", first)
    frames = frames_through(w, clock, drawn, chips, 0, scorebug.SIDE_FADE_MS + 32)
    xs = [laps_right(seen) for _ms, seen, *_ in frames]
    fresh = render(qtbot, "madison", copy.deepcopy(first))
    drawn.clear()
    fresh.grab()
    opened = next(r.right() for s, r, *_ in drawn if s == "+1L")
    assert opened < shut - 100
    assert_glides(xs, shut, opened)
    frame(w, clock, drawn, SETTLED)
    assert at_rest_as(qtbot, w, copy.deepcopy(first))

    second = penalized(first, "Blue", -2)
    start = clock.now()
    w.set_layout("madison", second)
    frames = frames_through(w, clock, drawn, chips, start, start + scorebug.SIDE_FADE_MS + 32)
    assert {laps_right(seen) for _ms, seen, *_ in frames} == {opened}

    frame(w, clock, drawn, start + SETTLED)
    start = clock.now()
    w.set_layout("madison", quiet(copy.deepcopy(prev)))
    looks.clear()
    frames = frames_through(w, clock, drawn, chips, start, start + scorebug.REORDER_MS + 16)
    assert_glides([laps_right(seen) for _ms, seen, *_ in frames], opened, shut)
    assert 0 < fades(looks)["−5"] < 1
    assert at_rest_as(qtbot, w, copy.deepcopy(prev))


def test_a_race_switch_mid_sequence_plays_nothing(qtbot, drawn):
    prev = standings(5)
    data = scored(prev, {"Red": 5, "Orange": 3})
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    frame(w, clock, drawn, 500)
    other = scored(standings(5), {"Blue": 4})
    other.header.race_id = 2
    w.set_layout("madison", other)
    at = frame(w, clock, drawn, 600)
    assert not {"+5", "+3", "+4"} & set(at) and "21" in at
    # Back to the first race: the board last showed another, so its next sprint lands quietly.
    w.set_layout("madison", scored(data, {"Yellow": 2}))
    at = frame(w, clock, drawn, 700)
    assert "+2" not in at and "8" in at
    assert not w.pages["madison"].scoring_now()


def test_another_data_file_plays_nothing_from_the_last_files_races(qtbot, drawn):
    """Race ids are a file's own: after another file opens, a race with the
    same id as one shown before starts with no memory of it."""
    prev = standings(5)
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", scored(prev, {"Red": 5}))
    frame(w, clock, drawn, 100)
    w.forget_races()
    assert not w.pages["madison"].scoring_now()
    w.set_layout("madison", scored(prev, {"Orange": 3}))
    at = frame(w, clock, drawn, 200)
    assert "+3" not in at and "+5" not in at and "14" in at


def test_a_team_scoring_off_the_shown_page_turns_the_table_to_it(qtbot, drawn):
    from madtracker.board import scorebug

    pink = [surname(NAMES[b]) for b in key("Pink")]
    prev = standings(12)
    # Pink is on the second page, and its lap takes it to the first.
    w, clock = playing(qtbot, prev)
    assert not set(pink) & set(frame(w, clock, drawn, 50))
    w.set_layout("madison", scored(prev, {"Pink": 20}, kind="lap_gained", laps={"Pink": 1}))
    at = frame(w, clock, drawn, 100)
    assert "+20" in at and set(pink) <= set(at)
    assert w.pages["madison"].scoring_now()
    # A sprint scored on both pages, one team on each, plays on the earlier page.
    w2, clock2 = playing(qtbot, prev)
    w2._turn_page()
    w2.set_layout("madison", scored(prev, {"Red": 5, "Pink": 3}))
    assert "+5" in frame(w2, clock2, drawn, 100)
    assert "+3" not in frame(w2, clock2, drawn, scorebug.STEP_GAP_MS + 100)


def ladder() -> P.Standings:
    """Twelve teams on two pages of six, each total two below the one above."""
    rows = [
        P.StandingRow(rank=i + 1, entry=team(*TEAMS[i]), sprints=[], laps=0, total=60 - 2 * i)
        for i in range(12)
    ]
    header = P.Header("2 Mile Madison", "Group A", "After Sprint 2 of 4")
    return P.Standings(header=header, sprint_count=4, rows=rows, current_sprint=2)


def team_y(at: dict, color: str) -> float:
    """The middle of ``color``'s row as drawn, by its first rider's surname."""
    return at[surname(NAMES[key(color)[0]])][0].center().y()


def on_page(qtbot, prev, page: int):
    """A clocked twelve-team board showing ``prev`` on ``page`` (0 or 1)."""
    w, clock = playing(qtbot, prev)
    for _ in range(page):
        w._turn_page()
    return w, clock


def rest_on(qtbot, data, page: int):
    """The board a fresh feed of ``data`` draws on ``page``, with no clock."""
    fresh = render(qtbot, "madison", quiet(copy.deepcopy(data)))
    for _ in range(page):
        fresh._turn_page()
    return fresh.grab().toImage()


ONE_STEP = scorebug.SWAP_AT_MS + scorebug.SWAP_MS


def test_a_team_rising_off_the_page_in_view_leaves_over_the_top(qtbot, drawn, monkeypatch):
    """Seen from the second page, a team whose lap takes it to the first
    slides up and off the top, and the first page's last team, pushed
    down a place, comes in over the top. At rest the board is a fresh one."""
    chips = record_chips(monkeypatch)
    prev = ladder()
    data = scored(prev, {"Silver": 20}, kind="lap_gained", laps={"Silver": 1})
    w, clock = on_page(qtbot, prev, 1)
    w.set_layout("madison", data)
    at = frame(w, clock, drawn, 100)
    assert [c[0] for c in chips] == ["+20"]
    start, top = team_y(at, "Silver"), team_y(at, "Purple")
    pitch = team_y(at, "White") - top
    # Green waits above the page, a slot over its top row.
    assert team_y(at, "Green") == pytest.approx(top - pitch, abs=1)
    mid = frame(w, clock, drawn, ONE_STEP + scorebug.REORDER_MS / 2)
    assert team_y(mid, "Silver") < start
    assert top - pitch < team_y(mid, "Green") < top
    end = frame(w, clock, drawn, ONE_STEP + scorebug.REORDER_MS - 1)
    assert team_y(end, "Silver") < top - 0.9 * pitch
    assert team_y(end, "Green") == pytest.approx(top, abs=2)
    frame(w, clock, drawn, ONE_STEP + scorebug.REORDER_MS + 50)
    assert not w.pages["madison"].scoring_now() and w.pages["madison"].shown_page() == 1
    assert w.grab().toImage() == rest_on(qtbot, data, 1)
    # The Undo, quiet, brings Silver back over the top and Green leaves the same way.
    w.set_layout("madison", quiet(prev))
    at = frame(w, clock, drawn, clock.now() + 1)
    assert team_y(at, "Silver") < top and team_y(at, "Green") == pytest.approx(top, abs=2)
    mid = frame(w, clock, drawn, clock.now() + scorebug.REORDER_MS / 2)
    assert team_y(mid, "Green") < top and team_y(mid, "Silver") > top - pitch
    frame(w, clock, drawn, clock.now() + scorebug.REORDER_MS)
    assert w.grab().toImage() == rest_on(qtbot, prev, 1)


def test_a_team_rising_onto_the_page_in_view_comes_up_from_below(qtbot, drawn, monkeypatch):
    """Seen from the first page, a second-page team that scores its way to
    the lead rises in from under the last row, and the team it pushes off
    the page leaves the same way."""
    chips = record_chips(monkeypatch)
    prev = ladder()
    data = scored(prev, {"Blue": 5, "Red": 3, "Silver": 30})
    w, clock = on_page(qtbot, prev, 0)
    w.set_layout("madison", data)
    at = frame(w, clock, drawn, 100)
    top, last = team_y(at, "Blue"), team_y(at, "Green")
    pitch = team_y(at, "Red") - top
    assert team_y(at, "Silver") == pytest.approx(last + pitch, abs=1)
    frame(w, clock, drawn, scorebug.STEP_GAP_MS + 100)
    assert {c[0] for c in chips} == {"+5", "+3"}
    reorder = scorebug.STEP_GAP_MS + ONE_STEP
    mid = frame(w, clock, drawn, reorder + scorebug.REORDER_MS / 2)
    assert top < team_y(mid, "Silver") < last
    assert team_y(mid, "Green") > last
    frame(w, clock, drawn, reorder + scorebug.REORDER_MS + 50)
    assert w.grab().toImage() == rest_on(qtbot, data, 0)


def test_a_team_falling_off_a_page_leaves_below_and_comes_in_over_the_top(qtbot, drawn):
    """A penalty seen from the first page sends Black off the bottom; the
    same fall moved quietly, seen from the second page, brings it in over
    the top while the team that rises leaves over the top."""
    prev = ladder()
    penalized = scored(prev, {"Black": -20}, kind="penalty")
    w, clock = on_page(qtbot, prev, 0)
    w.set_layout("madison", penalized)
    at = frame(w, clock, drawn, 100)
    start, last = team_y(at, "Black"), team_y(at, "Green")
    mid = frame(w, clock, drawn, ONE_STEP + scorebug.REORDER_MS / 2)
    assert team_y(mid, "Black") > start
    end = frame(w, clock, drawn, ONE_STEP + scorebug.REORDER_MS - 1)
    assert team_y(end, "Black") > last
    # The same fall, quiet (a correction), from the second page.
    w2, clock2 = on_page(qtbot, prev, 1)
    w2.set_layout("madison", quiet(penalized))
    at = frame(w2, clock2, drawn, 0)
    top = team_y(at, "Purple")
    pitch = team_y(at, "White") - top
    assert team_y(at, "Black") == pytest.approx(top - pitch, abs=2)
    mid = frame(w2, clock2, drawn, scorebug.REORDER_MS / 2)
    assert team_y(mid, "Purple") < top and team_y(mid, "Black") > top - pitch
    frame(w2, clock2, drawn, scorebug.REORDER_MS + 50)
    assert w2.grab().toImage() == rest_on(qtbot, penalized, 1)


def test_a_sprint_plays_on_the_page_that_holds_most_of_its_scorers(qtbot, drawn, monkeypatch):
    """From the first page, a sprint that two second-page teams and one
    first-page team score turns the table to the second page and plays
    their chips there; the first-page team updates quietly."""
    chips = record_chips(monkeypatch)
    prev = ladder()
    data = scored(prev, {"Pink": 5, "Silver": 3, "Blue": 2}, status="After Sprint 3 of 4")
    w, clock = on_page(qtbot, prev, 0)
    page = w.pages["madison"]
    w.set_layout("madison", data)
    assert page.turned_for_score
    at = frame(w, clock, drawn, 100)
    assert "+5" in at and surname(NAMES[key("Pink")[0]]) in at
    assert surname(NAMES[key("Blue")[0]]) not in at
    frame(w, clock, drawn, scorebug.STEP_GAP_MS + 100)
    frame(w, clock, drawn, 2 * scorebug.STEP_GAP_MS + 100)
    assert {c[0] for c in chips} == {"+5", "+3"}
    frame(w, clock, drawn, 6000)
    assert not page.scoring_now() and page.shown_page() == 1
    assert w.grab().toImage() == rest_on(qtbot, data, 1)


@pytest.mark.parametrize("status", ["Final", "Provisional"])
def test_a_status_change_keeps_the_page_in_view(qtbot, drawn, monkeypatch, status):
    """Mark Final, Reopen, or End Race Early as a sprint plays on the
    second page: the play ends there and the page stays, so its teams
    read what they just watched land; at rest the same holds."""
    record_chips(monkeypatch)
    prev = ladder()
    data = scored(prev, {"Pink": 5, "Silver": 3, "Blue": 2}, status="After Sprint 3 of 4")
    w, clock = on_page(qtbot, prev, 1)
    page = w.pages["madison"]
    w.set_layout("madison", data)
    frame(w, clock, drawn, 300)
    last = status_only(data, status)
    w.set_layout("madison", last)
    assert page.scoring_now() and page.shown_page() == 1
    frame(w, clock, drawn, 6000)
    assert not page.scoring_now() and page.shown_page() == 1
    w.set_layout("madison", status_only(data, "After Sprint 3 of 4"))
    assert page.shown_page() == 1


def test_a_sprint_whose_page_is_in_view_keeps_it(qtbot, drawn, monkeypatch):
    chips = record_chips(monkeypatch)
    prev = ladder()
    data = scored(prev, {"Pink": 5, "Silver": 3, "Blue": 2}, status="After Sprint 3 of 4")
    w, clock = on_page(qtbot, prev, 1)
    page = w.pages["madison"]
    w.set_layout("madison", data)
    assert not page.turned_for_score and page.shown_page() == 1
    for at in (100, scorebug.STEP_GAP_MS + 100, 2 * scorebug.STEP_GAP_MS + 100):
        frame(w, clock, drawn, at)
    assert {c[0] for c in chips} == {"+5", "+3"}


def test_a_sprint_tied_across_pages_plays_on_the_earlier_page(qtbot, drawn, monkeypatch):
    chips = record_chips(monkeypatch)
    prev = ladder()
    data = scored(prev, {"Pink": 5, "Blue": 3}, status="After Sprint 3 of 4")
    w, clock = on_page(qtbot, prev, 1)
    w.set_layout("madison", data)
    frame(w, clock, drawn, scorebug.STEP_GAP_MS + 100)
    assert {c[0] for c in chips} == {"+3"} and w.pages["madison"].shown_page() == 0


def test_a_turn_to_show_a_score_starts_the_pagers_count_over(qtbot, drawn):
    """A lap with no new header turns the table to its team's page, and the
    pager counts its six seconds from that turn, on the TV and the preview alike."""
    from PySide6.QtCore import Qt

    from madtracker.board.motion import ManualClock
    from madtracker.board.window import BoardCanvas, ScoreboardWindow

    prev = ladder()
    data = scored(prev, {"Silver": 20}, kind="lap_gained", laps={"Silver": 1})
    clock = ManualClock()
    boards = []
    for canvas in (ScoreboardWindow("Test Velodrome", "Test Event"), BoardCanvas()):
        qtbot.addWidget(canvas)
        canvas.resize(1920, 1080)
        canvas.set_clock(clock)
        canvas._pager.setTimerType(Qt.TimerType.PreciseTimer)
        canvas.set_layout("madison", prev)
        canvas._pager.start()
        boards.append(canvas)
    qtbot.wait(400)
    for canvas in boards:
        assert canvas._pager.remainingTime() < canvas.PAGE_MS - 300
        canvas.set_layout("madison", data)
        assert canvas.pages["madison"].shown_page() == 1
        assert canvas._pager.remainingTime() > canvas.PAGE_MS - 100
    clock.advance(200)
    seen = []
    for canvas in boards:
        drawn.clear()
        canvas.grab()
        seen.append([(s, QRectF(r).getRect(), px, c) for s, r, px, c in drawn])
    assert seen[0] == seen[1] and any(s == "+20" for s, *_ in seen[0])


def test_queued_sprints_each_play_on_their_own_page(qtbot, drawn, monkeypatch):
    """Two entries waiting: each plays on the page that holds most of its
    scorers in the order the one ahead leaves, at the speed of the queue."""
    chips = record_chips(monkeypatch)
    prev = ladder()
    a = scored(prev, {"Pink": 5, "Silver": 3}, status="After Sprint 3 of 4")
    b = scored(a, {"Red": 5, "Orange": 3}, status="After Sprint 4 of 4")
    w, clock = on_page(qtbot, prev, 0)
    page = w.pages["madison"]
    w.set_layout("madison", a)
    frame(w, clock, drawn, 50)
    w.set_layout("madison", b)
    at = frame(w, clock, drawn, 100)
    assert surname(NAMES[key("Pink")[0]]) in at and surname(NAMES[key("Red")[0]]) not in at
    first = scorebug.duration(page._queue.playing(clock.now()))
    chips.clear()
    at = frame(w, clock, drawn, first + 100)
    assert surname(NAMES[key("Red")[0]]) in at and [c[0] for c in chips] == ["+5"]
    frame(w, clock, drawn, first + 6000)
    assert not page.scoring_now() and page.shown_page() == 0
    assert w.grab().toImage() == rest_on(qtbot, b, 0)


def test_a_resize_mid_sequence_ends_on_the_new_sizes_end_picture(qtbot, drawn):
    prev = standings(5)
    data = scored(prev, {"Red": 5, "Orange": 13})
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    frame(w, clock, drawn, 500)
    w.resize(1280, 720)
    frame(w, clock, drawn, 900)
    frame(w, clock, drawn, SETTLED)
    got = sorted((s, QRectF(r).getRect(), px, c) for s, r, px, c in drawn)
    drawn.clear()
    render(qtbot, "madison", quiet(data), size=(1280, 720))
    want = sorted((s, QRectF(r).getRect(), px, c) for s, r, px, c in drawn)
    assert got == want


@pytest.mark.usefixtures("rotating")
def test_the_rotation_pauses_during_a_sequence_and_restarts_on_names(qtbot, drawn, monkeypatch):
    from madtracker.board import rotation, scorebug

    bands = record_bands(monkeypatch)
    prev = standings(5)
    data = scored(prev, {"Black": 20}, kind="lap_gained", laps={"Black": 1})
    w, clock = playing(qtbot, prev)
    page = w.pages["madison"]
    start = rotation.NAMES_MS - 100
    frame(w, clock, drawn, start)
    w.set_layout("madison", data)
    assert page.scoring_now() and page._ticker._timer.isActive()
    # The change to color would be under way by now; the names view holds.
    bands.clear()
    frame(w, clock, drawn, start + 1000)
    assert {s for _r, s, _z in bands} == {0.0}
    # When the scoring ends the rotation starts over on the names view,
    # from the moment the last total landed, not from the next paint.
    drained = start + scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    bands.clear()
    frame(w, clock, drawn, start + 2000)
    assert not page.scoring_now()
    assert {s for _r, s, _z in bands} == {0.0}
    assert page.since() == pytest.approx(start + 2000 - drained)
    assert page.wake_in() == pytest.approx(rotation.NAMES_MS - (start + 2000 - drained), abs=1)
    bands.clear()
    frame(w, clock, drawn, drained + rotation.NAMES_MS + 330)
    assert max(s for _r, s, _z in bands) > 0


def sweeps_through(w, clock, drawn, bands, ats) -> list[list[float]]:
    """Each row's sweep at each of the clock times ``ats``."""
    seen = []
    for at in ats:
        bands.clear()
        frame(w, clock, drawn, at)
        seen.append([s for _r, s, _z in bands])
    return seen


@pytest.mark.usefixtures("rotating")
@pytest.mark.parametrize("kind", ["lap_gained", "sprint"])
def test_a_score_change_in_the_color_view_eases_back_to_names_after(
    qtbot, drawn, monkeypatch, kind
):
    """The slams play over the color view; once the queue drains the table
    takes the change back to names, never a jump. A sprint's new header
    leaves the rotation where it stands."""
    from madtracker.board import rotation, scorebug

    bands = record_bands(monkeypatch)
    prev = standings(5)
    if kind == "sprint":
        data = scored(prev, {"Red": 5, "Orange": 3}, status="After Sprint 3 of 4")
    else:
        data = scored(prev, {"Black": 20}, kind=kind, laps={"Black": 1})
    w, clock = playing(qtbot, prev, size=(960, 540))
    page = w.pages["madison"]
    start = color_view_ms() + 500
    before = sweeps_through(w, clock, drawn, bands, [start])
    w.set_layout("madison", data)
    drained = start + scorebug.duration(page._queue.playing(clock.now()))
    change = rotation.change_ms(5)
    first = sweeps_through(w, clock, drawn, bands, range(start + 16, start + 160, 16))
    held = sweeps_through(w, clock, drawn, bands, range(start + 200, drained - 160, 200))
    last = sweeps_through(w, clock, drawn, bands, range(drained - 160, drained + change + 200, 16))
    assert all(s == [1.0] * 5 for s in before + first + held)
    steps = before + first
    for frames in (steps, last):
        for a, b in zip(frames, frames[1:], strict=False):
            assert max(abs(x - y) for x, y in zip(a, b, strict=True)) < 0.25
    assert last[0] == [1.0] * 5 and last[-1] == [0.0] * 5
    assert any(0 < s < 1 for f in last for s in f)
    # Then the names hold, in full.
    rest = sweeps_through(w, clock, drawn, bands, [drained + change + rotation.NAMES_MS - 100])
    assert rest == [[0.0] * 5]


@pytest.mark.usefixtures("rotating")
def test_only_a_new_race_starts_the_rotation_over_on_the_first_pages_names(
    qtbot, drawn, monkeypatch
):
    from madtracker.board import rotation

    bands = record_bands(monkeypatch)
    prev = standings(12)
    names = surnames(prev)
    second = [r.entry.team for r in prev.rows[6:]]
    w, clock = playing(qtbot, prev, size=(960, 540))
    start = rotation.cycle_ms(6) + color_view_ms(6)
    bands.clear()
    at = frame(w, clock, drawn, start)
    assert {s for _r, s, _z in bands} == {1.0} and set(second) <= set(at)
    # The same race's new status leaves the color view and the page in view.
    status = copy.deepcopy(prev)
    status.header.status = "After Sprint 3 of 4"
    w.set_layout("madison", status)
    bands.clear()
    at = frame(w, clock, drawn, start + 16)
    assert {s for _r, s, _z in bands} == {1.0} and set(second) <= set(at)
    other = copy.deepcopy(prev)
    other.header.race_id = 2
    w.set_layout("madison", other)
    bands.clear()
    at = frame(w, clock, drawn, start + 32)
    assert {s for _r, s, _z in bands} == {0.0}
    assert [s for s in strings(drawn) if s in names] == names[:12]


@pytest.mark.usefixtures("rotating")
def test_a_board_that_paints_nothing_while_the_scoring_ends_keeps_in_step(
    qtbot, drawn, monkeypatch
):
    """The TV hidden while the last total lands, or a minimized operator
    window's preview, turns its views and pages with the board that
    painted: both restart the rotation when the queue emptied."""
    from madtracker.board import rotation, scorebug
    from madtracker.board.motion import ManualClock
    from madtracker.board.window import ScoreboardWindow

    bands = record_bands(monkeypatch)
    # In place order, so Red's points leave the rows where they stand.
    prev = quiet(scored(standings(12), {}))
    data = scored(prev, {"Red": 5})
    clock = ManualClock()
    boards = []
    for _ in range(2):
        w = ScoreboardWindow("Test Velodrome", "Test Event")
        qtbot.addWidget(w)
        w.resize(1920, 1080)
        w.set_clock(clock)
        boards.append(w)
    for payload in (prev, data):
        for w in boards:
            w.set_layout("madison", payload)
    painted, idle = boards
    drained = scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    for at in (100, 800, drained + 10):
        clock.advance(at - clock.now())
        painted.grab()
    # The idle board first paints mid-change, a whole cycle and more later,
    # on the second page.
    clock.advance(drained + rotation.cycle_ms(6) + rotation.NAMES_MS + 300 - clock.now())
    seen = []
    for w in boards:
        bands.clear()
        drawn.clear()
        w.grab()
        page = w.pages["madison"]
        sweeps = [round(s, 6) for _r, s, _z in bands]
        seen.append((page.since(), sweeps, sorted(strings(drawn))))
    assert seen[0] == seen[1]
    assert 0 < max(seen[0][1]) < 1
    assert set(seen[0][2]) & {surname(NAMES[b]) for b in key("Brown")}


def test_queued_scoring_plays_after_the_play_ahead_from_its_totals(qtbot, drawn):
    from madtracker.board import scorebug

    prev = standings(5)
    a = scored(prev, {"Red": 5})
    b = scored(a, {"Blue": 4})
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", a)
    frame(w, clock, drawn, 100)
    w.set_layout("madison", b)
    at = frame(w, clock, drawn, 200)
    assert "+5" in at and "+4" not in at and "21" not in at
    at = frame(w, clock, drawn, scorebug.SWAP_AT_MS + scorebug.SWAP_MS + 100)
    assert "+4" in at and "33" in at and "+5" not in at


def test_a_team_whose_total_did_not_change_gets_no_chip(qtbot, drawn, monkeypatch):
    from madtracker.board import scorebug

    chips = record_chips(monkeypatch)
    prev = standings(5)
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", scored(prev, {"Red": 5, "Blue": 0}))
    frame(w, clock, drawn, scorebug.STEP_GAP_MS + 100)
    assert {s for s, *_ in chips} == {"+5"}
    # Nothing left to play: the table updates quietly.
    w2, _clock2 = playing(qtbot, prev)
    w2.set_layout("madison", scored(prev, {"Blue": 0}))
    assert not w2.pages["madison"].scoring_now()


def test_a_headless_board_shows_the_new_table_at_once(qtbot, drawn, monkeypatch):
    chips = record_chips(monkeypatch)
    prev = standings(5)
    w = render(qtbot, "madison", prev)
    drawn.clear()
    w.set_layout("madison", scored(prev, {"Red": 5, "Orange": 3}))
    w.grab()
    assert not chips and {"33", "14"} <= set(strings(drawn))
    assert not w.pages["madison"].scoring_now()


def test_the_tv_and_the_preview_play_the_same_sequence(qtbot, drawn):
    from madtracker.board.motion import ManualClock
    from madtracker.board.window import ScoreboardWindow

    prev = standings(5)
    data = scored(prev, {"Red": 5, "Orange": 3})
    clock = ManualClock()
    boards = []
    for _ in range(2):
        w = ScoreboardWindow("Test Velodrome", "Test Event")
        qtbot.addWidget(w)
        w.resize(1920, 1080)
        w.set_clock(clock)
        boards.append(w)
    for payload in (prev, data):
        for w in boards:
            w.set_layout("madison", payload)
    clock.advance(300)
    seen = []
    for w in boards:
        drawn.clear()
        w.grab()
        seen.append([(s, QRectF(r).getRect(), px, c) for s, r, px, c in drawn])
    assert seen[0] == seen[1] and any(s == "+5" for s, *_ in seen[0])


def test_a_lost_lap_and_a_penalty_read_apart_without_headings(qtbot, drawn):
    """With no headings, the laps carry an L ("−1L") and a penalty stays a
    bare figure ("−5"); both are in the loss color at the figure's size."""
    from madtracker.board import theme as t

    data = standings(5)
    for r in data.rows:
        r.laps = 0
    data.rows[0].laps, data.rows[0].penalty = -1, -5
    data.rows[1].laps = 1
    render(qtbot, "madison", data)
    at = {s: (px, c) for s, _r, px, c in drawn}
    assert at["−1L"][1] == t.LOSS.name() and at["−5"][1] == t.LOSS.name()
    assert at["+1L"][1] == t.GAIN.name()
    assert at["−1L"][0] == at["−5"][0] == at["+1L"][0]
    assert "−1" not in at and "+1" not in at


@pytest.mark.parametrize("teams", [1, 2, 5])
def test_the_first_lap_with_its_l_never_steps_the_figures_down(qtbot, drawn, teams):
    """The laps column is measured with the L, so the first lap gained or lost
    leaves the totals, the surnames, and the laps size where they were."""
    seen = []
    for laps in (0, 1, -1, 8, -8):
        data = standings(teams)
        for r in data.rows:
            r.laps = 0
        data.rows[0].laps = laps
        data.rows[-1].penalty = -5 if laps else 0
        seen.append(table_sizes(qtbot, drawn, data))
    assert all(s == seen[0] for s in seen)


def test_a_shrunk_surname_is_never_cut_while_a_size_above_the_floor_fits(qapp, drawn):
    """A name's width does not scale exactly with its size, so the shrunk
    size is checked against the room: at every room a long surname fits
    at some size above the floor, it is drawn whole."""
    from PySide6.QtGui import QFontMetricsF, QImage, QPainter

    from madtracker.board import team_rows
    from madtracker.board import theme as t

    image = QImage(1200, 200, QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(image)
    try:
        at_floor = QFontMetricsF(t.font(t.MIN_PX, t.HEAVY)).horizontalAdvance("Ostrowski")
        for tenth in range(math.ceil(at_floor * 10) + 1, 5200, 7):
            drawn.clear()
            rect = QRectF(0, 0, tenth / 10, 200)
            team_rows.paint_stacked(p, rect, "Dana Ostrowski", 52, 96, surname="Ostrowski")
            assert "Ostrowski" in [s for s, *_ in drawn], rect.width()
    finally:
        p.end()


# How a score change reads frame by frame -------------------------------------


def test_a_leaving_chip_never_covers_the_row_above_on_eight_teams(qtbot, monkeypatch):
    """On eight teams' rows, a chip lifting away from its total is under
    FAINT before it reaches the total or the chip on the row above."""
    marks = record_paint(monkeypatch)
    prev = standings(8)
    # Green's chip leaves under Black's, still standing; Black's leaves
    # under Yellow's total, and White's under Purple's.
    changes = {"Green": 3, "Black": 2, "White": 4}
    data = scored(prev, changes)
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    w.grab()
    lay = w.pages["madison"]._layout[1]
    gap = scorebug.STEP_GAP_MS
    starts = {f"+{v}": i * gap for i, v in enumerate(changes.values())}
    end = 2 * gap + scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    seen, met = chips_leaving_over_the_row_above(
        w, clock, marks, starts, lay.total_f.pixelSize(), lay.rh, end
    )
    assert seen and not met


def test_a_full_reversal_paints_rows_that_stay_then_falling_then_rising(qtbot, drawn):
    """Five teams turned upside down: each frame of the slide paints the
    team that stays, then the falling teams, the largest fall first, then
    the rising ones, the largest rise last, each row whole."""
    prev = standings(5)
    # Red 28, Blue 17, Orange 11, Yellow 6, Black −14 become Black 36,
    # Yellow 34, Orange 32, Blue 30, Red 28.
    data = scored(prev, {"Blue": 13, "Orange": 21, "Yellow": 28, "Black": 50})
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    firsts = {r.entry.team: surname(r.entry.names[0]) for r in prev.rows}
    reorder = 3 * scorebug.STEP_GAP_MS + scorebug.SWAP_AT_MS + scorebug.SWAP_MS
    at = reorder
    while at <= reorder + scorebug.REORDER_MS:
        frame(w, clock, drawn, at)
        painted = list(dict.fromkeys(s for s, *_ in drawn if s in firsts.values()))
        assert painted == [firsts[c] for c in ("Orange", "Red", "Blue", "Yellow", "Black")], at
        at += 16


def test_laps_and_an_undos_totals_dip_rather_than_overlap(qtbot, drawn, monkeypatch):
    """Red's "+1L" goes to "+2L" as its chip slams, and an Undo's totals go
    back, each the old figure out before the new one in."""
    marks = record_opacities(monkeypatch)
    prev = standings(5)
    data = scored(prev, {"Red": 20}, kind="lap_gained", laps={"Red": 1})
    w, clock = playing(qtbot, prev)
    w.set_layout("madison", data)
    frames = []
    for at in range(0, scorebug.SIDE_FADE_MS + 16, 16):
        clock.advance(at - clock.now())
        marks.clear()
        w.grab()
        frames.append(strongest(marks, lambda s, r: s in ("+1L", "+2L")))
    assert_dips(frames, "+1L", "+2L")
    w, clock, prev = after_a_sprint(qtbot, drawn)
    start = clock.now()
    w.set_layout("madison", copy.deepcopy(prev))
    frames = []
    for at in range(int(start), int(start + scorebug.REORDER_MS + 32), 16):
        clock.advance(at - clock.now())
        marks.clear()
        w.grab()
        frames.append(strongest(marks, lambda s, r: s in ("33", "28")))
    assert_dips(frames, "33", "28")


@pytest.mark.parametrize(
    ("at", "kind", "hidden"),
    [(100, "penalty", "17"), (200, "penalty", "17"), (300, "sprint", "−14")],
    ids=["100 ms into a first penalty", "200 ms into a first penalty", "300 ms into a sprint"],
)
def test_a_total_under_a_chip_an_undo_removes_fades_back_in(
    qtbot, drawn, monkeypatch, at, kind, hidden
):
    """An Undo as a chip covers its total: the chip goes at once, and the
    total it hid comes back in over UNVEIL_MS from the strength it had,
    never at full strength in one frame. The table rests as a fresh board."""
    from madtracker.board.pages import UNVEIL_MS

    if kind == "penalty":
        prev = standings(8)
        data = penalized(prev, "Blue", -5)
    else:
        prev = standings(5)
        data = scored(prev, FOUR)
    _before, after, _rest = undo_frames(qtbot, drawn, monkeypatch, prev, data, at)
    shown = [totals.get(hidden, 0.0) for _rows, totals, _chip, _pen in after]
    assert 0 < shown[0] < 1, shown
    full = next(i for i, op in enumerate(shown) if op >= 1)
    assert (full + 1) * 16 <= UNVEIL_MS + 16, shown
    assert all(b >= a for a, b in zip(shown, shown[1:], strict=False)), shown


def record_places(monkeypatch, words: set[str]) -> list[tuple[str, QRectF, float, object]]:
    """Every string in ``words`` the board paints: its rect, the painter's opacity, and its font."""
    from madtracker.board import theme

    marks: list = []
    text = theme.text

    def record(p, rect, s, f, *args, **kwargs):
        if s in words:
            marks.append((s, QRectF(rect), p.opacity(), f))
        return text(p, rect, s, f, *args, **kwargs)

    monkeypatch.setattr(theme, "text", record)
    return marks


def place_inks(marks, edge: float) -> list[tuple[str, float, float]]:
    """Each place drawn left of the block's ``edge``: its text, opacity, and its ink's right."""
    from PySide6.QtGui import QFontMetricsF

    out = []
    for s, r, op, f in marks:
        if r.left() >= edge:
            continue
        fm = QFontMetricsF(f)
        base = r.top() + (r.height() - fm.height()) / 2 + fm.ascent()
        out.append((s, op, fm.tightBoundingRect(s).translated(r.left(), base).right()))
    return out


@pytest.mark.parametrize(
    ("teams", "size"),
    [(2, (1920, 1080)), (5, (1920, 1080)), (8, (1920, 1080)), (5, (1024, 768))],
    ids=["2 teams", "5 teams", "8 teams", "5 teams at 1024x768"],
)
def test_a_places_ordinal_never_shows_under_the_block_as_its_column_glides(
    qtbot, drawn, monkeypatch, teams, size
):
    """The race decided, then reopened: in every frame of the place column's
    glide each place's digits stand at full strength, its suffix stays
    under FAINT until the column holds the widest ordinal clear of the
    block, and no place's ink above FAINT reaches past the block's left
    edge. Each glide rests on the whole ordinal or the number, as a fresh
    board fed that payload draws it."""
    from madtracker.board.pages import FAINT
    from madtracker.board.payloads import ordinal

    prev = standings(teams)
    ranks = [r.rank for r in prev.rows]
    marks = record_places(monkeypatch, {w for n in ranks for w in (str(n), ordinal(n))})
    w, clock = playing(qtbot, prev, size=size)
    page = w.pages["madison"]
    decided = status_only(prev, "Provisional")
    reopened = status_only(prev, "After Sprint 2 of 4")
    start = 0.0
    for data, end_word in ((decided, ordinal), (reopened, str)):
        w.set_layout("madison", copy.deepcopy(data))
        at = start
        while at <= start + scorebug.REORDER_MS + 16:
            clock.advance(at - clock.now())
            marks.clear()
            w.grab()
            edge = page._layout[1].row_x
            seen = place_inks(marks, edge)
            for s, op, right in seen:
                if op > FAINT:
                    assert right <= edge, (at, s, op, right, edge)
            for n in ranks:
                digits = max((op for s, op, _r in seen if s in (str(n), ordinal(n))), default=0)
                assert digits == 1.0, (at, n, seen)
            at += 16
        assert {s for s, _op, _r in seen} == {end_word(n) for n in ranks}
        assert all(op == 1.0 for _s, op, _r in seen)
        fresh = render(qtbot, "madison", copy.deepcopy(data), size=size)
        assert w.grab().toImage() == fresh.grab().toImage()
        start = at
