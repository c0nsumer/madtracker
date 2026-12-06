"""The board's motion layer: a clock that is off when headless, easing, a ticker."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from madtracker.board import motion
from madtracker.board.window import BoardCanvas


def test_phase_clamps_and_eases_end_where_they_start():
    assert motion.phase(50, 100, 200) == 0.0
    assert motion.phase(200, 100, 200) == 0.5
    assert motion.phase(400, 100, 200) == 1.0
    assert motion.phase(99, 100, 0) == 0.0
    assert motion.phase(100, 100, 0) == 1.0
    for ease in (motion.ease_out, motion.ease_in, motion.ease_back):
        assert ease(0.0) == pytest.approx(0.0) and ease(1.0) == pytest.approx(1.0)
    assert max(motion.ease_back(i / 100) for i in range(101)) > 1.0


def test_manual_clock_moves_only_when_told():
    c = motion.ManualClock(10)
    assert c.now() == 10
    c.advance(5)
    assert c.now() == 15


def test_a_headless_canvas_has_no_clock_and_a_set_clock_reaches_every_page(qtbot):
    canvas = BoardCanvas()
    qtbot.addWidget(canvas)
    assert canvas.clock is None
    clock = motion.ManualClock()
    canvas.set_clock(clock)
    assert canvas.clock is clock
    assert all(page.clock is clock for page in canvas.pages.values())


def test_the_ticker_repaints_while_busy_and_stops_after(qtbot):
    class Counted(QWidget):
        updates = 0

        def update(self):
            self.updates += 1

    widget = Counted()
    qtbot.addWidget(widget)
    state = {"ticks": 0}

    def busy():
        state["ticks"] += 1
        return state["ticks"] <= 3

    ticker = motion.Ticker(widget, busy)
    # A coarse timer on Windows fires on a 15.6 ms grid, which doubles some frames.
    assert ticker._timer.timerType() == Qt.TimerType.PreciseTimer
    ticker.poke()
    ticker.poke()  # a second poke while running changes nothing
    qtbot.waitUntil(lambda: state["ticks"] >= 4, timeout=1000)
    qtbot.wait(5 * motion.FRAME_MS)
    assert widget.updates == 4  # three busy ticks, then one last
    assert state["ticks"] == 4  # the timer stopped
    ticker.poke()
    qtbot.waitUntil(lambda: state["ticks"] >= 5, timeout=1000)
    assert widget.updates == 5


# The Madison table's rotation ------------------------------------------------


def test_rotation_shows_names_then_color_then_names():
    from madtracker.board import rotation
    from madtracker.board.rotation import RowLook

    assert rotation.look(0, 0, 5) == RowLook(0, 1, 0)
    mid = rotation.NAMES_MS + rotation.change_ms(5)
    assert rotation.look(mid + 10, 0, 5) == RowLook(1, 0, 1)
    assert rotation.look(mid + 10, 4, 5) == RowLook(1, 0, 1)
    assert rotation.look(rotation.cycle_ms(5) + 10, 0, 5) == RowLook(0, 1, 0)
    assert rotation.cycle_ms(5) == 10000 + 4000 + 2 * (4 * 80 + 750)


def test_rows_start_their_change_eighty_ms_apart():
    from madtracker.board import rotation

    t0 = rotation.NAMES_MS + 100
    assert rotation.look(t0, 0, 5).sweep > rotation.look(t0, 1, 5).sweep > 0
    assert rotation.look(t0 - 100 + 80, 1, 5) == rotation.look(t0 - 100, 0, 5)
    assert rotation.look(rotation.NAMES_MS + 79, 1, 5) == rotation.RowLook(0, 1, 0)


def test_a_rows_names_fade_before_its_color_word_rises():
    from madtracker.board import rotation

    at = rotation.NAMES_MS
    early = rotation.look(at + rotation.NAMES_FADE_MS, 0, 5)
    assert early.names == 0 and early.label == 0 and 0 < early.sweep < 1
    late = rotation.look(at + rotation.LABEL_AT_MS + rotation.LABEL_MS / 2, 0, 5)
    assert 0 < late.label < 1
    assert rotation.look(at + rotation.SWEEP_MS, 0, 5).sweep == 1


def test_the_change_back_is_the_change_to_color_run_backward():
    from madtracker.board import rotation

    change = rotation.change_ms(5)
    back = rotation.NAMES_MS + change + rotation.COLOR_MS
    for s in (0, 100, 333, 700, change - 1):
        for row in range(5):
            assert rotation.look(back + s, row, 5) == rotation.look(
                rotation.NAMES_MS + change - s, row, 5
            )


def test_the_rotation_says_when_it_moves_and_how_long_until_it_next_does():
    from madtracker.board import rotation

    change = rotation.change_ms(5)
    assert not rotation.moving(0, 5)
    assert rotation.until_change(0, 5) == rotation.NAMES_MS
    assert rotation.moving(rotation.NAMES_MS + 1, 5)
    assert rotation.until_change(rotation.NAMES_MS + 1, 5) == 0
    color = rotation.NAMES_MS + change + 1000
    assert not rotation.moving(color, 5)
    assert rotation.until_change(color, 5) == rotation.COLOR_MS - 1000
    assert rotation.moving(rotation.cycle_ms(5) - 1, 5)


def test_after_a_hold_the_rotation_goes_on_from_the_look_it_held():
    from madtracker.board import rotation

    rows, cycle, change = 6, rotation.cycle_ms(6), rotation.change_ms(6)
    to_color, color = rotation.NAMES_MS, rotation.NAMES_MS + change
    back = color + rotation.COLOR_MS
    for page in (0, 1, 3):
        base = page * cycle
        # Held on names: the names hold starts over on the same page.
        for s in (0, 5000, rotation.NAMES_MS):
            assert rotation.resumed(base + s, rows) == base
        # Held anywhere else: the same look, now on its way back to names.
        for s in (to_color + 1, to_color + 300, color - 1, color, color + 2000, back, back + 400):
            at = rotation.resumed(base + s, rows)
            assert at >= base + back and rotation.page_at(at, rows, 4) == page % 4
            for row in range(rows):
                assert rotation.look(at, row, rows) == rotation.look(base + s, row, rows)


def test_the_page_turns_after_each_names_and_color_cycle():
    from madtracker.board import rotation

    cycle = rotation.cycle_ms(6)
    assert [rotation.page_at(t, 6, 2) for t in (0, cycle - 1, cycle, 2 * cycle + 5)] == [0, 0, 1, 0]
    assert rotation.page_at(5 * cycle, 6, 1) == 0


def test_the_mockups_draw_every_board_with_no_clock(qtbot, tmp_path, monkeypatch):
    """A native platform gives the boards a clock; the mockups take it away,
    so every picture is the page at rest whatever the platform's timing."""
    from contextlib import nullcontext

    from apps import dispose_app

    from madtracker import app as app_module
    from madtracker.board import window
    from madtracker.ui import mockup

    monkeypatch.setattr(window, "default_clock", motion.ManualClock)
    made = []
    controller = app_module.AppController

    def keep(*args, **kwargs):
        c = controller(*args, **kwargs)
        made.append(c)
        assert c.board.clock is not None and c.main.board_preview.clock is not None
        return c

    monkeypatch.setattr(app_module, "AppController", keep)
    clocks = []

    def grab(w, size, path, over=None):
        clocks.append((path.name, made[0].board.clock, made[0].main.board_preview.clock))
        return path

    monkeypatch.setattr(mockup, "_grab", grab)
    # The app's log stays open in its data folder, which a temporary
    # folder's cleanup cannot remove on Windows.
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(mockup.tempfile, "TemporaryDirectory", lambda **_: nullcontext(work))
    try:
        mockup.render_mockups(tmp_path / "out")
    finally:
        for c in made:
            dispose_app(c)
    assert any(name == "board_madison.png" for name, *_ in clocks)
    assert all(board is None and preview is None for _name, board, preview in clocks)


