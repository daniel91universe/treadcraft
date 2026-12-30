import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from app import TreadmillApp
from qz_discovery_ui import DiscoveryControls
from qz_ws_payload import build_save_payload
from qz_xml_export import QzXmlExportError, export_workout


class EditorDurationTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.close_root)
        self.enterContext(patch('app.load_qz_endpoint', return_value=None))
        self.enterContext(patch.object(DiscoveryControls, 'search'))
        self.enterContext(patch('app.messagebox.showinfo'))
        self.errors = self.enterContext(patch('app.messagebox.showerror'))
        self.app = TreadmillApp(self.root)
        self.root.update()

    def close_root(self):
        for callback in self.root.tk.call('after', 'info'):
            self.root.after_cancel(callback)
        self.root.destroy()

    def select(self, row):
        self.app.tree.selection_set(row)
        self.root.update()

    def set_segment(self, value):
        self.app.segment_name.set('Run')
        self.app.measure_value.set(value)
        self.app.speed.set('10')
        self.app.incline.set('1.5')

    def test_examples_and_qz_upper_boundary(self):
        for value, seconds, qz_duration in (
            ('00:01', 1, '00:00:01'), ('00:20', 20, '00:00:20'),
            ('01:30', 90, '00:01:30'), ('02:20', 140, '00:02:20'),
            ('10:00', 600, '00:10:00'), ('60:01', 3601, '01:00:01'),
            ('1439:59', 86399, '23:59:59'),
        ):
            with self.subTest(value=value):
                self.set_segment(value)
                segment = self.app.get_segment_values()
                self.assertEqual(segment['measure_value'], seconds / 60)
                result = export_workout({'segments': [segment]})
                self.assertEqual(result.timed_seconds, seconds)
                self.assertEqual(ET.fromstring(result.xml)[0].get('duration'), qz_duration)
                self.assertEqual(result.duration_adjustment_seconds, 0)
                self.assertNotIn('duration_rounded', {item.code for item in result.diagnostics})

    def test_invalid_input_does_not_add_or_update(self):
        self.assertEqual(self.app.measure_value.get(), '10:00')
        for value in ('', '1:30', '01:', ':30', '01:3', 'ab:20', '01:aa',
                      '00:60', '-1:30', '10', '00:00', '9' * 310 + ':00'):
            with self.subTest(value=value):
                self.set_segment(value)
                self.app.add_segment_button.invoke()
                self.assertEqual(self.app.blocks, [])
                self.errors.assert_called_once()
                self.errors.reset_mock()
        self.set_segment('00:20')
        self.app.add_segment_button.invoke()
        self.select('standalone_0')
        self.app.measure_value.set('01:60')
        self.app.update_segment_button.invoke()
        self.errors.assert_called_once()
        self.assertEqual(self.app.blocks[0]['segment']['measure_value'], 20 / 60)
        self.assertEqual(self.app.measure_value.get(), '01:60')

    def test_time_and_distance_drafts_survive_switching_modes(self):
        mode = next(widget for widget in self.app.distance_unit_menu.master.winfo_children()
                    if widget.winfo_class() == 'TCombobox'
                    and widget.cget('textvariable') == str(self.app.measure_mode))
        self.set_segment('00:20')
        mode.current(1)
        mode.event_generate('<<ComboboxSelected>>')
        self.assertTrue(self.app.distance_unit_menu.winfo_manager())
        self.app.measure_value.set('0.009')
        mode.current(0)
        mode.event_generate('<<ComboboxSelected>>')
        self.assertFalse(self.app.distance_unit_menu.winfo_manager())
        self.assertEqual(self.app.measure_value.get(), '00:20')
        mode.current(1)
        mode.event_generate('<<ComboboxSelected>>')
        self.assertEqual(self.app.measure_value.get(), '0.009')
        self.assertEqual(self.app.get_segment_values()['measure_value'], 0.009)

    def test_editor_keeps_json_range_and_both_qz_paths_enforce_their_limit(self):
        self.set_segment('1440:00')
        segment = self.app.get_segment_values()
        self.assertEqual(segment['measure_value'], 1440)
        workout = {'segments': [segment]}
        with self.assertRaisesRegex(QzXmlExportError, '23:59:59'):
            export_workout(workout)
        with self.assertRaisesRegex(QzXmlExportError, '23:59:59'):
            build_save_payload(workout, name='Out of range')

    def test_repeat_totals_use_authoritative_timed_minutes(self):
        self.app.block_name.set('Repeat')
        self.app.block_repetitions.set('100')
        self.app.add_block()
        self.select('block_0')
        self.set_segment('00:20')
        self.app.add_segment_button.invoke()
        self.assertAlmostEqual(self.app.calculate_totals()[0] * 60, 2000)
        self.assertEqual(self.app.tree.set('block_0', 'duration'), '33:20')
        self.assertIn('33:20', self.app.summary.get())

    def test_mixed_workout_edit_save_reopen_and_qz(self):
        self.set_segment('00:20')
        self.app.add_segment_button.invoke()
        self.select('standalone_0')
        self.assertEqual(self.app.measure_value.get(), '00:20')
        self.app.measure_value.set('01:30')
        self.app.update_segment_button.invoke()
        self.app.block_name.set('Repeat')
        self.app.block_repetitions.set('3')
        self.app.add_block()
        self.select('block_1')
        self.set_segment('02:20')
        self.app.add_segment_button.invoke()
        self.select('block_1')
        self.set_segment('500')
        self.app.measure_mode.set('Distance')
        self.app.distance_unit.set('m')
        self.app.add_segment_button.invoke()

        with TemporaryDirectory() as folder:
            path = Path(folder) / 'mixed.json'
            with patch('app.filedialog.asksaveasfilename', return_value=str(path)):
                self.app.save_workout()
            saved = json.loads(path.read_bytes())
            self.assertEqual(saved['format_version'], 4)
            self.assertEqual(saved['blocks'], self.app.blocks)
            self.app.blocks = []
            with patch('app.filedialog.askopenfilename', return_value=str(path)):
                self.app.open_workout()

        self.assertEqual(self.app.blocks, saved['blocks'])
        self.assertEqual(self.app.tree.set('standalone_0', 'duration'), '01:30')
        self.assertEqual(self.app.tree.set('block_1', 'duration'), '16:00')
        self.assertIn('17:30', self.app.summary.get())
        self.select('segment_1_0')
        self.assertEqual(self.app.measure_value.get(), '02:20')
        self.select('segment_1_1')
        self.assertEqual(self.app.measure_mode.get(), 'Distance')
        self.assertEqual(float(self.app.measure_value.get()), 500)
        self.assertEqual(self.app.distance_unit.get(), 'm')

        xml = export_workout(saved)
        self.assertEqual(xml.timed_seconds, 510)
        expected = ['00:01:30'] + ['00:02:20', '00:03:00'] * 3
        rows = list(ET.fromstring(xml.xml))
        payload = build_save_payload(saved, name='Mixed')
        payload_rows = json.loads(json.dumps(payload))['content']['list']
        self.assertEqual([row.get('duration') for row in rows], expected)
        self.assertEqual([row['duration'] for row in payload_rows], expected)
        for index, (row, payload_row) in enumerate(zip(rows, payload_rows)):
            distance = index in (2, 4, 6)
            self.assertEqual(row.get('distance'), '0.5' if distance else None)
            self.assertEqual(payload_row.get('distance'), 0.5 if distance else None)
            self.assertEqual((row.get('speed'), row.get('inclination')), ('10', '1.5'))
            self.assertEqual((payload_row['speed'], payload_row['inclination']), (10, 1.5))
            self.assertEqual(row.get('forcespeed'), '1')
            self.assertIs(payload_row['forcespeed'], True)
            self.assertNotIn('zonehr', row.attrib)
            self.assertNotIn('zoneHR', payload_row)

    def test_legacy_fractional_second_survives_unrelated_edit(self):
        workout = {'segments': [{'name': 'Legacy', 'duration_min': 0.3375,
                                 'speed_kmh': 10, 'incline_percent': 1.5}]}
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'legacy.json'
            path.write_text(json.dumps(workout), encoding='utf-8')
            with patch('app.filedialog.askopenfilename', return_value=str(path)):
                self.app.open_workout()
        self.select('segment_0_0')
        self.assertEqual(self.app.measure_value.get(), '00:20')
        self.app.segment_name.set('Renamed')
        self.app.update_segment_button.invoke()
        segment = self.app.blocks[0]['segments'][0]
        self.assertEqual(segment['name'], 'Renamed')
        self.assertEqual(segment['measure_value'], 0.3375)
        self.assertEqual(export_workout({'blocks': self.app.blocks}).duration_adjustment_seconds,
                         export_workout(workout).duration_adjustment_seconds)
        self.select('segment_0_0')
        self.app.measure_value.set('00:21')
        self.app.update_segment_button.invoke()
        self.assertEqual(self.app.blocks[0]['segments'][0]['measure_value'], 21 / 60)
        self.errors.assert_not_called()
