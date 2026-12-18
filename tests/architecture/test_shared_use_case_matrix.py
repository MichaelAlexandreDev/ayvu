from __future__ import annotations

import json
import ast
import re
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.main import get_command

from ayvu.interfaces.cli.app import app

from tests.support.paths import PROJECT_ROOT as ROOT
from tests.architecture.cli_surface_support import (
    _subcommands, normalize_ai_additions, normalize_remote_egress, normalized_cli_contract,
)
MATRIX_PATH = ROOT / "docs" / "architecture" / "modules" / "interfaces-cli.md"
SURFACE_PATH = ROOT / "docs" / "architecture" / "cross-cutting" / "cli-surface.md"  # option boundary and snapshot
SNAPSHOT_PATTERN = re.compile(
    r"<!-- AYVU_CLI_SURFACE_SNAPSHOT_START -->\s*"
    r"```json\s*(?P<payload>.*?)\s*```\s*"
    r"<!-- AYVU_CLI_SURFACE_SNAPSHOT_END -->",
    re.DOTALL,
)
LOCAL_LINK_PATTERN = re.compile(r"\[[^]]+\]\((?P<target>[^)]+)\)")
MAPPING_PATTERN = re.compile(r"^AYVU-(?:UC|UI)-\d{3}$")
DECLARED_MAPPING_PATTERN = re.compile(
    r"^\|\s*`(?P<mapping>AYVU-(?:UC|UI)-\d{3})`\s*\|",
    re.MULTILINE,
)
OPTION_KINDS = {
    "adapter-configuration",
    "application-policy",
    "artifact-destination",
    "compatibility-routing",
    "domain-input",
    "presentation-confirmation",
    "presentation-only",
}
PUBLIC_LINK_TARGETS = {
    MATRIX_PATH,  # the two halves of the matrix link each other
    SURFACE_PATH,
    ROOT / "docs" / "architecture" / "cross-cutting" / "network-policy.md",
    ROOT / "README.md",
    ROOT / "docs" / "product-scope.md",
    ROOT / "docs" / "translation-workflow-migration-baseline.md",
    ROOT / "src" / "ayvu" / "knowledge" / "cache" / "repository.py",
    ROOT / "src" / "ayvu" / "knowledge" / "cache" / "admin.py",
    ROOT / "src" / "ayvu" / "knowledge" / "cache" / "admin_store.py",
    ROOT / "src" / "ayvu" / "interfaces/cli/app.py",
    ROOT / "src" / "ayvu" / "interfaces/cli/progress.py",
    ROOT / "src" / "ayvu" / "preferences" / "config_facade.py",
    ROOT / "src" / "ayvu" / "composition" / "builders" / "content.py",
    ROOT / "src" / "ayvu" / "formats" / "use_cases.py",
    ROOT / "src" / "ayvu" / "formats" / "epub" / "io.py",
    ROOT / "src" / "ayvu" / "formats" / "epub" / "adapter.py",
    ROOT / "src" / "ayvu" / "formats" / "service.py",
    ROOT / "src" / "ayvu" / "knowledge" / "glossary" / "rules.py",
    ROOT / "src" / "ayvu" / "knowledge" / "glossary" / "catalog.py",
    ROOT / "src" / "ayvu" / "knowledge" / "glossary" / "catalog_store.py",
    ROOT / "src" / "ayvu" / "composition" / "builders" / "glossary.py",
    ROOT / "src" / "ayvu" / "formats" / "epub" / "html_structure.py",
    ROOT / "src" / "ayvu" / "translation" / "document.py",
    ROOT / "src" / "ayvu" / "library" / "service.py",
    ROOT / "src" / "ayvu" / "library" / "adapters.py",
    ROOT / "src" / "ayvu" / "formats" / "markdown" / "writer.py",
    ROOT / "src" / "ayvu" / "translation/preflight.py",
    ROOT / "src" / "ayvu" / "recovery" / "checkpoint.py",
    ROOT / "src" / "ayvu" / "review/csv_export.py",
    ROOT / "src" / "ayvu" / "review/exchange.py",
    ROOT / "src" / "ayvu" / "review/csv_import.py",
    ROOT / "src" / "ayvu" / "review/application.py",
    ROOT / "src" / "ayvu" / "composition" / "builders" / "review.py",
    ROOT / "src" / "ayvu" / "knowledge" / "memory" / "fuzzy.py",
    ROOT / "src" / "ayvu" / "translation/project.py",
    ROOT / "src" / "ayvu" / "providers" / "libretranslate" / "client.py",
    ROOT / "src" / "ayvu" / "composition" / "builders" / "translate_project.py",
    ROOT / "src" / "ayvu" / "formats" / "epub" / "validation.py",
    ROOT / "tests" / "test_cache.py",
    ROOT / "tests" / "knowledge" / "cache" / "test_cache_admin.py",
    ROOT / "tests" / "knowledge" / "cache" / "test_cache_admin_transactions.py",
    ROOT / "tests" / "interfaces" / "cli" / "test_cache_admin_legacy_commands.py",
    ROOT / "tests" / "knowledge" / "cache" / "test_cache_admin_legacy_storage.py",
    ROOT / "tests" / "knowledge" / "cache" / "test_cache_admin_file_publication.py",
    ROOT / "tests/interfaces/cli/test_cli_content.py", ROOT / "tests/interfaces/cli/test_cli_translator.py",
    ROOT / "tests/interfaces/cli/test_cli_root_processing.py", ROOT / "tests/kernel/test_cli_output_plan.py",
    ROOT / "tests/interfaces/cli/test_cli_translate_review_export.py",
    ROOT / "tests" / "interfaces" / "cli" / "test_cli_progress.py",
    ROOT / "tests" / "preferences" / "test_config.py",
    ROOT / "tests" / "formats" / "use_cases" / "test_content_inspection.py",
    ROOT / "tests" / "formats" / "use_cases" / "test_content_export.py",
    ROOT / "tests" / "formats" / "markdown" / "test_markdown_writer_guards.py",
    ROOT / "tests" / "formats" / "markdown" / "test_markdown_writer_publication.py",
    ROOT / "tests" / "formats" / "markdown" / "test_markdown_writer_filesystem.py",
    ROOT / "tests" / "formats" / "use_cases" / "test_content_redaction.py",
    ROOT / "tests" / "knowledge" / "glossary" / "test_glossary.py",
    ROOT / "tests" / "library" / "test_library.py",
    ROOT / "tests" / "recovery" / "test_resume.py",
    ROOT / "tests" / "review" / "test_review_import.py",
    ROOT / "tests/review/test_review_exchange_codec.py", ROOT / "tests/review/test_review_exchange_mapping.py",
    ROOT / "tests/review/test_review_exchange_legacy.py", ROOT / "tests/review/test_review_exchange_epub_integration.py",
    ROOT / "tests" / "review" / "test_review_application_export_validate.py",
    ROOT / "tests" / "review" / "test_review_application_apply.py",
    ROOT / 'tests/interfaces/cli/test_cli_project_translation.py', ROOT / 'tests/interfaces/cli/test_cli_project_review_application.py',
    ROOT / 'tests/interfaces/cli/test_cli_project_review_status.py', ROOT / 'tests/interfaces/cli/test_cli_project_review_races.py',
    ROOT / 'tests/interfaces/cli/test_cli_project_review_reconciliation.py',
    ROOT / "tests" / "architecture" / "test_shared_use_case_matrix.py",
    ROOT / "tests" / "providers" / "libretranslate" / "test_translator_http.py",
    ROOT / "tests" / "providers" / "libretranslate" / "test_translator_rate_limit.py",
    ROOT / "tests" / "providers" / "libretranslate" / "test_translator_languages.py",
    ROOT / "tests" / "providers" / "libretranslate" / "test_translator_routes.py",
    ROOT / "tests/interfaces/cli/test_workflow_translation_resume.py", ROOT / "tests/interfaces/cli/test_workflow_route_review.py", ROOT / "tests/interfaces/cli/test_workflow_translation_reporting.py", ROOT / "tests/interfaces/cli/test_workflow_batch_preview.py",
}


