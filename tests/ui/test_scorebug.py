"""The score sequence model: when each total slams, holds, swaps and reorders."""

from __future__ import annotations

import pytest

from madtracker.board.motion import ease_out
from madtracker.board.scorebug import (
    REORDER_MS,
    RING_AT_MS,
    RING_MS,
    RUSH,
    SIDE_FADE_MS,
    STEP_GAP_MS,
    SWAP_AT_MS,
    SWAP_MS,
    Play,
    ScoreQueue,
    Step,
    duration,
)

A, B = ("A",), ("B",)
LAND = SWAP_AT_MS + SWAP_MS


def play(*steps, before=(A, B), after=(A, B)) -> Play:
    return Play(steps=tuple(steps), before=tuple(before), after=tuple(after))


def sprint(n: int) -> Play:
    """A sprint of ``n`` placings over ``n`` rows, last place first, so it reverses the order."""
    keys = tuple((str(i),) for i in range(n))
    steps = tuple(Step(k, 0, n - i, 0, 0) for i, k in enumerate(keys))
    return Play(steps=steps, before=keys[::-1], after=keys)


def test_one_step_slams_holds_then_swaps_to_the_new_total():
    q = ScoreQueue()
    q.push(play(Step(A, 23, 28, 1, 1)), now=0)
    assert q.frame(100).totals[A] == 23 and A in q.frame(100).chips
    assert q.frame(SWAP_AT_MS + 1).totals[A] == 28
    assert q.frame(LAND + 1) is None


def test_chips_count_ms_into_their_step():
    q = ScoreQueue()
    q.push(play(Step(A, 0, 5, 0, 0), Step(B, 0, 5, 0, 0)), now=0)
    f = q.frame(STEP_GAP_MS + 50)
    assert f.chips[B] == 50 and f.chips[A] == STEP_GAP_MS + 50


def test_a_sprints_steps_start_a_gap_apart_in_order():
    p = sprint(6)
    q = ScoreQueue()
    q.push(p, now=0)
    # The next step starts while the one before still holds its chip.
    assert STEP_GAP_MS < SWAP_AT_MS
    for k, step in enumerate(p.steps):
        start = k * STEP_GAP_MS
        if k:
            assert step.key not in q.frame(start - 1).chips
        assert q.frame(start + 1).chips[step.key] == pytest.approx(1)


def test_chips_stand_together_midway_and_draw_in_step_order():
    p = sprint(4)
    q = ScoreQueue()
    q.push(p, now=0)
    # Each step holds its chip until its swap ends, so three overlap here.
    f = q.frame(2 * STEP_GAP_MS + 100)
    assert list(f.chips) == [s.key for s in p.steps[:3]]
    assert list(f.chips.values()) == [2 * STEP_GAP_MS + 100, STEP_GAP_MS + 100, 100]


def test_each_total_lands_at_its_own_steps_swap():
    p = sprint(4)
    q = ScoreQueue()
    q.push(p, now=0)
    for k, step in enumerate(p.steps):
        swap = k * STEP_GAP_MS + SWAP_AT_MS
        assert q.frame(swap - 1).totals[step.key] == step.old
        assert q.frame(swap + 1).totals[step.key] == step.new


def test_a_sprint_plays_its_teams_in_order():
    q = ScoreQueue()
    q.push(play(Step(A, 0, 5, 0, 0), Step(B, 0, 3, 0, 0)), now=0)
    assert B not in q.frame(STEP_GAP_MS - 1).chips
    assert B in q.frame(STEP_GAP_MS + 1).chips
    assert q.frame(STEP_GAP_MS + 1).totals[B] == 0
    assert q.frame(SWAP_AT_MS + 1).totals[A] == 5
    assert q.frame(SWAP_AT_MS + 1).totals[B] == 0


def test_rows_reorder_only_after_the_last_total_lands():
    p = play(
        Step(A, 0, 5, 0, 0),
        Step(B, 0, 9, 0, 0),
        before=(A, B),
        after=(B, A),
    )
    q = ScoreQueue()
    q.push(p, now=0)
    start = STEP_GAP_MS + LAND
    assert q.frame(start - 1).rows == {A: 0, B: 1}
    mid = q.frame(start + REORDER_MS / 2).rows
    assert mid[A] == 0 + ease_out(0.5) and mid[B] == 1 - ease_out(0.5)
    assert q.frame(start + REORDER_MS - 1).rows[A] > 0.99
    assert duration(p) == STEP_GAP_MS + LAND + REORDER_MS
    assert q.frame(duration(p) + 1) is None


