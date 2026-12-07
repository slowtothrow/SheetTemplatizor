# SheetTemplatizor

Design and edit TechDraw drawing-sheet templates visually: borders, title blocks,
and fill-in fields, all without leaving FreeCAD. Requires FreeCAD 26.3 or newer.

![The SheetTemplatizor editor showing a title block on a drawing sheet](https://raw.githubusercontent.com/slowtothrow/SheetTemplatizor/main/Resources/Media/template-editor.png)

## Tools

- **Open Template Editor**: edits the selected page's template, lets you pick a
  page, or starts a new template.
- **Canvas and item table**: draw lines, polylines, rectangles, circles, and text.
  Move and resize them, with undo and redo.
- **Fields**: editable text fields for TechDraw pages, optionally filled automatically.
- **Units and grid**: millimetres or decimal/fractional inches, with a snapping grid.
- **Save / Save As New**: saves an SVG template plus a companion file that keeps it editable.
- **Apply Changes**: updates your TechDraw pages and keeps the text already
  entered on each page.

## How to use it

1. Select a TechDraw page, or switch to SheetTemplatizor.
2. Click **Open Template Editor** and pick a page or start a new template.
3. Draw and arrange your border, title block, and fields.
4. Save into your own templates folder.
5. Click **Apply Changes**, then check the pages in TechDraw.

## Good to know

- Keep the `.svg` and `.json` files together so you can edit the template later.
- Curves and complex artwork from other programs may be simplified. You'll see a
  warning, so edit a copy of complex templates.
- Overwriting a template makes a dated backup first. FreeCAD Undo doesn't undo saved files.
