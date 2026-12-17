"""The project a translation of a book runs in: its source, its languages and the configuration that is its identity.

The translation run and the work profile's remote consent (#418) resolve it here, so the consent a profile asks
for is recorded in the project a translation of the book with the same choices then uses.
"""
from __future__ import annotations

from ...projects import ProjectError, resolve_project
from ...projects.schema import check_project_database, project_migration_runner
from ...translation import ProjectTranslationUnavailable
from ...projects.store import ProjectJsonRepository, build_project_request, translation_selections


def resolve_translation_project(processing_dir, epub_path, *, source, target, glossary_path, profile_name, **selections):
    request = build_project_request(epub_path, source=source, target=target,
        glossary_path=glossary_path, profile_name=profile_name, selections=translation_selections(**selections))
    return resolve_project(ProjectJsonRepository(processing_dir), request)


def prepare_project_storage(processing_dir, project_id) -> None:
    """Bootstrap explicitly, then refuse damaged project pages before provider preparation."""
    try:
        paths = ProjectJsonRepository(processing_dir).resolve_database_paths(project_id)
        result = project_migration_runner().migrate(paths.database, paths.backups)
        if not result.ok:
            raise ProjectError(result.error or 'io')
        check_project_database(paths.database)
    except ProjectError as error:
        raise ProjectTranslationUnavailable(str(error)) from None
