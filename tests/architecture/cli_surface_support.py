"""Reading the effective Typer/Click surface of the CLI, shared by the matrix tests (moved out by REF-20)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import typer
from typer.main import get_command

from ayvu.interfaces.cli.app import app


def _subcommands(command: Any) -> dict[str, Any] | None:
    commands = getattr(command, "commands", None)
    if commands is None:
        return None
    assert isinstance(commands, dict), "command children must be stored by name"
    return commands


def normalized_cli_contract():
    """Effective Click/Typer metadata, including generated options and defaults (#132/#158)."""
    from enum import Enum
    def value(item):
        if isinstance(item, Enum):
            return item.value
        if isinstance(item, Path):
            return str(item)
        if isinstance(item, (tuple, list)):
            return [value(part) for part in item]
        return item
    def command_record(command):
        parameters = []
        for parameter in command.get_params(typer.Context(command)):
            parameter_type = parameter.type
            parameters.append({
                'name': parameter.name, 'kind': parameter.param_type_name,
                'opts': list(parameter.opts), 'secondary_opts': list(getattr(parameter, 'secondary_opts', ())),
                'required': parameter.required, 'default': value(parameter.default),
                'nargs': parameter.nargs, 'multiple': getattr(parameter, 'multiple', False),
                'envvar': parameter.envvar, 'type': parameter_type.name,
                'choices': value(getattr(parameter_type, 'choices', None)),
                'is_flag': getattr(parameter, 'is_flag', False),
                'help': getattr(parameter, 'help', None),
            })
        return {'parameters': parameters, 'help': command.help,
                'commands': {name: command_record(child) for name, child in sorted((_subcommands(command) or {}).items())}}
    return command_record(get_command(app))


def normalize_remote_egress(current):
    """#379 adds the root --consent-remote flag, the consent revoke command and the remote policy choice."""
    added = [parameter for parameter in current['parameters'] if parameter['name'] == 'consent_remote']
    assert [(item['opts'], item['default'], item['is_flag']) for item in added] == [(['--consent-remote'], False, True)]
    current['parameters'].remove(added[0])
    consent = current['commands'].pop('consent')
    assert list(consent['commands']) == ['revoke']
    assert [item['name'] for item in consent['commands']['revoke']['parameters']] == ['target', 'translator_name', 'help']


def normalize_cost_cap(current):
    """#380 adds the root --max-cost option: an amount in US dollars, never saved, with no default."""
    added = [parameter for parameter in current['parameters'] if parameter['name'] == 'max_cost']
    assert [(item['opts'], item['default'], item['is_flag'], item['required']) for item in added] == [
        (['--max-cost'], None, False, False)]
    current['parameters'].remove(added[0])


def normalize_chapter_batches(current):
    """#410 adds the root --no-batch flag: one unit per LLM request for this invocation, never saved."""
    added = [parameter for parameter in current['parameters'] if parameter['name'] == 'no_batch']
    assert [(item['opts'], item['default'], item['is_flag'], item['required']) for item in added] == [
        (['--no-batch'], False, True, False)]
    current['parameters'].remove(added[0])


def normalize_translation_style(current):
    """#419 adds the root --style and --style-note options: one run's style and note, over the book's, never saved."""
    added = [parameter for parameter in current['parameters'] if parameter['name'] in ('style', 'style_note')]
    assert [(item['opts'], item['default'], item['is_flag'], item['required']) for item in added] == [
        (['--style'], None, False, False), (['--style-note'], None, False, False)]
    for item in added:
        current['parameters'].remove(item)


def normalize_ai_review(current):
    """#384 adds the ai-review command: a reviewer writes suggestions into a new v3 package and applies nothing."""
    command = current['commands'].pop('ai-review')
    assert [item['name'] for item in command['parameters']] == [
        'epub_path', 'review_csv', 'reviewer', 'output', 'overwrite', 'dry_run', 'glossary_path', 'cache_path', 'url',
        'timeout', 'report_path', 'network_policy', 'help']
    assert next(item for item in command['parameters'] if item['name'] == 'reviewer')['required'] is True


def normalize_ai_review_accept(current):
    """#385 adds ai-review-accept: a confirmed bulk accept of the suggestions, saved in the package it was given."""
    command = current['commands'].pop('ai-review-accept')
    assert [item['name'] for item in command['parameters']] == ['review_csv', 'finding', 'severity', 'yes', 'help']
    assert next(item for item in command['parameters'] if item['name'] == 'yes')['default'] is False


def normalize_work_profile(current):
    """#418 adds perfil: shows, generates, edits, approves or clears the work profile LLM translations send."""
    command = current['commands'].pop('perfil')
    assert [item['name'] for item in command['parameters']] == [
        'epub_path', 'generate_draft', 'edit_draft', 'approve_draft', 'clear', 'samples', 'style', 'style_note',
        'dry_run', 'max_cost', 'target', 'source', 'translator_name', 'model', 'url', 'timeout', 'network_policy',
        'help']
    assert all(item['default'] is False for item in command['parameters'] if item['is_flag'] and item['name'] != 'help')


def normalize_ai_additions(current):
    """The AI series' explicit additions: --max-cost (#380), --no-batch (#410), ai-review (#384) and its accept (#385),
    perfil (#418) and its style options with the root --style and --style-note (#419)."""
    for normalize in (normalize_cost_cap, normalize_chapter_batches, normalize_ai_review, normalize_ai_review_accept,
                      normalize_work_profile, normalize_translation_style):
        normalize(current)
