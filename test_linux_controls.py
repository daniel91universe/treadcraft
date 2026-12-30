"""Geometry and interaction regressions for Linux clam controls."""
import sys
import tkinter as tk
from tkinter import font as tkfont, ttk
import unittest
from unittest.mock import patch

from app import TreadmillApp
from qz_discovery_ui import DiscoveryControls


class LinuxControlTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.close_root)
        self.enterContext(patch("app.load_qz_endpoint", return_value=None))
        self.enterContext(patch("app.save_qz_endpoint"))
        self.enterContext(patch.object(DiscoveryControls, "search"))
        self.app = TreadmillApp(self.root)
        self.root.geometry("900x600")
        self.root.update()

    def close_root(self):
        for callback in self.root.tk.call("after", "info"):
            self.root.after_cancel(callback)
        self.root.destroy()

    def controls(self, widget, kind):
        return [child for child in widget.winfo_children()
                if isinstance(child, kind)] + [found
                for child in widget.winfo_children()
                for found in self.controls(child, kind)]

    def test_clam_arrow_geometry_and_tree_rows(self):
        if sys.platform != "linux":
            self.skipTest("Linux geometry")
        style = ttk.Style(self.root)
        self.assertEqual(style.theme_use(), "clam")
        linespace = tkfont.Font(root=self.root, font=style.lookup("Treeview", "font")).metrics("linespace")
        expected = round(linespace * 0.45)
        self.assertIn("arrowsize", style.element_options("Combobox.downarrow"))
        self.assertEqual(int(style.lookup("TCombobox", "arrowsize")), expected)
        self.assertEqual(int(style.lookup("Vertical.TScrollbar", "arrowsize")), expected)
        self.assertEqual(int(style.lookup("Horizontal.TScrollbar", "arrowsize")), expected)
        scrollbars = self.controls(self.root, ttk.Scrollbar)
        self.assertEqual(len(scrollbars), 3)
        for scrollbar in scrollbars:
            thickness = (scrollbar.winfo_width() if str(scrollbar.cget("orient")) == "vertical"
                         else scrollbar.winfo_height())
            self.assertEqual(thickness, expected)
            self.assertGreater(scrollbar.winfo_width() * scrollbar.winfo_height(), 0)
        combos = [combo for combo in self.controls(self.root, ttk.Combobox)
                  if combo.winfo_ismapped()]
        self.assertEqual(len(combos), 3)
        self.assertIn(self.app.speed_unit_menu, combos)
        for combo in combos:
            arrow_x = next(x for x in range(combo.winfo_width())
                           if combo.identify(x, combo.winfo_height() // 2) == "downarrow")
            self.assertEqual(combo.winfo_width() - arrow_x, expected)
            self.assertGreater(combo.winfo_height(), linespace)
            self.assertGreater(combo.winfo_width() - expected, 0)
        self.assertEqual(int(style.lookup("Treeview", "rowheight")),
                         linespace + 2 * max(4, round(linespace * 0.1)))

    def test_scroll_views_and_combobox_states(self):
        tree = self.app.tree
        for index in range(30):
            tree.insert("", "end", text=f"Row {index}")
        tree.column("#0", width=1000, stretch=False)
        self.root.update()
        vertical = next(s for s in self.controls(self.root, ttk.Scrollbar)
                        if str(s.cget("orient")) == "vertical" and s.master is tree.master)
        horizontal = next(s for s in self.controls(self.root, ttk.Scrollbar)
                          if str(s.cget("orient")) == "horizontal")
        self.assertLess(vertical.get()[1], 1.0)
        tree.yview_moveto(1.0)
        self.root.update()
        self.assertGreater(vertical.get()[0], 0.0)
        self.assertLess(horizontal.get()[1], 1.0)
        tree.xview_moveto(1.0)
        self.root.update()
        self.assertGreater(horizontal.get()[0], 0.0)
        combo = next(c for c in self.controls(self.root, ttk.Combobox)
                     if c.cget("textvariable") == str(self.app.measure_mode))
        self.assertEqual(str(combo.cget("state")), "readonly")
        combo.event_generate("<ButtonPress-1>", x=combo.winfo_width() - 5,
                             y=combo.winfo_height() // 2)
        self.root.update()
        popdown = combo.tk.call("ttk::combobox::PopdownWindow", str(combo))
        self.assertTrue(int(combo.tk.call("winfo", "ismapped", popdown)))
        combo.event_generate("<Down>")
        combo.event_generate("<Return>")
        self.root.update()
        self.assertEqual(self.app.measure_mode.get(), "Distance")
        self.assertTrue(self.app.distance_unit_menu.winfo_ismapped())
        combo.configure(state="normal")
        combo.delete(0, "end")
        combo.insert(0, "Time")
        self.assertEqual(combo.get(), "Time")
        combo.configure(state="disabled")
        self.assertIn("disabled", combo.state())

    def test_windows_branch_does_not_set_arrow_size(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        other = TreadmillApp.__new__(TreadmillApp)
        other.root = root
        with patch("app.sys.platform", "win32"):
            other.configure_styles()
        style = ttk.Style(root)
        for name in ("TCombobox", "Vertical.TScrollbar", "Horizontal.TScrollbar"):
            self.assertNotIn("arrowsize", style.configure(name) or {})
        self.assertIsNone(style.configure("Horizontal.TScrollbar"))


if __name__ == "__main__":
    unittest.main()
