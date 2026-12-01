"""Small widgets and helpers shared by the main window and the assembly field window."""
from __future__ import annotations

import pathlib
import sys
import tkinter as tk
from tkinter import ttk

import core


def resource_path(name: str) -> pathlib.Path:
    """Find a bundled resource both in source form and in a PyInstaller build."""
    base = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).resolve().parent))
    return base / name


class ScrollableFrame(ttk.Frame):
    """A compact, vertically scrollable container for a template's fields."""

    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas, padding=(4, 4, 14, 4))
        self.window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind(
            "<Configure>",
            lambda _event: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.bind(
            "<Configure>",
            lambda event: self.canvas.itemconfigure(self.window, width=event.width),
        )
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)
        self.inner.columnconfigure(1, weight=1)

    def _bind_wheel(self, _event=None):
        self.canvas.bind_all("<MouseWheel>", self._wheel)
        self.canvas.bind_all("<Button-4>", lambda _e: self.canvas.yview_scroll(-3, "units"))
        self.canvas.bind_all("<Button-5>", lambda _e: self.canvas.yview_scroll(3, "units"))

    def _unbind_wheel(self, _event=None):
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.unbind_all(sequence)

    def _wheel(self, event):
        if self.canvas.winfo_height() >= self.inner.winfo_height():
            return
        step = -event.delta if sys.platform == "darwin" else -int(event.delta / 120) * 3
        self.canvas.yview_scroll(step, "units")

    def clear(self):
        for child in self.inner.winfo_children():
            child.destroy()
        self.canvas.yview_moveto(0)


