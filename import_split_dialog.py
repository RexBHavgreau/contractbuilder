"""Review a Word document cut into components, then save them with an assembly (T-064-D).

The rules live in ``import_split_review.SplitPlan`` (no Tkinter); this window
draws the plan and passes the user's changes to it. Nothing is saved until
**Save**, which creates every component and the assembly in one transaction.
The Word file is only read, never changed.
"""
from __future__ import annotations

import sqlite3
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from assembly_helpers import shell_file_sha256
from component_preview import configure_preview_tags, render_markdown_preview
import import_selection
from import_split_review import SplitPlan, default_assembly_name, heading_levels
from layout_file_dialog import confirm_layout_file
import shell_selection

TICKED = "☑"
UNTICKED = "☐"


def _plain_list(lines) -> str:
    return "\n".join("• " + line for line in lines)


class SplitImportDialog:
    """List the pieces of a Word import; adjust, name and save them as an assembly."""

    def __init__(self, parent, library, imported, path, on_saved=None):
        self.library = library
        self.path = Path(path)
        self.on_saved = on_saved
        self.plan = SplitPlan(imported, find_identical=library.find_identical_component)
        self.layout_path = self.path
        self._loading = False

        self.window = tk.Toplevel(parent)
        self.window.title("Split into components and an assembly")
        self.window.geometry("1180x760")
        self.window.minsize(900, 600)
        self.window.lift()
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(1, weight=1)

        ttk.Label(
            self.window, padding=(12, 12, 12, 6), justify="left", wraplength=1100,
            text=(
                f"“{self.path.name}” is cut into pieces at its headings. Each ticked piece "
                "becomes a component, and an assembly puts them back in order. Change the "
                "cuts, names and order below, then choose Save. Your Word file is never changed."
            ),
        ).grid(row=0, column=0, sticky="ew")

        body = ttk.Panedwindow(self.window, orient="horizontal")
        body.grid(row=1, column=0, sticky="nsew", padx=12)
        body.add(self._build_list(body), weight=3)
        body.add(self._build_detail(body), weight=2)
        self._build_footer()

        self.window.bind("<Escape>", lambda _e: self.window.destroy())
        self._redraw(select=0)
        self.window.grab_set()

    # -- building -------------------------------------------------------------------

    def _build_list(self, parent):
        frame = ttk.Frame(parent)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        cut_row = ttk.Frame(frame)
        cut_row.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        ttk.Label(cut_row, text="Start a new piece at each").pack(side="left")
        levels = sorted(set(heading_levels(self.plan.blocks)) | {1, 2, 3})
        self.level_variable = tk.StringVar(
            master=self.window, value=f"Heading {self.plan.heading_level}"
        )
        self.level_box = ttk.Combobox(
            cut_row, textvariable=self.level_variable, state="readonly", width=12,
            values=[f"Heading {level}" for level in levels],
        )
        self.level_box.pack(side="left", padx=(6, 0))
        self.level_box.bind("<<ComboboxSelected>>", self._change_level)

        self.tree = ttk.Treeview(
            frame, columns=("tick", "name", "text", "notes"), show="headings",
            selectmode="browse",
        )
        for column, title, width, stretch in (
            ("tick", "Use", 44, False), ("name", "Name", 220, True),
            ("text", "Starts with", 300, True), ("notes", "Notes", 150, False),
        ):
            self.tree.heading(column, text=title)
            self.tree.column(
                column, width=width, stretch=stretch,
                anchor="center" if column == "tick" else "w",
            )
        self.tree.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", self._show_selected)
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<space>", lambda _e: self.toggle_selected() or "break")

        buttons = ttk.Frame(frame)
        buttons.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.up_button = ttk.Button(buttons, text="Move up", command=lambda: self.move(-1))
        self.down_button = ttk.Button(buttons, text="Move down", command=lambda: self.move(1))
        self.merge_button = ttk.Button(
            buttons, text="Merge with next", command=self.merge_with_next
        )
        self.split_button = ttk.Button(buttons, text="Split this piece…", command=self.open_split)
        self.leave_out_button = ttk.Button(
            buttons, text="Leave out", command=self.toggle_selected
        )
        for button in (self.up_button, self.down_button, self.merge_button,
                       self.split_button, self.leave_out_button):
            button.pack(side="left", padx=(0, 5))
        return frame

    def _build_detail(self, parent):
        frame = ttk.Frame(parent, padding=(10, 0, 0, 0))
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(2, weight=1)

        ttk.Label(frame, text="Name").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.name_variable = tk.StringVar(master=self.window)
        self.name_entry = ttk.Entry(frame, textvariable=self.name_variable)
        self.name_entry.grid(row=0, column=1, sticky="ew")
        self.name_variable.trace_add("write", lambda *_a: self._rename())

        self.reuse_variable = tk.BooleanVar(master=self.window, value=False)
        self.reuse_check = ttk.Checkbutton(
            frame, variable=self.reuse_variable, command=self._toggle_reuse, text=""
        )
        self.reuse_check.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 4))

        self.preview = tk.Text(
            frame, wrap="word", height=12, state="disabled", relief="solid", borderwidth=1,
            padx=7, pady=6, font="TkDefaultFont", cursor="arrow",
        )
        self.preview.grid(row=2, column=0, columnspan=2, sticky="nsew")
        configure_preview_tags(self.preview)

        self.piece_notes = tk.Text(
            frame, height=5, wrap="word", state="disabled", relief="solid", borderwidth=1,
            padx=7, pady=4, font="TkDefaultFont",
        )
        self.piece_notes.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        return frame

    def _build_footer(self):
        footer = ttk.Frame(self.window, padding=12)
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(1, weight=1)

        ttk.Label(footer, text="Assembly name").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.assembly_variable = tk.StringVar(
            master=self.window, value=default_assembly_name(self.path)
        )
        ttk.Entry(footer, textvariable=self.assembly_variable).grid(
            row=0, column=1, columnspan=2, sticky="ew"
        )
        ttk.Label(footer, text="Page layout file").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(6, 0)
        )
        self.layout_label = ttk.Label(footer, text=str(self.layout_path))
        self.layout_label.grid(row=1, column=1, sticky="w", pady=(6, 0))
        ttk.Button(footer, text="Choose another…", command=self.choose_layout).grid(
            row=1, column=2, sticky="e", pady=(6, 0)
        )

        self.plan_notes = ttk.Label(
            footer, text="", foreground="#8a5a00", wraplength=1100, justify="left"
        )
        self.plan_notes.grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 0))

        buttons = ttk.Frame(footer)
        buttons.grid(row=3, column=0, columnspan=3, sticky="e", pady=(8, 0))
        ttk.Button(buttons, text="Cancel", command=self.window.destroy).pack(side="right")
        self.save_button = ttk.Button(buttons, text="Save", command=self.save)
        self.save_button.pack(side="right", padx=(0, 8))

    # -- drawing ------------------------------------------------------------------

    def _selected(self):
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def _row_notes(self, index) -> str:
        if self.plan.reuses_existing(index):
            return "uses existing"
        count = len(self.plan.piece(index).warnings)
        return f"⚠ {count}" if count else ""

    def _redraw(self, select=None):
        if select is None:
            select = self._selected()
        self.tree.delete(*self.tree.get_children())
        for index in range(len(self.plan)):
            blocks = self.plan.piece(index).blocks
            first = import_selection.block_preview(blocks[0]) if blocks else ""
            self.tree.insert(
                "", "end", iid=str(index),
                values=(
                    TICKED if self.plan.included(index) else UNTICKED,
                    self.plan.name(index), first, self._row_notes(index),
                ),
            )
        if len(self.plan):
            index = max(0, min(len(self.plan) - 1, select or 0))
            self.tree.selection_set(str(index))
            self.tree.focus(str(index))
            self.tree.see(str(index))
        self._show_selected()
        self._show_plan_notes()

    def _show_selected(self, _event=None):
        index = self._selected()
        if index is None:
            return
        piece = self.plan.piece(index)
        self._loading = True
        try:
            self.name_variable.set(self.plan.name(index))
        finally:
            self._loading = False
        match = self.plan.identical_match(index)
        if match:
            self.reuse_variable.set(self.plan.reuses_existing(index))
            self.reuse_check.configure(
                text=f"Use the existing component “{match['name']}” instead of a copy"
            )
            self.reuse_check.grid()
        else:
            self.reuse_check.grid_remove()
        self.name_entry.configure(
            state="disabled" if self.plan.reuses_existing(index) else "normal"
        )
        self.leave_out_button.configure(
            text="Leave out" if self.plan.included(index) else "Include"
        )
        self.up_button.configure(state="normal" if index > 0 else "disabled")
        self.down_button.configure(state="normal" if index < len(self.plan) - 1 else "disabled")
        self.merge_button.configure(
            state="normal" if self.plan.can_merge_with_next(index) else "disabled"
        )
        self.split_button.configure(state="normal" if len(piece.blocks) > 1 else "disabled")

        try:
            segments = render_markdown_preview(piece.markdown, piece.paragraph_styles)
        except (TypeError, ValueError) as exc:
            segments = [(f"Preview unavailable: {exc}", ("source_text",))]
        self._fill(self.preview, segments or [("This piece is empty.", ("source_text",))])

        lines = [f"{w.location}: {w.message}" for w in piece.warnings]
        self._fill(
            self.piece_notes,
            [(_plain_list(lines) if lines else "Nothing to note for this piece.", ())],
        )

    @staticmethod
    def _fill(widget, segments):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        for text, tags in segments:
            widget.insert("end", text, tags)
        widget.configure(state="disabled")

    def _existing_names(self):
        try:
            return [c["name"] for c in self.library.list_components(include_archived=True)]
        except (OSError, sqlite3.Error):
            return []

    def _show_plan_notes(self):
        problems, notes = self.plan.notes(self._existing_names())
        lines = list(problems) + list(notes)
        lines.extend(f"{w.location}: {w.message}" for w in self.plan.document_warnings)
        self.plan_notes.configure(text=_plain_list(lines))
        self.save_button.configure(state="disabled" if problems else "normal")

    # -- changes ------------------------------------------------------------------

    def _rename(self):
        index = self._selected()
        if self._loading or index is None:
            return
        self.plan.rename(index, self.name_variable.get())
        self.tree.set(str(index), "name", self.plan.name(index))
        self._show_plan_notes()

    def _toggle_reuse(self):
        index = self._selected()
        if index is not None:
            self.plan.set_reuse_existing(index, self.reuse_variable.get())
            self._redraw(index)

    def _click(self, event):
        if self.tree.identify_region(event.x, event.y) != "cell":
            return None
        row = self.tree.identify_row(event.y)
        if row and self.tree.identify_column(event.x) == "#1":
            self.tree.selection_set(row)
            self.toggle_selected()
            return "break"
        return None

    def toggle_selected(self):
        index = self._selected()
        if index is not None:
            self.plan.set_included(index, not self.plan.included(index))
            self._redraw(index)

    def move(self, step):
        index = self._selected()
        if index is not None:
            self._redraw(self.plan.move(index, step))

    def merge_with_next(self):
        index = self._selected()
        if index is None:
            return
        try:
            self.plan.merge_with_next(index)
        except ValueError as exc:
            messagebox.showinfo("Cannot merge these pieces", str(exc), parent=self.window)
            return
        self._redraw(index)

    def split_at(self, index, block_offset):
        self.plan.split_here(index, block_offset)
        self._redraw(index)

    def open_split(self):
        index = self._selected()
        if index is None or len(self.plan.piece(index).blocks) < 2:
            return
        SplitPointDialog(self.window, self.plan.piece(index),
                         lambda offset: self.split_at(index, offset))

    def _change_level(self, _event=None):
        level = int(self.level_variable.get().split()[-1])
        self.plan.set_heading_level(level)
        self._redraw(0)

    def choose_layout(self):
        selected = filedialog.askopenfilename(
            parent=self.window,
            title="Choose a page layout file (a Word document)",
            filetypes=[("Word documents and templates", "*.docx *.dotx"), ("All files", "*.*")],
        )
        if selected:
            self.layout_path = Path(selected)
            self.layout_label.configure(text=str(self.layout_path))

    # -- saving -------------------------------------------------------------------

    def _usable_layout(self):
        """Check the page layout file as the assembly builder does; None to stop."""
        try:
            check = shell_selection.choose_shell(self.layout_path, remember=False)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not use this page layout file", str(exc), parent=self.window)
            return None
        if not check.usable:
            messagebox.showerror(
                "This page layout file cannot be used",
                "\n".join(check.lines) + "\n\nChoose another page layout file.",
                parent=self.window,
            )
            return None
        if check.needs_review and not confirm_layout_file(self.window, check.lines):
            return None
        return shell_file_sha256(self.layout_path)

    def save(self):
        problems, _notes = self.plan.notes(self._existing_names())
        if problems:
            messagebox.showerror("Not saved yet", _plain_list(problems), parent=self.window)
            return None
        digest = self._usable_layout()
        if digest is None:
            return None
        pieces = self.plan.save_pieces()
        try:
            result = self.library.create_components_and_assembly(
                self.assembly_variable.get(), str(self.layout_path), digest, pieces,
                note=f"Imported from {self.path.name}",
            )
        except (ValueError, TypeError, OSError, sqlite3.Error) as exc:
            messagebox.showerror(
                "Nothing was saved",
                f"{exc}\n\nNo components or assembly were created. Fix this and try again.",
                parent=self.window,
            )
            return None
        created = len(result["created_component_ids"])
        reused = len(result["reused_version_ids"])
        summary = (
            f"Saved the assembly “{result['revision']['assembly_name']}” with "
            f"{created} new component{'s' if created != 1 else ''}"
            + (f" and {reused} you already had" if reused else "")
            + f". It opens in Build an assembly now. {self.path.name} was not changed."
        )
        self.window.destroy()
        if self.on_saved is not None:
            self.on_saved(result, summary)
        return result


