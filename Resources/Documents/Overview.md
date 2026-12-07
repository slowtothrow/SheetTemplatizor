# SheetTemplatizor

Create and edit TechDraw SVG sheet templates in a graphical editor.
Requires FreeCAD 26.3 or newer.

![Graphical TechDraw template editor](https://raw.githubusercontent.com/slowtothrow/SheetTemplatizor/main/Resources/Media/template-editor.png)

## Tools

- **Open Template Editor** opens the selected TechDraw page's template,
  presents a sheet selector, or starts a new template.
- **Canvas and item table** edits lines, polylines, rectangles, circles,
  and text with selection, movement, resizing, and undo/redo.
- **Fields** defines editable TechDraw text and autofill bindings.
- **Units and grid** supports metric and decimal/fractional imperial input;
  geometry stays in millimetres.
- **Save / Save As New** writes an SVG and a JSON source sidecar.
  Retain both files for continued editing.
- **Apply Changes** updates the chosen document's TechDraw templates while
  preserving applicable page-specific editable text.

## Quick start

1. Select an existing TechDraw page or activate SheetTemplatizor.
2. Choose **Open Template Editor**, then a sheet or a new template.
3. Edit geometry and fields in the canvas/table.
4. Save to your own template directory, not the FreeCAD installation directory.
5. Apply to the intended sheets and inspect the result in TechDraw.

## Important limits

This is a local release candidate, not an indexed community release.
The importer supports a subset of SVG, not an arbitrary illustration format.
Review import warnings before saving; use a copy of complex templates.
Unsupported artwork may not survive regeneration.

Applying to a page in a different document is rejected. Saving an SVG is a
filesystem operation: FreeCAD Undo does not restore overwritten files.
Timestamped backups are made when replacing existing templates.
