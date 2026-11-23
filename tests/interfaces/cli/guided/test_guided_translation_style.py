"""The guided style screen (#419), after the work profile offer and before an LLM translation of a book.

Ollama is answered in process (no socket, no real model): it translates in the style its prompt names and reviews
through the review schema. LibreTranslate gets only the glossary-only notice and no question.
"""
import json
from types import SimpleNamespace

import pytest

from ayvu.interfaces.cli.app import app
from ayvu.interfaces.cli.guided.translation_style import parse_answer
from ayvu.projects.store import source_digest
from ayvu.projects.translation_style_store import TranslationStyleStore
from ayvu.providers.llm import STYLE_PROMPTS, StyleChoice
from tests.interfaces.cli.test_cli_rich_surfaces import guided
from tests.support.cli_rich_runtime_support import config, isolate, runner, text  # noqa: F401
from tests.support.cli_translate_project_support import _book
from tests.support.ollama_fakes import MODEL, chat_answer
from tests.support.ollama_selection_support import OllamaTransport
from tests.support.style_fakes import DIALOGUE, NARRATIVE, FakeStyleModel

NOTE = "diálogos com travessão"


class StyleOllama(OllamaTransport):
    """Answers a sample's translation and review as ``FakeStyleModel`` does, and a run's translation as before."""

    def __init__(self, model: FakeStyleModel) -> None:
        super().__init__()
        self.model = model

    def post(self, url, **kwargs):
        system, user = (message['content'] for message in kwargs['json']['messages'])
        if system.startswith('You review') or len(json.loads(user)['segments'][0]['text'].split()) > 90:
            self.requests.append(('POST', url, kwargs['json']))
            return self._response(chat_answer(self.model.complete(SimpleNamespace(system=system, user=user)).text))
        return super().post(url, **kwargs)

    def systems(self):
        return [body['messages'][0]['content'] for method, _, body in self.requests if method == 'POST']


def run(tmp_path, monkeypatch, answers, model=None):
    config(tmp_path, label=None, profiles={'local': {'translator': 'ollama', 'model': MODEL}})
    source = tmp_path / 'book.epub'
    _book(source, chapter_two=''.join(f'<p>{item}</p>' for item in (NARRATIVE, *DIALOGUE)))
    session = StyleOllama(model or FakeStyleModel())
    monkeypatch.setattr('requests.Session', lambda: session)
    # Menu, book, translation profile, translator, target, no work profile; then the style screen's answers; then
    # the run's own prompts.
    result = runner.invoke(app, [], input=f'1\n{source}\n1\n\n1\nn\n{answers}y\nn\n')
    stored = TranslationStyleStore(tmp_path / 'processing').load(source_digest(source)[1], 'pt')
    return result, session, None if stored is None else stored.choice


@pytest.mark.parametrize("answer,expected", [
    ("1", ("fluente", None)), ("3", ("epoca", None)), (f"2 {NOTE}", ("equilibrado", NOTE)), (f"3, {NOTE}", ("epoca", NOTE)),
    (NOTE, (None, NOTE)), ("", (None, None)), ("  ", (None, None)), ("10 notas", (None, "10 notas")),
])
def test_an_answer_is_a_number_a_note_or_both(answer, expected):
    assert parse_answer(answer) == expected


def test_samples_then_a_style_and_a_note_are_saved_and_every_request_carries_them(tmp_path, monkeypatch):
    result, session, chosen = run(tmp_path, monkeypatch, f'y\n3 {NOTE}\n')
    assert result.exit_code == 0, text(result)
    output = ' '.join(text(result).split())
    assert 'Como você quer que este livro seja traduzido?' in output
    assert 'Trecho 1 (narrativo' in output and 'Trecho 2 (com diálogo' in output
    assert output.count('[3] Fiel à época') >= 3 and 'Estilo salvo' in output
    assert chosen == StyleChoice('epoca', NOTE)
    run_systems = session.systems()[6 + 1:]
    assert run_systems and all(system == STYLE_PROMPTS['epoca'].system for system in run_systems)


def test_a_style_whose_versions_were_all_hidden_is_not_offered(tmp_path, monkeypatch):
    def verdict(style, _redo, _source):
        return ('mistranslation', 'major', 'wrong sense') if style == 'fluente' else ('none', None, None)

    result, _session, chosen = run(tmp_path, monkeypatch, 'y\n1\n2\n', FakeStyleModel(verdict))
    assert result.exit_code == 0, text(result)
    output = ' '.join(text(result).split())
    assert 'Fluente e atual não é oferecido' in output and 'Escolha entre 2, 3' in output
    assert chosen == StyleChoice('equilibrado')


def test_without_samples_an_empty_answer_saves_nothing_and_translates_balanced(tmp_path, monkeypatch):
    result, session, chosen = run(tmp_path, monkeypatch, 'n\n\n')
    assert result.exit_code == 0, text(result)
    assert 'segue no estilo Equilibrado' in ' '.join(text(result).split()) and chosen is None
    assert session.systems() and all(system == STYLE_PROMPTS['equilibrado'].system for system in session.systems())


def test_a_note_alone_is_saved_with_the_balanced_style(tmp_path, monkeypatch):
    result, _session, chosen = run(tmp_path, monkeypatch, f'n\n{NOTE}\n')
    assert result.exit_code == 0, text(result)
    assert chosen == StyleChoice('equilibrado', NOTE)


def test_a_book_with_a_chosen_style_is_not_asked_again(tmp_path, monkeypatch):
    source = _book(tmp_path / 'book.epub', chapter_two=''.join(f'<p>{item}</p>' for item in (NARRATIVE, *DIALOGUE)))
    TranslationStyleStore(tmp_path / 'processing').save(source_digest(source)[1], 'pt', StyleChoice('fluente'))
    result, session, chosen = run(tmp_path, monkeypatch, '')
    assert result.exit_code == 0, text(result)
    output = ' '.join(text(result).split())
    assert 'Como você quer' not in output and 'Estilo de tradução deste livro: Fluente e atual' in output
    assert all(system == STYLE_PROMPTS['fluente'].system for system in session.systems())


def test_libretranslate_gets_the_glossary_only_notice_and_no_style_question(tmp_path, monkeypatch):
    config(tmp_path)
    result, _session = guided(tmp_path, monkeypatch)
    assert result.exit_code == 0, text(result)
    output = ' '.join(text(result).split())
    assert 'nem o estilo de tradução' in output and 'Como você quer' not in output
