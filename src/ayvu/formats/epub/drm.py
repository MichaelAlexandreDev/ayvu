"""Recognising which protection scheme locks an EPUB, from the package alone.

This is detection and nothing else: it looks at marker members and at the algorithm names a book declares,
so a refusal can say what it found. It holds no key, decrypts nothing and asks no licence server. It never
raises, and a book without a protection marker, or one that only obfuscates fonts, yields ``None``.
"""
from __future__ import annotations

from enum import Enum
from typing import BinaryIO
from zipfile import BadZipFile, ZipFile

from lxml import etree

from .archive import DEFAULT_LIMITS, ENCRYPTION_MEMBER, EpubLimits, _FONT_OBFUSCATION, _local, _parse_xml

ADOBE_RIGHTS_MEMBER = "META-INF/rights.xml"
READIUM_LICENSE_MEMBER = "META-INF/license.lcpl"
APPLE_SINF_MEMBER = "META-INF/sinf.xml"
_ADOBE_NAMESPACE = "http://ns.adobe.com/adept"
_READIUM_URI = b"readium.org/2014/01/lcp"


class DrmScheme(Enum):
    ADOBE_ADEPT = "adobe_adept"
    READIUM_LCP = "readium_lcp"
    APPLE_FAIRPLAY = "apple_fairplay"
    UNKNOWN = "unknown"


def detect_drm_scheme(stream: BinaryIO, *, limits: EpubLimits = DEFAULT_LIMITS) -> DrmScheme | None:
    """The scheme the package declares, ``UNKNOWN`` for encryption it cannot name, or None when it finds none."""
    try:
        with ZipFile(stream, "r") as archive:
            return _detect(archive, limits)
    except (BadZipFile, OSError, ValueError, EOFError, RuntimeError, etree.LxmlError):
        return None


def _detect(archive: ZipFile, limits: EpubLimits) -> DrmScheme | None:
    names = set(archive.namelist())
    if READIUM_LICENSE_MEMBER in names:
        return DrmScheme.READIUM_LCP
    if APPLE_SINF_MEMBER in names:
        return DrmScheme.APPLE_FAIRPLAY
    rights = _read(archive, ADOBE_RIGHTS_MEMBER, names, limits)
    if rights is not None and _declares_adobe(rights):
        return DrmScheme.ADOBE_ADEPT
    encryption = _read(archive, ENCRYPTION_MEMBER, names, limits)
    if encryption is not None:
        if _READIUM_URI in encryption:
            return DrmScheme.READIUM_LCP
        if _ADOBE_NAMESPACE.encode() in encryption:
            return DrmScheme.ADOBE_ADEPT
        if _encrypts_more_than_fonts(encryption):
            return DrmScheme.UNKNOWN
    if rights is not None or any(info.flag_bits & 0x1 for info in archive.infolist()):
        return DrmScheme.UNKNOWN
    return None


def _read(archive: ZipFile, name: str, names: set[str], limits: EpubLimits) -> bytes | None:
    if name not in names or archive.getinfo(name).file_size > limits.max_package_bytes:
        return None
    with archive.open(name) as member:
        return member.read(limits.max_package_bytes + 1)[: limits.max_package_bytes]


def _declares_adobe(data: bytes) -> bool:
    try:
        root = _parse_xml(data, "malformed_rights")
    except ValueError:
        return False
    return any(etree.QName(element).namespace == _ADOBE_NAMESPACE for element in root.iter()
               if isinstance(element.tag, str))


def _encrypts_more_than_fonts(data: bytes) -> bool:
    try:
        root = _parse_xml(data, "malformed_encryption")
    except ValueError:
        return False
    methods = [element for element in root.iter() if _local(element) == "EncryptionMethod"]
    return any(method.get("Algorithm") not in _FONT_OBFUSCATION for method in methods)
