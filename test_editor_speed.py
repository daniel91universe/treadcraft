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
from qz_xml_export import export_workout


class EditorSpeedTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.close_root)
        self.enterContext(patch('app.load_qz_endpoint', return_value=None))
        self.enterContext(patch.object(DiscoveryControls, 'search'))
        self.enterContext(patch('app.messagebox.showinfo'))
        self.enterContext(patch('app.messagebox.showerror'))
        self.app = TreadmillApp(self.root)
        self.root.update()

    def close_root(self):
        for callback in self.root.tk.call('after', 'info'):
            self.root.after_cancel(callback)
        self.root.destroy()

    def choose_unit(self, unit):
        self.assertTrue(hasattr(self.app, 'speed_unit_menu'), 'Editor needs a speed/pace selector')
        menu = self.app.speed_unit_menu
        menu.set(unit)
        menu.event_generate('<<ComboboxSelected>>')

    def test_pace_examples_and_reverse_preview(self):
        for pace, speed in (('3:00', 20), ('04:00', 15), ('04:30', 13.333333333333334),
                            ('05:00', 12), ('06:00', 10), ('07:30', 8), ('10:00', 6)):
            with self.subTest(pace=pace):
                self.choose_unit('min/km')
                self.app.speed.set(pace)
                self.assertEqual(self.app.get_segment_values()['speed_kmh'], speed)
                expected = '≈ 13.3333 km/h' if pace == '04:30' else f'{speed:g} km/h'
                self.assertEqual(self.app.speed_equivalent.get(), expected)
                self.choose_unit('km/h')
                self.assertEqual(float(self.app.speed.get()), speed)
                self.assertIn(f'{pace.zfill(5)} min/km', self.app.speed_equivalent.get())

    def test_legacy_speed_survives_toggles_and_unrelated_edit(self):
        with TemporaryDirectory() as folder:
            legacy = Path(folder) / 'legacy.json'
            legacy.write_text(json.dumps({'segments': [
                {'name': 'Legacy', 'duration_min': 0.3375,
                 'speed_kmh': '13.34567890123456', 'incline_percent': 1.5},
            ]}), encoding='utf-8')
            with patch('app.filedialog.askopenfilename', return_value=str(legacy)):
                self.app.open_workout()
        self.app.tree.selection_set('segment_0_0')
        self.root.update()
        for _ in range(10):
            self.choose_unit('min/km')
            self.assertEqual(self.app.speed.get(), '04:30')
            self.assertEqual(self.app.get_segment_values()['speed_kmh'], 13.34567890123456)
            self.choose_unit('km/h')
            self.assertEqual(float(self.app.speed.get()), 13.34567890123456)
        self.choose_unit('min/km')
        self.app.segment_name.set('Renamed')
        self.app.update_segment_button.invoke()
        segment = self.app.blocks[0]['segments'][0]
        self.assertEqual(segment['speed_kmh'], 13.34567890123456)
        self.assertEqual(segment['measure_value'], 0.3375)
        self.assertEqual(segment['incline_percent'], 1.5)

    def test_explicit_reentry_of_rounded_pace_and_speed(self):
        self.app.speed.set('13.34567890123456')
        self.choose_unit('min/km')
        self.app.speed.set('04:30')
        self.app.add_segment_button.invoke()
        self.app.tree.selection_set('standalone_0')
        self.root.update()
        self.assertEqual(self.app.get_segment_values()['speed_kmh'], 13.333333333333334)
        self.choose_unit('km/h')
        self.app.speed.set('12.125')
        self.app.update_segment_button.invoke()
        self.assertEqual(self.app.blocks[0]['segment']['speed_kmh'], 12.125)

    def test_invalid_inputs_and_existing_speed_boundaries(self):
        for unit, invalid in (
            ('km/h', ('', '0', '-1', 'NaN', 'inf', '20.001', '04:30')),
            ('min/km', ('', '00:00', '-03:00', '02:59', '03:60', '4:3', '4.30', 'inf',
                        '03:ab', '9' * 400 + ':00')),
        ):
            self.choose_unit(unit)
            for value in invalid:
                with self.subTest(unit=unit, value=value):
                    self.app.speed.set(value)
                    self.app.add_segment_button.invoke()
                    self.assertEqual(self.app.blocks, [])
            self.app.speed.set('20' if unit == 'km/h' else '03:00')
            self.assertEqual(self.app.get_segment_values()['speed_kmh'], 20)
        self.choose_unit('km/h')
        self.app.speed.set('0')
        self.choose_unit('min/km')
        self.assertEqual(self.app.speed_unit_menu.get(), 'km/h')
        self.assertEqual(self.app.speed.get(), '0')
        self.app.speed.set('0.001')
        self.choose_unit('min/km')
        self.assertEqual(self.app.speed.get(), '60000:00')
        self.assertEqual(self.app.get_segment_values()['speed_kmh'], 0.001)

    def test_preset_keeps_selected_unit_and_authoritative_speed(self):
        self.choose_unit('min/km')
        self.app.preset_type.set('Tempo Run')
        self.app.apply_preset()
        self.assertEqual(self.app.speed.get(), '05:27')
        self.assertEqual(self.app.speed_equivalent.get(), '11 km/h')
        self.assertEqual(self.app.get_segment_values()['speed_kmh'], 11)
        self.app.add_segment_button.invoke()
        self.assertEqual(self.app.speed_unit_menu.get(), 'min/km')
        self.assertEqual(self.app.speed.get(), '10:00')

    def test_json_round_trip_totals_xml_and_websocket(self):
        self.choose_unit('min/km')
        self.app.speed.set('04:30')
        self.app.measure_value.set('01:30')
        self.app.add_segment_button.invoke()
        self.app.segment_name.set('Distance run')
        self.app.speed.set('04:30')
        self.app.measure_mode.set('Distance')
        self.app.measure_value.set('500')
        self.app.distance_unit.set('m')
        self.app.add_segment_button.invoke()
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'workout.json'
            with patch('app.filedialog.asksaveasfilename', return_value=str(path)):
                self.app.save_workout()
            saved = json.loads(path.read_bytes())
            self.app.blocks = []
            with patch('app.filedialog.askopenfilename', return_value=str(path)):
                self.app.open_workout()
        self.assertEqual(saved['format_version'], 4)
        self.assertEqual(self.app.blocks, saved['blocks'])
        self.assertIn('03:45', self.app.summary.get())
        self.assertEqual(saved['estimated_distance_km'], 0.8333)
        rows = list(ET.fromstring(export_workout(saved).xml))
        payload = build_save_payload(saved, name='Pace workout')['content']['list']
        for index, duration in enumerate(('00:01:30', '00:02:15')):
            self.assertEqual(saved['blocks'][index]['segment']['speed_kmh'], 13.333333333333334)
            self.assertEqual(rows[index].get('speed'), '13.333333333333334')
            self.assertEqual(payload[index]['speed'], 13.333333333333334)
            self.assertEqual(rows[index].get('duration'), duration)
            self.assertEqual(payload[index]['duration'], duration)
            self.assertNotIn('zonehr', rows[index].attrib)
            self.assertNotIn('zoneHR', payload[index])
        self.assertEqual(rows[1].get('distance'), '0.5')
        self.assertEqual(payload[1]['distance'], 0.5)