# A board hidden while it moves -------------------------------------------------
#
# The motion keeps time while a board cannot be seen: shown again, it
# shows the frame the clock is on. Each case is a board shown all along
# and one kept out of sight, fed the same payloads on one clock.


def _hidden_cases(name: str) -> list:
    """The payloads of case ``name``: what the board stands on, then the change."""
    from ui import test_madison_board as mad
    from ui import test_rider_board as rid

    if name == "madison_first":
        first = mad.scored(mad.zero_table(5), {"Red": 5, "Orange": 3})
        return [("pre_race", mad.start_list(5)), ("madison", first)]
    if name in ("madison_later", "madison_undo", "madison_rotating"):
        prev = mad.standings(5)
        prev.rows[1].total = 12
        data = mad.scored(prev, {"Red": 5, "Orange": 3}, status="After Sprint 3 of 4")
        if name == "madison_undo":
            return [("madison", prev), ("madison", data), ("madison", prev)]
        return [("madison", prev), ("madison", data)]
    if name == "points_first":
        first = rid.scored(rid.zero_table(9), {4: 5, 2: 3})
        return [("pre_race", rid.start_list(9)), ("sprint_points", first)]
    if name == "points_later":
        prev = rid.table(9)
        return [("sprint_points", prev), ("sprint_points", rid.scored(prev, {4: 9, 6: 3}))]
    # An Elimination whose last rider out was just called, then the next.
    start = rid.elimination(10, out_before=1)
    called = rid.put_out(start, 3)
    return [
        ("elimination", start),
        ("elimination", called),
        ("elimination", rid.put_out(called, 6)),
    ]


