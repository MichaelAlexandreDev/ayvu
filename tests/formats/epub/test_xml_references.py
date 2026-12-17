"""Character references are spelled for the XML parser before a book document is read (#443)."""
import pytest

from ayvu.formats.epub.xml_references import spell_references


@pytest.mark.parametrize("markup,spelled", [
    ("<p>one&nbsp;two&mdash;three &copy;</p>", "<p>one&#160;two&#8212;three &#169;</p>"),
    ("<p>Tom & Jerry, AT&T</p>", "<p>Tom &amp; Jerry, AT&amp;T</p>"),
    ('<a href="a.xhtml?x=1&y=2">x</a>', '<a href="a.xhtml?x=1&amp;y=2">x</a>'),
    ("<p>&notareference; & &#; &#x;</p>", "<p>&amp;notareference; &amp; &amp;#; &amp;#x;</p>"),
    ("<p>&NotEqualTilde;</p>", "<p>&#8770;&#824;</p>"),  # one name, two characters
], ids=["named", "bare", "attribute", "unknown", "two-characters"])
def test_html_references_become_xml_references(markup, spelled):
    assert spell_references(markup) == spelled
    assert spell_references(markup.encode()) == spelled.encode()


@pytest.mark.parametrize("markup", [
    "<p>plain text</p>",
    "<p>&amp; &lt; &gt; &quot; &apos; &#169; &#xA9;</p>",
    "<!-- a & b &nbsp; --><p>x</p>",
    "<p><![CDATA[x & y &nbsp;]]></p>",
    '<?pi a & b?><p>x</p>',
    '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd"><p>x</p>',
], ids=["no-ampersand", "xml-references", "comment", "cdata", "pi", "doctype"])
def test_documents_without_html_references_are_unchanged(markup):
    assert spell_references(markup) == markup
    assert spell_references(markup.encode()) == markup.encode()


def test_bytes_outside_references_are_kept_exactly():
    latin1 = "<p>caf\u00e9 &nbsp;</p><!-- \u00e9 & -->".encode("latin-1")
    assert spell_references(latin1) == "<p>caf\u00e9 &#160;</p><!-- \u00e9 & -->".encode("latin-1")
    utf16 = "<p>a & b</p>".encode("utf-16")  # with its byte-order mark
    assert spell_references(utf16) == utf16
