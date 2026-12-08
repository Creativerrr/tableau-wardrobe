---
name: tableau-wardrobe
description: Give a Tableau dashboard several colour outfits and a switch between them, using wardrobe.py from this folder. Use when asked to theme, re-skin, dress, or make a Tableau dashboard switchable between looks.
---

# Tableau wardrobe — instructions for an agent

You have this folder (`wardrobe.py`, `themes/`, this file) and a Tableau workbook
(`.twb` or `.twbx`). You need Python 3. Nothing else: no install, no network, no other files.

## What you are making
A NEW workbook in which the chosen dashboard exists once per theme (`<Dashboard> · <Theme>`),
each copy wearing that theme's colours, with a row of text buttons at the top of every copy
(one per theme) that navigates to that outfit. The original dashboard and sheets stay as they were.

## Steps, in order
1. **Find the dashboard name.** If the person did not name one, list them:
   `python3 wardrobe.py census <workbook> --dash x` refuses and prints `dashboards: [...]` (stories are not dashboards and are refused).
   Pick the one they mean. If there are several and nothing says which, ask once; if you cannot
   ask, dress EVERY dashboard (step 4, chained) and say so — that is never worse than guessing.
2. **Census it** (read-only): `python3 wardrobe.py census <workbook> --dash "<name>" > census.json`.
   Read `summary.dress` first: it says either that dress can write this dashboard or exactly why
   dress would refuse (census tries the same steps). Then read `summary.cannot_reach_because`. Tell the person, in one line each, what will NOT
   change colour (e.g. tooltips, images, map tiles). Do not try to fix those by editing XML.
3. **Pick themes.** Use `themes/` as given unless the person asked for other colours. To add
   one, copy a theme file, change `name` (plain words) and all 12 `roles`, then run
   `python3 wardrobe.py check --themes <dir>`; it refuses a theme whose text would not read.
4. **Dress**: `python3 wardrobe.py dress <workbook> --dash "<name>" --themes <dir> --out <new file>`.
   - `--out` must be a new file of the same kind (`.twb`→`.twb`, `.twbx`→`.twbx`). Never overwrite the input.
   - Exit code 0 = written; the JSON says what each outfit got. Exit code 2 = refused, nothing
     written, the reason is on stderr. Report the reason; do not hand-edit the workbook to get round it.
5. **Check the result** before you say it is done:
   - the input file's checksum is unchanged (`shasum -a 256` before and after);
   - the output parses and has one new dashboard per theme:
     `grep -c "<dashboard " <out>` (inside a `.twbx`, unzip the `.twb` first) went up by the number of themes;
   - every outfit in the JSON lists the same worksheets with ` · <Theme>` appended.
6. **Hand over** with: the output path, the dashboard names to open, what could not be
   reached (from step 2), and how to press the switch: in Tableau Desktop a navigation button
   responds to a plain click in presentation mode (F7 / the Presentation Mode button) and to
   Option-click (Mac) / Alt-click (Windows) while editing.

## Rules
- Do not edit the workbook XML yourself; the script checks its own output and refuses instead of writing half a result.
- If the person wants to change a chart later, they change the ORIGINAL and dress again from
  the original (dressing an already-dressed workbook is refused because the names exist).
- **Several dashboards:** dress one per run and chain the runs — the second run takes the first
  run's output as its input (`dress A.twbx --dash One --out B.twbx`, then
  `dress B.twbx --dash Two --out C.twbx`). Each dashboard's buttons switch between ITS outfits;
  the kit does not link one dashboard's outfits to another's.
- Each outfit adds one dashboard and one copy of every sheet on it; mention this if the workbook is large.
- `.twb` files point at their data by path; give the person a `.twbx` back if you were given one.

## If something goes wrong
| message | meaning | do |
|---|---|---|
| `no dashboard 'X' (dashboards: [...])` | wrong name | use a name from the list, exactly |
| `missing role(s) ...` | a theme file lacks a colour | add it; all 12 roles are required |
| `... reads at 2.1:1, needs 4.5:1` | text would not read on that ground | change `ink`, `canvas` or `card` |
| `already exists — was this workbook dressed before?` | dressing a dressed file | dress the original |
| `embeds other dashboards/stories` | unsupported layout | say so; do not work round it |
| `is a story, not a dashboard` | you named a story | dress the dashboards the story shows instead |
| `not a Tableau workbook` | wrong file | ask for the `.twb`/`.twbx` |
