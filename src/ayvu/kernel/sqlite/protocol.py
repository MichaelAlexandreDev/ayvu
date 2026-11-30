"""Frozen SQLite identity, migration registry values and content-free failure codes."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import sqlite3

from .contracts import MigrationError

APPLICATION_ID = 0x41595655
MAX_DATABASE_BYTES = 64 * 1024 * 1024
MAX_BACKUPS = 1024
LEDGER = 'ayvu_schema_migrations'


@dataclass(frozen=True, repr=False)
class SqliteMigration:
    version: int
    statements: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (type(self.version) is not int or not 1 <= self.version <= 64
                or type(self.statements) is not tuple or len(self.statements) > 128
                or any(not isinstance(sql, str) or not sql.strip() or len(sql) > 65536
                       or '\x00' in sql for sql in self.statements)):
            raise MigrationError('invalid_registry')
        try:
            for sql in self.statements:
                sql.encode('utf-8')
        except UnicodeError:
            raise MigrationError('invalid_registry') from None

    @property
    def checksum(self) -> str:
        return hashlib.sha256(b'\x00'.join(sql.encode('utf-8') for sql in self.statements)).hexdigest()


def sqlite_failure_code(error: sqlite3.Error) -> str:
    code = getattr(error, 'sqlite_errorcode', 0)
    if code in {getattr(sqlite3, 'SQLITE_READONLY_ROLLBACK', 776),
                getattr(sqlite3, 'SQLITE_READONLY_RECOVERY', 264)}:
        return 'recovery_required'
    primary = code & 255
    if primary in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
        return 'busy'
    if primary == sqlite3.SQLITE_INTERRUPT:
        return 'deadline'
    if primary in {sqlite3.SQLITE_TOOBIG, sqlite3.SQLITE_NOMEM}:
        return 'resource_limit'
    if primary in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
        return 'integrity_failed'
    if primary in {sqlite3.SQLITE_READONLY, sqlite3.SQLITE_PERM}:
        return 'permission'
    if primary in {sqlite3.SQLITE_IOERR, sqlite3.SQLITE_FULL, sqlite3.SQLITE_CANTOPEN}:
        return 'io'
    return 'sql_failure'
