"""Reviewed dependencies of the translation style (#419): its texts, prompt v3, passages and sampler in the LLM core,
its store in projects, its composition, the perfil options, the root --style options and the guided screen."""
STYLE_EDGES = {
    ('ayvu.providers.llm.style', 'ayvu.providers.llm.model'),
    *((f"ayvu.providers.llm.{name}", "ayvu.providers.llm.style") for name in ('prompt', 'settings', 'style_sampler')),
    *(('ayvu.providers.llm.style_sampler', f"ayvu.{name}") for name in (
        'kernel.failures', 'providers.llm.calls', 'providers.llm.estimate', 'providers.llm.failures',
        'providers.llm.model', 'providers.llm.output', 'providers.llm.prompt', 'providers.llm.review',
        'providers.llm.review_output', 'providers.llm.review_prompt', 'providers.llm.settings', 'providers.ports')),
    *(('ayvu.projects.translation_style_store', f"ayvu.{name}") for name in (
        'projects.book_files', 'projects.model', 'providers.llm.model', 'providers.llm.style')),
    *(('ayvu.composition.builders.translation_style', f"ayvu.{name}") for name in (
        'composition.builders.llm', 'composition.builders.work_profile', 'projects.translation_style_store',
        'providers.llm.model', 'providers.llm.style', 'translation.errors')),
    *(('ayvu.composition.builders.style_samples', f"ayvu.{name}") for name in (
        'composition.builders.book_model', 'composition.builders.content', 'composition.builders.rich_provider',
        'composition.builders.translation_style', 'composition.builders.usage', 'composition.builders.work_profile',
        'providers.llm.review', 'providers.llm.style', 'providers.llm.style_passages', 'providers.llm.style_sampler',
        'providers.prices', 'translation.errors', 'translation.usage')),
    *((f"ayvu.composition.builders.{name}", "ayvu.composition.builders.translation_style") for name in (
        'rich_provider', 'usage')),
    ('ayvu.composition.builders.usage', 'ayvu.providers.llm.style'),
    ('ayvu.composition.cli', 'ayvu.composition.builders.style_samples'),
    *(('ayvu.interfaces.cli.options', f"ayvu.{name}") for name in ('providers.llm.model', 'providers.llm.style')),
    ('ayvu.interfaces.cli.commands.work_profile', 'ayvu.interfaces.cli.commands.translation_style'),
    ('ayvu.interfaces.cli.guided.translation', 'ayvu.interfaces.cli.guided.translation_style'),
    *(('ayvu.interfaces.cli.commands.translation_style', f"ayvu.{name}") for name in (
        'composition.cli', 'interfaces.cli.options', 'interfaces.cli.render', 'interfaces.cli.settings',
        'interfaces.cli.translate_options', 'interfaces.cli.translation_style_view', 'projects.model',
        'translation.errors')),
    *(('ayvu.interfaces.cli.guided.translation_style', f"ayvu.{name}") for name in (
        'composition.cli', 'interfaces.cli.commands.translation_style', 'interfaces.cli.render',
        'interfaces.cli.settings', 'interfaces.cli.translation_style_view', 'projects.model', 'translation.errors')),
    *(('ayvu.interfaces.cli.translation_style_view', f"ayvu.{name}") for name in (
        'interfaces.cli.options', 'interfaces.cli.render', 'interfaces.cli.usage_report')),
}
