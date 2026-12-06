# Changelog

What changed in each build, in the scorer's words. Newest first. Each
entry names the version shown in About.

## Unreleased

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
- The Scoring help's shared rules open with what each of **Did Not Start**, **Did Not Finish**, **Disqualify**, and **Withdrawn** does to the rider's place.
- The Scoring help for the Win-and-Out no longer describes a dead heat on a bell lap or a lap winner marked Did Not Finish, which the scoring window does not offer.
- The scoreboard has a new look, contributed by a rider at the venue: rows with a color bar and a faint texture, and larger names and totals. The Madison table has no column headings, and a race's page no longer shows its format line.
- The scoreboard shows a score change as it happens: each sprint, lap, and penalty plays as a chip on the rider's or team's total, in sprint order, and then the rows move to their new places. The separate sprint card is gone.
- The Madison scoreboard names each team's riders, and turns to the team's color and name for a few seconds at a time.
- Settings has **Scoreboard texture**: Slant Strokes, Chevrons, Dots, None, or the venue's own shape from an SVG file.
- Settings shows a small preview of the scoreboard texture beside its dropdown: a piece of a scoreboard row with the chosen pattern, in the accent color.
- Settings refuses a texture file whose first shape fills its whole frame, such as a logo with a background rectangle, which would tile as a grid of blocks.
- On the scoreboard's result, the rows below the podium have no color bar, so long names there are cut less often.
- On the scoreboard, only the leader, the podium, and the rider just put out have a color bar. The start list, the other rows of the table, and the riders still in an Elimination have none, so long names there have more room.
- Each Madison row on the scoreboard opens with a solid block of the team's color with the team's name on it (or its color word, such as "Red"), on the start list and the table. A dark color such as Black or Brown has a light outline.
- The Madison table shows each rider's bib plate before the surname with **Bibs and Names**, as the start list does. When two riders in the race share a surname, each shows a first initial ("A. Lee"). A thin line separates a team's two riders, and with few teams the two riders stand one above the other.
- The Madison table's totals are larger with few teams (at 1080p, 190 px for one to three teams), and a long surname shrinks alone instead of making the totals and the other names smaller.
- The Madison table stays on the riders' names instead of turning to the team's color and name every few seconds. With more than eight teams it turns its pages every 6 seconds, and a Provisional or Final table holds still.
- After an Undo or a correction, the scoreboard's totals fade to the figures that stand while the rows slide back to their places, instead of changing all at once. No chip plays, and nothing on the board says a correction was made.
- Each Madison row on the scoreboard carries a dark tint of the team's color from its block all the way to the total, on the start list and the table, so the total reads as the team's. A dark color such as Black or Brown has its light outline around the whole row.
- On the scoreboard, a sprint's chips come in about a third of a second apart instead of one after another, so a four-place sprint's rows are in their new order in about 2.6 seconds.
- When a rider is put out of an Elimination, the scoreboard moves their row or card from the riders still racing to the red Eliminated card. The other riders close the gap, and the count of riders remaining changes as the card lands.
- On the Points Race and Tempo Race scoreboard table, every other row is a lighter stripe, so a rider can follow their row from bib to total from across the track.
- When a race's first sprint or lap is recorded, the scoreboard clears the start list, and the table comes in already in the order of the standings, every total at 0. The points then play down the list from the top, and the rows do not move afterward.
- On the scoreboard, a rider's sprint points, laps, and penalty fade to their new figures as the chip drops onto the total, instead of changing after the new total appears. Only the total moves.
- On a rider or team card, the lap chip ("+1 lap") stays in one place when the card is clicked for a place in a sprint, instead of sliding left to make room for the place badge.
- The first rider put out of an Elimination moves to the red Eliminated card too. The scoreboard clears the start list, the riders come in with the one put out still among them, and then that rider moves as later riders do.
- On a scoreboard table longer than one page, each sprint, lap, or penalty plays on the page that holds most of the riders or teams who scored, turning to it if needed. A row that moves to another page slides up or down toward its new place, off the top or off the bottom.
- When a rider or team is marked Did Not Finish, Disqualify, or Withdrawn during a race (or one is undone), the scoreboard table keeps its row and type sizes. The riders or teams still racing fill the pages at the same size.
- Fixed **Mark Final** or **Reopen** clicked while the final sprint plays on the scoreboard cutting the play short. The status changes at once, and every rider's or team's points still play.
- A scoreboard that is off or showing the logo keeps its motion in time with the preview. Shown again, it shows where the motion stands, so a play that ended while it was out of sight is at rest, and an Elimination's move partway through goes on from where it is.
- When a Did Not Finish or a Disqualify is an Elimination's first entry, the first rider then put out moves to the red Eliminated card on the scoreboard, as later riders do, instead of appearing there at once.
- On the Madison scoreboard table, when a race is decided or reopened, the places slide to their new width and fade between "1" and "1st" over half a second once the points have played, instead of the whole table jumping sideways. On both tables, the PENALTY column slides open as the first penalty fades in, and slides shut when it is undone, instead of the figures beside it jumping.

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
