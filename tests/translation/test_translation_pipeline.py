"""The pipeline on its own: plain ports, no document types and no durable identity."""
from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
import sys

import pytest

from ayvu.knowledge.cache.cache_only import CacheOnlyRequest
from ayvu.knowledge.memory.fuzzy import TranslationMemoryMatch
from ayvu.translation.pipeline import (
    DEFAULT_MAX_RECOVERY_CALLS, LEGACY_TEXT_STAGES, LegacyTextPipelineFacade, LinguisticSource,
)
from ayvu.content.protection import protect_special_terms, protected_content_is_intact
from ayvu.kernel import LanguagePair

from tests.support.translation_pipeline_support import ALL, CORRUPTIONS, Cache, Glossed, Memory
from tests.support.translation_pipeline_support import PAIR, Provider, ROOT, facade, imported_roots


def test_stage_identities_and_order_are_stable():
    assert ALL == ['unit_whitespace', 'exact_reuse', 'legacy_fuzzy_reuse', 'execution_gates', 'protection', 'provider_chunks',
                   'placeholder_restoration', 'raw_cache_write', 'post_processing']
    # #456, on purpose: only glossary post-processing changes; raw cache stages stay stable.
    assert [(stage.stage_id, stage.version) for stage in LEGACY_TEXT_STAGES if stage.version != 1] == [('post_processing', 2)]


def test_a_provider_translation_passes_every_stage_in_order():
    subject, stages = facade()
    outcome = subject.run(' Hello ', PAIR)
    assert stages == ALL
    assert (outcome.text, outcome.source, outcome.glossary_usage) == (' [Hello] ', LinguisticSource.PROVIDER, 'usage')


def test_blank_text_stops_at_the_first_stage():
    subject, stages = facade()
    outcome = subject.run('  ', PAIR)
    assert stages == ALL[:1] and (outcome.text, outcome.source, outcome.glossary_usage) == ('  ', LinguisticSource.BLANK, None)


def test_a_cache_hit_skips_to_post_processing():
    subject, stages = facade(cache=Cache({('Hello', 'en', 'pt'): 'Ola'}))
    outcome = subject.run('Hello', PAIR)
    assert stages == ['unit_whitespace', 'exact_reuse', 'post_processing'] and outcome.source is LinguisticSource.EXACT_CACHE


def test_applied_memory_skips_to_post_processing():
    found = TranslationMemoryMatch('Hello', 'Ola', 0.99, True)
    subject, stages = facade(memory=Memory(found))
    outcome = subject.run('Hello', PAIR)
    assert stages == ALL[:3] + ['post_processing'] and outcome.source is LinguisticSource.APPLIED_MEMORY
    assert outcome.memory_suggestion is None


@pytest.mark.parametrize('options,source', [
    ({'cache_only': True}, LinguisticSource.CACHE_ONLY_MISSING), ({'dry_run': True}, LinguisticSource.DRY_RUN),
    ({'cache_only': True, 'dry_run': True}, LinguisticSource.CACHE_ONLY_MISSING),
], ids=['cache-only', 'dry-run', 'both'])
def test_gates_stop_before_the_provider_and_write_nothing(options, source):
    provider, cache = Provider(), Cache()
    subject, stages = facade(provider, cache)
    outcome = subject.run(' Hello ', PAIR, **options)
    assert stages == ALL[:4] and provider.calls == [] and cache.stored == {}
    assert (outcome.text, outcome.source, outcome.glossary_usage) == (' Hello ', source, None)


def test_legacy_facade_rejects_versioned_cache_only_requests():
    subject, _ = facade()
    with pytest.raises(ValueError, match='^legacy_cache_only_requires_boolean$'):
        subject.run('Hello', PAIR, cache_only=CacheOnlyRequest.resolve_compatible())


def test_the_provider_receives_the_language_pair_and_the_cache_is_keyed_by_it():
    provider, cache = Provider(), Cache()
    facade(provider, cache)[0].run('Hello', LanguagePair(source='fr', target='de'))
    assert provider.calls == [('Hello', 'fr', 'de')] and cache.stored == {('Hello', 'fr', 'de'): '[Hello]'}


def test_the_glossary_sees_the_raw_translation_and_the_cache_keeps_it():
    seen, cache = [], Cache()

    def glossary(text):
        seen.append(text)
        return Glossed(text.replace('[', '<').replace(']', '>'))

    outcome = facade(cache=cache, glossary=glossary)[0].run('Hello', PAIR)
    assert seen == ['[Hello]'] and outcome.text == '<Hello>' and cache.stored == {('Hello', 'en', 'pt'): '[Hello]'}


def test_a_suggestion_is_returned_with_the_provider_translation():
    found = TranslationMemoryMatch('Hello', 'Ola', 0.6, False)
    outcome = facade(memory=Memory(found))[0].run('Hello', PAIR)
    assert outcome.source is LinguisticSource.PROVIDER and outcome.memory_suggestion == found


@pytest.mark.parametrize('kind', CORRUPTIONS)
def test_a_corrupted_placeholder_never_reaches_the_cache_and_never_reaches_the_provider_again(kind):
    def respond(text):
        return CORRUPTIONS[kind](text) if '__AYVU' in text else f'<{text}>'

    provider, cache = Provider(respond), Cache()
    outcome = facade(provider, cache)[0].run('Use foo_bar now', PAIR)
    assert outcome.text == '<Use> foo_bar <now>' and cache.stored[('Use foo_bar now', 'en', 'pt')] == outcome.text
    assert [call[0] for call in provider.calls[1:]] == ['Use', 'now']


