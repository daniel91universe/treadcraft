"""Exact, offline workout progression over a validated immutable snapshot."""

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction

from workout_data import normalize_workout


ZERO = Fraction(0)


class PreparationError(ValueError):
    """The input could not be prepared as a playable workout."""


class TransitionError(RuntimeError):
    """The operation is unavailable in the current session state."""


class SampleError(ValueError):
    """A time sample or clock scale is invalid."""


@dataclass(frozen=True, slots=True)
class Segment:
    name: str
    mode: str
    measure: Fraction
    distance_unit: str
    speed_kmh: Fraction
    incline_percent: Fraction
    meters_per_second: Fraction
    seconds: Fraction
    meters: Fraction


@dataclass(frozen=True, slots=True)
class Entry:
    index: int
    name: str | None
    segments: tuple[Segment, ...]
    repetitions: int
    cycle_seconds: Fraction
    cycle_meters: Fraction
    seconds: Fraction
    meters: Fraction


@dataclass(frozen=True, slots=True)
class WorkoutSnapshot:
    name: str
    entries: tuple[Entry, ...]
    seconds: Fraction
    meters: Fraction
    occurrences: int


def _prepare_segment(data):
    measure = Fraction(str(data["measure_value"]))
    speed = Fraction(str(data["speed_kmh"]))
    meters_per_second = speed * Fraction(5, 18)
    mode = data["measure_mode"]
    unit = data["distance_unit"]
    if mode == "Time":
        seconds = measure * 60
        meters = seconds * meters_per_second
    else:
        meters = measure * (1000 if unit == "km" else 1)
        seconds = meters / meters_per_second
    return Segment(data["name"], mode, measure, unit, speed,
                   Fraction(str(data["incline_percent"])), meters_per_second,
                   seconds, meters)


def prepare_workout(workout):
    """Capture a workout accepted by the existing JSON/model validation."""
    try:
        normalized = normalize_workout(workout)
    except ValueError as error:
        raise PreparationError(str(error)) from error

    entries = []
    for index, data in enumerate(normalized["blocks"]):
        standalone = data["type"] == "segment"
        segments = tuple(map(_prepare_segment,
                             (data["segment"],) if standalone else data["segments"]))
        repetitions = 1 if standalone else data["repetitions"]
        cycle_seconds = sum((segment.seconds for segment in segments), ZERO)
        cycle_meters = sum((segment.meters for segment in segments), ZERO)
        entries.append(Entry(index, data.get("name"), segments, repetitions,
                             cycle_seconds, cycle_meters,
                             cycle_seconds * repetitions, cycle_meters * repetitions))
    occurrences = sum(len(entry.segments) * entry.repetitions for entry in entries)
    if not occurrences:
        raise PreparationError("Add at least one segment before simulating a workout.")
    return WorkoutSnapshot(normalized["workout_name"], tuple(entries),
                           sum((entry.seconds for entry in entries), ZERO),
                           sum((entry.meters for entry in entries), ZERO), occurrences)


class State(Enum):
    READY = "ready"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    COMPLETED = "completed"


@dataclass(frozen=True, slots=True)
class ActiveSegment:
    identity: tuple[int, int, int]  # entry, segment, one-based repetition
    segment: Segment
    repetitions: int
    start: Fraction
    end: Fraction
    local_time: Fraction


@dataclass(frozen=True, slots=True)
class Reading:
    state: State
    active: ActiveSegment | None
    elapsed: Fraction
    remaining: Fraction
    distance: Fraction
    distance_remaining: Fraction
    total_seconds: Fraction
    total_meters: Fraction


@dataclass(frozen=True, slots=True)
class _Cursor:
    entry: Entry
    entry_start: Fraction
    entry_distance: Fraction
    segment_index: int
    repetition: int
    start: Fraction
    end: Fraction
    distance: Fraction


def _rational(value):
    if type(value) not in (int, Fraction):
        raise SampleError("Use an integer or Fraction for exact time and scale values.")
    return Fraction(value)


