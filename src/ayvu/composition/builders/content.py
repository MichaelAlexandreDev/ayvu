"""Composition root for the read-only content workflows."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ...formats import (
    ExportVisibleContent, ExportVisibleContentRequest, ExportVisibleContentResult, InspectContent,
    InspectContentRequest, InspectContentResult, OutputDirectoryRef, SourceRef,
)
from ...formats.epub.drm import detect_drm_scheme
from ...formats.epub.adapter import EPUB_REGISTRATION, epub_format_adapter
from ...formats.local import LocalFormatSource
from ...formats import FormatRegistry, FormatService
from ...formats.markdown.writer import MarkdownDirectoryWriter


@dataclass(frozen=True, repr=False)
class ContentUseCases:
    inspect: InspectContent
    export_visible_content: ExportVisibleContent

    def __repr__(self) -> str:
        return "ContentUseCases()"

    def drm_scheme(self, path: Path) -> str | None:
        """The protection a refused book declares (``DrmScheme.value``), read from the package only."""
        try:
            with path.open("rb") as stream:
                scheme = detect_drm_scheme(stream)
        except OSError:
            return None
        return None if scheme is None else scheme.value

    def inspect_path(self, path: Path) -> InspectContentResult:
        return self.inspect.execute(InspectContentRequest(SourceRef("cli_input"), LocalFormatSource(path)))

    def export_path(self, source: Path, destination: Path, *, overwrite: bool = False) -> ExportVisibleContentResult:
        return self.export_visible_content.execute(ExportVisibleContentRequest(
            SourceRef("cli_input"), LocalFormatSource(source), None, OutputDirectoryRef(str(destination)), overwrite,
        ))


def _epub_formats() -> FormatService:
    registry = FormatRegistry()
    registry.register(EPUB_REGISTRATION, epub_format_adapter())
    return FormatService(registry)


def open_content_use_cases() -> ContentUseCases:
    formats = _epub_formats()
    return ContentUseCases(InspectContent(formats), ExportVisibleContent(formats, MarkdownDirectoryWriter()))


def visible_documents(path: Path):
    """The visible text of every spine document, in reading order, as ``extract`` reads it. Nothing is written."""
    return _epub_formats().export_visible_content(EPUB_REGISTRATION.adapter_id, LocalFormatSource(path))



__all__ = ["ContentUseCases", "LocalFormatSource", "open_content_use_cases", "visible_documents"]