def test_reordered_placeholders_never_reach_the_cache():
    def respond(text):
        return text.replace('__AYVU_PROTECTED_0__', '@').replace('__AYVU_PROTECTED_1__', '__AYVU_PROTECTED_0__').replace('@', '__AYVU_PROTECTED_1__') if '__AYVU' in text else f'<{text}>'

    provider, cache = Provider(respond), Cache()
    outcome = facade(provider, cache)[0].run('Use foo_bar and bar_baz now', PAIR)
    assert outcome.text == '<Use> foo_bar <and> bar_baz <now>'


@pytest.mark.parametrize('response', [lambda text: '', lambda text: '   '], ids=['empty', 'blank'])
def test_an_empty_recovery_fails_before_the_cache_write(response):
    cache = Cache()
    subject, stages = facade(Provider(response), cache)
    with pytest.raises(ValueError):
        subject.run('Hello', PAIR)
    assert cache.stored == {} and 'raw_cache_write' not in stages and 'post_processing' not in stages


def test_recovery_calls_are_bounded():
    assert DEFAULT_MAX_RECOVERY_CALLS == 64
    cache = Cache()
    provider = Provider(lambda text: 'x __AYVU' if '__AYVU' in text else 'ok')
    subject, _ = facade(provider, cache, max_recovery_calls=1)
    with pytest.raises(ValueError, match='^A recuperação excedeu o limite de chamadas ao tradutor.$'):
        subject.run('one foo_bar two', PAIR)
    assert cache.stored == {}


def test_a_result_with_altered_protected_terms_fails_before_the_cache_write():
    cache = Cache()
    provider = Provider(lambda text: 'x __AYVU' if '__AYVU' in text else 'foo_bar')
    subject, stages = facade(provider, cache)
    with pytest.raises(ValueError, match='^O tradutor devolveu marcadores internos ou perdeu termos protegidos.$'):
        subject.run('Use foo_bar now', PAIR)
    assert cache.stored == {} and 'raw_cache_write' not in stages
    assert not protected_content_is_intact('Use foo_bar now', 'Use now')


def test_non_document_text_runs_without_any_format_type():
    provider = Provider()
    outcome = facade(provider)[0].run('A subtitle cue, not markup <at all>', PAIR)
    assert outcome.source is LinguisticSource.PROVIDER and provider.calls[0][0] == 'A subtitle cue, not markup <at all>'


def test_chunks_join_in_the_order_they_were_sent():
    provider = Provider()
    text = 'First sentence here. Second sentence here. Third sentence here.'
    outcome = facade(provider)[0].run(text, PAIR, chunk_limit=25)
    assert ''.join(call[0] for call in provider.calls) == text and len(provider.calls) > 1
    # #450: each answer keeps its chunk's outer whitespace, so the separating space stays between the answers.
    assert outcome.text == '[First sentence here.] [ Second sentence here.] [ Third sentence here.]'


@pytest.mark.parametrize('name', ['translation/pipeline.py', 'content/protection.py'])
def test_the_pipeline_imports_no_format_provider_or_storage(name):
    roots = imported_roots(name)
    assert not roots & {'bs4', 'ebooklib', 'lxml', 'requests', 'sqlite3', 'typer', 'rich', 'xml', 'html', 'zipfile', 'os'}
    assert not roots & {'.cache', '.glossary', '.translator', '.html_translate', '.epub_io', '.artifact_store', '.provenance_store'}


def test_the_facade_cannot_create_durable_state():
    roots = imported_roots('translation/pipeline.py')
    assert not roots & {'.artifact', '.artifact_service', '.provenance', '.provenance_service', '.job', '.job_store'}
    taken = {alias.name for node in ast.walk(ast.parse((ROOT / 'translation/pipeline.py').read_text()))
             if isinstance(node, ast.ImportFrom) and node.level and node.module == 'content' for alias in node.names}
    assert taken and taken <= set(vars(sys.modules['ayvu.content.protection']))  # never the model
    subject, _ = facade()
    assert not {name for name in vars(subject) if 'project' in name or 'job' in name or 'unit' in name}


def test_private_text_stays_out_of_representations():
    subject, _ = facade()
    assert repr(subject) == 'LegacyTextPipelineFacade()'
    assert sys.modules['ayvu.translation.pipeline'].__doc__


def test_protection_keeps_its_exact_placeholder_format():
    protected = protect_special_terms('Use foo_bar now')
    assert protected.text == 'Use __AYVU_PROTECTED_0__ now' and protected.terms == (('__AYVU_PROTECTED_0__', 'foo_bar'),)
    assert protected.restore('Usar __AYVU_PROTECTED_0__ agora') == 'Usar foo_bar agora'


def test_the_text_result_lives_in_the_report_module():
    from ayvu.translation import TextTranslationResult
    assert TextTranslationResult.__module__ == 'ayvu.translation.report'


@pytest.mark.parametrize('text', [
    'It cost $5 and he paid it gladly. Then he went home to sleep.',
    'She loved poetry and music. He did not care for either of them.',
    'The lymph node was swollen. The doctor frowned.',
])
def test_ordinary_prose_reaches_the_provider_whole(text):
    # #444: a prose word that is also a command name protected the rest of the paragraph from translation.
    provider = Provider()
    facade(provider)[0].run(text, PAIR)
    assert [call[0] for call in provider.calls] == [text]


@pytest.mark.parametrize('respond', [lambda text: text, lambda text: text.strip()], ids=['identity', 'strips'])
def test_a_long_unit_without_sentence_ends_comes_back_whole(respond):
    # #450: a unit longer than the limit and without `.!?` was split by words, and the spaces between chunks were lost,
    # also when a provider strips its answer.
    text = ' '.join(f'line{index}' for index in range(1, 400))
    provider = Provider(respond)
    outcome = facade(provider)[0].run(text, PAIR, chunk_limit=100)
    assert len(provider.calls) > 1 and outcome.text == text
