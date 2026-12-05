"""The split review window under a virtual display (T-064-D). CI runs it with xvfb-run."""
import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

pytestmark = pytest.mark.skipif(
    os.name != "nt" and not os.environ.get("DISPLAY"),
    reason="Tk window tests need a display; CI runs window tests under xvfb-run.",
)


def make_document(path):
    from docx import Document

    document = Document()
    document.add_paragraph("An invented agreement between two invented parties.")
    document.add_heading("Services", level=1)
    document.add_paragraph("The studio will plant an invented hedge.")
    document.add_paragraph("It will also water it.")
    document.add_heading("Fees", level=1)
    document.add_paragraph("The client pays an invented fee.")
    document.save(path)
    return path


def test_split_review_window_saves_components_and_opens_the_assembly(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import messagebox

    import component_editor
    import import_split_dialog
    from library import ComponentLibrary

    shown = []
    for name in ("showinfo", "showerror"):
        monkeypatch.setattr(messagebox, name, lambda *a, n=name, **k: shown.append((n, a)))
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(import_split_dialog, "confirm_layout_file", lambda *a, **k: True)
    monkeypatch.setattr(import_split_dialog.shell_selection, "last_shell", lambda *a, **k: None,
                        raising=False)

    source = make_document(tmp_path / "Invented Hedge Agreement.docx")
    before = source.read_bytes()
    root = tk.Tk()
    try:
        library = ComponentLibrary(tmp_path / "library.sqlite3")
        editor = component_editor.ComponentEditorWindow(root, library)
        root.update()
        dialog = import_split_dialog.open_split_import(editor, source)
        root.update()
        plan = dialog.plan
        assert len(plan) == 3
        assert dialog.assembly_variable.get() == "Invented Hedge Agreement"
        assert dialog.layout_path == source
        assert dialog.tree.set("0", "tick") == import_split_dialog.TICKED

        # Rename the opening piece through the Name box.
        dialog.tree.selection_set("0")
        root.update()
        dialog.name_variable.set("Parties")
        assert plan.name(0) == "Parties"
        assert dialog.tree.set("0", "name") == "Parties"

        # Split "Services" before its second paragraph, then merge it back.
        dialog.tree.selection_set("1")
        root.update()
        dialog.split_at(1, 2)
        assert len(plan) == 4
        assert plan.piece(2).markdown.startswith("It will also water it")
        dialog.tree.selection_set("1")
        dialog.merge_with_next()
        assert len(plan) == 3

        # Move Fees above Services, then leave the opening piece out.
        dialog.tree.selection_set("2")
        dialog.move(-1)
        assert [plan.name(i) for i in range(3)] == ["Parties", "Fees", "Services"]
        dialog.tree.selection_set("0")
        dialog.toggle_selected()
        assert dialog.tree.set("0", "tick") == import_split_dialog.UNTICKED
        assert "no longer in the Word document's order" in dialog.plan_notes.cget("text")

        result = dialog.save()
        root.update()
        assert result is not None, shown
        names = sorted(c["name"] for c in library.list_components())
        assert names == ["Fees", "Services"]
        revision = result["revision"]
        assert [c["markdown"].splitlines()[0] for c in revision["components"]] == [
            "# Fees", "# Services",
        ]
        assert revision["shell_path"] == str(source)
        builder = editor.assembly_builder_window
        assert builder is not None and builder.window.winfo_exists()
        assert builder.assembly_name == "Invented Hedge Agreement"
        assert shown and shown[-1][0] == "showinfo"
        assert "2 new components" in shown[-1][1][1]
        assert source.read_bytes() == before
    finally:
        root.destroy()


def test_import_word_offers_the_split_choice(tmp_path, monkeypatch):
    import tkinter as tk
    from tkinter import filedialog

    import component_editor
    import import_choice_dialog
    import import_split_dialog
    from library import ComponentLibrary

    source = make_document(tmp_path / "Invented.docx")
    opened = []
    monkeypatch.setattr(filedialog, "askopenfilename", lambda *a, **k: str(source))
    offered = {}

    def ask(parent, name, split_available=False):
        offered["split"] = split_available
        return import_choice_dialog.SPLIT

    monkeypatch.setattr(import_choice_dialog, "ask_import_mode", ask)
    monkeypatch.setattr(import_split_dialog, "open_split_import",
                        lambda editor, path: opened.append(path))
    root = tk.Tk()
    try:
        editor = component_editor.ComponentEditorWindow(
            root, ComponentLibrary(tmp_path / "library.sqlite3")
        )
        editor.open_import_dialog()
        assert offered == {"split": True}
        assert opened == [str(source)]
    finally:
        root.destroy()
