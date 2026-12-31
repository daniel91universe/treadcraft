import unittest
from dataclasses import FrozenInstanceError
from fractions import Fraction


def segment(value, speed=6, mode="Time", unit="km"):
    return dict(name="Same", measure_mode=mode, measure_value=value,
                distance_unit=unit, speed_kmh=speed, incline_percent=-1)


def standalone(item):
    return dict(type="segment", segment=item)


def block(items, repetitions):
    return dict(type="block", name="Same", segments=items, repetitions=repetitions)


def workout(*entries):
    return dict(workout_name="Run", blocks=list(entries))


def reference(unit="km"):
    return workout(standalone(segment(1)),
                   standalone(segment(1 if unit == "km" else 1000, 7, "Distance", unit)),
                   standalone(segment(0.5, 12)))


class SnapshotTests(unittest.TestCase):
    def test_exact_snapshot_and_original_indices(self):
        from workout_simulation import prepare_workout

        source = workout(block([], 100), block([segment(0.0003, 20)], 2),
                         *reference()["blocks"])
        plan = prepare_workout(source)
        source["blocks"][1]["segments"][0]["speed_kmh"] = 1
        source["blocks"].reverse()
        source["blocks"] = []
        self.assertEqual(plan.name, "Run")
        self.assertEqual([entry.index for entry in plan.entries], [0, 1, 2, 3, 4])
        self.assertEqual(plan.entries[1].segments[0].seconds, Fraction("0.018"))
        self.assertEqual(plan.entries[1].segments[0].meters, Fraction("0.1"))
        self.assertEqual(plan.entries[1].segments[0].speed_kmh, 20)
        self.assertEqual(plan.occurrences, 5)
        self.assertEqual(plan.seconds, 90 + Fraction(3600, 7) + Fraction("0.036"))
        self.assertEqual(plan.meters, Fraction("1200.2"))
        with self.assertRaises(FrozenInstanceError):
            plan.entries[1].segments[0].speed_kmh = 3

    def test_validation_and_empty_diagnostics(self):
        from workout_simulation import PreparationError, prepare_workout

        with self.assertRaisesRegex(PreparationError, "at least one"):
            prepare_workout(workout(block([], 2)))
        with self.assertRaisesRegex(PreparationError, "entry 1"):
            prepare_workout(workout(standalone(segment(1, 0))))

    def test_historical_and_rounded_distance(self):
        from workout_simulation import prepare_workout

        legacy = dict(segments=[dict(name="Old", duration_min=0.0003,
                                     speed_kmh=20, incline_percent=0)])
        self.assertEqual(prepare_workout(legacy).seconds, Fraction(18, 1000))
        for unit in ("km", "m"):
            plan = prepare_workout(reference(unit))
            self.assertEqual(plan.seconds, 90 + Fraction(3600, 7))
            self.assertEqual(plan.meters, 1200)
            self.assertEqual(plan.entries[1].segments[0].distance_unit, unit)


def expanded_oracle(source):
    """Expand small reference plans independently, using speed in km/h."""
    rows = []
    end = distance = Fraction(0)
    for entry_index, entry in enumerate(source["blocks"]):
        items = [entry["segment"]] if entry["type"] == "segment" else entry["segments"]
        for repetition in range(1, entry.get("repetitions", 1) + 1):
            for segment_index, item in enumerate(items):
                measure = Fraction(str(item["measure_value"]))
                speed = Fraction(str(item["speed_kmh"]))
                if item["measure_mode"] == "Distance":
                    meters = measure if item["distance_unit"] == "m" else measure * 1000
                    seconds = meters * Fraction(18, 5) / speed
                else:
                    seconds = 60 * measure
                    meters = seconds * speed / Fraction(18, 5)
                rows.append(((entry_index, segment_index, repetition), end,
                             end + seconds, distance, speed))
                end += seconds
                distance += meters
    return rows, end, distance