@pytest.mark.parametrize("n", [4, 6])
def test_the_reorder_starts_as_the_last_total_has_landed(n):
    p = sprint(n)
    q = ScoreQueue()
    q.push(p, now=0)
    start = (n - 1) * STEP_GAP_MS + LAND
    assert q.frame(start - 1).rows == {s.key: n - 1 - i for i, s in enumerate(p.steps)}
    assert q.frame(start - 1).totals == {s.key: s.new for s in p.steps}
    assert q.frame(start + REORDER_MS / 2).rows[p.steps[0].key] == pytest.approx(
        n - 1 - (n - 1) * ease_out(0.5)
    )
    assert duration(p) == start + REORDER_MS
    assert q.busy(duration(p) - 1) and not q.busy(duration(p) + 1)


def test_a_four_place_sprint_is_in_order_well_inside_three_seconds():
    assert duration(sprint(4)) == 3 * STEP_GAP_MS + LAND + REORDER_MS == 2630
    assert duration(sprint(6)) == 3330


def test_a_one_step_play_keeps_its_timing():
    p = play(Step(A, 0, 20, 0, 1), before=(B, A), after=(A, B))
    assert duration(p) == SWAP_AT_MS + SWAP_MS + REORDER_MS == 1580
    q = ScoreQueue()
    q.push(p, now=0)
    # The lap figure has crossfaded long before the new total rises in.
    assert q.frame(SIDE_FADE_MS).sides[A] == 1
    assert q.frame(SWAP_AT_MS - 1).totals[A] == 0
    assert q.frame(LAND - 1).rows == {B: 0, A: 1}


def test_each_rows_other_figures_crossfade_from_its_steps_start():
    """The sprint points, laps and penalty beside a total change as its chip
    slams, not as the total lands: each step's crossfade runs from its own
    start, and a later step's row holds its old figures until then."""
    p = sprint(4)
    q = ScoreQueue()
    q.push(p, now=0)
    for k, step in enumerate(p.steps):
        start = k * STEP_GAP_MS
        if k:
            assert q.frame(start - 1).sides[step.key] == 0
        assert 0 < q.frame(start + 100).sides[step.key] < 1
        assert q.frame(start + SIDE_FADE_MS).sides[step.key] == 1
        # Still under its chip, with the old total in the cell's place.
        assert step.key in q.frame(start + SIDE_FADE_MS).chips
        assert q.frame(start + SIDE_FADE_MS).totals[step.key] == step.old
    # Done about as the ring settles, well before any total rises in.
    assert SIDE_FADE_MS <= RING_AT_MS + RING_MS < SWAP_AT_MS


def test_a_quiet_plays_figures_all_fade_with_its_slide():
    q = ScoreQueue()
    q.push(Play((Step(A, 5, 0, 1, 0),), (A, B), (B, A), quiet=True), now=0)
    f = q.frame(REORDER_MS / 2)
    assert f.sides[A] == f.fade == ease_out(0.5)


def test_rush_halves_a_sprints_gap():
    p = sprint(4)
    q = ScoreQueue()
    q.push(p, now=0)
    q.push(play(Step(A, 0, 5, 0, 0)), now=0)
    q.push(play(Step(A, 5, 8, 0, 0)), now=0)
    second = p.steps[1].key
    assert second not in q.frame(STEP_GAP_MS / RUSH - 1).chips
    assert second in q.frame(STEP_GAP_MS / RUSH + 1).chips
    assert q.playing(duration(p) / RUSH - 1) is p
    assert q.playing(duration(p) / RUSH + 1) is not p


def _plays():
    return [
        play(Step(A, 0, 5, 0, 0)),
        play(Step(A, 5, 8, 0, 0)),
        play(Step(A, 8, 9, 0, 0)),
    ]


