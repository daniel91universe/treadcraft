"""Map monotonic clock readings to the offline simulator's virtual time."""

from fractions import Fraction
from time import monotonic_ns

from workout_simulation import SampleError, Session, State, _rational


class SimulationClock:
    """Own a session and sample it with an injectable integer clock."""

    def __init__(self, snapshot, source=monotonic_ns):
        self._session = Session(snapshot)
        self._source = source
        self._last_sample = None
        self._real_anchor = None
        self._virtual_anchor = Fraction(0)
        self._scale = Fraction(1)

    def read(self):
        return self._session.read()

    def _sample(self):
        now = self._source()
        if type(now) is not int:
            raise SampleError("The clock must return integer nanoseconds.")
        if self._last_sample is not None and now < self._last_sample:
            raise SampleError("The monotonic clock moved backwards.")
        return now

    def _anchor(self, now, reading):
        self._last_sample = self._real_anchor = now
        self._virtual_anchor = reading.elapsed
        return reading

    def _apply_sample(self, operation):
        now = self._sample()
        delta = Fraction(now - self._real_anchor, 10**9)
        reading = operation(self._virtual_anchor + delta * self._scale)
        self._last_sample = now
        return now, reading

    def start(self):
        self._session._require_state(State.READY)
        return self._anchor(self._sample(), self._session.start())

    def restart(self):
        self._session._require_state(State.STOPPED, State.COMPLETED)
        return self._anchor(self._sample(), self._session.restart())

    def update(self):
        self._session._require_state(State.RUNNING)
        _, reading = self._apply_sample(self._session.advance)
        return reading

    def pause(self):
        self._session._require_state(State.RUNNING)
        _, reading = self._apply_sample(self._session.pause)
        return reading

    def resume(self):
        self._session._require_state(State.PAUSED)
        return self._anchor(self._sample(), self._session.resume())

    def stop(self):
        if self._session.state is State.RUNNING:
            _, reading = self._apply_sample(self._session.stop)
            return reading
        return self._session.stop()

    def set_scale(self, scale):
        """Set a positive exact multiplier, preserving the current coordinate."""
        self._session._require_state(State.RUNNING, State.PAUSED)
        scale = _rational(scale)
        if scale <= 0:
            raise SampleError("The virtual clock scale must be positive.")
        if self._session.state is State.RUNNING:
            now, reading = self._apply_sample(self._session.advance)
            self._anchor(now, reading)
        else:
            reading = self.read()
        self._scale = scale
        return reading