class ProgressionTests(unittest.TestCase):
    def assert_matches_oracle(self, source, samples):
        from workout_simulation import Session, State, prepare_workout

        rows, total, meters = expanded_oracle(source)
        plan = prepare_workout(source)
        running = Session(plan)
        running.start()
        self.assertEqual((plan.seconds, plan.meters), (total, meters))
        for sample in sorted(set(samples)):
            view = running.advance(sample)
            with self.subTest(sample=sample):
                if sample >= total:
                    self.assertIs(view.state, State.COMPLETED)
                    self.assertIsNone(view.active)
                    self.assertEqual((view.elapsed, view.distance), (total, meters))
                    self.assertEqual((view.remaining, view.distance_remaining), (0, 0))
                    break
                identity, start, end, distance, speed = next(
                    row for row in rows if row[1] <= sample < row[2])
                self.assertEqual(view.active.identity, identity)
                self.assertEqual((view.active.start, view.active.end), (start, end))
                self.assertEqual(view.active.local_time, sample - start)
                self.assertEqual(view.active.segment.speed_kmh, speed)
                self.assertEqual(view.active.segment.incline_percent, -1)
                self.assertEqual(view.distance, distance + (sample - start) * speed * Fraction(5, 18))
                self.assertEqual((view.elapsed, view.remaining), (sample, total - sample))

    def test_reference_boundaries_and_meters(self):
        middle = 60 + Fraction(3600, 7)
        epsilon = Fraction(1, 10**9)
        for unit in ("km", "m"):
            self.assert_matches_oracle(reference(unit), [
                0, 30, 60 - epsilon, 60, 60 + epsilon,
                middle - epsilon, middle, middle + epsilon, middle + 30 - epsilon,
                middle + 30,
            ])

    def test_repeated_heterogeneous_cycles_and_empty_blocks(self):
        source = workout(block([], 100), standalone(segment(1)),
                         block([segment(1, 7, "Distance"), segment(0.0003, 20),
                                segment(200, 11, "Distance", "m")], 17),
                         block([], 2), standalone(segment(1)), block([], 10))
        rows, total, _ = expanded_oracle(source)
        epsilon = Fraction(1, 10**9)
        self.assert_matches_oracle(source, [0, total + 1] + [
            row[1] + offset for row in rows[1:] for offset in (-epsilon, 0, epsilon)])

    def test_large_jump_and_duplicate_are_independent_of_cadence(self):
        from workout_simulation import Session, prepare_workout

        plan = prepare_workout(workout(block([segment(0.5), segment(1)], 20),
                                       standalone(segment(1))))
        direct, sampled = Session(plan), Session(plan)
        direct.start()
        sampled.start()
        for seconds in range(0, 1750, 13):
            sampled.advance(seconds)
        target = 1760
        self.assertEqual(sampled.advance(target), direct.advance(target))
        self.assertEqual(sampled.advance(target), direct.read())

    def test_very_large_start_does_not_swallow_fractional_segment(self):
        source = workout(standalone(segment(1e20)),
                         standalone(segment(0.0003, 20)), standalone(segment(1)))
        boundary = 60 * 10**20
        self.assert_matches_oracle(source, [
            boundary - Fraction(1, 1000), boundary, boundary + Fraction(1, 1000),
            boundary + Fraction(18, 1000), boundary + 100])

    def test_execution_past_graphical_prefix(self):
        from workout_simulation import Session, prepare_workout

        plan = prepare_workout(workout(*(block([segment(1)], 100) for _ in range(21))))
        session = Session(plan)
        session.start()
        view = session.advance(2000 * 60)
        self.assertEqual(view.active.identity, (20, 0, 1))
        self.assertEqual(view.distance, 200_000)
        self.assertEqual(session.advance(2100 * 60).distance, 210_000)

    def test_two_layouts_with_100000_occurrences(self):
        from workout_simulation import Session, State, prepare_workout

        for blocks, segments in ((10, 100), (1000, 1)):
            with self.subTest(blocks=blocks, segments=segments):
                # Alternating denominators, with the same pattern in both layouts.
                def speed(index):
                    return (7, 11)[index % 2]

                source = workout(*(block([
                    segment(1, speed(index * segments + offset), "Distance")
                    for offset in range(segments)], 100) for index in range(blocks)))
                plan = prepare_workout(source)
                seconds = 50_000 * (Fraction(3600, 7) + Fraction(3600, 11))
                self.assertEqual((plan.occurrences, plan.seconds, plan.meters),
                                 (100_000, seconds, 100_000_000))
                session = Session(plan)
                session.start()
                penultimate_speed = 7 if segments == 100 else 11
                view = session.advance(seconds - Fraction(3600, 11)
                                       - Fraction(3600, penultimate_speed))
                identity = (9, 98, 100) if segments == 100 else (999, 0, 99)
                self.assertEqual(view.active.identity, identity)
                self.assertEqual(view.distance, 99_998_000)
                final = session.advance(seconds + 1)
                self.assertIs(final.state, State.COMPLETED)
                self.assertEqual(final.distance, 100_000_000)


