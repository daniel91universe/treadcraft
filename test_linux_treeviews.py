"""Tk layout regressions for the workout and QZ service trees."""
import tkinter as tk
from tkinter import font as tkfont, ttk
import unittest
from unittest.mock import patch

from app import TreadmillApp
from qz_discovery import QzService, SERVICE_TYPE
from qz_discovery_ui import DiscoveryControls


class TreeviewLayoutTests(unittest.TestCase):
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
        self.root.update()

    def close_root(self):
        for callback in self.root.tk.call("after", "info"):
            self.root.after_cancel(callback)
        self.root.destroy()

    def open_dialog(self):
        self.app.qz_discovery.open()
        self.root.update()
        return self.app.qz_discovery

    def open_dialog_with_heading_width(self, endpoint_text_width):
        with patch("qz_discovery_ui.tkfont.Font") as heading_font:
            heading_font.return_value.measure.side_effect = lambda label: (
                endpoint_text_width if label.startswith("IPv4") else 200
            )
            controls = self.app.qz_discovery
            controls.open()
            initial_width = controls.listbox.column("endpoint")["width"]
        self.root.update()
        return controls, initial_width

    def test_endpoint_column_keeps_legacy_floor_when_heading_is_narrow(self):
        controls, initial_width = self.open_dialog_with_heading_width(231)
        tree = controls.listbox
        self.assertEqual(initial_width, 330)
        self.assertEqual(tree.column("endpoint")["minwidth"], 330)
        self.assertGreaterEqual(tree.column("endpoint")["width"], 330)
        self.assertEqual(tree.column("service")["minwidth"], 222)
        self.assertEqual(controls.dialog.minsize()[0], 222 + 330 + 28)

    def test_endpoint_column_keeps_larger_dynamic_heading_width(self):
        controls, initial_width = self.open_dialog_with_heading_width(444)
        tree = controls.listbox
        self.assertEqual(initial_width, 466)
        self.assertEqual(tree.column("endpoint")["minwidth"], 466)
        self.assertGreaterEqual(tree.column("endpoint")["width"], 466)
        self.assertEqual(tree.column("service")["minwidth"], 222)
        self.assertEqual(controls.dialog.minsize()[0], 222 + 466 + 28)

    def test_shared_rows_clear_effective_font_with_vertical_margin(self):
        controls = self.open_dialog()
        style = ttk.Style(self.root)
        body_font = tkfont.Font(root=self.root, font=style.lookup("Treeview", "font"))
        linespace = body_font.metrics("linespace")
        rowheight = int(style.lookup("Treeview", "rowheight"))
        self.assertGreaterEqual(rowheight, linespace + 8)
        self.assertEqual(self.app.tree.cget("style"), "")
        self.assertEqual(controls.listbox.cget("style"), "")
        self.app.tree.insert("", "end", iid="sample", text="Agypq")
        controls.services = (QzService("Agypq." + SERVICE_TYPE, ("ws://192.0.2.1:12345/",)),)
        controls.render()
        self.root.update()
        self.assertEqual(self.app.tree.bbox("sample")[3], rowheight)
        self.assertEqual(controls.listbox.bbox("0")[3], rowheight)
        self.assertEqual(style.lookup("Treeview", "background"), self.app.colors["input"])

    def test_rowheight_tracks_an_alternate_resolved_font(self):
        with patch("app.UI_FONT", "Courier New"):
            self.app.configure_styles()
        style = ttk.Style(self.root)
        resolved_font = tkfont.Font(root=self.root, font=style.lookup("Treeview", "font"))
        linespace = resolved_font.metrics("linespace")
        self.assertEqual(int(style.lookup("Treeview", "rowheight")),
                         linespace + 2 * max(4, round(linespace * 0.1)))

    def test_qz_headings_fit_at_minimum_and_after_resize(self):
        controls = self.open_dialog()
        dialog = controls.dialog
        tree = controls.listbox
        style = ttk.Style(self.root)
        heading_font = tkfont.Font(root=self.root, font=style.lookup("Treeview.Heading", "font"))
        padding = int(self.root.tk.splitlist(style.lookup("Treeview.Heading", "padding"))[0])
        for column in ("service", "endpoint"):
            label = tree.heading(column)["text"]
            minimum = heading_font.measure(label) + 2 * padding + 8
            self.assertGreaterEqual(tree.column(column)["minwidth"], minimum)
            self.assertGreaterEqual(tree.column(column)["width"], minimum)
        minimum_width = dialog.minsize()[0]
        self.assertGreaterEqual(minimum_width,
                                sum(tree.column(c)["minwidth"] for c in ("service", "endpoint")) + 28)
        for width in (minimum_width, minimum_width + 240, minimum_width):
            dialog.geometry(f"{width}x{dialog.winfo_height()}")
            self.root.update()
            self.assertGreaterEqual(tree.winfo_width(),
                                    sum(tree.column(c)["minwidth"] for c in ("service", "endpoint")))
            for column in ("service", "endpoint"):
                self.assertGreaterEqual(tree.column(column)["width"], tree.column(column)["minwidth"])

    def test_long_names_and_multiple_endpoints_are_readable_and_copyable(self):
        controls = self.open_dialog()
        long_name = "Long QZ service " + "machine room " * 14
        endpoints = ("ws://192.0.2.123:12345/long/path?token=example",
                     "ws://198.51.100.24:12345/another/long/path")
        controls.services = (
            QzService(long_name + "." + SERVICE_TYPE, endpoints),
            QzService("Second." + SERVICE_TYPE, ("ws://203.0.113.7:12345/",)),
        )
        controls.render()
        self.root.update()
        self.assertEqual(controls.listbox.get_children(), ("0", "1"))
        self.assertLess(len(controls.listbox.item("0", "values")[0]), len(long_name))
        controls.listbox.selection_set("0")
        self.root.update()
        self.assertEqual(controls.details.get("1.0", "end-1c"),
                         "\n".join((long_name, *endpoints)))
        self.assertEqual(controls.details.cget("state"), "disabled")
        controls.details.tag_add("sel", "2.0", "2.end")
        controls.details.event_generate("<<Copy>>")
        self.assertEqual(self.root.clipboard_get(), endpoints[0])
        controls.details.see("end")
        self.assertGreater(controls.details.yview()[0], 0)
        controls.listbox.selection_set("1")
        self.root.update()
        self.assertIn("ws://203.0.113.7:12345/", controls.details.get("1.0", "end-1c"))
        self.assertNotIn(endpoints[0], controls.details.get("1.0", "end-1c"))


if __name__ == "__main__":
    unittest.main()
