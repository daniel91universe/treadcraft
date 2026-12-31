"""Tk rendering for the workout editor's read-only temporal profile."""

from decimal import Decimal
import tkinter as tk
from tkinter import font as tkfont, ttk

from workout_data import WorkoutProfile, format_time_minutes


class WorkoutPreview(ttk.LabelFrame):
    def __init__(self, parent, colors, font_family):
        super().__init__(parent, text="Workout Preview", padding=8)
        self.colors = colors
        self.font = tkfont.Font(self, family=font_family, size=9)
        self.heading_font = tkfont.Font(self, family=font_family, size=9, weight="bold")
        self.line_height = self.font.metrics("linespace")
        self.canvas = tk.Canvas(
            self, width=1, height=14 * self.line_height,
            background=colors["input"], highlightthickness=0, borderwidth=0,
        )
        self.canvas.pack(fill="x")
        self.profile = WorkoutProfile((), 0)
        self.total_minutes = 0
        self.draw_id = None
        self.window = self.winfo_toplevel()
        self.canvas.bind("<Configure>", self.schedule_draw)

    def set_profile(self, profile, total_minutes):
        self.profile = profile
        self.total_minutes = total_minutes
        self.schedule_draw()

    def schedule_draw(self, event=None):
        if self.draw_id is None:
            self.draw_id = self.window.after_idle(self.draw)

    def destroy(self):
        if self.draw_id is not None:
            self.window.after_cancel(self.draw_id)
        super().destroy()

    def draw(self):
        self.draw_id = None
        canvas = self.canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if not self.profile.spans:
            canvas.create_text(
                width / 2, height / 2, text="Add a segment to preview the workout.",
                fill=self.colors["muted"], font=self.font, tags="empty-preview",
            )
            return

        line = self.line_height
        axis_margin = self.font.measure("−00") + line
        left, right = axis_margin, width - axis_margin
        if right <= left:
            return

        top, bottom = 1.5 * line, 11.5 * line
        canvas.create_rectangle(left, top, right, bottom, outline=self.colors["border"],
                                fill=self.colors["background"])
        spans = self.profile.spans
        end = spans[-1].end
        truncated = len(spans) < self.profile.occurrences
        axis_minutes = (end if truncated or self.total_minutes is None
                        else Decimal(str(self.total_minutes)))
        # Both curves use the same positions and segment boundaries.
        points = [left + (right - left) * float(span.start / end) for span in spans] + [right]
        last_border = left
        for start in points[1:-1]:
            if start - last_border >= 8 and right - start >= 8:
                canvas.create_line(start, top, start, bottom, fill=self.colors["border"],
                                   dash=(1, 3))
                last_border = start

        speed_color, incline_color = self.colors["accent"], "#FFC078"
        speed_ticks = (0, 5, 10, 15, 20)
        # One grid follows the speed axis. Incline uses right-side ticks.
        for tick in speed_ticks[1:-1]:
            y = bottom - (bottom - top) * tick / speed_ticks[-1]
            canvas.create_line(left, y, right, y, fill="#17344D", tags="speed-grid")
        self.draw_scale(left, top, bottom, speed_ticks, "Speed (km/h) · grid", speed_color,
                        left_axis=True)
        self.draw_scale(right, top, bottom, (-3, 0, 3, 6, 9, 12), "Incline (%)", incline_color,
                        left_axis=False)
        self.draw_steps(points, [span.speed for span in spans], top, bottom,
                        0, 20, speed_color, None, "speed-profile")
        self.draw_steps(points, [span.incline for span in spans], top, bottom,
                        -3, 12, incline_color, (7, 4), "incline-profile")

        for index in range(5):
            fraction = index / 4
            x = left + (right - left) * fraction
            anchor = ("w" if index == 0 else "e" if index == 4 else "center")
            canvas.create_text(
                x, bottom + 0.65 * line, anchor=anchor,
                text=self.time_label(axis_minutes * index / 4, axis_minutes),
                fill=self.colors["foreground"], font=self.font, tags="time-tick",
            )
        note = "Elapsed time"
        if any(span.estimated for span in spans):
            note += " · includes estimated durations"
        if truncated:
            note += f" · first {len(spans):,} of {self.profile.occurrences:,} segments"
        canvas.create_text(
            left, bottom + 1.85 * line, anchor="w", text=note, fill=self.colors["foreground"],
            font=self.font, tags="axis-note",
        )

    def draw_scale(self, edge, top, bottom, ticks, label, color, *, left_axis):
        canvas = self.canvas
        line = self.line_height
        legend_y = top - line * 0.65
        direction = 1 if left_axis else -1
        canvas.create_line(edge, legend_y, edge + direction * 2 * line, legend_y,
                           fill=color, dash=None if left_axis else (7, 4),
                           width=max(2, line // 8))
        canvas.create_text(
            edge + direction * 2.5 * line, legend_y, text=label,
            anchor="w" if left_axis else "e", fill=self.colors["foreground"],
            font=self.heading_font,
        )
        low, high = ticks[0], ticks[-1]
        scale = (bottom - top) / (high - low)
        for tick in ticks:
            y = bottom - (tick - low) * scale
            canvas.create_line(edge, y, edge - direction * 4, y, fill=color)
            canvas.create_text(
                edge - direction * 7, y, anchor="e" if left_axis else "w",
                text=str(tick).replace("-", "−"), fill=color, font=self.font, tags="speed-tick" if left_axis else "incline-tick",
            )

    def draw_steps(self, points, values, top, bottom, low, high, color, dash, tag):
        scale = (bottom - top) / (high - low)
        coordinates = []
        for start, end, value in zip(points, points[1:], values):
            y = bottom - (value - low) * scale
            coordinates.extend((start, y, end, y))
        self.canvas.create_line(*coordinates, fill=color, width=max(2, self.line_height // 8),
                                dash=dash, tags=tag)

    @staticmethod
    def time_label(minutes, span):
        if span * 60 < 10:
            return f"{float(minutes * 60):.3g} s"
        if span >= 1e7:
            return f"{minutes / 60:.3g} h"
        return format_time_minutes(minutes)
