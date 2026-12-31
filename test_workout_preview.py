from copy import deepcopy
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch

from app import TreadmillApp
from qz_discovery_ui import DiscoveryControls
import workout_data
from workout_data import normalize_workout


def mixed_workout():
    return {'format_version': 4, 'blocks': [
        {'type': 'segment', 'segment': {'name': 'Warm-up', 'duration_min': 1,
                                       'speed_kmh': 6, 'incline_percent': 0}},
        {'type': 'block', 'name': 'Hills', 'repetitions': 2, 'segments': [
            {'name': 'Climb', 'measure_mode': 'Time', 'measure_value': 2,
             'speed_kmh': 12, 'incline_percent': 6},
            {'name': 'Downhill', 'measure_mode': 'Distance', 'measure_value': 100,
             'distance_unit': 'm', 'speed_kmh': 6, 'incline_percent': -3},
        ]},
    ]}


class WorkoutProfileTests(unittest.TestCase):
    def build(self, blocks):
        self.assertTrue(hasattr(workout_data, 'build_workout_profile'),
                        'A reusable workout profile is required')
        return workout_data.build_workout_profile(blocks)

    def test_expanded_profile_tracks_elapsed_time_and_programmed_targets(self):
        blocks = normalize_workout(mixed_workout())['blocks']
        before = deepcopy(blocks)
        profile = self.build(blocks)
        self.assertEqual([(span.start, span.end, span.speed, span.incline, span.estimated)
                          for span in profile.spans], [
            (0, 1, 6, 0, False),
            (1, 3, 12, 6, False),
            (3, 4, 6, -3, True),
            (4, 6, 12, 6, False),
            (6, 7, 6, -3, True),
        ])
        self.assertEqual(profile.occurrences, 5)
        self.assertEqual(blocks, before)

    def test_large_workout_counts_all_occurrences_and_bounds_preview(self):
        workout = mixed_workout()
        group = workout['blocks'][1]
        group['segments'] *= 25
        group['repetitions'] = 100
        blocks = normalize_workout(workout)['blocks']
        profile = self.build(blocks)
        self.assertEqual(profile.occurrences, 5001)
        self.assertEqual(len(profile.spans), 2000)
        self.assertEqual(profile.spans[-1].end, 3000)
        self.assertEqual(profile.spans[-1].speed, 12)
        self.assertEqual(len(blocks[1]['segments']), 50)

    def test_expanding_large_finite_duration_keeps_positions_finite(self):
        workout = {'blocks': [{'name': 'Long repeats', 'repetitions': 11, 'segments': [
            {'name': 'Long', 'duration_min': 1.6342664862384688e307,
             'speed_kmh': 1, 'incline_percent': 0},
        ]}]}
        blocks = normalize_workout(workout)['blocks']
        profile = self.build(blocks)
        end = profile.spans[-1].end
        self.assertTrue(math.isfinite(float(profile.spans[0].end / end)))
        self.assertAlmostEqual(float(profile.spans[0].end / end), 1 / 11)


