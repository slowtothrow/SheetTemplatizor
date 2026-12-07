# SPDX-License-Identifier: MIT
"""FreeCAD GUI entry point for SheetTemplatizor."""

import os

import FreeCADGui as Gui


_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_ICONS_DIR = os.path.join(_ROOT, "Resources", "Icons")
_ICON = os.path.join(_ICONS_DIR, "SheetTemplatizor.svg")

Gui.addIconPath(_ICONS_DIR)


class SheetTemplatizorWorkbench(Gui.Workbench):
    MenuText = "SheetTemplatizor"
    ToolTip = "Create and edit FreeCAD TechDraw sheet templates"
    Icon = ""

    def Initialize(self):
        from .freecad_commands import register_commands

        register_commands()
        self.appendToolbar("SheetTemplatizor", ["SheetTemplatizor_OpenEditor"])
        self.appendMenu("SheetTemplatizor", ["SheetTemplatizor_OpenEditor"])

    def Activated(self):
        return

    def Deactivated(self):
        return

    def GetClassName(self):
        return "Gui::PythonWorkbench"


SheetTemplatizorWorkbench.Icon = _ICON
Gui.addWorkbench(SheetTemplatizorWorkbench())