def _boards(qtbot, clock, n: int = 2):
    from madtracker.board.window import ScoreboardWindow

    out = []
    for _ in range(n):
        w = ScoreboardWindow("Test Velodrome", "Test Event")
        qtbot.addWidget(w)
        w.resize(960, 540)
        w.set_clock(clock)
        out.append(w)
    return out


def _out_of_sight(board, how: str) -> None:
    if how == "hidden":
        board.hide()
    else:
        board.set_live(False)


def _back(board, how: str) -> None:
    if how in ("hidden", "never_shown"):
        board.show()
    else:
        board.set_live(True)


HIDDEN_CASES = [
    "madison_first",
    "madison_later",
    "madison_undo",
    "points_first",
    "points_later",
    "elimination",
    # The Madison table's names-and-color rotation switched on.
    "madison_rotating",
]


@pytest.mark.parametrize("case", HIDDEN_CASES)
@pytest.mark.parametrize(
    "how, back_at",
    [
        # Scoreboard > None, then a display picked again.
        ("hidden", 150),
        ("hidden", 9000),
        # The logo face over the live pages, then Live.
        ("logo", 150),
        ("logo", 9000),
        # On the logo since the board opened, so the live pages have never shown.
        ("logo_from_launch", 150),
        # A board never shown until partway through the move.
        ("never_shown", 150),
    ],
)
def test_a_board_shown_late_shows_the_frame_of_one_shown_all_along(
    qtbot, monkeypatch, case, how, back_at
):
    """Mid-turn or mid-lift, mid-chip, mid-reorder, and after the end."""
    from PySide6.QtWidgets import QApplication

    from madtracker.board import pages

    monkeypatch.setattr(pages, "MADISON_ROTATES", case == "madison_rotating")
    clock = motion.ManualClock()
    seen, late = _boards(qtbot, clock)
    seen.show()
    if how == "logo_from_launch":
        late.set_live(False)
    if how != "never_shown":
        late.show()
    *before, change = _hidden_cases(case)
    for layout, data in before:
        for w in (seen, late):
            w.set_layout(layout, data)
        clock.advance(10_000)
        QApplication.processEvents()
        for w in (seen, late):
            w.grab()
    if how in ("hidden", "logo"):
        _out_of_sight(late, how)
    # A card called fresh settles while the late board is out of sight, as
    # the canvas's highlight timer settles it.
    for w in (seen, late):
        w._settle_elimination()
    seen.grab()
    start = clock.now()
    for w in (seen, late):
        w.set_layout(*change)
    for at in range(0, min(back_at, 3000), 100):
        clock.advance(start + at - clock.now())
        seen.grab()
    clock.advance(start + back_at - clock.now())
    _back(late, how)
    QApplication.processEvents()
    apart = []
    for at in (back_at, back_at + 250, back_at + 750, back_at + 1450, back_at + 2450, 20_000):
        clock.advance(start + at - clock.now())
        if seen.grab().toImage() != late.grab().toImage():
            apart.append(at)
    assert not apart


@pytest.mark.parametrize("case", ["madison_later", "elimination"])
def test_a_board_shown_partway_through_a_move_runs_its_frames_on(qtbot, case):
    """The ticker idles while nothing can see the board, and takes up the frames once it shows."""
    clock = motion.ManualClock()
    (board,) = _boards(qtbot, clock, 1)
    board.show()
    *before, change = _hidden_cases(case)
    for layout, data in before:
        board.set_layout(layout, data)
        clock.advance(10_000)
        board.grab()
    board.hide()
    board.set_layout(*change)
    page = board.pages[change[0]]
    ticker = page._ticker._timer
    qtbot.waitUntil(lambda: not ticker.isActive(), timeout=1000)
    clock.advance(150)
    board.show()
    qtbot.waitUntil(ticker.isActive, timeout=1000)