class WorkoutPreviewTests(unittest.TestCase):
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
        self.assertTrue(hasattr(self.app, 'workout_preview'), 'Editor needs a workout preview')
        self.canvas = self.app.workout_preview.canvas

    def close_root(self):
        for callback in self.root.tk.call('after', 'info'):
            self.root.after_cancel(callback)
        self.root.destroy()

    def open(self, workout):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'preview.json'
            path.write_text(json.dumps(workout), encoding='utf-8')
            with patch('app.filedialog.askopenfilename', return_value=str(path)):
                self.app.open_workout()
        self.errors.assert_not_called()
        self.root.update()

    def select(self, row):
        self.app.tree.selection_set(row)
        self.root.update()

    def line(self, tag):
        return self.canvas.coords(tag)

    def text(self, tag):
        return [self.canvas.itemcget(item, 'text') for item in self.canvas.find_withtag(tag)]

    def test_canvas_uses_horizontal_steps_with_independent_signed_scales(self):
        self.open(mixed_workout())
        speed = self.line('speed-profile')
        incline = self.line('incline-profile')
        xs, ys = speed[::2], speed[1::2]
        self.assertAlmostEqual(xs[3] - xs[2], 2 * (xs[1] - xs[0]))
        self.assertEqual(xs[1], xs[2])
        self.assertEqual(ys[2], ys[3])
        self.assertLess(ys[2], ys[0])
        self.assertEqual(incline[::2], xs)
        self.assertGreater(incline[9], incline[1])  # -3% is plotted below 0%.
        self.assertTrue(self.canvas.itemcget('incline-profile', 'dash'))
        self.assertIn('07:00', self.text('time-tick'))
        self.assertIn('07:00', self.app.summary.get())
        self.assertTrue(any('estimated' in note.lower() for note in self.text('axis-note')))

    def test_plot_height_and_independent_axis_ticks(self):
        self.open(mixed_workout())
        rectangle = next(item for item in self.canvas.find_all()
                         if self.canvas.type(item) == "rectangle")
        left, top, right, bottom = self.canvas.coords(rectangle)
        self.assertEqual(bottom - top, 10 * self.app.workout_preview.line_height)
        for tag, labels, edge, side in (
            ("speed-tick", ["0", "5", "10", "15", "20"], left, -1),
            ("incline-tick", ["−3", "0", "3", "6", "9", "12"], right, 1),
        ):
            self.assertEqual(self.text(tag), labels)
            for index, item in enumerate(self.canvas.find_withtag(tag)):
                x, y = self.canvas.coords(item)
                self.assertEqual(x, edge + side * 7)
                self.assertAlmostEqual(y, bottom - index * (bottom - top) / (len(labels) - 1))
        grid = [self.canvas.coords(item) for item in self.canvas.find_withtag("speed-grid")]
        self.assertEqual(grid, [[left, bottom - step * (bottom - top) / 4,
                                 right, bottom - step * (bottom - top) / 4]
                                for step in (1, 2, 3)])

    def test_minimum_window_can_scroll_to_the_temporal_axis(self):
        self.open(mixed_workout())
        width, height = self.root.minsize()
        self.root.geometry(f"{width}x{height}")
        self.root.update()
        self.app.show_workout_preview()
        self.root.update()
        page = self.app.page_canvas
        legend_y = self.canvas.winfo_rooty() + self.app.workout_preview.line_height
        self.assertGreaterEqual(legend_y, page.winfo_rooty())
        self.assertLess(legend_y, page.winfo_rooty() + page.winfo_height())
        page.yview_scroll(1, "pages")
        self.root.update()
        self.assertEqual(page.yview()[1], 1)
        axis_note = self.canvas.bbox("axis-note")
        self.assertGreaterEqual(
            self.canvas.winfo_rooty() + axis_note[1], page.winfo_rooty())
        self.assertLessEqual(self.canvas.winfo_rooty() + axis_note[3],
                             page.winfo_rooty() + page.winfo_height())
        page.yview_moveto(0)
        self.root.update()
        self.assertEqual(page.yview()[0], 0)
        self.assertTrue(self.app.validation_button.winfo_ismapped())

    def test_draft_changes_and_unit_switch_leave_profile_until_segment_update(self):
        self.assertFalse(self.line('speed-profile'))
        self.app.measure_value.set('00:20')
        self.app.add_segment_button.invoke()
        self.root.update()
        previous = self.line('speed-profile')
        self.assertIn('00:20', self.text('time-tick'))
        self.select('standalone_0')
        menu = self.app.speed_unit_menu
        menu.set('min/km')
        menu.event_generate('<<ComboboxSelected>>')
        self.app.speed.set('04:30')
        self.app.measure_value.set('01:30')
        self.root.update()
        self.assertEqual(self.line('speed-profile'), previous)
        self.app.update_segment_button.invoke()
        self.root.update()
        self.assertLess(self.line('speed-profile')[1], previous[1])
        self.assertIn('01:30', self.text('time-tick'))
        self.select('standalone_0')
        self.app.remove_segment()
        self.root.update()
        self.assertFalse(self.line('speed-profile'))
        self.assertTrue(self.text('empty-preview'))

    def test_block_repetitions_reordering_and_loading_empty_redraw(self):
        self.open(mixed_workout())
        self.select('block_1')
        self.app.block_repetitions.set('3')
        self.app.update_block_button.invoke()
        self.root.update()
        self.assertIn('10:00', self.text('time-tick'))
        before = self.line('speed-profile')
        self.app.finish_block_drag('block_1', ('standalone_0', False))
        self.root.update()
        self.assertLess(self.line('speed-profile')[1], before[1])
        self.assertIn('10:00', self.text('time-tick'))
        self.open({'blocks': []})
        self.assertFalse(self.line('speed-profile'))

    def test_resize_preserves_model_and_scales_single_segment(self):
        self.open({'segments': [{'name': 'Brief', 'duration_min': 0.0003,
                                 'speed_kmh': 12, 'incline_percent': -1}]})
        before = deepcopy(self.app.blocks)
        initial = self.line('speed-profile')
        min_width = self.root.minsize()[0]
        for width in (min_width, min_width + 260, min_width):
            self.root.geometry(f'{width}x600')
            self.root.update()
            coords = self.line('speed-profile')
            self.assertEqual(coords[1], coords[3])
            self.assertLessEqual(coords[2], self.canvas.winfo_width())
            if width > min_width:
                self.assertGreater(coords[2] - coords[0], initial[2] - initial[0])
        self.assertEqual(self.app.blocks, before)
        self.assertIn('0.018 s', self.text('time-tick'))

    def test_extreme_duration_and_visible_graph_limit(self):
        self.open({'segments': [{'name': 'Long', 'duration_min': 1e306,
                                 'speed_kmh': 1, 'incline_percent': 0}]})
        self.assertTrue(self.line('speed-profile'))
        self.assertTrue(any('e+' in label for label in self.text('time-tick')))
        workout = mixed_workout()
        workout['blocks'][1]['segments'] *= 25
        workout['blocks'][1]['repetitions'] = 100
        self.open(workout)
        self.assertLessEqual(len(self.line('speed-profile')), 8000)
        self.assertTrue(any('2,000' in note and '5,001' in note for note in self.text('axis-note')))
        self.assertIn('3000:00', self.text('time-tick'))
        self.assertIn('7501:00', self.app.summary.get())
