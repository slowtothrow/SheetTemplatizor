# SheetTemplatizor

**Design and edit TechDraw drawing-sheet templates visually, right inside FreeCAD.**

SheetTemplatizor is a FreeCAD workbench for creating and changing the templates
behind your TechDraw pages: the border, title block, logo area, and fill-in
fields such as title, drawing number, author, and date. Instead of hand-editing
SVG files in a separate program, you draw and arrange everything on a canvas,
then save the template and apply it to your drawing pages.

![The SheetTemplatizor editor showing a title block on a drawing sheet](Resources/Media/template-editor.png)

## What you can do

- **Edit existing templates.** Open the template used by any TechDraw page,
  including FreeCAD's built-in templates, and change it.
- **Start from scratch.** Create a new template for any sheet size.
- **Draw title blocks and borders.** Add lines, polylines, rectangles, circles,
  and text, then move and resize them on the canvas or set exact values in the
  item table. Choose fonts, colors, line styles, and text alignment.
- **Add fill-in fields.** Create editable text fields for TechDraw pages, and
  optionally have TechDraw fill them automatically with the author, date,
  organization, scale, sheet number, or title.
- **Work in your units.** Enter sizes in millimetres or in decimal or fractional
  inches, with a snapping grid.
- **Apply to your drawings.** Update one or more TechDraw pages with the new
  template, while keeping the text you already entered on each page.

## Tools

| Tool | What it does |
|---|---|
| **Open Template Editor** | Opens the selected page's template, lets you pick a page, or starts a new template. |
| **Canvas and item table** | Draw and select items on the sheet, or edit their exact positions and sizes in the table. Includes undo and redo while you edit. |
| **Fields** | Create editable text fields and choose what fills them automatically. |
| **Units and grid** | Switch between metric and imperial input and set the snapping grid. |
| **Save / Save As New** | Saves your template as an SVG file, plus a small companion file that keeps it editable. |
| **Apply Changes** | Updates the chosen TechDraw pages to use your template. |

## Getting started

1. Open a document with a TechDraw page and select the page, or just switch
   to the **SheetTemplatizor** workbench.
2. Click **Open Template Editor**, then pick a page or start a new template.
3. Draw and arrange your border, title block, and fields.
4. Click **Save As New** and save into your own templates folder (not the FreeCAD
   program folder).
5. Click **Apply Changes** to update your pages, then check them in TechDraw.

## Good to know

- **Keep both saved files together.** Saving creates an `.svg` template and a
  matching `.json` file. The `.json` file lets you reopen and edit the template
  later without losing anything, so keep them in the same folder.
- **Templates from other programs may not come through completely.** Lines, shapes,
  and text import well. Curves and complex artwork (for example, detailed logos
  made in Inkscape) may be simplified or skipped. The editor warns you when that
  happens, so work on a copy of complex templates.
- **Backups are automatic.** When you overwrite an existing template, a dated
  backup copy is made first.
- **FreeCAD Undo doesn't undo saved files.** Saving a template writes a file to
  disk. Use the automatic backups to go back to an earlier version.
- **Pages update in their own document.** A template is applied only to pages in
  the document you opened it from.

## Installation

**Requires FreeCAD 26.3 or newer.**

**Add-on Manager (recommended):** once listed, open **Tools → Add-on Manager**,
search for *SheetTemplatizor*, click **Install**, and restart FreeCAD.

**Manual install:** download this repository (**Code → Download ZIP**), extract it,
and place the folder in your FreeCAD `Mod` folder. To find it, run this in FreeCAD's
Python console:

```python
import os, FreeCAD; print(os.path.join(FreeCAD.getUserAppDataDir(), "Mod"))
```

Restart FreeCAD and choose **SheetTemplatizor** from the workbench list.

## Feedback and help

Found a problem or have an idea? Please
[open an issue](https://github.com/slowtothrow/SheetTemplatizor/issues).
Attaching the template file you were working with makes it much easier to help.

## License

Free to download, use, modify, and share under the [MIT License](LICENSE).
