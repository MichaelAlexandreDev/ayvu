"""Reviewed dependencies of the LLM review (#384): role E's prompt and reviewer in the LLM core, the review
package's rules, cache and local job, their composition and the ai-review command."""
AI_REVIEW_EDGES = {
    *(('ayvu.composition.builders.ai_review', f"ayvu.{name}") for name in (
        'composition.builders.llm', 'composition.builders.ollama', 'composition.builders.remote',
        'composition.builders.remote_consent', 'composition.builders.review',
        'composition.builders.translate_project', 'composition.builders.usage', 'knowledge.cache.repository',
        'knowledge.cache.schema', 'knowledge.cache.scope', 'preferences.model', 'projects.schema',
        'providers.capabilities', 'providers.llm.review', 'providers.llm.review_prompt', 'providers.prices',
        'review.ai_review', 'review.ai_review_cache', 'review.ai_review_model', 'review.csv_import',
        'review.exchange_codec', 'review.exchange_files', 'review.exchange_model', 'review.local_ai_review',
        'review.local_files', 'translation.errors', 'translation.usage')),
    *(('ayvu.composition.cli', f"ayvu.{name}") for name in (
        'composition.builders.ai_review',)),
    *(('ayvu.interfaces.cli.ai_review_report', f"ayvu.{name}") for name in (
        'interfaces.cli.usage_report',)),
    *(('ayvu.interfaces.cli.app', f"ayvu.{name}") for name in (
        'interfaces.cli.commands.ai_review',)),
    *(('ayvu.interfaces.cli.commands.ai_review', f"ayvu.{name}") for name in (
        'composition.cli', 'interfaces.cli.ai_review_report', 'interfaces.cli.options', 'interfaces.cli.render',
        'interfaces.cli.settings', 'network.policy', 'review.ai_review_model', 'translation.errors')),
    *(('ayvu.providers.llm.review', f"ayvu.{name}") for name in (
        'provenance.model', 'providers.llm.batching', 'providers.llm.calls', 'providers.llm.estimate',
        'providers.llm.failures', 'providers.llm.model', 'providers.llm.output', 'providers.llm.review_output',
        'providers.llm.review_prompt', 'providers.llm.settings', 'providers.ports')),
    *(('ayvu.providers.llm.review_output', f"ayvu.{name}") for name in (
        'providers.llm.output', 'providers.llm.review_prompt')),
    *(('ayvu.providers.llm.review_prompt', f"ayvu.{name}") for name in (
        'providers.llm.model', 'providers.llm.prompt')),
    *(('ayvu.review.ai_review', f"ayvu.{name}") for name in (
        'content.protection', 'knowledge.glossary.matching', 'providers.llm.model', 'providers.llm.review_output', 'review.ai_review_model',
        'review.exchange_model', 'review.exchange_parts')),
    *(('ayvu.review.ai_review_cache', f"ayvu.{name}") for name in (
        'knowledge.cache.entries', 'knowledge.cache.identity', 'knowledge.cache.identity_values',
        'knowledge.cache.scope', 'provenance.model', 'providers.llm.review', 'providers.llm.review_output',
        'providers.llm.review_prompt', 'providers.llm.settings', 'providers.ports', 'review.ai_review_model')),
    *(('ayvu.review.ai_review_model', f"ayvu.{name}") for name in (
        'providers.llm.model', 'providers.llm.review_output', 'review.exchange_model')),
    *(('ayvu.review.local_ai_review', f"ayvu.{name}") for name in (
        'formats.local', 'formats.service', 'jobs.model', 'projects.model', 'projects.schema', 'projects.store',
        'provenance.model', 'review.ai_review_model', 'review.exchange_codec', 'review.exchange_model',
        'review.local_files', 'review.local_packages')),
}
