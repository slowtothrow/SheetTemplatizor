# SheetTemplatizor

A graphical TechDraw SVG sheet-template editor for **FreeCAD 26.3+**.
Version 0.2.0 is a local release candidate, not an indexed community release.

![Template editor](Resources/Media/template-editor.png)

See the [user overview and tool descriptions](Resources/Documents/Overview.md).

## Workflow

1. Select an existing TechDraw page/template, or open the workbench to choose
   a page or create a new template.
2. Edit lines, polylines, rectangles, circles, text, and editable/autofill fields
   in the canvas and item table.
3. Use metric or decimal/fractional imperial display and input. Geometry is
   always stored in millimetres.
4. Save to your own template directory. Keep both generated SVG and the JSON
   source sidecar for stable item/field IDs.
5. Apply to the intended sheets and inspect the result in TechDraw.

Selected sheets are distinguished by document and object name. The editor binds
to the selected sheet's document, not whichever document happened to be active.
Applying to a page belonging to another document is rejected before file writes.

The SVG importer handles a supported subset, not arbitrary Inkscape artwork.
Review import warnings and edit a copy of complex templates: unsupported content
may not survive regeneration. Existing SVG replacements receive timestamped
backups. FreeCAD Undo does not undo filesystem saves.

## Architecture and installation

`freecad/sheettemplatizor/` contains the namespace package, with pure model,
unit and SVG modules; a FreeCAD integration layer; and Qt canvas/editor modules.
`init_gui.py` registers the workbench with deferred commands. UI code uses
FreeCAD's `PySide` wrapper; no external Python packages are required.
Do not add `freecad/__init__.py` or change `sys.path` in runtime code.

Install this entire repository folder under the directory printed in FreeCAD:

```python
import os, FreeCAD
print(os.path.join(FreeCAD.getUserAppDataDir(), "Mod"))
```

Restart FreeCAD. Replace an older installation rather than retaining both layouts.
On Windows, 26.3 uses `%APPDATA%\FreeCAD\v26-3\Mod`. A development junction can
point to the checkout; keep the checkout in place.

## Tests

From the repository root:

```powershell
& 'C:\Program Files\FreeCAD 26.3\bin\python.exe' -B -m unittest discover -s tests -v
```

Core tests also run with ordinary Python. They cover units, model persistence,
SVG/field round-trips, page resolution, editable text preservation, and
cross-document apply rejection. GUI save/apply/close and representative complex
templates require acceptance testing.

## Licensing

Code, tests, icons, documentation, and screenshots are released under the
[MIT License](LICENSE). Anyone may download, install, use, modify, and
redistribute them; keep the copyright and license notice with copies.

## Before community publication

Published at [slowtothrow/SheetTemplatizor](https://github.com/slowtothrow/SheetTemplatizor),
branch `main`.

Verify clean Addon Manager installation, overview/image rendering, native
template rendering, editable values after save/reopen, Undo limitations, and
independent user feedback. Current Index rules require a repository and codebase
at least 30 days old. Update manifest version/date for each published release
and keep the indexed branch stable. Request **Addon - Addition** in
[FreeCAD/Addons](https://github.com/FreeCAD/Addons/issues/new/choose).

Official references: [layout](https://www.freecad.org/dev/academy/topics/layout/),
[manifest](https://www.freecad.org/dev/academy/topics/manifest/),
[overview/media](https://www.freecad.org/dev/academy/guides/metadata/),
[index requirements](https://www.freecad.org/dev/academy/topics/addons-index/).
