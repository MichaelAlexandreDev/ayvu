"""The project a translation of a book runs in: its source, its languages and the configuration that is its identity.

The translation run and the work profile's remote consent (#418) resolve it here, so the consent a profile asks
for is recorded in the project a translation of the book with the same choices then uses.
"""
from __future__ import annotations

from ...projects import resolve_project
from ...projects.store import ProjectJsonRepository, build_project_request, translation_selections


def resolve_translation_project(processing_dir, epub_path, *, source, target, glossary_path, profile_name, **selections):
    request = build_project_request(epub_path, source=source, target=target,
        glossary_path=glossary_path, profile_name=profile_name, selections=translation_selections(**selections))
    return resolve_project(ProjectJsonRepository(processing_dir), request)
