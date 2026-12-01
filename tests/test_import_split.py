"""Pure rules for splitting imported Word documents into components (T-064-B)."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from docx_to_markdown import DocxBlock, DocxImportWarning  # noqa: E402
import import_split  # noqa: E402


def block(kind, markdown, *, level=None, style="", position=0, warnings=()):
    return DocxBlock(kind, markdown, style, level, position, (), tuple(warnings))


def sample_blocks():
    return (
        block("paragraph", "Introductory material.", style="Title", position=0),
        block("heading", "# First section", level=1, position=1),
        block("paragraph", "The first section's opening.", style="Normal", position=2),
        block("heading", "## A subsection", level=2, position=3),
        block("paragraph", "More detail.", style="Subtitle", position=4),
        block("heading", "# Second section", level=1, position=5),
        block("paragraph", "The second section.", position=6),
    )


def test_a_document_without_the_selected_heading_stays_one_piece():
    blocks = (
        block("paragraph", "A title.", style="Title"),
        block("paragraph", "The body."),
    )

    pieces = import_split.split_by_heading(blocks, heading_level=1)

    assert len(pieces) == 1
    assert pieces[0].name == "A title."
    assert pieces[0].markdown == "A title.\n\nThe body."
    assert pieces[0].paragraph_styles == ("Title",)
    assert import_split.joined_markdown(pieces) == "A title.\n\nThe body."


def test_an_empty_document_still_has_one_editable_piece():
    pieces = import_split.split_by_heading([])

    assert len(pieces) == 1
    assert pieces[0].name == "Untitled component"
    assert pieces[0].markdown == ""


def test_material_before_the_first_heading_becomes_its_own_piece():
    pieces = import_split.split_by_heading(sample_blocks(), 1)

    assert [piece.name for piece in pieces] == [
        "Introductory material.", "First section", "Second section"
    ]
    assert pieces[0].markdown == "Introductory material."
    assert pieces[1].markdown.startswith("# First section")
    assert pieces[2].markdown.startswith("# Second section")
    assert import_split.joined_markdown(pieces) == "\n\n".join(
        item.markdown for item in sample_blocks()
    )


def test_two_matching_headings_in_a_row_do_not_create_an_empty_piece():
    blocks = (
        block("heading", "# First", level=1),
        block("heading", "# Second", level=1),
        block("paragraph", "Body."),
    )

    pieces = import_split.split_by_heading(blocks, 1)

    assert [piece.name for piece in pieces] == ["First", "Second"]
    assert [len(piece.blocks) for piece in pieces] == [1, 2]
    assert import_split.joined_markdown(pieces) == "# First\n\n# Second\n\nBody."


def test_duplicate_heading_names_are_made_unique_case_insensitively():
    blocks = (
        block("heading", "# Terms", level=1),
        block("paragraph", "First."),
        block("heading", "# terms", level=1),
        block("paragraph", "Second."),
    )

    pieces = import_split.split_by_heading(blocks, 1)

    assert [piece.name for piece in pieces] == ["Terms", "terms (2)"]


def test_a_piece_uses_a_heading_even_when_ordinary_text_precedes_it():
    blocks = (
        block("paragraph", "Intro."),
        block("heading", "## Heading **with** emphasis", level=2),
        block("paragraph", "Body."),
    )

    pieces = import_split.split_by_heading(blocks, 1)

    assert pieces[0].name == "Intro."
    assert pieces[1].name == "Heading with emphasis"


def test_paragraph_styles_follow_their_own_piece():
    blocks = (
        block("heading", "# One", level=1),
        block("paragraph", "First body paragraph.", style="Title"),
        block("heading", "# Two", level=1),
        block("paragraph", "Second body paragraph.", style="Subtitle"),
    )

    pieces = import_split.split_by_heading(blocks, 1)

    assert pieces[0].paragraph_styles == ("Title",)
    assert pieces[1].paragraph_styles == ("Subtitle",)


def test_moving_a_cut_keeps_the_blocks_in_order_and_does_not_lose_text():
    blocks = sample_blocks()
    pieces = import_split.split_by_heading(blocks, 1)
    original = import_split.joined_markdown(pieces)

    moved = import_split.move_cut(pieces, 1, 4)

    assert [len(piece.blocks) for piece in moved] == [1, 3, 3]
    assert import_split.joined_markdown(moved) == original
    assert [piece.name for piece in moved] == [
        "Introductory material.", "First section", "Second section"
    ]


def test_a_cut_cannot_create_an_empty_piece_or_cross_a_neighbouring_cut():
    pieces = import_split.split_by_heading(sample_blocks(), 1)

    with pytest.raises(ValueError):
        import_split.move_cut(pieces, 1, 1)
    with pytest.raises(ValueError):
        import_split.move_cut(pieces, 1, 7)
    with pytest.raises(IndexError):
        import_split.move_cut(pieces, 9, 2)


def test_merging_neighbours_and_splitting_at_a_block_preserves_the_whole():
    blocks = sample_blocks()
    pieces = import_split.split_by_heading(blocks, 1)
    original = import_split.joined_markdown(pieces)

    merged = import_split.merge_with_next(pieces, 1)
    assert len(merged) == 2
    assert import_split.joined_markdown(merged) == original

    split_again = import_split.split_piece_at(merged, 1, 2)
    assert len(split_again) == 3
    assert import_split.joined_markdown(split_again) == original


def test_a_warning_stays_with_the_block_when_a_piece_is_moved_or_merged():
    warning = DocxImportWarning("An invented warning.", "paragraph 1")
    blocks = (
        block("heading", "# One", level=1),
        block("paragraph", "Body.", warnings=(warning,)),
        block("heading", "# Two", level=1),
    )
    pieces = import_split.split_by_heading(blocks, 1)

    assert pieces[0].warnings == (warning,)
    merged = import_split.merge_with_next(pieces, 0)
    assert merged[0].warnings == (warning,)


def test_cut_positions_must_fall_between_blocks():
    pieces = import_split.split_by_heading(sample_blocks(), 1)

    with pytest.raises(ValueError):
        import_split.split_piece_at(pieces, 1, 0)
    with pytest.raises(ValueError):
        import_split.split_piece_at(pieces, 1, len(pieces[1].blocks))
    with pytest.raises(IndexError):
        import_split.split_piece_at(pieces, 8, 1)
