"""Classification of failures while opening approved memory."""
from types import SimpleNamespace

import pytest

from ayvu.composition.builders import rich_workers
from ayvu.composition.builders.translate_project import RichTranslationRuntime
from ayvu.knowledge.memory.approved import MemoryStorageError
from ayvu.kernel import JobFailureFamily
from ayvu.translation import ProjectTranslationUnavailable


@pytest.mark.parametrize('code', ['busy', 'deadline', 'io'])
def test_memory_open_failure_is_classified_at_the_composition_boundary(monkeypatch, tmp_path, code):
    runtime = SimpleNamespace(_options=SimpleNamespace(translation_memory=object()),
                              _project_id='00000000-0000-0000-0000-000000000001', _database=tmp_path / 'project.sqlite')
    monkeypatch.setattr(rich_workers, 'bind_usage', lambda *_: None)

    def refuse(*_args, **_kwargs):
        raise MemoryStorageError(code)

    monkeypatch.setattr(rich_workers, 'open_approved_memory', refuse)
    with pytest.raises(Exception) as caught:
        rich_workers.online_work(runtime, None, None, None, None, None, lambda _: None)
    failure = RichTranslationRuntime.classify(None, caught.value)
    if code in {'busy', 'deadline'}:
        assert isinstance(caught.value, ProjectTranslationUnavailable)
        assert failure.family == JobFailureFamily.RESOURCE
        assert failure.code == code
    else:
        assert isinstance(caught.value, MemoryStorageError)
        assert failure.family == JobFailureFamily.INTERNAL
        assert failure.code == 'rich_translation_failed'


def test_classified_open_failure_reaches_project_unavailable():
    failure = RichTranslationRuntime.classify(None, ProjectTranslationUnavailable('busy'))
    result = SimpleNamespace(raised=ProjectTranslationUnavailable('busy'), failure=failure, engine=object())
    with pytest.raises(ProjectTranslationUnavailable, match='^busy$'):
        rich_workers.project_engine(result)


def test_recording_failure_keeps_its_own_diagnostic():
    from ayvu.kernel import JobFailure

    failure = JobFailure(JobFailureFamily.INTEGRITY, 'integrity_failed')
    engine = object()
    result = SimpleNamespace(raised=ProjectTranslationUnavailable('busy'), failure=failure, engine=engine)
    assert rich_workers.project_engine(result) is engine
