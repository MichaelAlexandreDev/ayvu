"""Scoped runner instrumentation; timings include failures and never change deadlines."""
from __future__ import annotations

from contextlib import contextmanager
import importlib
import time
from unittest.mock import patch

from ayvu.kernel.sqlite import SqliteMigrationRunner

STEPS = ('lock', 'connect', 'integrity', 'backup_copy', 'backup_verify', 'apply',
         'fsync_file', 'fsync_directory', 'other')
METHODS = {'_connect': 'connect', '_integrity': 'integrity', '_copy_backup': 'backup_copy',
           '_verify_backup': 'backup_verify', '_apply': 'apply', '_sync_file': 'fsync_file',
           '_sync_directory': 'fsync_directory'}


class Timing:
    def __init__(self):
        self.exclusive = dict.fromkeys(STEPS, 0.0)
        self.inclusive = dict.fromkeys(STEPS, 0.0)
        self.calls = dict.fromkeys(STEPS, 0)
        self.stack = []

    @contextmanager
    def step(self, name):
        frame = [time.perf_counter(), 0.0]
        self.stack.append(frame)
        self.calls[name] += 1
        try:
            yield
        finally:
            elapsed = time.perf_counter() - frame[0]
            self.stack.pop()
            self.inclusive[name] += elapsed
            self.exclusive[name] += max(0.0, elapsed - frame[1])
            if self.stack:
                self.stack[-1][1] += elapsed

    def wrap(self, original, name):
        def measured(*args, **kwargs):
            with self.step(name):
                return original(*args, **kwargs)
        return measured

    @contextmanager
    def instrument(self, runner):
        module = importlib.import_module(SqliteMigrationRunner.__module__)
        original_lock = module._migration_lock

        @contextmanager
        def measured_lock(*args, **kwargs):
            manager = original_lock(*args, **kwargs)
            with self.step('lock'):
                manager.__enter__()
            try:
                yield
            finally:
                # The runner's lock manager always releases in finally.
                with self.step('lock'):
                    manager.__exit__(None, None, None)

        originals = {name: getattr(runner, name) for name in METHODS}
        try:
            for name, original in originals.items():
                setattr(runner, name, self.wrap(original, METHODS[name]))
            with patch.object(module, '_migration_lock', measured_lock):
                yield
        finally:
            for name in originals:
                delattr(runner, name)

    def measure(self, runner, database, backups):
        with self.instrument(runner):
            start = time.perf_counter()
            result = runner.migrate(database, backups)
            total = time.perf_counter() - start
        self.exclusive['other'] = max(0.0, total - sum(self.exclusive.values()))
        self.inclusive['other'] = self.exclusive['other']
        return {'total_seconds': total, 'steps_seconds': self.exclusive,
                'inclusive_steps_seconds': self.inclusive, 'step_calls': self.calls,
                'status': result.status, 'error': result.error,
                'from_version': result.from_version, 'to_version': result.to_version,
                'backup_verified': result.backup_verified,
                'dominant_step': max(self.exclusive, key=self.exclusive.get)}
