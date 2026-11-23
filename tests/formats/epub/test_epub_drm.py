import io
from zipfile import ZIP_DEFLATED
import pytest
from ayvu.formats.epub.archive import EpubLimits
from ayvu.formats.epub.drm import DrmScheme, detect_drm_scheme
from tests.formats.epub.epub_archive_support import encryption
from tests.support.epub_fakes import epub_bytes

ADOBE_RIGHTS = b'<adept:rights xmlns:adept="http://ns.adobe.com/adept"><adept:licenseToken/></adept:rights>'
OTHER_RIGHTS = b'<rights xmlns="http://example.test/rights"/>'
LCP_ENCRYPTION = (b'<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:e="http://www.w3.org/2001/04/xmlenc#">'
                  b'<e:EncryptedData><e:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes256-cbc"/>'
                  b'<e:KeyInfo><e:RetrievalMethod URI="license.lcpl#/encryption/content_key" Type="http://readium.org/2014/01/lcp#EncryptedContentKey"/></e:KeyInfo>'
                  b'<e:CipherData><e:CipherReference URI="OEBPS/text/one.xhtml"/></e:CipherData></e:EncryptedData></encryption>')


def detected(*extra, **options):
    data = epub_bytes(add=[(name, content, ZIP_DEFLATED) for name, content in extra])
    return detect_drm_scheme(io.BytesIO(data), **options)


@pytest.mark.parametrize("members,scheme", [
    ((("META-INF/rights.xml", ADOBE_RIGHTS),), DrmScheme.ADOBE_ADEPT),
    ((("META-INF/license.lcpl", b"{}"),), DrmScheme.READIUM_LCP),
    ((("META-INF/sinf.xml", b"<sinf/>"),), DrmScheme.APPLE_FAIRPLAY),
    ((("META-INF/encryption.xml", LCP_ENCRYPTION),), DrmScheme.READIUM_LCP),
    ((("META-INF/rights.xml", OTHER_RIGHTS),), DrmScheme.UNKNOWN),
    ((("META-INF/encryption.xml", encryption("OEBPS/text/one.xhtml", "http://www.w3.org/2001/04/xmlenc#aes128-cbc")),), DrmScheme.UNKNOWN),
], ids=["adobe", "lcp_license", "fairplay", "lcp_algorithm_uri", "unknown_rights", "unknown_cipher"])
def test_each_scheme_is_named_from_its_markers(members, scheme):
    assert detected(*members) is scheme


def test_a_book_without_protection_has_no_scheme():
    assert detected() is None


def test_font_obfuscation_is_not_protection():
    obfuscated = encryption("OEBPS/images/a.png", "http://www.idpf.org/2008/embedding")
    assert detected(("META-INF/encryption.xml", obfuscated)) is None


@pytest.mark.parametrize("data", [b"", b"not a zip"], ids=["empty", "text"])
def test_detection_never_fails_on_what_is_not_an_archive(data):
    assert detect_drm_scheme(io.BytesIO(data)) is None


def test_a_damaged_encryption_file_is_not_named_as_a_scheme():
    assert detected(("META-INF/encryption.xml", b"<broken")) is None


def test_a_marker_larger_than_the_package_limit_is_not_read():
    assert detected(("META-INF/rights.xml", ADOBE_RIGHTS), limits=EpubLimits(max_package_bytes=10)) is None