def _load_matrix() -> tuple[str, dict[str, Any]]:
    text = MATRIX_PATH.read_text(encoding="utf-8")
    match = SNAPSHOT_PATTERN.search(SURFACE_PATH.read_text(encoding="utf-8"))
    assert match is not None, "CLI surface snapshot markers are missing"
    return text, json.loads(match.group("payload"))


def _long_options(command: Any) -> list[str]:
    result: list[str] = []
    for parameter in command.get_params(typer.Context(command)):
        opts = getattr(parameter, "opts", None)
        secondary_opts = getattr(parameter, "secondary_opts", None)
        if opts is None or secondary_opts is None:
            continue
        declared_options = (*opts, *secondary_opts)
        option_tokens = [
            option for option in declared_options if option.startswith("-")
        ]
        if not option_tokens:
            continue
        long_options = [
            option
            for option in option_tokens
            if option.startswith("--")
        ]
        assert long_options, (
            f"public option {command.name}.{parameter.name} has no canonical long form"
        )
        result.extend(long_options)
    return sorted(result)

def _discover_command(command: Any, universal_options: set[str]) -> dict[str, Any]:
    subcommands: dict[str, Any] = {}
    command_children = _subcommands(command)
    if command_children is not None:
        subcommands = {
            name: _discover_command(child, universal_options)
            for name, child in sorted(command_children.items())
        }
    return {
        "options": sorted(set(_long_options(command)) - universal_options),
        "subcommands": subcommands,
    }


