"""Measure how evenly the scoreboard's motion paints on this machine's real display.

A hand tool, not a test: it opens the demo event, puts the scoreboard on
Live, puts riders out of the Elimination and records a Points Race sprint
on a timer, and times every paint of every scoreboard page while they
move. It writes a short report to ``frame-probe-<platform>.txt`` in the
current folder and prints it. Nothing is written to the venue's data
file: the demo lives in a temporary folder.

    python tools/frame_probe.py

Leave the windows alone while it runs (about 30 seconds). Move the
scoreboard window to the display to measure before the first rider goes
out, if it should be another one.
"""

from __future__ import annotations

import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QSettings, QTimer, qVersion
from PySide6.QtWidgets import QApplication

# How long one action's motion is watched, and the pause between actions.
WATCH_S = 2.2
GAP_MS = 2600
# Two paints further apart than this are not one run of motion.
IDLE_MS = 100.0
FRAME_BUDGET_MS = 1000 / 60


def main() -> int:
    qapp = QApplication.instance() or QApplication(sys.argv[:1])
    from madtracker.app import AppController
    from madtracker.board import motion, pages
    from madtracker.ui import icons

    if motion.default_clock() is None:
        print(
            "This display has no clock (the offscreen platform): nothing moves, nothing to measure."
        )
        return 2

    paints: list[tuple[float, float, int, str, int]] = []
    paint_event = pages.Page.paintEvent

    def timed(self, event) -> None:
        start = time.perf_counter()
        paint_event(self, event)
        took = (time.perf_counter() - start) * 1000
        dpr = self.devicePixelRatioF()
        pixels = round(self.width() * dpr) * round(self.height() * dpr)
        paints.append((start, took, id(self), type(self).__name__, pixels))

    pages.Page.paintEvent = timed
    # Every question is answered yes, so no box waits for a click.
    icons.ask = lambda *a, **k: True

    tmp = Path(tempfile.mkdtemp(prefix="madtracker-frame-probe-"))
    settings = QSettings(str(tmp / "settings.ini"), QSettings.Format.IniFormat)
    c = AppController(qapp, settings=settings, data_dir=tmp / "data", demo=True)
    c.main.show()
    c.show_board(True)

    marks: list[tuple[str, float]] = []
    steps: list = []

    def race(word: str):
        return next(r for r in c.races if word in r.name)

    def select(word: str) -> None:
        c.select_race(race(word).race_id)
        c.choose_board_face(True)

    def out() -> None:
        for entrant in c.live.roster.entrants:
            before = len(paints)
            if c.click(entrant.entrant_id):
                marks.append(
                    (
                        f"Elimination, rider out {sum(m[0].startswith('Elim') for m in marks) + 1}",
                        time.perf_counter(),
                    )
                )
                return
            del paints[before:]

    def sprint() -> None:
        clicked = 0
        for entrant in c.live.roster.entrants:
            if clicked < 4 and c.click(entrant.entrant_id):
                clicked += 1
        if c.record_sprint():
            marks.append(("Points Race, sprint of 4 recorded", time.perf_counter()))

    steps.append(lambda: select("Elimination"))
    steps.extend([out] * 5)
    steps.append(lambda: select("Points"))
    steps.append(sprint)
    steps.append(sprint)

    def run_next() -> None:
        if not steps:
            QTimer.singleShot(GAP_MS, c.main, finish)
            return
        steps.pop(0)()
        QTimer.singleShot(GAP_MS, c.main, run_next)

    def finish() -> None:
        report = build_report(c, paints, marks)
        name = f"frame-probe-{platform.system().lower()}.txt"
        Path(name).write_text(report, encoding="utf-8")
        print(report)
        print(f"Written to {Path(name).resolve()}")
        qapp.quit()

    QTimer.singleShot(1500, c.main, run_next)
    return qapp.exec()


def build_report(c, paints, marks) -> str:
    import madtracker

    board = c.board
    screen = board.screen()
    lines = [
        f"MadTracker {madtracker.__version__} frame probe",
        f"{platform.platform()}, Python {platform.python_version()}, Qt {qVersion()}",
        f"Scoreboard window {board.width()} by {board.height()}, device pixel ratio"
        f" {board.devicePixelRatioF():g}, on a {screen.size().width()} by {screen.size().height()}"
        f" display at {screen.refreshRate():g} Hz",
        "",
        "Per action: the scoreboard's page first, then the preview's. 'gap' is the time"
        " between one paint and the next; 'paint' is how long a paint took.",
        "",
    ]
    if not marks:
        lines.append("No action was recorded: nothing to report.")
    for label, at in marks:
        window = [p for p in paints if at <= p[0] <= at + WATCH_S]
        lines.append(label)
        by_page: dict[int, list] = {}
        for p in window:
            by_page.setdefault(p[2], []).append(p)
        for page in sorted(by_page.values(), key=lambda ps: -ps[0][4]):
            gaps = [
                (b[0] - a[0]) * 1000
                for a, b in zip(page, page[1:], strict=False)
                if (b[0] - a[0]) * 1000 < IDLE_MS
            ]
            took = [p[1] for p in page]
            if len(gaps) < 5:
                continue
            late = sum(g > FRAME_BUDGET_MS * 1.5 for g in gaps)
            lines.append(
                f"  {page[0][3]} {page[0][4] / 1e6:.1f} MP: {len(page)} paints,"
                f" gap median {statistics.median(gaps):.1f} p90 {_p90(gaps):.1f} max {max(gaps):.1f} ms,"
                f" late (over 25 ms) {late} of {len(gaps)};"
                f" paint median {statistics.median(took):.1f} p90 {_p90(took):.1f} max {max(took):.1f} ms"
            )
    return "\n".join(lines) + "\n"


def _p90(values: list[float]) -> float:
    return sorted(values)[int(len(values) * 0.9)]


if __name__ == "__main__":
    sys.exit(main())