def test_queued_plays_run_at_double_speed_and_end_on_the_newest_totals():
    p1, p2, p3 = _plays()
    q = ScoreQueue()
    q.push(p1, now=0)
    q.push(p2, now=100)
    q.push(p3, now=200)
    # p1 runs real time to 200, then RUSH while two wait; p2 and p3 then
    # run real time because at most one waits behind each.
    end = 200 + (duration(p1) - 200) / RUSH + duration(p2) + duration(p3)
    assert q.busy(end - 1)
    assert q.frame(end - 1).totals[A] == 9
    assert not q.busy(end + 1)
    assert q.frame(end + 1) is None


def test_the_queue_plays_at_real_time_until_its_steady_stretch_ends():
    """Two plays waiting rush the queue only once the steady stretch is past,
    whether the queue is asked before it, across it, or after it."""
    p1, p2, p3 = _plays()
    for asks in ((100, 400, 500), (500,), (250, 500)):
        q = ScoreQueue()
        q.steady_until(300)
        q.push(p1, now=0)
        q.push(p2, now=0)
        q.push(p3, now=0)
        for now in asks:
            frame = q.frame(now)
        # Real time to 300, then RUSH for the 200 ms after it.
        assert frame.chips[A] == 300 + 200 * RUSH, asks
    q.cancel()
    q.push(p1, now=0)
    q.push(p2, now=0)
    q.push(p3, now=0)
    assert q.frame(500).chips[A] == 500 * RUSH, "a cancel ends the steady stretch"


def test_the_queue_is_faster_than_real_time_while_two_wait():
    p1, p2, p3 = _plays()
    q = ScoreQueue()
    q.push(p1, now=0)
    q.push(p2, now=0)
    q.push(p3, now=0)
    # Real time would leave p1 500 ms in; RUSH leaves it 1000 in.
    assert q.frame(500).chips[A] == 500 * RUSH


def test_one_waiting_play_gets_no_speed_up():
    p1, p2, _ = _plays()
    q = ScoreQueue()
    q.push(p1, now=0)
    q.push(p2, now=0)
    assert q.frame(1000).chips[A] == 1000
    end = duration(p1) + duration(p2)
    assert q.busy(end - 1)
    assert not q.busy(end + 1)


def test_cancel_drops_the_playing_and_waiting_plays():
    p1, p2, _ = _plays()
    q = ScoreQueue()
    q.push(p1, now=0)
    q.push(p2, now=0)
    q.cancel()
    assert q.frame(10) is None and not q.busy(10)


def test_push_on_an_idle_queue_starts_at_now():
    q = ScoreQueue()
    q.push(play(Step(A, 0, 5, 0, 0)), now=5000)
    assert q.frame(5100).chips[A] == 100


def test_a_loss_reads_with_the_board_minus():
    assert Step(A, 6, -14, 0, -1).text == "−20"
    assert Step(A, 6, 11, 0, 0).text == "+5"
    assert Step(A, 6, 11, 0, 0).gain and not Step(A, 6, -14, 0, -1).gain


def test_playing_names_the_play_the_frame_is_from():
    p1, p2, _ = _plays()
    q = ScoreQueue()
    q.push(p1, now=0)
    q.push(p2, now=0)
    assert q.playing(10) is p1
    assert q.playing(duration(p1) + 10) is p2
    assert q.playing(duration(p1) + duration(p2) + 10) is None


def test_ended_at_is_when_the_last_play_ended_whenever_it_is_asked():
    p1, p2, _ = _plays()
    end = duration(p1) + duration(p2)
    early, late = ScoreQueue(), ScoreQueue()
    for q in (early, late):
        q.push(p1, now=0)
        q.push(p2, now=0)
    assert early.ended_at(end - 1) is None
    assert early.ended_at(end + 10) == end
    assert late.ended_at(end + 4000) == end
    early.push(p1, now=end + 5000)
    assert early.ended_at(end + 5001) is None


def test_a_held_play_is_busy_on_its_first_frame_and_starts_after_its_wait():
    """A play told to wait holds the table it starts from, with no chip, then plays whole."""
    q = ScoreQueue()
    q.push(play(Step(A, 23, 28, 1, 1)), now=0, wait=400)
    held = q.frame(399)
    assert q.busy(399) and not held.chips and held.totals[A] == 23
    assert q.frame(400).chips == {A: 0}
    assert q.frame(400 + LAND - 1) is not None and q.frame(400 + LAND + 1) is None
    assert q.ended_at(1000) == 400 + LAND