def _discover_cli_surface(universal_options: set[str]) -> dict[str, Any]:
    root = get_command(app)
    root_commands = _subcommands(root)
    assert root_commands is not None, "root Typer command must expose subcommands"
    return {
        "root_options": sorted(set(_long_options(root)) - universal_options),
        "commands": {
            name: _discover_command(command, universal_options)
            for name, command in sorted(root_commands.items())
        },
    }


def _snapshot_surface(snapshot: dict[str, Any]) -> dict[str, Any]:
    def normalize(record: dict[str, Any]) -> dict[str, Any]:
        return {
            "options": sorted(record["options"]),
            "subcommands": {
                name: normalize(child)
                for name, child in sorted(record.get("subcommands", {}).items())
            },
        }

    return {
        "root_options": sorted(snapshot["root_options"]),
        "commands": {
            name: normalize(record)
            for name, record in sorted(snapshot["commands"].items())
        },
    }


def _iter_command_records(snapshot: dict[str, Any]):
    def walk(path: str, record: dict[str, Any]):
        yield path, record
        for name, child in sorted(record.get("subcommands", {}).items()):
            yield from walk(f"{path} {name}", child)

    for name, record in sorted(snapshot["commands"].items()):
        yield from walk(name, record)


def _section(text: str, heading: str, next_heading: str) -> str:
    return text.split(heading, 1)[1].split(next_heading, 1)[0]


def _declared_mappings(text: str) -> list[str]:
    definition_tables = "\n".join(
        (
            _section(text, "## Use cases", "## Proposed target ownership"),
            _section(text, "## Interface-only behavior", "## Option boundary"),
        )
    )
    return DECLARED_MAPPING_PATTERN.findall(definition_tables)


def _guided_mappings(text: str) -> list[str]:
    guided_table = _section(
        text,
        "## Guided workflow coverage",
        "## Extraction constraints and known gaps",
    )
    mappings: list[str] = []
    for line in guided_table.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if cells[0] == "Guided choice" or set(cells[0]) <= {"-", " "}:
            continue
        assert len(cells) == 2, f"invalid guided workflow row: {line}"
        match = re.fullmatch(r"`(?P<mapping>AYVU-(?:UC|UI)-\d{3})`", cells[1])
        assert match is not None, f"guided workflow has no valid mapping: {line}"
        mappings.append(match.group("mapping"))
    assert mappings, "guided workflow table has no mapped rows"
    return mappings


def test_committed_matrix_matches_effective_typer_surface() -> None:
    _, snapshot = _load_matrix()
    universal_options = set(snapshot["universal_options"])

    assert _snapshot_surface(snapshot) == _discover_cli_surface(universal_options)


def test_universal_options_exist_at_every_command_level() -> None:
    _, snapshot = _load_matrix()
    expected = set(snapshot["universal_options"])
    root = get_command(app)
    pending = [root]

    while pending:
        command = pending.pop()
        assert expected <= set(_long_options(command))
        command_children = _subcommands(command)
        if command_children is not None:
            pending.extend(command_children.values())


