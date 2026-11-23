"""The two passages a book's style samples are translated from (#419): narrative and dialogue, their length, and the
short-book fallback. Only visible text goes in; nothing is read or written."""
from __future__ import annotations

from ayvu.providers.llm import SAMPLE_WORDS, select_passages
from tests.support.style_fakes import DIALOGUE, NARRATIVE, book_documents


def words(count: int, word: str = "word") -> str:
    return " ".join([word] * count) + "."


def test_a_narrative_passage_and_a_dialogue_passage_of_at_least_100_words_are_chosen():
    chosen = select_passages(book_documents())
    assert not chosen.short and [passage.kind for passage in chosen.passages] == ["narrative", "dialogue"]
    narrative, dialogue = chosen.passages
    assert narrative.text == NARRATIVE and narrative.words >= SAMPLE_WORDS
    assert dialogue.words >= SAMPLE_WORDS and dialogue.text.startswith(DIALOGUE[0])
    assert "Chapter" not in narrative.text + dialogue.text  # a heading never starts a passage


def test_short_fragments_are_joined_within_one_document_until_the_threshold():
    paragraphs = tuple(words(30, "calm") for _ in range(5))
    chosen = select_passages((paragraphs, (*(f"“{words(20, 'yes')}”" for _ in range(6)),)))
    assert not chosen.short
    narrative, dialogue = chosen.passages
    assert narrative.text.count("\n") == 3 and narrative.words == 120  # four paragraphs reach 100 words
    assert dialogue.kind == "dialogue" and dialogue.words >= SAMPLE_WORDS


def test_a_passage_never_crosses_a_document_and_a_quote_makes_a_passage_not_narrative():
    quoted = (words(60) + ' He said "no" twice.', words(60))
    chosen = select_passages((quoted, (words(50, "a"),), (words(55, "b"),)))
    assert chosen.short and all(passage.kind == "longest" for passage in chosen.passages)
    assert all("\n" not in passage.text or passage.text.startswith("word") for passage in chosen.passages)


def test_a_short_book_falls_back_to_its_longest_passages_and_says_so():
    chosen = select_passages(((words(40, "one"),), (words(70, "two"),), (words(10, "three"),)))
    assert chosen.short and [passage.kind for passage in chosen.passages] == ["longest", "longest"]
    assert [passage.words for passage in chosen.passages] == [70, 40]


def test_a_book_with_narrative_but_no_dialogue_keeps_its_narrative_and_adds_its_longest_other_passage():
    chosen = select_passages(((NARRATIVE,), (words(30, "x"),)))
    assert chosen.short and [passage.kind for passage in chosen.passages] == ["narrative", "longest"]
    assert chosen.passages[0].text == NARRATIVE


def test_a_huge_paragraph_is_cut_after_a_sentence_and_a_book_without_text_gives_nothing():
    huge = " ".join(f"Sentence number {index} goes on for a while." for index in range(400))
    chosen = select_passages(((huge,),))
    assert len(chosen.passages) == 1 and len(chosen.passages[0].text) <= 1500
    assert chosen.passages[0].text.endswith("for a while.")
    assert select_passages(()).passages == () and select_passages(((" ", ""),)).short
