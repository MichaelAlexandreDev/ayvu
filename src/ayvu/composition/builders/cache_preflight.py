"""What the user is told when the v2 translation cache cannot be prepared (#445).

Only a bounded code reaches here. Nothing is ever deleted: every next step keeps the files.
"""
from __future__ import annotations

from ...translation import PreflightError

_MESSAGES = {
    "cache_corrupt": (
        "O cache de traduções (arquivo irmão de --cache) está danificado.",
        "Nada foi traduzido. Guarde uma cópia do cache e dos arquivos ao lado dele e veja a recuperação do cache "
        "no guia; o Ayvu não apaga o cache."),
    "cache_recovery_required": (
        "O cache de traduções precisa de recuperação manual.",
        "Uma migração do cache foi interrompida. Nada foi traduzido. Guarde uma cópia de todos os arquivos do cache "
        "e veja a recuperação do cache no guia."),
    "cache_busy": (
        "Outro comando do Ayvu está usando o cache de traduções.",
        "Espere o outro comando terminar e repita. Nada foi traduzido nem escrito."),
}
_DEFAULT = ("Não foi possível preparar o cache v2.",
            "Verifique o arquivo irmão de --cache e as permissões do sistema de arquivos.")


def cache_preflight_error(code: str) -> PreflightError:
    summary, next_step = _MESSAGES.get(code, _DEFAULT)
    return PreflightError(summary, next_step, detail=code)
