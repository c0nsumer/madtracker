# Changelog

What changed in each release build. Newest first, AI generated.

## Unreleased

- Fixed a data file named with `.open` (eg: `practice.open`) being damaged when opened and deleted when closed. The marker file beside an open data file is now named after the whole file name (`madtracker.sqlite.open`).
- Fixed a rider added to a race showing as already placed. This happened when a rider was clicked for a place, then unticked in **Choose Riders...** and deleted before the place was recorded, and a new rider was added to the same race.
- An export that fails on a removed USB stick reports the write's own error (eg: a full disk) instead of a second error from the cleanup.
- The scoreboard texture's **Add from File...** takes an SVG that starts with an invisible page-sized rectangle, as exports from drawing programs (eg: Adobe Illustrator) often do. Before, such a file was refused as having no filled shape.
- A Madison whose team lost a rider (the rider was deleted in **All Riders...** before the race started) no longer starts with a short team. The race waits with its task line saying which team, eg: "Team Blue has one rider. Edit Event > Program > Edit...".
- The header of a recorded sprint (S1, S2, and so on) is drawn in the accent color, since a click on it reopens that sprint. Before, the window's style sheet hid that color.
- On a wide window, a race with many sprints (eg: a 36-sprint Tempo Race) no longer squeezes the rider cards until their names are cut. The cards keep every rider in view with the name whole, and the result list scrolls sideways for the later sprints.
- On a laptop-sized window, a field too big to leave room for the result list under the rider cards (9 riders and up at 1366x768) now scrolls the cards and the list together with one scroll bar. Before, the list was a strip a row or two tall, or only its header. **Record Sprint** and **Mark Final** sit under the list on such a window and stay put, the list's column header stays at the top while scrolled, and smaller fields scroll the list on its own as before.

## 1.2.0 (2026-Dec-06)

- Removed the ruleset option **Lapped riders are placed by laps down**. A lapped Scratch Race rider who stays in is now always placed by laps down (USAC 2C4). This behavior is the same as the previous default of the box being checked. This is a breaking change. It will change the result of any past race where 1) this option had been set to off (from its default) and 2) a rider was automatically marked DNF in a Scratch Race after going a lap down.
- A withdrawn rider or team is taken off the scoreboard while the race runs (so it only shows who is still racing). The rider or team is shown again, placed, once the race is completed.
- The result list in the scoring window more clearly says why a placed rider is not a plain finish (eg: "Withdrawn", "Did not finish", etc.). Previously this detail was hidden in a tooltip.
- Fixed the results PDF leaving off "Withdrawn" and "Out of the finish (mishap)" for a Madison team, and for a rider with a long name.
- The Scoring help says what to mark when the officials remove a lapped rider, and the help pages cite USAC articles only.
- The macOS build requires macOS 14 (Sonoma) or newer. The version of Qt the program is built with does not run on older systems.
- The Linux build requires glibc 2.39 or newer (eg: Ubuntu 24.04, Debian 13, Fedora 40).
- Fixed a results PDF exported while a race is still running listing the riders still racing as "DNP". They are now listed with no place until the race has a result.
- Renamed **End Race Now, Result As-Is...** to **End Race Early, Result As-Is...**. Its question now says how many sprints are recorded out of the race's count, and that the results are calculated from only those.
- The questions for **Did Not Finish**, **Withdrawn**, and **Disqualify** now say what each does to the rider's place.
- A withdrawn rider or team can be disqualified while the race is still running, from the ⋯ on the card or the row.
- The rider's ⋯ menu has separators: the ways out of the race are grouped together, and **Disqualify** is set apart.
- A Sprint Final and a Keirin Final no longer offer a tie. A dead heat there is rerun (USAC 2F12, 2H2), and the scorer enters the order after the rerun.
- In the ruleset editor, **Scratch Race and Others** is now the last tab.
- The results PDF prints the points of a rider or team marked Did Not Finish, in gray. Before, the row had no figures, though the points still counted in a Team Omnium by Points.
- The Scoring help has a shorter **All formats** section, after **Rulesets**, that says what each of **Did Not Start**, **Did Not Finish**, **Disqualify**, and **Withdrawn** does to the rider's place.
- The Scoring help for the Win-and-Out no longer describes a dead heat on a bell lap or a lap winner marked Did Not Finish, which the scoring window does not offer.
- The scoreboard has a new look, contributed by a rider at the venue. This is a large set of visual improvements: larger names and totals, each Madison team's color carried across its row, and score changes that play on the scoreboard as they happen. The separate sprint card is gone.
- Settings has **Scoreboard texture**: Slant Strokes, Chevrons, Dots, None, or the venue's own shape from an SVG file, with a small preview beside the dropdown.
- On a rider or team card, the lap chip ("+1 lap") stays in one place when the card is clicked for a place in a sprint, instead of sliding left to make room for the place badge. The place badge sits beside the buttons on every card, so a sprint's badges line up.
- An exported PDF now opens in the PDF viewer, ready to print. Settings has **Open PDFs after export** to turn this off. The USAC CSV is never opened.
- Settings has shorter labels under two headings, **Scoreboard** and **Backups and Exports**. **Backup folder** is now **Extra backup**, and its field is empty until a folder is chosen. **Riders on the scoreboard** is now **Rider details**. **Rulesets...** is at the bottom left.
- In an Elimination, the first rider put out starts moving to the red Eliminated card while the riders are still coming in on the scoreboard, so it reads as one motion.
- When a race's first score is recorded, the scoreboard plays the first points as the table's first row comes in, while the rows below are still coming in, so it reads as one motion. Before, the whole table came in and paused first.
- A Points Race's and a Tempo Race's result on the scoreboard now looks like a Scratch Race's: 1st, 2nd, and 3rd in large rows, the other places below, each with its total. The last sprint's points play on the table first, and then the table clears and the result comes in. A Madison keeps its table.
- Fixed the Slant Strokes texture's lines being stepped. The strokes are a little narrower and now run as unbroken lines.
- The scoreboard's motion is paced by a precise timer, so it is smoother on Windows.
- Fixed the **Edit** and **Score** switch's two sides standing past the lower edge of its frame.
- **Place the Rest Together** and **Record Sprint** stay in place for the whole race, grayed when they can't be used, instead of appearing and disappearing and moving the scoring window's layout. **Place the Rest Together** also works with one rider left.
- On a small screen, the rider cards stay one size for the whole race. Before, a big field's cards shrank at the first click to make room for the standings. The cards now keep their room, and the standings scroll.

