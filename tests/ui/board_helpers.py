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