class SessionTests(unittest.TestCase):
    def test_pause_resume_stop_restart_and_snapshot_isolation(self):
        from workout_simulation import Session, State, prepare_workout

        source = reference()
        session = Session(prepare_workout(source))
        self.assertIs(session.read().state, State.READY)
        source["blocks"][0]["segment"]["speed_kmh"] = 20
        source["blocks"] = []
        start = session.start()
        self.assertEqual((start.elapsed, start.distance), (0, 0))
        paused = session.pause(Fraction(3, 7))
        self.assertIs(paused.state, State.PAUSED)
        self.assertEqual(paused.active.segment.speed_kmh, 6)
        self.assertEqual(paused.distance, Fraction(5, 7))
        resumed = session.resume()
        self.assertEqual((resumed.elapsed, resumed.active), (paused.elapsed, paused.active))
        stopped = session.stop(10)
        self.assertIs(stopped.state, State.STOPPED)
        self.assertIsNone(stopped.active)
        self.assertEqual(stopped.distance, Fraction(50, 3))
        self.assertEqual(session.restart(), start)
        session.pause(10)
        self.assertEqual(session.stop().distance, Fraction(50, 3))

    def test_completion_precedes_actions(self):
        from workout_simulation import Session, State, prepare_workout

        for action in ("pause", "stop", "advance"):
            session = Session(prepare_workout(reference()))
            start = session.start()
            finish = getattr(session, action)(1000)
            self.assertIs(finish.state, State.COMPLETED)
            self.assertIsNone(finish.active)
            self.assertEqual(finish.elapsed, 90 + Fraction(3600, 7))
            self.assertEqual(finish.distance, 1200)
            self.assertEqual(finish.remaining, 0)
            self.assertEqual(session.restart(), start)

    def test_invalid_operation_or_sample_is_atomic(self):
        from workout_simulation import SampleError, Session, TransitionError, prepare_workout

        session = Session(prepare_workout(reference()))
        initial = session.read()
        for operation, args in ((session.resume, ()), (session.restart, ()),
                                (session.advance, (0,)), (session.stop, ())):
            with self.assertRaises(TransitionError):
                operation(*args)
            self.assertEqual(session.read(), initial)
        session.start()
        after = session.advance(10)
        for bad in (-1, 9, float("nan"), float("inf"), True, "11"):
            with self.subTest(bad=bad), self.assertRaises(SampleError):
                session.advance(bad)
            self.assertEqual(session.read(), after)
        with self.assertRaises(SampleError):
            session.pause(9)
        with self.assertRaises(TransitionError):
            session.start()
        self.assertEqual(session.read(), after)
        session.pause()
        with self.assertRaises(TransitionError):
            session.advance(12)


class FakeClock:
    def __init__(self, now=0):
        self.now = now

    def __call__(self):
        return self.now


class ClockTests(unittest.TestCase):
    def test_integer_samples_above_float_precision(self):
        from workout_simulation import prepare_workout
        from simulation_clock import SimulationClock

        source = FakeClock(2**54)
        clock = SimulationClock(prepare_workout(reference()), source)
        clock.start()
        source.now += 1
        self.assertEqual(clock.update().elapsed, Fraction(1, 10**9))
        self.assertEqual(clock.update(), clock.read())

    def test_scale_change_and_pause_preserve_fractional_anchor(self):
        from workout_simulation import State, prepare_workout
        from simulation_clock import SimulationClock

        source = FakeClock()
        clock = SimulationClock(prepare_workout(reference()), source)
        clock.start()
        source.now = 1
        self.assertEqual(clock.set_scale(Fraction(5, 2)).elapsed, Fraction(1, 10**9))
        source.now = 2
        frozen = clock.pause()
        self.assertIs(frozen.state, State.PAUSED)
        self.assertEqual(frozen.elapsed, Fraction(7, 2 * 10**9))
        source.now += 60 * 10**9
        self.assertEqual(clock.set_scale(3), frozen)
        self.assertEqual(clock.resume().elapsed, frozen.elapsed)
        source.now += 10**9
        self.assertEqual(clock.update().elapsed, 3 + frozen.elapsed)
        source.now += 10**9
        self.assertEqual(clock.stop().elapsed, 6 + frozen.elapsed)
        self.assertEqual(clock.restart().elapsed, 0)
        source.now += 10**9
        self.assertEqual(clock.update().elapsed, 3)

    def test_suspend_policy_uses_reported_delta_and_tardy_sample(self):
        from workout_simulation import Session, prepare_workout
        from simulation_clock import SimulationClock

        plan = prepare_workout(reference())
        for reported in (1, 91):
            source = FakeClock()
            clock = SimulationClock(plan, source)
            direct = Session(plan)
            clock.start()
            direct.start()
            source.now = 30 * 10**9
            clock.update()
            source.now += reported * 10**9
            self.assertEqual(clock.update(), direct.advance(30 + reported))

    def test_clock_rejection_retains_state_and_scale(self):
        from workout_simulation import SampleError, State, TransitionError, prepare_workout
        from simulation_clock import SimulationClock

        source = FakeClock()
        clock = SimulationClock(prepare_workout(reference()), source)
        with self.assertRaises(TransitionError):
            clock.update()
        clock.start()
        source.now = 10**9
        previous = clock.update()
        source.now -= 1
        with self.assertRaises(SampleError):
            clock.set_scale(2)
        self.assertEqual(clock.read(), previous)
        source.now = 2 * 10**9
        for bad in (0, -1, float("inf"), True):
            with self.assertRaises(SampleError):
                clock.set_scale(bad)
            self.assertEqual(clock.read(), previous)
        source.now = 2.5
        with self.assertRaises(SampleError):
            clock.pause()
        source.now = 2 * 10**9
        self.assertEqual(clock.update().elapsed, 2)
        source.now = 1000 * 10**9
        self.assertIs(clock.pause().state, State.COMPLETED)
        self.assertEqual(clock.read().distance, 1200)