## 1.1.5 (2026-Oct-30)

- Changed how the cards work when clicked in races such as the Elimination. Instead of being removed and rearranged to show the remaining riders, they now stay in the same position, grayed out, and show the placing (or the status, such as DNF) of a rider who is out. This is to ensure the scorer doesn't have to re-find the location of a bib or rider name with each position entry.
- Also added more "Out Earlier" results to the Elimination scoreboard.
- Fixed a tie in Multi-Race Standings for a Four-Race Omnium over two events when the second event's Points Race is left out (USAC 2O4). Riders with equal points totals were split by the last Elimination's final (wrong) instead of the Points Race's final sprint (2O3(g)) (correct). The first event's Points Race now decides the tie.
- Fixed the Four-Race Omnium's standings leaving off a rider who was on a field but never started any of its races. USAC 2O2(c) places such a rider last as DNF, so the standings now list them after every finisher, as they already did for a rider who started one race and missed another.
- A BikeReg file with a stray byte in a name now imports that letter as "?", as the import preview says, rather than as a replacement-character glyph.
- Cleanup with no change for the scorer: unused code, parameters, an icon file, and a style rule removed; comments brought up to date; the About box no longer credits PyObjC, which the installed program never used.

## 1.0.0 (2026-Oct-28)

The first public release. MadTracker scores track cycling races, shows the results on a scoreboard for the crowd, and exports PDF results and the USA Cycling results CSV.

- Formats: every mass-start format in the Track Racing chapter of the USA Cycling Rulebook, version 8•25: Scratch Race, Handicap, Elimination, Sprint Final, Keirin Final, Points Race, Madison, and Tempo Race. Also three club formats: Unknown Distance, Chariot, and Win-and-Out.
- Scoring: the scorer clicks riders as the officials call each placing, sprint, elimination, and lap. Ties, Did Not Start, Did Not Finish, Disqualify, Withdrawn, Out of the Finish (Mishap), Points Penalty, Lap Not Counted, End Race Now, and Shorten Race are each a menu item, a recorded sprint is corrected by reopening it, and anything can be undone.
- Scoreboard: a full-screen board on a second display, switched between the logo and the race from the preview in the scoring window. Its rows and type grow to fill the screen for optimal readability.
- Multi-Race Standings: Team Omnium by points or by place, Omnium by Place, and the Four-Race Omnium, across races and events.
- Riders: imported from BikeReg or a similarly formatted spreadsheet, kept in one data file per venue with automatic backups.
- Exports: the event's program and results as PDF/A sheets that print as they look, and the CSV acceptable for submission to USA Cycling's results website.
- Runs offline on Windows, macOS (Apple silicon), and Linux.
