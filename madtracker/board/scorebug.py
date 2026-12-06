"""The score sequence for the standings tables: when each total changes.

A play is one sprint's score changes. Each rider's or team's points slam
onto its total, hold, and the new total rises in. The row's other figures
(sprint points, laps, penalty) crossfade to their new values as the chip
slams, so the cause shows with the chip and the total stays the one loud
move. A sprint's steps start
STEP_GAP_MS apart in sprint order, each on its own whole timeline, so
several chips stand on the board at once. The rows reorder only after
the last total has landed. A quiet play is a change with no new scoring to play (an
Undo, a correction): its figures crossfade to the ones that stand while
the rows slide, all in one REORDER_MS move with no chip. This module is
timing only, with no painting, so the rules are tested without a display.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

from madtracker.board.motion import ease_in_out, ease_out, phase
from madtracker.board.payloads import MINUS
from madtracker.board.rotation import ROW_STAGGER_MS

SLAM_MS = 260
OLD_OUT_MS = 160
RING_AT_MS = 182
RING_MS = 320
SHEEN_MS = 420
SWAP_AT_MS = 800
SWAP_MS = 280
# How long a row's other figures take to crossfade, from its step's start.
# They have changed by the time the slam and its ring settle, well before
# the new total rises in at SWAP_AT_MS.
SIDE_FADE_MS = 300
# How far apart a play's steps start. Each step keeps its whole timeline,
# so a step's chip is as readable as when it plays alone, and a sprint's
# new totals come in a beat apart rather than one after another.
STEP_GAP_MS = 350
REORDER_MS = 500
# How long the Madison's place column holds after the motion before it
# ends, before it glides to a new wording: a glide that started in the
# frame the rows stopped would read as a second reorder.
GLIDE_BEAT_MS = 300
# How long a decided Points Race's or Tempo Race's table holds once its
# last play ends, before it turns to the result: long enough that the
# final order reads as settled, so the turn reads as a page of its own
# rather than the reorder's tail.
RESULT_BEAT_MS = 500
# Queue speed while two or more plays wait behind the one playing, so a
# burst of sprints catches up to the newest totals.
RUSH = 2.0
# The first score of a race turns the start list into the table before it
# plays. The table comes in in the order the score leaves it, so it lines
# up with no start list row: the start list first clears top to bottom over
# INTRO_CLEAR_MS behind a soft edge INTRO_CLEAR_BAND units tall, and the
# table's rows then come in on the cleared board, row by row, top to bottom,
# as the rotation's changes move, each fading in from INTRO_DRIFT units
# right. The first chip starts as the first row is in, while the rows
# below it are still coming in, so the turn and the play read as one move.
INTRO_STAGGER_MS = ROW_STAGGER_MS
INTRO_FADE_MS = 500
INTRO_DRIFT = 30
INTRO_CLEAR_MS = 300
INTRO_CLEAR_BAND = 120

Key = tuple[str, ...]


@dataclass(frozen=True)
class Step:
    key: Key
    old: int
    new: int
    old_laps: int
    new_laps: int

    @property
    def gain(self) -> bool:
        return self.new > self.old

    @property
    def text(self) -> str:
        d = self.new - self.old
        return f"+{d}" if d > 0 else f"{MINUS}{-d}"


@dataclass(frozen=True)
class Play:
    steps: tuple[Step, ...]
    # Row order (keys top to bottom) before and after the play.
    before: tuple[Key, ...]
    after: tuple[Key, ...]
    # No chips: every step's figures crossfade as the rows slide, from the start.
    quiet: bool = False
    # How many keys at the head of ``before`` and of ``after`` stand above
    # the page: a row that comes from an earlier page enters from above, and
    # one going to an earlier page leaves over the top, so a row crossing
    # pages moves the way its place does.
    above_before: int = 0
    above_after: int = 0
    # A quiet move's starting slot for each row a play it stopped left
    # partway through its reorder, so each row goes on from where it stands.
    from_rows: dict[Key, float] | None = None

    def slot_before(self, key: Key) -> int:
        """``key``'s row slot on the page before the play; negative above the page."""
        return self.before.index(key) - self.above_before

    def slot_after(self, key: Key) -> int:
        """``key``'s row slot on the page after the play; negative above the page."""
        return self.after.index(key) - self.above_after

    def at_before(self, slot: int) -> Key | None:
        """The key in row ``slot`` before the play, or None."""
        i = slot + self.above_before
        return self.before[i] if 0 <= i < len(self.before) else None

    def at_after(self, slot: int) -> Key | None:
        """The key in row ``slot`` after the play, or None."""
        i = slot + self.above_after
        return self.after[i] if 0 <= i < len(self.after) else None

    @property
    def reorders(self) -> bool:
        """Whether any row stands in another slot after the play."""
        return any(
            key in self.after and self.slot_after(key) != self.slot_before(key)
            for key in self.before
        )


@dataclass(frozen=True)
class Frame:
    # What each TOTAL cell shows: the old value until its step's swap starts.
    totals: dict[Key, int]
    # Ms into the key's step, while its chip or swap shows, in step order,
    # so a later chip draws over an earlier one's ring and sheen.
    chips: dict[Key, float]
    # Fractional row index per key.
    rows: dict[Key, float]
    # How far a quiet play's figures have crossfaded from old to new, 0..1.
    fade: float = 1.0
    # How far each step's other figures have crossfaded from old to new, 0..1.
    sides: dict[Key, float] = field(default_factory=dict)
    # Ms into the play.
    ms: float = 0.0