class SplitPointDialog:
    """Pick the block where a new piece should start."""

    def __init__(self, parent, piece, on_split):
        self.on_split = on_split
        self.window = tk.Toplevel(parent)
        self.window.title("Split this piece")
        self.window.transient(parent)
        self.window.geometry("640x380")
        frame = ttk.Frame(self.window, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(
            frame, wraplength=600, justify="left",
            text="Choose where the new piece starts. Everything from that part on moves to it.",
        ).pack(anchor="w", pady=(0, 6))
        self.list = tk.Listbox(frame, activestyle="dotbox", exportselection=False)
        self.list.pack(fill="both", expand=True)
        for block in piece.blocks:
            self.list.insert(
                "end",
                f"{import_selection.block_label(block)}: {import_selection.block_preview(block, 80)}",
            )
        if piece.blocks:
            self.list.selection_set(min(1, len(piece.blocks) - 1))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Cancel", command=self.window.destroy).pack(side="right")
        ttk.Button(buttons, text="Start a new piece here", command=self.split).pack(
            side="right", padx=(0, 8)
        )
        self.list.bind("<Double-1>", lambda _e: self.split())
        self.window.grab_set()

    def split(self):
        chosen = self.list.curselection()
        if not chosen or chosen[0] == 0:
            messagebox.showinfo(
                "Choose a later part",
                "The first part already starts this piece. Choose a part below it.",
                parent=self.window,
            )
            return
        self.window.destroy()
        self.on_split(int(chosen[0]))


def open_split_import(editor, path):
    """From the Components window: read the file, show the split review, and open
    the saved assembly afterwards. Returns the review window, or None."""
    from docx_to_markdown import DocxImportError, import_docx

    try:
        imported = import_docx(path)
    except (DocxImportError, OSError) as exc:
        messagebox.showerror(
            "Could not import Word file",
            f"{exc}\n\nChoose an unencrypted .docx file and try again.",
            parent=editor.window,
        )
        return None
    if not imported.blocks:
        messagebox.showinfo(
            "Nothing to split",
            "The Word file did not contain any importable body wording.",
            parent=editor.window,
        )
        return None

    def saved(result, summary):
        editor.refresh_components()
        builder = None
        try:
            from assembly_builder import AssemblyBuilderWindow

            builder = AssemblyBuilderWindow(
                editor.window, editor.library, on_generate=getattr(editor, "on_generate", None)
            )
            builder._load_revision(result["revision"])
            editor.assembly_builder_window = builder
        except (ImportError, OSError, sqlite3.Error, tk.TclError, ValueError) as exc:
            summary += f"\n\nThe assembly could not be opened just now ({exc}); find it with Open saved…"
        messagebox.showinfo(
            "Assembly saved", summary,
            parent=builder.window if builder is not None else editor.window,
        )

    return SplitImportDialog(editor.window, editor.library, imported, path, on_saved=saved)
