"""Reviewed dependencies of the work profile (#418): its values, prompt and profiler in the LLM core, its store in
projects, its composition, the perfil command and the guided offer."""
WORK_PROFILE_EDGES = {
    *(('ayvu.providers.llm.work_profile', f"ayvu.{name}") for name in ('providers.llm.model',)),
    *((f"ayvu.providers.llm.{name}", "ayvu.providers.llm.work_profile") for name in ('batching', 'prompt', 'settings')),
    *(('ayvu.providers.llm.profile_prompt', f"ayvu.{name}") for name in (
        'providers.llm.model', 'providers.llm.output', 'providers.llm.work_profile')),
    *(('ayvu.providers.llm.profiler', f"ayvu.{name}") for name in (
        'providers.llm.calls', 'providers.llm.estimate', 'providers.llm.failures', 'providers.llm.model',
        'providers.llm.output', 'providers.llm.profile_prompt', 'providers.llm.settings', 'providers.llm.work_profile',
        'providers.ports')),
    *(('ayvu.projects.work_profile_store', f"ayvu.{name}") for name in (
        'projects.book_files', 'projects.model', 'providers.llm.work_profile')),
    *(('ayvu.projects.book_files', f"ayvu.{name}") for name in ('projects.model', 'projects.store')),
    *(('ayvu.composition.builders.work_profile', f"ayvu.{name}") for name in (
        'composition.builders.content', 'composition.builders.llm', 'projects.model', 'projects.store',
        'projects.work_profile_store', 'providers.llm.profile_prompt', 'providers.llm.profiler',
        'providers.llm.settings', 'providers.llm.work_profile', 'translation.errors')),
    *(('ayvu.composition.builders.work_profile_generation', f"ayvu.{name}") for name in (
        'composition.builders.book_model', 'composition.builders.rich_provider', 'composition.builders.usage',
        'composition.builders.work_profile', 'projects.work_profile_store', 'providers.llm.profiler',
        'providers.ports', 'providers.prices', 'translation.errors', 'translation.usage')),
    *(('ayvu.composition.builders.book_model', f"ayvu.{name}") for name in (
        'composition.builders.ollama', 'composition.builders.project_resolution', 'composition.builders.remote',
        'composition.builders.remote_consent', 'composition.builders.usage', 'kernel.values', 'translation.errors',
        'translation.usage')),
    ('ayvu.composition.builders.rich_provider', 'ayvu.composition.builders.work_profile'),
    *(('ayvu.composition.builders.usage', f"ayvu.{name}") for name in (
        'composition.builders.work_profile', 'providers.llm.work_profile')),
    *(('ayvu.composition.cli', f"ayvu.composition.builders.{name}") for name in (
        'project_resolution', 'work_profile_generation', 'translation_preparation')),
    *(('ayvu.composition.builders.translation_preparation', f"ayvu.{name}") for name in (
        'composition.builders.rich_provider', 'composition.builders.translate_transient')),
    *(('ayvu.composition.builders.project_resolution', f"ayvu.{name}") for name in ('projects.service', 'projects.store')),
    ('ayvu.interfaces.cli.app', 'ayvu.interfaces.cli.commands.work_profile'),
    ('ayvu.interfaces.cli.guided.translation', 'ayvu.interfaces.cli.guided.work_profile'),
    *(('ayvu.interfaces.cli.commands.work_profile', f"ayvu.{name}") for name in (
        'composition.cli', 'interfaces.cli.options', 'interfaces.cli.render', 'interfaces.cli.settings',
        'interfaces.cli.translate_options', 'interfaces.cli.work_profile_view', 'network.policy', 'projects.model',
        'translation.errors')),
    *(('ayvu.interfaces.cli.guided.work_profile', f"ayvu.{name}") for name in (
        'composition.cli', 'interfaces.cli.commands.work_profile', 'interfaces.cli.render', 'interfaces.cli.settings',
        'interfaces.cli.work_profile_view', 'projects.model', 'translation.errors')),
    *(('ayvu.interfaces.cli.work_profile_view', f"ayvu.{name}") for name in (
        'interfaces.cli.options', 'interfaces.cli.render', 'interfaces.cli.usage_report')),
}