def test_every_command_and_option_has_a_stable_mapping() -> None:
    text, snapshot = _load_matrix()
    declared_mappings = _declared_mappings(text)
    declared_mapping_set = set(declared_mappings)

    assert len(declared_mappings) == len(declared_mapping_set), (
        "use-case and interface IDs must have exactly one definition"
    )
    assert set(_guided_mappings(text)) <= declared_mapping_set

    for option_group in ("universal_options", "root_options"):
        for option, contract in snapshot[option_group].items():
            assert contract["kind"] in OPTION_KINDS, (
                f"{option} has an invalid classification"
            )
            mappings = contract.get("mappings", [])
            assert mappings, f"{option} has no use-case or interface mapping"
            assert all(MAPPING_PATTERN.fullmatch(mapping) for mapping in mappings)
            assert set(mappings) <= declared_mapping_set

    for command_path, record in _iter_command_records(snapshot):
        mappings = record.get("use_cases", [])
        assert mappings, f"{command_path} has no use-case or interface mapping"
        assert all(MAPPING_PATTERN.fullmatch(mapping) for mapping in mappings)
        assert set(record["options"].values()) <= OPTION_KINDS
        assert set(mappings) <= declared_mapping_set
        for mapping, exclusions in record.get("option_exclusions", {}).items():
            assert mapping in mappings
            assert set(exclusions) <= set(record["options"])


@pytest.mark.parametrize("document", [MATRIX_PATH, SURFACE_PATH], ids=["matrix", "surface"])
def test_matrix_local_links_resolve_inside_repository(document: Path) -> None:
    text = document.read_text(encoding="utf-8")

    for match in LOCAL_LINK_PATTERN.finditer(text):
        raw_target = match.group("target")
        if raw_target.startswith(("https://", "http://")):
            continue
        assert "://" not in raw_target, f"unsupported link scheme: {raw_target}"
        assert not raw_target.startswith("#"), (
            f"internal link fragments are not validated: {raw_target}"
        )
        assert "#" not in raw_target, f"local link fragments are not validated: {raw_target}"
        resolved = (document.parent / raw_target).resolve()
        assert resolved.is_relative_to(ROOT), f"link escapes repository: {raw_target}"
        assert resolved in PUBLIC_LINK_TARGETS, f"local link is not allowlisted: {raw_target}"
        assert resolved.exists(), f"broken local link: {raw_target}"

def test_frozen_post_predecessor_cli_contract_with_explicit_159_and_162_additions():
    baseline = json.loads((ROOT / 'tests/fixtures/cli-post-predecessor.json').read_text())
    assert baseline['base_sha'] == '3edd2c2813c592418189670dbef1866c3026780e'
    current = normalized_cli_contract()
    _normalize_ai03_selection(current, baseline['contract'])
    normalize_remote_egress(current)
    normalize_ai_additions(current)
    commands = [current, *(current['commands'][name] for name in ('languages', 'test-translator', 'translate', 'resume'))]
    for command in commands:
        added = [parameter for parameter in command['parameters'] if parameter['name'] == 'network_policy']
        assert len(added) == 1
        assert added[0]['opts'] == ['--network-policy'] and added[0]['choices'] == ['none', 'loopback', 'remote']
        assert added[0]['default'] is None and added[0]['required'] is False
        command['parameters'].remove(added[0])
    # #376 adds the translator choice to the two discovery commands, and the model to the test.
    for name, removed in (('languages', ('translator_name',)), ('test-translator', ('translator_name', 'model'))):
        parameters = current['commands'][name]['parameters']
        added = [parameter for parameter in parameters if parameter['name'] in removed]
        assert [parameter['opts'] for parameter in added] == [['--translator'], ['--model']][:len(removed)]
        assert all(parameter['required'] is False for parameter in added)
        for parameter in added:
            parameters.remove(parameter)
    # #162 explicitly changes these policy selectors and their help; the historical fixture stays frozen.
    translate = current['commands']['translate']['parameters']
    for name, option, help_text in (
        ('tm_conservative_auto_apply', '--tm-conservative-auto-apply',
         'Rich/v2 only: allow approved fuzzy reuse at a threshold of at least 0.98, with exact structural evidence.'),
        ('tm_legacy_cache_compatibility', '--tm-legacy-cache-compatibility',
         'Rich/v2 only: opt into machine/unreviewed cache compatibility; v1 rows without stage metadata are excluded.'),
    ):
        added = [parameter for parameter in translate if parameter['name'] == name]
        assert added == [dict(name=name, kind='option', opts=[option], secondary_opts=[], required=False,
            default=False, nargs=1, multiple=False, envvar=None, type='boolean', choices=None, is_flag=True, help=help_text)]
        translate.remove(added[0])
    changed_help = {
        'performance_profile_name': 'Performance profile: low, standard, high, custom, or auto (synthetic local benchmark).',
        'translation_memory': 'Enable translation memory: approved repository in rich/v2; legacy cache fuzzy reuse without a model label. Off by default.',
        'tm_apply_threshold': 'Similarity threshold (0-1). Rich/v2 fuzzy auto-apply also requires --tm-conservative-auto-apply and at least 0.98.',
        'tm_suggest_threshold': 'Minimum similarity for a review suggestion (0-1). Rich/v2 fuzzy matches are suggestions by default.',
    }
    original_parameters = baseline['contract']['commands']['translate']['parameters']
    for name, help_text in changed_help.items():
        parameter = next(parameter for parameter in translate if parameter['name'] == name)
        assert parameter['help'] == help_text
        parameter['help'] = next(parameter['help'] for parameter in original_parameters if parameter['name'] == name)
    assert current == baseline['contract']


