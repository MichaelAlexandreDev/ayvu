from tests.support.cli_rich_runtime_support import labeled_runtime
import re
from tests.support.cli_translate_project_support import ENCRYPTED_DOCUMENT, _book, _isolated_from_the_user, _run, runner
from ayvu.interfaces.cli.app import app
from ayvu.interfaces.cli.render import _BOOK_PROTECTED, _drm_refusal
from ayvu.formats.epub.drm import DrmScheme

ADOBE = ("META-INF/rights.xml", '<a:rights xmlns:a="http://ns.adobe.com/adept"/>')
LCP = ("META-INF/license.lcpl", "{}")
FAIRPLAY = ("META-INF/sinf.xml", "<sinf/>")
ENCRYPTION = ("META-INF/encryption.xml", ENCRYPTED_DOCUMENT)
BROKEN_ENCRYPTION = ("META-INF/encryption.xml", "<broken")
REMOVAL_WORDS = re.compile(r"remov(?:er|a)\s+(?:a\s+)?drm\s+com|calibre|dedrm|crack|burlar|contornar|quebrar", re.IGNORECASE)


def _flat(output):
    return " ".join(output.split())


def _refused(tmp_path, monkeypatch, *extra):
    source = _book(tmp_path / "book.epub", extra=extra)
    result, session = _run(tmp_path, monkeypatch, source=source)
    assert result.exit_code == 1 and not session.posts
    return _flat(result.output)


def test_a_refusal_names_the_adobe_scheme_and_points_to_legal_editions(tmp_path, monkeypatch):
    text = _refused(tmp_path, monkeypatch, ADOBE, ENCRYPTION)
    assert "Este livro tem DRM" in text and "Adobe ADEPT" in text
    assert "O Ayvu não remove DRM" in text and "O original não foi alterado." in text
    assert "sem DRM" in text and "Project Gutenberg" in text and "Standard Ebooks" in text


def test_a_refusal_names_readium_lcp(tmp_path, monkeypatch):
    assert "Readium LCP" in _refused(tmp_path, monkeypatch, LCP, ENCRYPTION)


def test_a_refusal_names_apple_fairplay(tmp_path, monkeypatch):
    assert "Apple FairPlay" in _refused(tmp_path, monkeypatch, FAIRPLAY, ENCRYPTION)


def test_unknown_encryption_gets_the_generic_text(tmp_path, monkeypatch):
    text = _refused(tmp_path, monkeypatch, ENCRYPTION)
    assert "Este livro tem DRM (proteção da loja):" in text and "tipo" not in text


def test_a_damaged_encryption_file_keeps_its_own_message(tmp_path, monkeypatch):
    text = _refused(tmp_path, monkeypatch, BROKEN_ENCRYPTION)
    assert _BOOK_PROTECTED[0] in text and "DRM" not in text


def test_inspect_names_the_scheme_and_hides_the_book(tmp_path):
    path = _book(tmp_path / "book.epub", extra=(ADOBE, ENCRYPTION))
    result = runner.invoke(app, ["--mode", "common", "inspect", str(path)])
    text = _flat(result.output)
    assert result.exit_code == 0 and "Adobe ADEPT" in text and "Project Gutenberg" in text and "My Title" not in text


def test_no_refusal_text_offers_a_way_to_remove_the_protection():
    for scheme in (*DrmScheme, None):
        assert not REMOVAL_WORDS.search(" ".join(_drm_refusal(None if scheme is None else scheme.value)))
