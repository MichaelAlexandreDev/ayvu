"""The guided main menu: first-use setup and the choice of what to do."""
from __future__ import annotations
from .translation import _run_guided_preview, _run_guided_translation
from .glossaries import _run_guided_glossaries
from .library import _run_guided_library
from .review import _run_guided_review
from .preferences import _prompt_path, _run_guided_settings, _save_config, _settings_with_folder_names
from .language import _prompt_target_language_code

from .. import settings

from pathlib import Path
from collections.abc import Callable
from dataclasses import dataclass
import typer
from rich.table import Table
from ..settings import _refuse_invalid_translator_models
from ....preferences import DEFAULT_BOOKS_DIR, AyvuConfig, FolderNames, config_from_preferences
from ..contracts import ConfigStore
from ....kernel import UserMode
from ....composition.cli import CliSurface

from ..render import console
from ..options import DEFAULT_TARGET_LANGUAGE


GUIDED_TRANSLATE_OPTION = "1"


GUIDED_PREVIEW_OPTION = "2"


GUIDED_LIBRARY_OPTION = "3"


GUIDED_SETTINGS_OPTION = "4"


GUIDED_GLOSSARY_OPTION = "5"


GUIDED_HELP_OPTION = "6"


GUIDED_REVIEW_OPTION = "7"


GUIDED_EXIT_OPTION = "0"


@dataclass(frozen=True)
class _GuidedAction:
    key: str
    label: str
    execute: Callable[[], None]


def _guided_main_actions(surface: CliSurface, ctx: typer.Context, config: AyvuConfig) -> tuple[_GuidedAction, ...]:
    bindings = {
        "translate": ("Translate a book", lambda: _run_guided_translation(config)),
        "preview": ("Generate preview", lambda: _run_guided_preview(config)),
        "library": ("Open library", lambda: _run_guided_library(config)),
        "settings": ("Settings", lambda: _run_guided_settings(config)),
        "glossaries": ("Glossaries", lambda: _run_guided_glossaries()),
        "review": ("Revisão", lambda: _run_guided_review(config, ctx)),
        "help": ("Show command help", lambda: console.print(ctx.get_help())),
        "exit": ("Exit", lambda: console.print("Canceled.")),
    }
    return tuple(_GuidedAction(key, *bindings[action]) for key, action in surface.menu_actions)


def _run_guided_main_flow(ctx: typer.Context, mode: UserMode, surface: CliSurface) -> bool:
    if mode == UserMode.DEVELOPER:
        return False

    config = _load_or_init_config()
    actions = _guided_main_actions(surface, ctx, config)
    _print_guided_main_menu(actions)
    choice = typer.prompt("Choose an option", default=GUIDED_PREVIEW_OPTION).strip()
    return _handle_guided_main_choice(choice, ctx, actions)


def _load_or_init_config(store: ConfigStore | None = None) -> AyvuConfig:
    store = store or settings.configuration_store()
    snapshot = store.get_preferences()
    _refuse_invalid_translator_models(snapshot)
    if snapshot.error:
        console.print(f"[yellow]Configuração inválida ignorada:[/yellow] {snapshot.error}")
        console.print("Usando configuração padrão. Ajuste o arquivo de configuração se quiser alterar o idioma.")
        return AyvuConfig.default()
    if not snapshot.exists:
        return _init_default_language_config(store)
    if snapshot.read_only:
        console.print("[yellow]Configuração em somente leitura: campos desconhecidos impedem a gravação.[/yellow]")
    return config_from_preferences(snapshot.preferences, snapshot.revision)


def _init_default_language_config(store: ConfigStore) -> AyvuConfig:
    console.print("[yellow]Primeiro uso do modo comum.[/yellow]")
    console.print("Escolha o idioma padrão de leitura/tradução. Você poderá alterá-lo depois em Settings.")
    language = _prompt_target_language_code(DEFAULT_TARGET_LANGUAGE)
    console.print(
        "Escolha a pasta base dos livros. "
        "O Ayvu usará essa pasta para biblioteca, previews, relatórios e traduções."
    )
    books_dir = _prompt_path("Books folder", Path(DEFAULT_BOOKS_DIR))
    folders = _choose_initial_folder_names(books_dir)
    config = AyvuConfig(
        default_target_language=language,
        books_dir=books_dir,
        folders=folders,
        _preferences_revision='missing',
    )
    config, persisted = _save_config(store, config)
    if persisted:
        console.print(f"[green]Idioma padrão salvo:[/green] {language}")
        console.print(f"[green]Pasta base salva:[/green] {books_dir}")
    return config


def _choose_initial_folder_names(books_dir: Path) -> FolderNames:
    config = AyvuConfig(books_dir=books_dir)
    console.print("O Ayvu usará estes nomes de pastas por padrão:")
    _print_feature_folder_paths(config)
    if typer.confirm("Manter estes nomes de pastas?", default=True):
        return config.folders

    updated = _settings_with_folder_names(config)
    _print_feature_folder_paths(updated)
    return updated.folders


def _print_feature_folder_paths(config: AyvuConfig) -> None:
    table = Table(title="Feature folders")
    table.add_column("Feature")
    table.add_column("Folder")
    table.add_row("Original books", str(config.original_dir))
    table.add_row("Translated books", str(config.translated_dir))
    table.add_row("Previews", str(config.preview_dir))
    table.add_row("Reports", str(config.reports_dir))
    table.add_row("Processing states", str(config.processing_dir))
    console.print(table)


def _print_guided_main_menu(actions: tuple[_GuidedAction, ...]) -> None:
    table = Table(title="Ayvu")
    table.add_column("Option")
    table.add_column("Action")
    for action in actions:
        table.add_row(action.key, action.label)
    console.print(table)


def _handle_guided_main_choice(choice: str, ctx: typer.Context, actions: tuple[_GuidedAction, ...]) -> bool:
    for action in actions:
        if choice == action.key:
            action.execute()
            return True

    console.print("[red]Unknown option.[/red]")
    console.print(ctx.get_help())
    return True
