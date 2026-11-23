"""The preparation a translation runs before its job: the book check, the selected preflight and the checkpoint.

A labeled dry run prepares the transient estimate; a rich cache-only run reads only local resources; any other
run takes the selected translator's preflight, then saves the compatibility checkpoint at its original safe point.
The CLI root gives the book check and the local preflight, which builders cannot import.
"""
from __future__ import annotations

from . import rich_provider, translate_transient


def prepare_translation(*, check_book, local_preflight, epub_path, options, cache_path, glossary_path, translator_name,
                        url, timeout, retries, requests_per_second, retry_backoff, retry_backoff_max,
                        output_path, overwrite, processing_dir, profile_name,
                        preflight, save_checkpoint, on_route, on_ready, network_policy=None,
                        translator_models=None, translator_settings=None, project_backed=False, modality="standard"):
    """Wire predecessor preparation and the compatibility checkpoint at its original safe point."""
    check_book(epub_path)
    if modality == "transient_dry_run":
        local = local_preflight(epub_path=epub_path, glossary_path=glossary_path,
            language_pair=options.language_pair,
            translator_name=translator_name, url=url, timeout=timeout, retries=retries,
            requests_per_second=requests_per_second, retry_backoff=retry_backoff, retry_backoff_max=retry_backoff_max,
            estimate_only=rich_provider.names_model(translator_name))
        prepared = translate_transient.prepare(epub_path=epub_path, options=options, glossary=local.glossary,
            glossary_path=glossary_path, translator_name=translator_name, url=url, processing_dir=processing_dir, profile_name=profile_name)
        on_ready()
        return prepared
    rich = project_backed and rich_provider.selected_model(translator_models or {}, translator_name) is not None
    if rich and options.cache_only:
        prepared = local_preflight(epub_path=epub_path, glossary_path=glossary_path,
            language_pair=options.language_pair,
            translator_name=translator_name, url=url, timeout=timeout, retries=retries,
            requests_per_second=requests_per_second, retry_backoff=retry_backoff, retry_backoff_max=retry_backoff_max)
        on_ready()
        return prepared
    # The rich runtime already prepared the sibling cache before entering this callback.
    cache_options = {"cache_check": lambda _path: None} if rich else {}
    prepared = preflight(epub_path=epub_path, cache_path=cache_path, glossary_path=glossary_path,
        translator_name=translator_name, url=url, timeout=timeout, retries=retries,
        requests_per_second=requests_per_second, retry_backoff=retry_backoff, retry_backoff_max=retry_backoff_max,
        language_pair=options.language_pair, dry_run=options.dry_run, cache_only=options.cache_only,
        network_policy=network_policy, **cache_options,
        **rich_provider.model_selection(translator_models if rich else None, translator_name, options, translator_settings))
    on_route(prepared.route)
    if not options.dry_run and not options.cache_only:
        save_checkpoint(epub_path=epub_path, output_path=output_path, cache_path=cache_path,
            translator_name=translator_name, url=url, glossary_path=glossary_path, options=options,
            overwrite=overwrite, timeout=timeout, retries=retries, requests_per_second=requests_per_second,
            retry_backoff=retry_backoff, retry_backoff_max=retry_backoff_max,
            processing_dir=processing_dir, profile_name=profile_name, **({"execution_revision": 2} if rich else {}))
    on_ready()
    return prepared
