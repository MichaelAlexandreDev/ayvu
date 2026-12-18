"""Adapt explicit command flags and present the automatic tuning explanation."""
from dataclasses import replace

import typer

from ...composition.cli import automatic_performance, detect_epub_language
from ...kernel import PERFORMANCE_PROFILES, LanguagePair
from ...translation import PreflightError
from . import translate_options
from .options import DEFAULT_SOURCE_LANGUAGE, _selected_network_policy
from .render import _print_expected_error


def automatic_controls(ctx, selected, controls, memory):
    if controls.performance_profile_name != 'auto':
        return controls
    flags = ctx.params
    mode = ctx.obj['mode']
    _, profile = translate_options._resolve_requested_profile(selected.config, flags['profile_name'], mode)
    source = (flags['source'] or '').strip()
    if not source:
        try:
            source = detect_epub_language(flags['epub_paths'][0])
        except Exception:
            source = None  # The ordinary translation preflight reports an unreadable EPUB.
    pair = LanguagePair(source or DEFAULT_SOURCE_LANGUAGE,
                        translate_options._resolve_target_language(flags['target'], profile))
    try:
        tuned = automatic_performance(
            translator_name=selected.translator, url=selected.url, language_pair=pair,
            model=selected.config.translator_models.get(selected.translator), timeout=flags['timeout'],
            requests_per_second=flags['requests_per_second'], translation_memory=memory is not None,
            network_policy=_selected_network_policy(flags['network_policy']),
            dry_run=flags['dry_run'], cache_only=flags['cache_only'],
        )
    except PreflightError as error:
        _print_expected_error(error.summary, error.next_step, mode, detail=error.detail)
        raise typer.Exit(code=1) from None
    choice = tuned.choice
    effective = translate_options._resolve_execution_controls(
        performance_profile_name=choice.profile.name, mode=mode,
        **{name: flags[name] for name in ('workers', 'requests_per_second', 'retries', 'retry_backoff',
                                         'retry_backoff_max', 'chunk_limit')},
    )
    if flags['workers'] is None:
        effective = replace(effective, workers=choice.profile.workers)
    if flags['chunk_limit'] is None:
        # The chunk limit is part of the cache identity: a noisy measurement must not change it,
        # or a book tuned to another preset would be translated again. Only operational controls move.
        effective = replace(effective, chunk_limit=PERFORMANCE_PROFILES['standard'].chunk_limit)
    translate_options._validate_worker_options(effective.workers, memory, mode)
    reasons = {'failure': 'falha no benchmark', 'slow': 'latência sequencial alta',
               'timeout': 'tradutor lento: um pedido de teste passou do tempo do benchmark',
               'model_load_timeout': 'o modelo demorou demais para carregar',
               'budget': 'limite do benchmark atingido', 'dry_run': 'seria medido ao traduzir; nada enviado'}
    reason = reasons.get(choice.reason, f'{choice.profile.workers} pedido(s) simultâneo(s) sem falhas, '
                                       f'vazão {choice.throughput_ratio:.1f}×')
    if choice.reason == 'ollama_measured':
        reason = f'Ollama traduz um pedido por vez; um pedido de teste levou {tuned.levels[0].median_seconds:.1f} s'
    if tuned.model_loaded:
        reason += '; modelo carregado antes da medição'
    return replace(effective, performance_profile_name=f'auto → {choice.profile.name}: {reason}')