class FieldInput:
    """A basic form control corresponding to one unique placeholder."""

    def __init__(
        self, parent, field, row, on_fill_from_publisher=None, help_text="",
        starting_value_rule=None, on_recalculate=None,
    ):
        self.field = field
        self.variable = None
        self.text = None
        self.control = None
        self.is_list = "list" in getattr(field, "formats", ())
        self.starting_value_rule = starting_value_rule
        self.manually_edited = False
        self._setting = False
        self._on_value_changed = None
        base_rows = 2 if self.is_list else 1
        help_rows = 1 if help_text else 0
        rule_rows = 1 if self.starting_value_rule else 0
        self.rows_used = base_rows + help_rows + rule_rows
        self.help_label = None
        if help_text:
            # Guidance for the person filling in the form; never put in the document.
            self.help_label = ttk.Label(
                parent, text=help_text, foreground="#555555", wraplength=460, justify="left"
            )
            self.help_label.grid(
                row=row + base_rows,
                column=0 if field.kind == "yesno" else 1,
                columnspan=2 if field.kind == "yesno" else 1, sticky="w",
                padx=(22, 0) if field.kind == "yesno" else 0,
            )
        self.list_hint = None
        self.default_note = None
        self.default_note_label = None
        self.recalculate_button = None

        if field.kind == "yesno":
            self.variable = tk.BooleanVar(master=parent, value=False)
            self.control = ttk.Checkbutton(
                parent, text=field.name, variable=self.variable
            )
            self.control.grid(row=row, column=0, columnspan=2, sticky="w", pady=5)
            if on_fill_from_publisher is not None:
                ttk.Button(
                    parent, text="From publisher", command=on_fill_from_publisher
                ).grid(row=row, column=2, sticky="e", padx=(8, 0), pady=5)
            if self.starting_value_rule:
                self.default_note = tk.StringVar(master=parent, value="")
                self.default_note_label = ttk.Label(
                    parent, textvariable=self.default_note, foreground="#555555",
                    wraplength=460, justify="left",
                )
                self.default_note_label.grid(
                    row=row + base_rows + help_rows, column=0, columnspan=2,
                    sticky="w", padx=(22, 0), pady=(2, 0),
                )
                if on_recalculate is not None:
                    self.recalculate_button = ttk.Button(
                        parent, text="Recalculate", command=on_recalculate
                    )
                    self.recalculate_button.grid(
                        row=row, column=3, sticky="e", padx=(6, 0), pady=5
                    )
            self._attach_value_listener()
            return

        ttk.Label(parent, text=field.name).grid(
            row=row, column=0, sticky="nw", padx=(0, 16), pady=(8, 0)
        )

        if field.kind == "long":
            self.text = tk.Text(
                parent,
                height=4,
                wrap="word",
                undo=True,
                font="TkDefaultFont",
                relief="solid",
                borderwidth=1,
                highlightthickness=0,
            )
            self.text.grid(row=row, column=1, sticky="ew", pady=(5, 0))
            if self.is_list:
                self.list_hint = ttk.Label(
                    parent, text="One item per line", foreground="#555555"
                )
                self.list_hint.grid(row=row + 1, column=1, sticky="w", pady=(2, 0))
        else:
            self.variable = tk.StringVar(master=parent, value="")
            if field.kind == "choice":
                self.control = ttk.Combobox(
                    parent,
                    textvariable=self.variable,
                    values=[""] + field.choices,
                    state="readonly",
                )
            else:
                self.control = ttk.Entry(parent, textvariable=self.variable)
            self.control.grid(row=row, column=1, sticky="ew", pady=(5, 0))

        if on_fill_from_publisher is not None:
            ttk.Button(
                parent, text="From publisher", command=on_fill_from_publisher
            ).grid(row=row, column=2, sticky="e", padx=(8, 0), pady=(5, 0))

        if self.starting_value_rule:
            self.default_note = tk.StringVar(master=parent, value="")
            self.default_note_label = ttk.Label(
                parent, textvariable=self.default_note, foreground="#555555",
                wraplength=460, justify="left",
            )
            self.default_note_label.grid(
                row=row + base_rows + help_rows, column=1, sticky="w", pady=(2, 0)
            )
            if on_recalculate is not None:
                self.recalculate_button = ttk.Button(
                    parent, text="Recalculate", command=on_recalculate
                )
                self.recalculate_button.grid(
                    row=row, column=3, sticky="e", padx=(6, 0), pady=(5, 0)
                )

        self._attach_value_listener()

    def _attach_value_listener(self):
        if self.variable is not None:
            self.variable.trace_add("write", self._variable_changed)
        elif self.text is not None:
            self.text.bind("<<Modified>>", self._text_changed)
            self.text.edit_modified(False)

    def _notify_value_changed(self):
        if self._on_value_changed is not None:
            self._on_value_changed(self.field.name)

    def _variable_changed(self, *_args):
        if self._setting:
            return
        self.manually_edited = True
        self._notify_value_changed()

    def _text_changed(self, _event=None):
        if not self.text.edit_modified():
            return
        self.text.edit_modified(False)
        if self._setting:
            return
        self.manually_edited = True
        self._notify_value_changed()

    def set_on_value_changed(self, callback):
        """Connect source-field edits to the form's calculated defaults."""
        self._on_value_changed = callback

    def show_starting_note(self, note):
        if self.default_note is not None:
            self.default_note.set(str(note or ""))

    def get(self):
        if self.field.kind == "yesno":
            return bool(self.variable.get())
        if self.text is not None:
            return self.text.get("1.0", "end-1c")
        return self.variable.get()

    def set(self, value, *, manual=True, notify=True):
        """Set a profile value; by default it is treated as the user's choice."""
        self._setting = True
        try:
            if self.field.kind == "yesno":
                self.variable.set(core.as_bool(value))
            elif self.text is not None:
                self.text.delete("1.0", "end")
                self.text.insert("1.0", "" if value is None else str(value))
                self.text.edit_modified(False)
            else:
                self.variable.set("" if value is None else str(value))
        finally:
            self._setting = False
        if manual:
            self.manually_edited = True
        if notify:
            self._notify_value_changed()

    def set_calculated(self, value):
        """Update an automatic value without treating the update as a manual edit."""
        self.set(value, manual=False, notify=False)

    def clear(self):
        """Clear a field and reset its manual-override state."""
        self.set("", manual=False, notify=False)
