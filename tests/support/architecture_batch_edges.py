"""Reviewed dependencies of a chapter's LLM units sent in batches (#410)."""
BATCH_EDGES = {
    ('ayvu.translation.document', 'ayvu.translation.document_batches'),
    ('ayvu.composition.cli', 'ayvu.composition.builders.llm'),
    ('ayvu.translation.document_batches', 'ayvu.content.protection'),
    ('ayvu.translation.document_batches', 'ayvu.providers.service'),
    ('ayvu.translation.document_batches', 'ayvu.providers.ports'),
    ('ayvu.translation.document_batches', 'ayvu.translation.document_bindings'),
    ('ayvu.translation.document_batches', 'ayvu.translation.document_contracts'),
    ('ayvu.translation.document_batches', 'ayvu.translation.pipeline'),
}
