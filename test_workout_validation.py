from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch

from app import TreadmillApp
from qz_discovery_ui import DiscoveryControls
from qz_ws_payload import build_save_payload
from qz_xml_export import export_workout
import workout_data


def time_segment(duration=1, **overrides):
    return dict(name="Run", duration_min=duration, speed_kmh=12, incline_percent=0) | overrides


def block(*segments, repetitions=1, name="Repeats"):
    return {"type": "block", "name": name, "repetitions": repetitions, "segments": list(segments)}


def assess(blocks):
    return workout_data.assess_editor_workout(blocks)


class WorkoutValidationTests(unittest.TestCase):
    def test_empty_ordinary_and_unusual_valid_workouts(self):
        for entries in ([], [block(time_segment())],
                        [block(time_segment(1440, incline_percent=-3, speed_kmh=20),
                               time_segment(1, incline_percent=12, speed_kmh=1))]):
            with self.subTest(entries=entries):
                blocks = workout_data.normalize_workout({"blocks": entries})["blocks"]
                self.assertEqual(assess(blocks).issues, ())

    def test_empty_block_warning_has_location_and_keeps_serializations(self):
        document = {"blocks": [block(name="Optional"), block(time_segment())]}
        normalized = workout_data.normalize_workout(document)
        before = deepcopy(normalized)
        xml = export_workout(normalized).xml
        payload = build_save_payload(normalized, name="Run")
        result = assess(normalized["blocks"])
        self.assertEqual([(i.severity, i.code, i.entry_index) for i in result.issues],
                         [("WARNING", "empty_block", 0)])
        self.assertEqual(result.totals, (1, 0.2))
        self.assertEqual(normalized, before)
        self.assertEqual(workout_data.normalize_workout(normalized), before)
        self.assertEqual(export_workout(normalized).xml, xml)
        self.assertEqual(build_save_payload(normalized, name="Run"), payload)
        self.assertEqual(payload["content"]["list"][0]["duration"], "00:01:00")

    def test_legacy_time_and_distance_can_round_to_zero_in_the_table(self):
        time = time_segment(0.0003, speed_kmh="12")
        distance = dict(name="Distance", speed_kmh=12, incline_percent=0,
                        measure_mode="Distance", measure_value=0.1, distance_unit="m")
        blocks = workout_data.normalize_workout({"blocks": [
            {"type": "segment", "segment": time}, block(time_segment(), distance),
        ]})["blocks"]
        before = deepcopy(blocks)
        result = assess(blocks)
        self.assertEqual([(i.severity, i.entry_index, i.segment_index) for i in result.issues],
                         [("INFO", 0, None), ("INFO", 1, 1)])
        self.assertIn("programmed", result.issues[0].message)
        self.assertIn("estimated", result.issues[1].message)
        self.assertEqual(result.profile.spans[-1].end, Decimal("1.0008"))
        self.assertEqual(blocks, before)

    def test_preview_coverage_info_uses_the_same_profile_and_full_totals(self):
        for stored_segments, repetitions, visible, expected in (
                (20, 100, 2000, ()), (21, 100, 2000, ("INFO",))):
            entries = [block(*[time_segment()] * stored_segments, repetitions=repetitions)]
            blocks = workout_data.normalize_workout({"blocks": entries})["blocks"]
            result = assess(blocks)
            self.assertEqual(tuple(i.severity for i in result.issues), expected)
            self.assertEqual(result.profile.occurrences, stored_segments * repetitions)
            self.assertEqual(len(result.profile.spans), visible)
            self.assertEqual(result.totals[0], stored_segments * repetitions)

    def test_aggregate_and_block_overflow_reuse_existing_error(self):
        for repetitions, location in (((18,), 0), ((10, 10), None)):
            with self.subTest(location=location):
                blocks = workout_data.normalize_workout({"blocks": [
                    block(time_segment(1e307, speed_kmh=1)) for _ in repetitions
                ]})["blocks"]
                for entry, count in zip(blocks, repetitions):
                    entry["repetitions"] = count
                with self.assertRaisesRegex(ValueError, "Total duration must be a finite number"):
                    workout_data.normalize_workout({"blocks": blocks})
                result = assess(blocks)
                self.assertIsNone(result.totals)
                self.assertEqual([(i.severity, i.entry_index) for i in result.issues],
                                 [("ERROR", location)])
                self.assertIn("duration", result.issues[0].message.lower())
                self.assertTrue(result.profile.spans[-1].end.is_finite())


class EditorValidationTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.close_root)
        self.enterContext(patch("app.load_qz_endpoint", return_value=None))
        self.enterContext(patch.object(DiscoveryControls, "search"))
        self.enterContext(patch("app.messagebox.showinfo"))
        self.errors = self.enterContext(patch("app.messagebox.showerror"))
        self.app = TreadmillApp(self.root)
        self.root.update()

    def close_root(self):
        for callback in self.root.tk.call("after", "info"):
            self.root.after_cancel(callback)
        self.root.destroy()

    def test_confirmed_empty_block_can_be_located_corrected_and_saved(self):
        app = self.app
        self.assertIn("No findings", app.validation_button["text"])
        app.block_repetitions.set("invalid draft")
        self.root.update()
        self.assertIn("No findings", app.validation_button["text"])
        app.add_block()
        self.errors.assert_called_once()
        self.errors.reset_mock()
        self.assertEqual(app.blocks, [])
        app.block_repetitions.set("2")
        app.add_block()
        self.assertIn("1 warning", app.validation_button["text"])
        app.validation_button.invoke()
        self.root.update()
        dialog = app.validation_details
        self.assertIsNone(dialog.grab_current())
        self.assertIn("New Block", dialog.issue_list.get(0))
        dialog.go_button.invoke()
        self.root.update()
        self.assertEqual(app.tree.selection(), ("block_0",))
        app.measure_value.set("00:")
        self.root.update()
        self.assertIn("1 warning", app.validation_button["text"])
        app.measure_value.set("01:00")
        app.add_segment()
        self.root.update()
        self.assertIn("No findings", app.validation_button["text"])
        self.assertEqual(dialog.issue_list.size(), 0)
        self.assertIn("02:00", app.summary.get())
        self.assertEqual(app.workout_preview.profile.occurrences, 2)
        self.errors.assert_not_called()

    def test_active_warning_allows_json_and_xml_export(self):
        app = self.app
        app.blocks = workout_data.normalize_workout({"blocks": [
            block(), block(time_segment()),
        ]})["blocks"]
        app.refresh_tree()
        app.update_summary()
        self.assertIn("1 warning", app.validation_button["text"])
        with TemporaryDirectory() as folder:
            json_path = Path(folder) / "workout.json"
            xml_path = Path(folder) / "workout.xml"
            with patch("app.filedialog.asksaveasfilename", side_effect=[json_path, str(xml_path)]):
                app.save_workout()
                with patch.object(app, "confirm_qz_preview", return_value=True):
                    app.export_qz_xml()
            self.assertEqual(json.loads(json_path.read_text())["blocks"], app.blocks)
            self.assertIn('duration="00:01:00"', xml_path.read_text())
        self.errors.assert_not_called()

    def test_details_locate_the_exact_segment_in_a_collapsed_block(self):
        app = self.app
        app.blocks = workout_data.normalize_workout({"blocks": [
            block(time_segment(), time_segment(0.0003)),
        ]})["blocks"]
        app.refresh_tree()
        app.tree.item("block_0", open=False)
        app.update_summary()
        app.validation_button.invoke()
        self.root.update()
        dialog = app.validation_details
        self.assertIn("1 info", app.validation_button["text"])
        self.assertIn("segment 2", dialog.issue_list.get(0))
        self.assertIn("programmed duration", dialog.message["text"])
        dialog.go_button.invoke()
        self.root.update()
        self.assertEqual(app.tree.selection(), ("segment_0_1",))
        self.assertTrue(app.tree.bbox("segment_0_1"))
        self.assertEqual(app.loaded_time_minutes, 0.0003)

    def test_overflow_after_confirmed_block_edit_is_recoverable(self):
        app = self.app
        app.blocks = workout_data.normalize_workout(
            {"blocks": [block(time_segment(1e307, speed_kmh=1))]})["blocks"]
        app.refresh_tree()
        app.update_summary()
        app.edit_block(0)
        app.block_repetitions.set("18")
        app.update_block()
        self.root.update()
        self.assertIn("1 error", app.validation_button["text"])
        self.assertIn("unavailable", app.summary.get())
        self.assertEqual(app.workout_preview.profile.occurrences, 18)
        app.save_workout()
        self.errors.assert_called_once()
        app.edit_block(0)
        app.block_repetitions.set("1")
        app.update_block()
        self.assertIn("No findings", app.validation_button["text"])
        self.assertNotIn("unavailable", app.summary.get())
