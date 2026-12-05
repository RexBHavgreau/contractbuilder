"""Whole-document import as components and an assembly (T-064-D): rules and saving.

All wording is invented.
"""
import pathlib
import sys

from docx import Document
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from assembly_helpers import shell_file_sha256  # noqa: E402
from docx_compose import ComponentText, compose_document  # noqa: E402
from docx_to_markdown import DocxBlock, DocxImport, import_docx  # noqa: E402
from import_split_review import (  # noqa: E402
    SplitPlan, default_assembly_name, default_heading_level, heading_levels,
)
from library import ComponentLibrary  # noqa: E402


def block(kind, markdown, *, level=None, style="", position=0):
    return DocxBlock(kind, markdown, style, level, position, (), ())


def sample_import():
    blocks = (
        block("paragraph", "Opening words.", position=0),
        block("heading", "# Fees", level=1, position=1),
        block("paragraph", "The fee is due monthly.", position=2),
        block("paragraph", "Late fees apply.", position=3),
        block("heading", "# Term", level=1, position=4),
        block("paragraph", "The term is one year.", position=5),
    )
    return DocxImport("\n\n".join(b.markdown for b in blocks), (), (), blocks)


def three_heading_docx(path):
    document = Document()
    document.add_heading("Services", level=1)
    document.add_paragraph("The studio will design an invented garden.")
    document.add_heading("Fees", level=1)
    document.add_paragraph("The client pays an invented fee each month.")
    document.add_paragraph("Second fee paragraph.")
    document.add_heading("Term", level=1)
    document.add_paragraph("This agreement lasts for one invented season.")
    document.save(path)
    return path


# -- the plan --------------------------------------------------------------------


def test_defaults_cut_at_heading_one_and_name_pieces_from_headings():
    plan = SplitPlan(sample_import())
    assert plan.heading_level == 1
    assert [plan.name(i) for i in range(len(plan))] == ["Opening words.", "Fees", "Term"]
    assert all(plan.included(i) for i in range(len(plan)))
    assert plan.included_markdown() == sample_import().markdown


def test_heading_two_is_the_default_when_there_is_no_heading_one():
    blocks = (block("heading", "## A", level=2), block("paragraph", "x"),
              block("heading", "## B", level=2))
    assert default_heading_level(blocks) == 2
    assert heading_levels(blocks) == [2]
    assert default_heading_level((block("paragraph", "x"),)) == 1


def test_default_assembly_name_comes_from_the_file_name():
    assert default_assembly_name("/some/where/Invented Lease.docx") == "Invented Lease"


def test_split_here_puts_the_new_piece_after_its_parent_and_keeps_names():
    plan = SplitPlan(sample_import())
    plan.rename(1, "Payment")
    plan.split_here(1, 2)        # "Late fees apply." starts its own piece
    assert len(plan) == 4
    assert plan.name(1) == "Payment"
    assert plan.piece(2).markdown == "Late fees apply."
    assert plan.included_markdown() == sample_import().markdown


def test_merge_with_next_joins_document_neighbours_only():
    plan = SplitPlan(sample_import())
    plan.merge_with_next(0)
    assert len(plan) == 2
    assert plan.piece(0).markdown.startswith("Opening words.\n\n# Fees")
    plan.move(1, -1)             # Term before the merged piece
    assert not plan.can_merge_with_next(0)
    with pytest.raises(ValueError, match="straight after it"):
        plan.merge_with_next(0)


def test_moving_changes_only_the_order_and_is_noted():
    plan = SplitPlan(sample_import())
    assert plan.move(2, -1) == 1
    assert [plan.name(i) for i in range(len(plan))] == ["Opening words.", "Term", "Fees"]
    problems, notes = plan.notes()
    assert not problems
    assert any("no longer in the Word document's order" in n for n in notes)
    assert plan.move(0, -1) == 0          # already first: stays put


def test_changing_the_heading_level_keeps_choices_for_surviving_pieces():
    plan = SplitPlan(sample_import())
    plan.rename(1, "Payment")
    plan.set_included(2, False)
    plan.set_heading_level(2)             # no Heading 2: one piece
    assert len(plan) == 1
    assert plan.name(0) == "Fees"         # one piece, named from its first heading
    plan.set_heading_level(1)
    assert len(plan) == 3
    assert plan.name(1) == "Fees"         # that piece was gone, so its name went too


def test_left_out_pieces_are_not_saved_and_one_must_stay():
    plan = SplitPlan(sample_import())
    plan.set_included(0, False)
    assert [item["name"] for item in plan.save_pieces()] == ["Fees", "Term"]
    for index in (1, 2):
        plan.set_included(index, False)
    problems, _ = plan.notes()
    assert problems == ["Tick at least one piece to include in the assembly."]


def test_empty_names_stop_saving_and_clashes_are_noted():
    plan = SplitPlan(sample_import())
    plan.rename(0, "   ")
    plan.rename(2, "Fees")
    problems, notes = plan.notes(existing_names=["fees"])
    assert problems == ["Piece 1 has no name. Type one in the Name box."]
    assert any("already the name of a component" in n for n in notes)
    assert any("Pieces 2 and 3 are both called" in n for n in notes)


