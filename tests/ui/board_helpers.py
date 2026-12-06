"""Rendering a board for the board tests; ``conftest.drawn`` records what it paints."""


def render(qtbot, layout, data, size=(1920, 1080), bibs=True, label=None):
    """A board of ``size`` showing ``data`` on ``layout``, painted once.

    ``label`` is the venue's rider label; without it, ``bibs`` picks
    bibs and names or names only.
    """
    from madtracker.board.window import ScoreboardWindow

    w = ScoreboardWindow("Test Velodrome", "Test Event")
    qtbot.addWidget(w)
    if label is None:
        w.set_show_bibs(bibs)
    else:
        w.set_rider_label(label)
    w.resize(*size)
    w.set_layout(layout, data)
    w.grab()
    return w


def strings(drawn) -> list[str]:
    return [s for s, *_ in drawn]


def record_looks(monkeypatch) -> list[tuple[str, float, float]]:
    """Every string the board paints, with the painter's opacity and its shift right."""
    from madtracker.board import theme

    looks: list[tuple[str, float, float]] = []
    text = theme.text

    def record(p, rect, s, *args, **kwargs):
        looks.append((s, p.opacity(), p.transform().dx()))
        return text(p, rect, s, *args, **kwargs)

    monkeypatch.setattr(theme, "text", record)
    return looks


def record_opacities(monkeypatch) -> list:
    """Every string the board paints, with its rect and the painter's opacity."""
    from PySide6.QtCore import QRectF

    from madtracker.board import theme

    marks: list = []
    text = theme.text

    def record(p, rect, s, *args, **kwargs):
        marks.append((s, QRectF(rect), p.opacity()))
        return text(p, rect, s, *args, **kwargs)

    monkeypatch.setattr(theme, "text", record)
    return marks


def faintest(marks, keep=lambda s, rect: True) -> dict[str, float]:
    """Each string ``keep`` passes, with the faintest opacity it was drawn at."""
    seen: dict[str, float] = {}
    for s, rect, op in marks:
        if keep(s, rect):
            seen[s] = min(op, seen.get(s, op))
    return seen


# Invented surnames for a field built in a store, distinct so no two riders share one.
SURNAMES = [
    "Ardwell", "Brisko", "Calloway", "Denholm", "Eskett", "Farrow", "Grint", "Holloway",
    "Ilsley", "Jarrow", "Kestrel", "Lindqvist", "Marrow", "Nettleby", "Orrick", "Pelham",
    "Quarry", "Rendt", "Sorvik", "Tamsk", "Ulbrin", "Vesk", "Wrenfold", "Yarrow",
]  # fmt: skip


def live_field(tmp_path, n: int, teams: bool, sprints: int = 4):
    """A Madison of ``n`` teams, or a Points Race of ``n`` riders, in a new store.

    Returns the store, the race's ``LiveRace``, and its entrant ids in
    start order. The caller closes the store.
    """
    from madtracker.control import formats
    from madtracker.control.race import LiveRace
    from madtracker.scoring import rules as R
    from madtracker.store.store import Store

    store = Store.open(tmp_path / f"field{n}.sqlite")
    event = store.add_event("Test Race Night", "2026-10-10")
    riders = []
    for i in range(2 * n if teams else n):
        rider = store.add_rider(
            f"Rider{i}", f"{SURNAMES[i % len(SURNAMES)]}{i // len(SURNAMES) or ''}"
        )
        store.add_entry(event.event_id, rider.rider_id, 10 + i)
        riders.append(rider.rider_id)
    unit = "team" if teams else "rider"
    rules = R.SprintPointsRules(sprint_count=sprints, lap_gained_points=20, scored_unit=unit)
    fmt = "madison" if teams else "points"
    race = store.add_race(event.event_id, "Test Race", fmt, rules=rules.to_dict())
    for rid in riders:
        store.add_race_entry(race.race_id, rid)
    if teams:
        for k, color in enumerate(list(formats.TEAM_COLORS)[:n]):
            team = store.add_team(race.race_id, color, color=color)
            for rid in riders[2 * k : 2 * k + 2]:
                store.add_team_member(team.team_id, rid)
    s = LiveRace(store, race.race_id)
    return store, s, list(s.roster.ids)


