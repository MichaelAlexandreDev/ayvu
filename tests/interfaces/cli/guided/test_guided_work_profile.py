"""The guided offer of a work profile (#418) before an LLM translation of a book without an approved profile.

Ollama is answered in process (no socket, no real model); LibreTranslate gets only the glossary-only notice.
"""
import json
import sys

from ayvu.interfaces.cli.app import app
from ayvu.projects.store import source_digest
from ayvu.projects.work_profile_store import WorkProfileStore
from tests.interfaces.cli.test_cli_rich_surfaces import guided
from tests.support.cli_rich_runtime_support import config, isolate, runner, text  # noqa: F401
from tests.support.cli_translate_project_support import _book
from tests.support.ollama_fakes import MODEL, chat_answer
from tests.support.ollama_selection_support import OllamaTransport
from tests.support.work_profile_fakes import profile_answer, work_profile


class ProfilingOllama(OllamaTransport):
    """Answers a profile request with a profile, and a translation request as the selection fake does."""

    def post(self, url, **kwargs):
        user = json.loads(kwargs['json']['messages'][1]['content'])
        if 'sample' in user:
            self.requests.append(('POST', url, kwargs['json']))
            return self._response(chat_answer(profile_answer()))
        return super().post(url, **kwargs)

    def users(self):
        return [json.loads(body['messages'][1]['content']) for method, _, body in self.requests if method == 'POST']


def run(tmp_path, monkeypatch, answers):
    config(tmp_path, label=None, profiles={'local': {'translator': 'ollama', 'model': MODEL}})
    source = _book(tmp_path / 'book.epub')
    session = ProfilingOllama()
    monkeypatch.setattr('requests.Session', lambda: session)
    # Menu, book, translation profile, translator, target; then the offer's answers; then the style screen's (no
    # samples, the default style, #419); then the run's own prompts.
    result = runner.invoke(app, [], input=f'1\n{source}\n1\n\n1\n{answers}n\n\ny\nn\n')
    _size, digest = source_digest(source)
    return result, session, WorkProfileStore(tmp_path / 'processing').load(digest, 'pt')


def test_generate_show_and_approve_then_the_translation_carries_the_profile(tmp_path, monkeypatch):
    result, session, profiles = run(tmp_path, monkeypatch, 'y\na\n')
    assert result.exit_code == 0, text(result)
    output = ' '.join(text(result).split())
    assert 'Gerar o perfil da obra antes de traduzir?' in output and 'Aprovar (a), editar (e) ou pular (p)?' in output
    assert 'Balela' in output and 'Perfil aprovado' in output
    assert profiles.approved.profile == work_profile() and profiles.draft is None
    users = session.users()
    assert 'sample' in users[0] and len(users) > 1
    assert all(user['work_profile'] == work_profile().to_mapping() for user in users[1:])


def test_declining_the_offer_translates_as_before(tmp_path, monkeypatch):
    result, session, profiles = run(tmp_path, monkeypatch, 'n\n')
    assert result.exit_code == 0, text(result)
    assert profiles.draft is None and profiles.approved is None
    assert session.users() and all('work_profile' not in user and 'sample' not in user for user in session.users())


def test_skipping_keeps_the_draft_unapproved_and_unsent(tmp_path, monkeypatch):
    result, session, profiles = run(tmp_path, monkeypatch, 'y\np\n')
    assert result.exit_code == 0, text(result)
    assert 'segue sem perfil da obra' in ' '.join(text(result).split())
    assert profiles.draft.profile == work_profile() and profiles.approved is None
    assert all('work_profile' not in user for user in session.users()[1:])


def test_an_edit_is_checked_shown_again_and_then_approved(tmp_path, monkeypatch):
    script = tmp_path / 'editor.py'
    script.write_text("import pathlib, sys\npath = pathlib.Path(sys.argv[1])\n"
                      "path.write_text(path.read_text().replace('\"em_dash\"', '\"quotes\"'))\n")
    monkeypatch.setenv('EDITOR', f'{sys.executable} {script}')
    monkeypatch.delenv('VISUAL', raising=False)
    result, session, profiles = run(tmp_path, monkeypatch, 'y\ne\na\n')
    assert result.exit_code == 0, text(result)
    assert profiles.approved.profile == work_profile(dialogue_convention='quotes')
    assert all(user['work_profile']['dialogue_convention'] == 'quotes' for user in session.users()[1:])


def test_an_approved_profile_is_not_offered_again(tmp_path, monkeypatch):
    source = _book(tmp_path / 'book.epub')
    _size, digest = source_digest(source)
    store = WorkProfileStore(tmp_path / 'processing')
    store.save_draft(digest, 'pt', work_profile(), 'ollama:model')
    store.approve(digest, 'pt')
    result, session, _ = run(tmp_path, monkeypatch, '')
    assert result.exit_code == 0, text(result)
    assert 'Gerar o perfil da obra' not in text(result)
    assert session.users() and all('work_profile' in user for user in session.users())


def test_libretranslate_gets_the_glossary_only_notice_and_no_question(tmp_path, monkeypatch):
    config(tmp_path)
    result, _session = guided(tmp_path, monkeypatch)
    assert result.exit_code == 0, text(result)
    output = ' '.join(text(result).split())
    assert 'LibreTranslate segue apenas o glossário' in output and 'Gerar o perfil da obra' not in output
