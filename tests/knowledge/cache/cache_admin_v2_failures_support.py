import errno
import hashlib
import io
import json
import os
import tempfile
from dataclasses import replace
from types import SimpleNamespace
import pytest
from ayvu.knowledge.cache.admin import (CacheAdminError, CacheInterchangeLimits, CacheNamespace,
    CacheRef, CacheScopeMapping, ExecuteImport, ExecuteImportRequest, ExportCache,
    ExportRequest, FileRef, ImportRequest, ImportScopeMap, PreviewImport)
from ayvu.composition.builders.cache_admin import NamespaceCacheStore
from ayvu.knowledge.cache.admin_v2_store import SQLiteCacheV2Store
from ayvu.knowledge.cache import admin_v2_export as export_module
from ayvu.knowledge.cache.interchange import iter_records, write_envelope
from ayvu.knowledge.cache.repository import SQLiteExactCache
from ayvu.knowledge.cache.schema import prepare_cache, participating_connection
from tests.support.cache_repository_v2_support import entry

def legacy(text):
    return dict(source_lang="en", target_lang="pt", original_text_hash=hashlib.sha256(text.encode()).hexdigest(), original_text=text, translated_text="ok", created_at="2026")


@pytest.fixture
def env(tmp_path):
    path = tmp_path / "cache.sqlite"
    prepare_cache(path)
    ns = CacheNamespace.legacy()
    mapping = ImportScopeMap((CacheScopeMapping(ns, ns),))
    return SimpleNamespace(path=path, ns=ns, mapping=mapping, store=NamespaceCacheStore(), dir=tmp_path)


def rows(path):
    with participating_connection(path) as conn:
        return conn.execute("SELECT source_lang,target_lang,original_text_hash,original_text,translated_text,created_at FROM translations ORDER BY id").fetchall()


def src(env, entries):
    path = env.dir / "source.json"
    path.write_text(json.dumps({"version": 2, "namespaces": [{"kind": "legacy-v1", "entries": entries}]}))
    return path


def request(env, path, **kwargs):
    return ImportRequest(CacheRef(str(env.path)), FileRef(str(path)), scope_map=env.mapping, **kwargs)


def fail_fstat_after_mkstemp(monkeypatch, prefix, number=errno.EIO):
    """Fail the first ``os.fstat`` of the stage that ``mkstemp`` creates with ``prefix``.

    Returns the created stages as ``(fd, identity)`` so a test can tell a
    leaked descriptor from a closed one whose number was reused.
    """
    real_mkstemp, real_fstat, armed, created = tempfile.mkstemp, os.fstat, [], []

    def mkstemp(*args, **kwargs):
        fd, name = real_mkstemp(*args, **kwargs)
        if kwargs.get("prefix") == prefix:
            info = real_fstat(fd)
            created.append((fd, (info.st_dev, info.st_ino)))
            armed.append(fd)
        return fd, name

    def fstat(fd):
        if armed and fd == armed[0]:
            armed.clear()
            raise OSError(number, "SECRET-FSTAT")
        return real_fstat(fd)

    monkeypatch.setattr("tempfile.mkstemp", mkstemp)
    monkeypatch.setattr("os.fstat", fstat)
    return created


def still_open(created):
    """Whether any created stage descriptor is still open on its own inode."""
    for fd, identity in created:
        try:
            info = os.stat(fd)
        except OSError:
            continue
        if (info.st_dev, info.st_ino) == identity:
            return True
    return False
