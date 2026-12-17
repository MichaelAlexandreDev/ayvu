"""Each cache preparation code gets its own next step; the files are always kept (#445)."""
import pytest

from ayvu.composition.builders.cache_preflight import cache_preflight_error


@pytest.mark.parametrize("code,summary", [
    ("cache_corrupt", "O cache de traduções (arquivo irmão de --cache) está danificado."),
    ("cache_recovery_required", "O cache de traduções precisa de recuperação manual."),
    ("cache_busy", "Outro comando do Ayvu está usando o cache de traduções."),
    ("cache_foreign", "Não foi possível preparar o cache v2."),
])
def test_each_code_has_its_message(code, summary):
    error = cache_preflight_error(code)
    assert (error.summary, error.detail) == (summary, code)
    assert "apaga" not in error.next_step or "não apaga" in error.next_step  # never advises deleting
