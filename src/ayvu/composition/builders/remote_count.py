"""A remote provider's exact token count for a dry run (#381), only where its egress is already consented.

A count sends the request's text to the provider, so it is built only when the book's project already has the
owner's recorded consent for this provider and the current text version. A dry run has no project of its own
and never asks: without a recorded consent, a credential, ``--network-policy remote`` or a counter, the
estimate stays approximate and no request is made.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from ...network import NetworkPolicyError, resolve_network_policy
from ...network.remote_http import RemoteHttpClient
from ...projects import ProjectError
from ...projects.schema import open_remote_consents
from ...projects.store import ProjectJsonRepository, source_digest
from ...providers import ProviderSetupError, credential_from_environment
from ...translation import PreflightError
from .remote import egress_notice, remote_adapter

COUNT_TIMEOUT_SECONDS = 30.0


def has_recorded_consent(processing_dir: Path | None, epub_path: Path, translator_name: str) -> bool:
    """True when some project of this EPUB holds a current consent. It reads; it never asks or records."""
    notice = egress_notice(translator_name)
    if notice is None or processing_dir is None:
        return False
    try:
        _size, digest = source_digest(Path(epub_path))
        repository = ProjectJsonRepository(processing_dir)
        for item in repository.list_projects():
            if item.source_sha256 != digest:
                continue
            paths = repository.resolve_database_paths(item.project_id)
            if paths.database.exists() and open_remote_consents(
                    paths.database, paths.backups, item.project_id).current(notice.provider, notice.text_version):
                return True
    except (ProjectError, OSError):
        return False
    return False


def token_counter(book, translator_name: str, model: str | None, *, environ: Mapping[str, str] | None = None):
    """The adapter's ``TokenCounter``, or ``None`` when any condition above is missing."""
    adapter = remote_adapter(translator_name)
    build = getattr(adapter, "token_counter", None)
    if adapter is None or build is None or model is None:
        return None
    if not has_recorded_consent(getattr(book, "processing_dir", None), book.epub_path, translator_name):
        return None
    try:
        credential = credential_from_environment(adapter.CREDENTIAL_ENV, os.environ if environ is None else environ)
        decision = resolve_network_policy(getattr(book, "network_policy", None), adapter.BASE_URL, adapter.ALLOWED_HOSTS)
        decision.require("translate")
    except ProviderSetupError as error:
        if str(error) == "invalid_credential":
            raise PreflightError(f"The {adapter.ADAPTER_ID} credential is not set or is invalid.",
                                 f"Set {adapter.CREDENTIAL_ENV} in this shell's environment. Ayvu never saves it.",
                                 detail="invalid_credential") from None
        return None
    except NetworkPolicyError:
        return None
    if not decision.remote:
        return None
    return build(RemoteHttpClient(decision, timeout=COUNT_TIMEOUT_SECONDS), credential, model)