def intro_ms(rows: int) -> float:
    """How long the turn from the start list takes, from the first row's start to the last row's end."""
    return (max(1, rows) - 1) * INTRO_STAGGER_MS + INTRO_FADE_MS


def intro_clear(ms: float) -> float:
    """How far a rider start list has cleared ``ms`` into the turn, 0..1."""
    return ease_in_out(phase(ms, 0, INTRO_CLEAR_MS))


def intro_row(ms: float, row: int) -> float:
    """How far row ``row`` has turned into the table ``ms`` into the turn, 0..1."""
    return ease_out(phase(ms, row * INTRO_STAGGER_MS, INTRO_FADE_MS))


def _reorder_at(play: Play) -> float:
    return (len(play.steps) - 1) * STEP_GAP_MS + SWAP_AT_MS + SWAP_MS


def duration(play: Play) -> float:
    if play.quiet:
        return REORDER_MS
    return _reorder_at(play) + (REORDER_MS if play.reorders else 0)


def _frame_at(play: Play, t: float) -> Frame:
    if play.quiet:
        return _quiet_frame_at(play, t)
    totals: dict[Key, int] = {}
    chips: dict[Key, float] = {}
    sides: dict[Key, float] = {}
    for i, step in enumerate(play.steps):
        local = t - i * STEP_GAP_MS
        totals[step.key] = step.new if local >= SWAP_AT_MS else step.old
        sides[step.key] = ease_in_out(phase(local, 0, SIDE_FADE_MS))
        if 0 <= local < SWAP_AT_MS + SWAP_MS:
            chips[step.key] = local
    k = ease_out(phase(t, _reorder_at(play), REORDER_MS))
    rows = _rows_at(play, k)
    return Frame(totals, chips, rows, sides=sides, ms=t)


def _rows_at(play: Play, k: float) -> dict[Key, float]:
    """Each row's fractional slot ``k`` of the way from its slot before to its slot after."""
    after = {key: i - play.above_after for i, key in enumerate(play.after)}
    rows = {}
    starts = play.from_rows or {}
    for i, key in enumerate(play.before):
        slot = starts.get(key, i - play.above_before)
        rows[key] = slot + (after.get(key, slot) - slot) * k
    return rows


def _quiet_frame_at(play: Play, t: float) -> Frame:
    """A quiet play's frame: the new figures, faded in as far as the rows have slid.

    The fade and the slide share the reorder's ease, so they read as one move.
    """
    k = ease_out(phase(t, 0, REORDER_MS))
    totals = {s.key: s.new for s in play.steps}
    sides = dict.fromkeys(totals, k)
    rows = _rows_at(play, k)
    return Frame(totals, {}, rows, k, sides, t)


class ScoreQueue:
    """Plays one sprint at a time and speeds up when plays pile up.

    A play that waits keeps its own steps as built: the caller builds it
    against the totals the play ahead ends on.
    """

    def __init__(self) -> None:
        self._playing: Play | None = None
        self._elapsed = 0.0  # queue time into the playing play
        self._synced = 0.0  # real time the state is current to
        self._waiting: deque[Play] = deque()
        # Real time the last play ended, None while one plays or none has.
        self._ended: float | None = None
        # Real time before which the queue never rushes (``steady_until``).
        self._steady_until = -math.inf

    def push(self, play: Play, now: float, wait: float = 0.0) -> None:
        """Queue ``play``; one that starts at once holds its first frame ``wait`` ms first.

        A held play is busy and draws the table it starts from, with no
        chip, so whatever must finish before its first chip finishes on
        that table.
        """
        self._advance(now)
        if self._playing is None:
            self._playing = play
            self._elapsed = -max(0.0, wait)
            self._synced = now
            self._ended = None
        else:
            self._waiting.append(play)

    def steady_until(self, when: float) -> None:
        """Play at real time until ``when``, however many plays wait.

        A table still coming in row by row has its chips timed against
        its rows; a rush would bring a waiting play's chip onto a row
        that is not in yet.
        """
        self._steady_until = when

    def cancel(self) -> None:
        self._playing = None
        self._waiting.clear()
        self._steady_until = -math.inf

    def busy(self, now: float) -> bool:
        self._advance(now)
        return self._playing is not None

    def ended_at(self, now: float) -> float | None:
        """Real time the last play ended, from the plays and not from when it is asked.

        Every board fed the same pushes gets the same answer whenever it
        asks, so what follows the plays starts at one moment on all of
        them. None while a play runs or waits, or when none has run.
        """
        self._advance(now)
        return self._ended if self._playing is None else None

    def playing(self, now: float) -> Play | None:
        """The play ``frame`` draws from at ``now``, so the caller can tell which one it is."""
        self._advance(now)
        return self._playing

    def frame(self, now: float) -> Frame | None:
        self._advance(now)
        if self._playing is None:
            return None
        return _frame_at(self._playing, self._elapsed)

    def _advance(self, now: float) -> None:
        """Bring the state to real time ``now``, finishing plays on the way."""
        while self._playing is not None and self._synced < now:
            rush = len(self._waiting) >= 2
            upto = now
            if rush and self._synced < self._steady_until:
                # Real time as far as the steady stretch runs, then on from there.
                rush = False
                upto = min(now, self._steady_until)
            speed = RUSH if rush else 1.0
            left = duration(self._playing) - self._elapsed
            if left <= (upto - self._synced) * speed:
                self._synced += left / speed
                if self._waiting:
                    self._playing = self._waiting.popleft()
                    self._elapsed = 0.0
                else:
                    self._playing = None
                    self._ended = self._synced
            else:
                self._elapsed += (upto - self._synced) * speed
                self._synced = upto
        if self._playing is None:
            self._synced = max(self._synced, now)
