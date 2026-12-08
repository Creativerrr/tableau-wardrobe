# The same wardrobe by hand, in Tableau Desktop (no script)

The construction is the one `wardrobe.py` writes: **one copy of the dashboard AND of each
worksheet on it, per outfit, plus a row of navigation buttons.** Sheets have to be copied
because Tableau stores most colours inside each sheet, and a colour given to a field
(Edit Colors) is shared by every sheet in the workbook.

Pick your colours first and write them down by role (see `themes/*.json`): canvas
(dashboard background), card (sheet background), ink (text), muted (secondary text), rule
(lines), accent…accent4 (marks / categories), low / mid / high (colour ramps).

Time: about 20 minutes per outfit for a four-sheet dashboard once you know the steps
(an estimate, not timed). Do one outfit fully, then repeat.

## For each outfit (example: "Night")
1. **Copy the sheets.** For every worksheet on the dashboard: right-click its tab ▸ **Duplicate**.
   Rename the copy (double-click the tab) to `<sheet> · Night`.
2. **Copy the dashboard.** Right-click the dashboard tab ▸ **Duplicate**; rename it `<Dashboard> · Night`.
3. **Swap in the copied sheets.** On `<Dashboard> · Night`, click each sheet on the canvas, then in
   the **Dashboard** pane's *Sheets* list hover its ` · Night` copy and click the **Swap Sheets**
   icon. Filters and legends follow the sheet.
4. **Dashboard background.** **Format ▸ Dashboard…** ▸ *Dashboard Shading* = canvas;
   *Dashboard Title* font colour = ink. For any container with a fill: select it ▸
   **Layout** pane ▸ *Background* = card.
5. **Sheet background, text, lines** (in each ` · Night` sheet): **Format ▸ Shading…** ▸
   *Worksheet* = card; **Format ▸ Font…** ▸ *Worksheet* = ink; **Format ▸ Lines…** ▸
   *Grid Lines* and *Zero Lines* = rule. Titles with their own colours: double-click the title,
   recolour the text to ink.
6. **Mark colours.**
   - One colour: **Marks** card ▸ **Color** ▸ pick accent.
   - A colour ramp (a measure on Color): **Color** ▸ **Edit Colors…** ▸ *Custom Diverging*
     (or Sequential) with low / mid / high.
   - Categories (a dimension on Color): Edit Colors would change EVERY sheet using that field.
     Right-click the field in the Data pane ▸ **Duplicate**, rename it `<field> · Night`, drag
     the copy onto **Color** in place of the original, then **Edit Colors…** to accent…accent4.
   - Maps: **Map ▸ Background Maps ▸ Dark** (or Light).
7. **Actions.** **Dashboard ▸ Actions…**: for each action on the original dashboard, **Add Action**
   of the same type with the same settings, choosing the ` · Night` dashboard and sheets as
   source and target.

## The switch (once all outfits exist)
8. On each outfit's dashboard: drag a **Horizontal** container from *Objects* to the top, then
   drag one **Navigation** object into it per outfit.
9. For each button: click its ▾ menu ▸ **Edit Button…** ▸ *Navigate to* = that outfit's dashboard,
   *Button Style* = Text, *Title* = the outfit's name; set the font colour and background
   (the current outfit's button dark, the others light reads well).
10. **Use it:** **Window ▸ Presentation Mode** (F7), then click a button. While editing, a
    navigation button needs **Option-click** (Mac) / **Alt-click** (Windows).

## What you give up by hand
Every later change to a chart must be made once per outfit (or the outfits rebuilt). The
script avoids that by re-dressing from the original in seconds.