class Session:
    """Advance a prepared snapshot with absolute, exact virtual seconds."""

    def __init__(self, snapshot: WorkoutSnapshot):
        self._snapshot = snapshot
        self._state = State.READY
        self._elapsed = ZERO
        self._cursor = None

    @property
    def snapshot(self):
        return self._snapshot

    @property
    def state(self):
        return self._state

    def _require_state(self, *states):
        if self.state not in states:
            raise TransitionError(f"Operation unavailable while {self.state.value}.")

    def _begin(self):
        self._cursor = self._find_cursor(ZERO, None)
        self._elapsed = ZERO
        self._state = State.RUNNING
        return self.read()

    def start(self):
        self._require_state(State.READY)
        return self._begin()

    def restart(self):
        self._require_state(State.STOPPED, State.COMPLETED)
        return self._begin()

    def advance(self, destination):
        self._require_state(State.RUNNING)
        self._advance(destination)
        return self.read()

    def _advance(self, destination):
        destination = _rational(destination)
        if destination < self._elapsed:
            raise SampleError("Virtual time cannot move backwards.")
        if destination >= self.snapshot.seconds:
            self._elapsed = self.snapshot.seconds
            self._cursor = None
            self._state = State.COMPLETED
        else:
            if destination >= self._cursor.end:
                self._cursor = self._find_cursor(destination, self._cursor)
            self._elapsed = destination

    def pause(self, destination=None):
        self._require_state(State.RUNNING)
        if destination is not None:
            self._advance(destination)
        if self.state is State.RUNNING:
            self._state = State.PAUSED
        return self.read()

    def resume(self):
        self._require_state(State.PAUSED)
        self._state = State.RUNNING
        return self.read()

    def stop(self, destination=None):
        self._require_state(State.RUNNING, State.PAUSED)
        if destination is not None:
            self._require_state(State.RUNNING)
            self._advance(destination)
        if self.state is not State.COMPLETED:
            self._state = State.STOPPED
        return self.read()

    def _find_cursor(self, destination, cursor):
        index = cursor.entry.index if cursor else 0
        entry_start = cursor.entry_start if cursor else ZERO
        entry_distance = cursor.entry_distance if cursor else ZERO
        entries = self.snapshot.entries
        entry = entries[index]
        while destination >= entry_start + entry.seconds:
            entry_start += entry.seconds
            entry_distance += entry.meters
            index += 1
            entry = entries[index]

        cycles, _ = divmod(destination - entry_start, entry.cycle_seconds)
        repetition = cycles + 1
        if cursor and entry is cursor.entry and repetition == cursor.repetition:
            segment_index = cursor.segment_index + 1
            start = cursor.end
            distance = cursor.distance + entry.segments[cursor.segment_index].meters
        else:
            segment_index = 0
            start = entry_start + cycles * entry.cycle_seconds
            distance = entry_distance + cycles * entry.cycle_meters

        segment = entry.segments[segment_index]
        end = start + segment.seconds
        while destination >= end:
            start = end
            distance += segment.meters
            segment_index += 1
            segment = entry.segments[segment_index]
            end = start + segment.seconds
        return _Cursor(entry, entry_start, entry_distance, segment_index,
                       repetition, start, end, distance)

    def read(self):
        active = None
        distance = ZERO
        if self._cursor is not None:
            cursor = self._cursor
            segment = cursor.entry.segments[cursor.segment_index]
            local_time = self._elapsed - cursor.start
            distance = cursor.distance + local_time * segment.meters_per_second
            if self.state in (State.RUNNING, State.PAUSED):
                active = ActiveSegment((cursor.entry.index, cursor.segment_index, cursor.repetition),
                                       segment, cursor.entry.repetitions,
                                       cursor.start, cursor.end, local_time)
        elif self.state is State.COMPLETED:
            distance = self.snapshot.meters
        return Reading(self.state, active, self._elapsed, self.snapshot.seconds - self._elapsed,
                       distance, self.snapshot.meters - distance,
                       self.snapshot.seconds, self.snapshot.meters)