def test_an_identical_component_is_reused_unless_the_user_keeps_a_new_one():
    found = {"version_id": 41, "name": "Standard term", "component_id": 9, "number": 3}
    plan = SplitPlan(
        sample_import(),
        find_identical=lambda md, styles: found if md.startswith("# Term") else None,
    )
    assert plan.reuses_existing(2)
    assert plan.save_pieces()[2]["use_version_id"] == 41
    _, notes = plan.notes()
    assert any("Standard term" in n for n in notes)
    plan.set_reuse_existing(2, False)
    assert "use_version_id" not in plan.save_pieces()[2]


# -- saving ----------------------------------------------------------------------


def test_three_headings_become_three_components_and_an_assembly_that_rebuilds_it(tmp_path):
    source = three_heading_docx(tmp_path / "Invented Agreement.docx")
    before = source.read_bytes()
    imported = import_docx(source)
    library = ComponentLibrary(tmp_path / "library.sqlite3")
    plan = SplitPlan(imported, find_identical=library.find_identical_component)
    assert [plan.name(i) for i in range(len(plan))] == ["Services", "Fees", "Term"]

    result = library.create_components_and_assembly(
        default_assembly_name(source), str(source), shell_file_sha256(source),
        plan.save_pieces(),
    )

    assert len(result["created_component_ids"]) == 3
    revision = result["revision"]
    assert revision["number"] == 1
    assert revision["assembly_name"] == "Invented Agreement"
    assert [c["markdown"] for c in revision["components"]] == [
        plan.piece(i).markdown for i in range(3)
    ]
    # Compose the assembly into the original file's layout and read it back.
    output = tmp_path / "rebuilt.docx"
    compose_document(
        source,
        [ComponentText(c["markdown"], tuple(c.get("paragraph_styles") or ()))
         for c in revision["components"]],
        output,
    )
    assert import_docx(output).markdown == imported.markdown
    assert source.read_bytes() == before

    # Importing the same file again offers the existing components instead.
    again = SplitPlan(import_docx(source), find_identical=library.find_identical_component)
    assert all(again.reuses_existing(i) for i in range(3))


def test_a_failure_part_way_leaves_nothing_behind(tmp_path):
    library = ComponentLibrary(tmp_path / "library.sqlite3")
    library.create_component("Existing", markdown="Kept wording.")
    pieces = [
        {"name": "First", "markdown": "One."},
        {"name": "Second", "markdown": "Two."},
        {"name": "Third", "use_version_id": 999},       # no such version
    ]
    with pytest.raises(ValueError, match="no longer exists"):
        library.create_components_and_assembly("Contract", "layout.docx", "a" * 64, pieces)
    assert [c["name"] for c in library.list_components()] == ["Existing"]
    assert library.list_assemblies() == []


def test_bad_input_is_refused_before_anything_is_written(tmp_path):
    library = ComponentLibrary(tmp_path / "library.sqlite3")
    with pytest.raises(ValueError, match="name for the assembly"):
        library.create_components_and_assembly(" ", "x.docx", "a" * 64, [{"name": "A"}])
    with pytest.raises(ValueError, match="no name"):
        library.create_components_and_assembly("C", "x.docx", "a" * 64, [{"name": ""}])
    with pytest.raises(ValueError, match="SHA-256"):
        library.create_components_and_assembly("C", "x.docx", "short", [{"name": "A"}])
    assert library.list_components() == [] and library.list_assemblies() == []


def test_find_identical_compares_the_latest_wording_and_styles(tmp_path):
    library = ComponentLibrary(tmp_path / "library.sqlite3")
    component_id = library.create_component("Notice", markdown="Old wording.")
    assert library.find_identical_component("Old wording.")["component_id"] == component_id
    library.save_component(component_id, "Notice", "New wording.")
    assert library.find_identical_component("Old wording.") is None
    assert library.find_identical_component("New wording.")["number"] == 2
    assert library.find_identical_component("New wording.", ["Title"]) is None
    library.archive_component(component_id)
    assert library.find_identical_component("New wording.") is None


def test_save_assembly_revision_behaves_as_before_after_the_refactor(tmp_path):
    library = ComponentLibrary(tmp_path / "library.sqlite3")
    component_id = library.create_component("Clause", markdown="Text.")
    version_id = library.list_component_versions(component_id)[0]["id"]
    assembly_id = library.create_assembly("Recipe")
    revision = library.save_assembly_revision(assembly_id, "shell.docx", "b" * 64, [version_id])
    assert revision["number"] == 1 and revision["components"][0]["markdown"] == "Text."
    library.archive_component(component_id)
    with pytest.raises(ValueError, match="Restore the archived component"):
        library.save_assembly_revision(assembly_id, "shell.docx", "b" * 64, [version_id])
    with pytest.raises(ValueError, match="Choose a Word document shell"):
        library.save_assembly_revision(assembly_id, "", "b" * 64, [version_id])


def test_the_user_guide_explains_the_split_import():
    guide = (pathlib.Path(__file__).resolve().parent.parent / "USER-GUIDE.txt").read_text(
        encoding="utf-8"
    )
    assert "Split into components and an assembly" in guide
    for words in ("Merge with next", "Split this piece", "uses existing", "nothing at all is saved"):
        assert words in guide
