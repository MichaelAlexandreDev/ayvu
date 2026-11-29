"""Synthetic EPUB bytes and the installed CLI's durable composition boundary."""
from __future__ import annotations

from contextlib import contextmanager
from io import BytesIO
import os
from pathlib import Path
import socket
import stat
from threading import Lock
import time
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo


def synthetic_book(chapters):
    """Mirror tests/support/epub_fakes.py, without importing test dependencies."""
    container = ('<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                 '<rootfiles><rootfile full-path="OEBPS/content.opf" '
                 'media-type="application/oebps-package+xml"/></rootfiles></container>')
    manifest = ''.join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>'
                       for i in range(chapters))
    spine = ''.join(f'<itemref idref="c{i}"/>' for i in range(chapters))
    opf = ('<package xmlns="http://www.idpf.org/2007/opf" '
           'xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0" unique-identifier="id">'
           '<metadata><dc:identifier id="id">synthetic</dc:identifier>'
           '<dc:title>Synthetic research</dc:title><dc:language>en</dc:language></metadata>'
           f'<manifest>{manifest}</manifest><spine>{spine}</spine></package>')
    entries = [('mimetype', 'application/epub+zip'), ('META-INF/container.xml', container),
               ('OEBPS/content.opf', opf)]
    for i in range(chapters):
        # Unique visible strings prevent artificial cross-chapter cache reuse.
        body = (f'<p>Chapter {i}: The synthetic traveller crosses a quiet valley, '
                f'finds <em>bright stones {i}</em> and follows '
                f'<a href="#note">a marked trail {i}</a>. '
                + 'A generated sentence describes the landscape and the changing light. ' * 5
                + f'</p><aside id="note"><p>Note {i}: this is generated prose.</p></aside>'
                f'<table><tr><td>Station {i}</td><td>Distance {i}</td></tr></table>'
                '<code>never_translate_code()</code><pre>never translate pre</pre>'
                '<svg xmlns="http://www.w3.org/2000/svg"><text>untouched</text></svg>'
                '<script>const untouched = 1;</script><style>p { color: black; }</style>')
        entries.append((f'OEBPS/c{i}.xhtml',
                        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title/></head>'
                        f'<body>{body}</body></html>'))
    buffer = BytesIO()
    with ZipFile(buffer, 'w') as archive:
        for name, value in entries:
            info = ZipInfo(name, (2024, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_STORED if name == 'mimetype' else ZIP_DEFLATED
            archive.writestr(info, value.encode())
    return buffer.getvalue()


@contextmanager
def isolated(root):
    """Isolate all product defaults and refuse sockets/DNS before importing Ayvu."""
    root = root.resolve()
    old_cwd = Path.cwd()
    variables = {name: str(root / child) for name, child in (
        ('HOME', 'home'), ('XDG_CONFIG_HOME', 'config'), ('XDG_CACHE_HOME', 'cache'),
        ('TMPDIR', 'tmp'))}
    for value in variables.values():
        Path(value).mkdir(parents=True, exist_ok=True)

    def denied(*_args, **_kwargs):
        raise RuntimeError('network_forbidden')

    with patch.dict(os.environ, variables), patch.object(socket, 'socket', denied), \
            patch.object(socket, 'getaddrinfo', denied):
        os.chdir(root)
        try:
            yield
        finally:
            os.chdir(old_cwd)


@contextmanager
def sandbox_ancestors(enabled):
    """Explicit research-only allowance for immutable/sticky synthetic sandbox roots."""
    if not enabled:
        yield
        return
    from ayvu.kernel.sqlite import migrations
    from ayvu.kernel.sqlite import MigrationError

    def private_parents(path):
        for item in path.parents:
            try:
                info = item.stat()
            except FileNotFoundError:
                continue
            sandbox_root = (str(item) == '/' and stat.S_IMODE(info.st_mode) == 0o555)
            sandbox_tmp = (str(item) == '/tmp' and stat.S_IMODE(info.st_mode) == 0o1777)
            allowed_owner = info.st_uid in {0, os.getuid()} or (
                info.st_uid == 65534 and (sandbox_root or sandbox_tmp))
            if (not stat.S_ISDIR(info.st_mode) or not allowed_owner
                    or (info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX)):
                raise MigrationError('unsafe_path')

    with patch.object(migrations, '_private_parents', private_parents):
        yield


class FakeTranslator:
    timeout = 30
    retries = 0
    rate_limiter = SimpleNamespace(requests_per_second=None)

    def __init__(self, meter, latency):
        self.meter, self.latency = meter, latency

    def translate(self, text, source, target):
        start = time.perf_counter()
        try:
            if self.latency:
                time.sleep(self.latency)
            return 'PT:' + text
        finally:
            self.meter.record(start, time.perf_counter())


class TranslatorMeter:
    def __init__(self):
        self.intervals, self.lock = [], Lock()

    def record(self, start, end):
        with self.lock:
            self.intervals.append((start, end))

    def summary(self):
        end, union = 0.0, 0.0
        for start, stop in sorted(self.intervals):
            union += max(0.0, stop - max(start, end))
            end = max(end, stop)
        return dict(requests=len(self.intervals), translator_wall_seconds=union,
                    translator_service_seconds=sum(b - a for a, b in self.intervals))


def request(root, chapters, workers, memory=False):
    from ayvu.composition.cli import _BookRequest
    from ayvu.kernel import LanguagePair, OutputPlan, TranslationMemoryOptions, TranslationOptions
    from ayvu.projects.store import ProjectJsonRepository, build_project_request

    root.mkdir(parents=True)
    source = root / 'synthetic.input'
    source.write_bytes(synthetic_book(chapters))
    processing = root / 'processing'
    project = ProjectJsonRepository(processing).create(build_project_request(source, source='en', target='pt'))
    meter = TranslatorMeter()
    options = TranslationOptions(LanguagePair('en', 'pt'), chunk_limit=300, workers=workers,
        translation_memory=TranslationMemoryOptions() if memory else None)
    book = _BookRequest(source, OutputPlan(root / 'translated.output'), True, options,
        root / 'exact.sqlite', lambda: None, project_id=project.project_id,
        source_sha256=project.source_sha256, processing_dir=processing,
        translator_models={'libretranslate': 'synthetic-native-hotspots-v1'})
    return book, meter


def execute(book, latency):
    from dataclasses import replace
    from ayvu.composition.cli import _BookHooks, _translate_in_project

    meter = TranslatorMeter()
    factory = lambda: FakeTranslator(meter, latency)
    prepared = SimpleNamespace(translator=factory(), glossary=None, translator_factory=factory)
    hooks = _BookHooks(*([lambda *_: None] * 4))
    outcome = _translate_in_project(replace(book, prepare=lambda: prepared), hooks)
    if outcome.failure or outcome.warning or outcome.report is None:
        code = outcome.failure or outcome.warning or 'missing_report'
        raise RuntimeError(code)
    return meter.summary()
