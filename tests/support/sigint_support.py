"""Lets a test deliver a real SIGINT to the main thread however pytest was started."""
import signal

import pytest


@pytest.fixture(autouse=True)
def ctrl_c_reaches_python():
    """A shell that starts pytest in the background ignores SIGINT, and Python keeps that disposition, so
    ``pthread_kill`` would never raise ``KeyboardInterrupt``. Install the default handler for the test."""
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)