def record_paint(monkeypatch) -> list[tuple]:
    """Every string the board paints, in board coordinates, with what reads it.

    Each is (string, rect through the painter's transform, opacity, font,
    clip or None, chip): ``chip`` is True for a score chip's label, whose
    rect is the chip's own as drawn, lift and all.
    """
    from PySide6.QtCore import QRectF

    from madtracker.board import pages, theme

    marks: list = []
    text, chip = theme.text, pages.score_chip
    in_chip = [False]

    def record(p, rect, s, f, *args, **kwargs):
        clip = p.transform().mapRect(p.clipBoundingRect()) if p.hasClipping() else None
        mapped = p.transform().mapRect(QRectF(rect))
        marks.append((s, mapped, p.opacity(), f, clip, in_chip[0]))
        return text(p, rect, s, f, *args, **kwargs)

    def record_chip(*args, **kwargs):
        in_chip[0] = True
        try:
            return chip(*args, **kwargs)
        finally:
            in_chip[0] = False

    monkeypatch.setattr(theme, "text", record)
    monkeypatch.setattr(pages, "score_chip", record_chip)
    return marks


def ink(s: str, rect, f, clip=None):
    """Where a right-aligned, vertically centered ``s`` in ``rect`` puts its ink, inside ``clip``."""
    from PySide6.QtGui import QFontMetricsF

    fm = QFontMetricsF(f)
    base = rect.top() + (rect.height() - fm.height()) / 2 + fm.ascent()
    out = fm.tightBoundingRect(s).translated(rect.right() - fm.horizontalAdvance(s), base)
    return out.intersected(clip) if clip is not None else out


def strongest(marks, keep) -> dict[str, float]:
    """Each string ``keep`` passes, with the strongest opacity it was drawn at."""
    seen: dict[str, float] = {}
    for s, rect, op in marks:
        if keep(s, rect):
            seen[s] = max(op, seen.get(s, op))
    return seen


def assert_dips(frames: list[dict[str, float]], old: str, new: str) -> None:
    """A cell's figure, frame by frame, turns from ``old`` to ``new`` as a dip.

    Each stands alone at full strength at its own end, it fades through
    the frames between, and the two are never both above ``pages.FAINT``.
    """
    from madtracker.board.pages import FAINT

    assert frames[0] == {old: 1.0} and frames[-1] == {new: 1.0}, (frames[0], frames[-1])
    for seen in frames:
        assert min(seen.get(old, 0.0), seen.get(new, 0.0)) <= FAINT, seen
    assert any(0 < seen.get(old, 0.0) < 1 for seen in frames)
    assert any(0 < seen.get(new, 0.0) < 1 for seen in frames)


def chips_leaving_over_the_row_above(
    w, clock, marks, starts, total_px, rh, end
) -> tuple[int, list]:
    """Step a play in 16 ms frames to ``end``; each chip on its way out over a row above it.

    ``starts`` is each chip's text and its step's start, ``total_px`` the
    totals' type size, and ``rh`` the row's height. A chip counts from
    ``SWAP_AT_MS`` into its step while it is above ``pages.FAINT``; what
    it meets is the ink of a total, or a chip, above FAINT whose middle
    stands more than half a row above the chip's. Returns how many
    leaving chips were seen and each meeting as (ms, chip, what it met).
    """
    from madtracker.board import scorebug
    from madtracker.board.pages import FAINT

    seen, met = 0, []
    at = 0.0
    while at <= end:
        clock.advance(at - clock.now())
        marks.clear()
        w.grab()
        chips = [(s, r, op) for s, r, op, _f, _c, chip in marks if chip and op > FAINT]
        others = [(s, r) for s, r, _op in chips]
        others += [
            (s, ink(s, r, f, c))
            for s, r, op, f, c, chip in marks
            if not chip and op > FAINT and f.pixelSize() == total_px
        ]
        for s, r, _op in chips:
            if at - starts[s] < scorebug.SWAP_AT_MS:
                continue
            seen += 1
            for s2, r2 in others:
                if r2.center().y() < r.center().y() - rh / 2 and r.intersects(r2):
                    met.append((at, s, s2))
        at += 16
    return seen, met
