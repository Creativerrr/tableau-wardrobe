# Wardrobe — one Tableau dashboard, several outfits, one switch

You have a Tableau dashboard. This kit gives it **outfits**: a copy of the dashboard per
theme, each wearing its own colours, with a row of buttons at the top that moves between
them. Your original dashboard is left as it was.

```
themes/        four outfits (Paper, Night, Mint, Plum). A theme is 12 colour ROLES, not hexes per chart.
wardrobe.py    one Python 3 file, standard library only. No install.
SKILL.md       the instructions to give your own AI agent.
BY-HAND.md     the same result in Tableau Desktop with no script.
```

```bash
python3 wardrobe.py census my.twbx --dash "Overview"        # what carries colour, what a theme can reach
python3 wardrobe.py dress  my.twbx --dash "Overview" --themes themes --out my-dressed.twbx
```

Open `my-dressed.twbx`, go to the dashboard `Overview · Paper`, and press the buttons at the
top (in presentation mode, or with Option/Alt held while you click when editing).

**How it is built** (the whole idea): Tableau keeps most colours as fixed values inside each
worksheet and dashboard, and a colour you give a field is shared by every sheet in the
workbook. So an outfit has to OWN its sheets. The kit copies the dashboard and its
worksheets once per theme, repaints each copy by role, gives coloured fields their own copy
per outfit, copies the dashboard's actions, and adds Go-to-Sheet buttons. Your workbook
grows by (sheets on the dashboard + 1) per outfit.

**What it cannot reach**: tooltips (Tableau draws them on its own white box, so they keep
their colours), image objects, web objects, extensions, and the background map's tiles
(only Tableau's light/dark map style is set). `census` lists every one for your dashboard.

**Make your own outfit**: copy a file in `themes/`, change the name and the 12 colours.
`python3 wardrobe.py check --themes themes` refuses any theme whose text would not read on
its own background.

## Scope of the demonstration

Journey 12 shows switching between already-built copies, not designing a dashboard in one second. The recorded 0.183-second command was one Superstore sample run; it is not a general performance guarantee. The film reports two samples tested so far. Review the output in Tableau Desktop before sharing it, including filters and navigation. Editing the original chart requires rebuilding its outfits.

The HR app's Soft, Paper, Rose and Dream outfits are different from this downloadable kit's Mint, Night, Paper and Plum themes. No source datasets, dashboard workbooks or third-party video clips are included.
