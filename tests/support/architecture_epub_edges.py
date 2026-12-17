"""Reviewed dependencies inside the EPUB format adapter."""
EPUB_EDGES = {
    ("ayvu.formats.epub.drm", "ayvu.formats.epub.archive"),
    ("ayvu.formats.epub.reader", "ayvu.formats.epub.archive"),
    ("ayvu.formats.epub.io", "ayvu.formats.epub.archive"),
    ("ayvu.formats.epub.validation", "ayvu.formats.epub.archive"),
    ("ayvu.formats.epub.adapter", "ayvu.content.model"),
    ("ayvu.formats.epub.adapter", "ayvu.formats.epub.archive"),
    ("ayvu.formats.epub.adapter", "ayvu.formats.contracts"),
    ("ayvu.formats.epub.adapter", "ayvu.formats.service"),
    ("ayvu.formats.epub.adapter", "ayvu.formats.epub.html_structure"),
    ("ayvu.formats.epub.html_structure", "ayvu.content.model"),
    ("ayvu.formats.epub.html_structure", "ayvu.formats.contracts"),
    ("ayvu.formats.epub.html_structure", "ayvu.content.protection"),
    ("ayvu.formats.epub.adapter", "ayvu.formats.epub.xml_references"),
    ("ayvu.formats.epub.html_structure", "ayvu.formats.epub.xml_references"),
    ("ayvu.formats.epub.validation", "ayvu.formats.epub.xml_references"),
}