def test_matrix_covers_every_current_presentation_helper_and_compatibility_delegate():
    text, _ = _load_matrix()
    inventory = text.split('## CLI helper and facade inventory', 1)[1]
    declared = set(_declared_mappings(text))
    symbols = []
    for line in inventory.splitlines():
        if not line.startswith('| `AYVU-'):
            continue
        _, mappings, helpers, _ = line.split('|')
        assert set(re.findall(r'`([^`]+)`', mappings)) <= declared
        symbols.extend(re.findall(r'`([^`]+)`', helpers))
    # The presenter's helpers: app.py and the modules REF-14 splits out of it (contracts and progress are not here).
    cli = ROOT / 'src/ayvu/interfaces/cli'
    files = [cli / 'app.py', cli / 'render.py', cli / 'options.py', cli / 'settings.py', cli / 'report.py', cli / 'output.py', cli / 'plan.py', cli / 'translate_options.py', cli / 'automatic_performance.py', cli / 'run_messages.py', cli / 'run_support.py', cli / 'run.py', cli / 'batch.py', cli / 'preview.py', *sorted((cli / 'commands').glob('*.py')), *sorted((cli / 'guided').glob('*.py'))]
    actual = {node.name for path in files for node in ast.parse(path.read_text()).body if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    assert len(symbols) == len(set(symbols)), 'helper classified more than once'
    assert set(symbols) == actual, 'unmapped or stale presentation helper'


def test_installed_cli_entrypoint_still_targets_the_presenter():
    import tomllib
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text())
    assert project['project']['scripts']['ayvu'] == 'ayvu.interfaces.cli.app:app'


def _normalize_ai03_selection(current, baseline):
    """Assert #377's explicit additions while keeping the historical fixture frozen."""
    for command, names in [(current, ('translator_name', 'model', 'url')),
                           (current['commands']['translate'], ('model',))]:
        for name in names:
            parameter = next(item for item in command['parameters'] if item['name'] == name)
            assert parameter['opts'] == ['--translator' if name == 'translator_name' else '--' + name]
            assert parameter['default'] is None and not parameter['required']
            command['parameters'].remove(parameter)
    for name, help_text in {
        'translator_name': 'Translator backend: libretranslate, ollama, anthropic, openai.',  # #459
        'url': 'Translator base URL; defaults to localhost:5000 or Ollama localhost:11434.',
    }.items():
        parameter = next(item for item in current['commands']['translate']['parameters'] if item['name'] == name)
        assert parameter['default'] is None and parameter['help'] == help_text
        original = next(item for item in baseline['commands']['translate']['parameters'] if item['name'] == name)
        parameter.update(default=original['default'], help=original['help'])
