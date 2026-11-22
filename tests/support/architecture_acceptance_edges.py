"""Reviewed dependencies of the human decisions on AI suggestions (#385): the decision rules, the package file they
are kept in, the provenance of each decision at apply time, and the CLI command and guided menu that use them."""
ACCEPTANCE_EDGES = {
    *(('ayvu.review.acceptance', f"ayvu.{name}") for name in (
        'content.protection', 'review.ai_review', 'review.exchange_model', 'review.exchange_parts')),
    *(('ayvu.review.local_progress', f"ayvu.{name}") for name in (
        'review.acceptance', 'review.application', 'review.exchange_codec', 'review.exchange_model',
        'review.local_files')),
    *(('ayvu.review.local_decisions', f"ayvu.{name}") for name in ('provenance.model', 'review.exchange_model')),
    ('ayvu.review.local_operations', 'ayvu.review.local_decisions'),
    ('ayvu.composition.builders.review', 'ayvu.review.local_progress'),
    *(('ayvu.interfaces.cli.commands.ai_review_accept', f"ayvu.{name}") for name in (
        'composition.cli', 'interfaces.cli.render', 'review.exchange_model')),
    *(('ayvu.interfaces.cli.guided.review', f"ayvu.{name}") for name in (
        'composition.cli', 'interfaces.cli.commands.ai_review', 'interfaces.cli.commands.review',
        'interfaces.cli.guided.preferences', 'interfaces.cli.options', 'interfaces.cli.render',
        'interfaces.cli.settings', 'preferences.model', 'review.exchange_model')),
    ('ayvu.interfaces.cli.guided.menu', 'ayvu.interfaces.cli.guided.review'),
    ('ayvu.interfaces.cli.app', 'ayvu.interfaces.cli.commands.ai_review_accept'),
}
