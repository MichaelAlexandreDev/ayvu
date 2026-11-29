"""Injected latency clock shared by synthetic tuning tests; no wall-clock assertions."""
from threading import Lock, local, current_thread, main_thread


class Clock:
    def __init__(self):
        self.value = 0.0
        self.lock = Lock()
        self.local = local()

    def __call__(self):
        with self.lock:
            if current_thread() is main_thread():
                return self.value
            if not hasattr(self.local, 'value'):
                self.local.value = self.value
            return self.local.value

    def advance(self, seconds=1.0):
        with self.lock:
            self.value += seconds
            if current_thread() is not main_thread():
                self.local.value = getattr(self.local, 'value', self.value - seconds) + seconds
