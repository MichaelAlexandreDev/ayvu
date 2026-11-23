"""The evaluation corpus: its manifest, its glossary, and each segment as Ayvu's HTML flow sees it.

A segment is one XHTML block. Ayvu's own HTML rules (``ayvu.formats.epub.TransientHtmlDocument``) turn its
inline markup into tag tokens, exactly as a book's paragraph would be, and put the markup back afterwards.
The corpus identity is its id and the SHA-256 of the manifest and glossary bytes, so a report names the
exact text it measured.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path

from ayvu.content import TextParts, protect_special_terms
from ayvu.formats.epub import TransientHtmlDocument
from ayvu.knowledge.glossary import Glossary, load_glossary
from ayvu.translation import count_words

MANIFEST = "manifest.json"
KINDS = ("prose", "dialogue", "paragraph", "technical", "markup")
LICENCES = ("public-domain", "project-authored")
REFERENCE_STATUSES = ("draft", "reviewed")
PUBLIC_DOMAIN_DEATH_BEFORE = 1956  # Brazil: the author's life plus 70 years, counted from 2026
CHUNK_LIMIT = 3000  # TranslationOptions' default chunk limit: every corpus segment fits one chunk
_TAG = re.compile(r"<[^>]+>")
_XML_DECLARATION = re.compile(r"^<\?xml[^>]*\?>\s*")


class CorpusError(ValueError):
    """The corpus does not follow its own rules. The message names the segment and the rule."""


@dataclass(frozen=True)
class Work:
    title: str
    author: str
    death_year: int
    url: str


@dataclass(frozen=True)
class Segment:
    id: str
    kind: str
    licence: str
    html: str
    work: Work | None = None
    reference: str | None = None
    reference_status: str | None = None
    required: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = ()

    @property
    def template(self) -> str:
        """The text Ayvu translates: the block's inline markup as tag tokens."""
        return _single_run(self).template

    @property
    def request_text(self) -> str:
        """What a provider receives for this segment: the template with special terms protected."""
        return protect_special_terms(TextParts.from_text(self.template).core).text

    @property
    def request_sha256(self) -> str:
        """The identity of what a provider receives for this segment, recorded so a later run can reuse it."""
        return hashlib.sha256(self.request_text.encode("utf-8")).hexdigest()

    @property
    def source_text(self) -> str:
        """What a reader sees of the source block; an MQM judge reviews this against the translation."""
        return visible_text(self.html)

    @property
    def words(self) -> int:
        """Source words, counted as Ayvu counts a book's words; the MQM score is a penalty per 100 of them."""
        return count_words(self.source_text)

    @property
    def has_glossary_checks(self) -> bool:
        return bool(self.required or self.forbidden)


@dataclass(frozen=True)
class Corpus:
    corpus_id: str
    source: str
    target: str
    target_variant: str
    segments: tuple[Segment, ...]
    glossary_path: Path
    glossary: Glossary
    sha256: str
    glossary_sha256: str = ""
    total_segments: int = 0  # the whole corpus, when ``--segments`` ran only some of it

    @property
    def references(self) -> tuple[Segment, ...]:
        return tuple(segment for segment in self.segments if segment.reference is not None)

    @property
    def draft_references(self) -> int:
        return sum(1 for segment in self.references if segment.reference_status == "draft")

    def select(self, ids: list[str] | None) -> Corpus:
        """Only these segments, in corpus order (``--segments``); an unknown id is an error, never ignored."""
        if not ids:
            return self
        known = {segment.id for segment in self.segments}
        unknown = sorted(set(ids) - known)
        if unknown:
            raise CorpusError(f"unknown segment id: {', '.join(unknown)}")
        wanted = set(ids)
        return replace(self, segments=tuple(segment for segment in self.segments if segment.id in wanted))


def _document(segment: Segment) -> TransientHtmlDocument:
    """The block inside a wrapper, so that an XML parser never drops a second element silently."""
    return TransientHtmlDocument(f"<div>{segment.html}</div>")


def _single_run(segment: Segment):
    runs = _document(segment).runs
    if len(runs) != 1:
        raise CorpusError(f"{segment.id}: a segment must be exactly one translatable run, found {len(runs)}")
    return runs[0]


def restored_html(segment: Segment, translated_template: str) -> str:
    """The segment's block with the translation in place and its original markup put back by Ayvu's rules."""
    document = _document(segment)
    document.restore(document.runs[0], translated_template)
    wrapped = _XML_DECLARATION.sub("", document.encode().decode("utf-8")).strip()
    return wrapped.removeprefix("<div>").removesuffix("</div>")


def visible_text(fragment: str) -> str:
    """What a reader sees of an XHTML fragment, for scoring only: tags dropped, entities read, spaces collapsed."""
    return " ".join(html.unescape(_TAG.sub("", fragment)).split())


def _work(raw: dict, segment_id: str) -> Work:
    try:
        work = Work(str(raw["title"]), str(raw["author"]), int(raw["death_year"]), str(raw["url"]))
    except (KeyError, TypeError, ValueError):
        raise CorpusError(f"{segment_id}: a public-domain segment names title, author, death_year and url") from None
    if work.death_year >= PUBLIC_DOMAIN_DEATH_BEFORE:
        raise CorpusError(f"{segment_id}: the author must have died before {PUBLIC_DOMAIN_DEATH_BEFORE}")
    if not work.url.startswith("https://"):
        raise CorpusError(f"{segment_id}: the source url must be https")
    return work


def _segment(raw: dict) -> Segment:
    segment_id = str(raw.get("id", ""))
    kind, licence = raw.get("kind"), raw.get("licence")
    if kind not in KINDS or licence not in LICENCES:
        raise CorpusError(f"{segment_id}: unknown kind or licence")
    work = _work(raw.get("work"), segment_id) if licence == "public-domain" else None
    if licence == "project-authored" and "work" in raw:
        raise CorpusError(f"{segment_id}: a project-authored segment cites no work")
    reference = raw.get("reference")
    if reference is not None and (not isinstance(reference, dict) or reference.get("status") not in REFERENCE_STATUSES
                                  or not str(reference.get("text", "")).strip()):
        raise CorpusError(f"{segment_id}: a reference has a text and a status (draft or reviewed)")
    checks = raw.get("glossary_checks", {})
    segment = Segment(segment_id, kind, licence, str(raw.get("html", "")), work,
                      None if reference is None else str(reference["text"]),
                      None if reference is None else reference["status"],
                      tuple(checks.get("required", ())), tuple(checks.get("forbidden", ())))
    if len(segment.request_text) > CHUNK_LIMIT:
        raise CorpusError(f"{segment_id}: a segment must fit one chunk of {CHUNK_LIMIT} characters")
    return segment


def load_corpus(directory: Path) -> Corpus:
    manifest_path = Path(directory) / MANIFEST
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    glossary_path = manifest_path.parent / manifest["glossary"]
    glossary_bytes = glossary_path.read_bytes()
    segments = tuple(_segment(raw) for raw in manifest["segments"])
    if len({segment.id for segment in segments}) != len(segments):
        raise CorpusError("segment ids must be unique")
    digest = hashlib.sha256(manifest_bytes + b"\0" + glossary_bytes).hexdigest()
    return Corpus(str(manifest["corpus_id"]), str(manifest["source_language"]), str(manifest["target_language"]),
                  str(manifest.get("target_variant", manifest["target_language"])), segments, glossary_path,
                  load_glossary(glossary_path), digest, hashlib.sha256(glossary_bytes).hexdigest(), len(segments))
