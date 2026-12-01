"""The field-entry window for a contract assembled from components."""
from __future__ import annotations

import pathlib
import sqlite3
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import core
import field_defaults
from publisher_panel import PublisherPanel
from publisher_profiles import field_help_for
from ui_widgets import FieldInput, ScrollableFrame


class AssemblyDocumentWindow:
    """Fill an assembled temporary DOCX without changing the template workflow."""

    def __init__(
        self, app, template, temporary_directory, shell_path,
        assembly_name="", composition_warnings=(), assembly_revision=None,
        on_edit_assembly=None, on_review_updates=None,
    ):
        self.app = app
        self.template = template
        self.temporary_directory = temporary_directory
        self.shell_path = pathlib.Path(shell_path)
        self.assembly_name = str(assembly_name or "").strip()
        self.composition_warnings = tuple(composition_warnings or ())
        self.assembly_revision = assembly_revision
        self.on_edit_assembly = on_edit_assembly
        self.on_review_updates = on_review_updates
        self.inputs = []
        self.publisher_profile_ids = {}

        self.window = tk.Toplevel(app.root)
        self.window.title("Fill assembly fields")
        self.window.geometry("820x690")
        self.window.minsize(620, 500)
        self.window.transient(app.root)
        self.window.protocol("WM_DELETE_WINDOW", self.close)

        outer = ttk.Frame(self.window, padding=16)
        outer.pack(fill="both", expand=True)
        ttk.Label(
            outer, text="Fill assembly fields", font=("TkDefaultFont", 15, "bold")
        ).pack(anchor="w")
        ttk.Label(
            outer,
            text=(
                f"{self.assembly_name or 'Unsaved assembly'} · "
                f"{len(template.field_list())} unique field(s) in {template.places} location(s)"
            ),
            wraplength=760,
        ).pack(anchor="w", pady=(3, 10))

        if self.assembly_revision is not None:
            assembly_actions = ttk.Frame(outer)
            assembly_actions.pack(fill="x", pady=(0, 8))
            if self.on_edit_assembly is not None:
                ttk.Button(
                    assembly_actions, text="Edit this assembly…",
                    command=self.on_edit_assembly,
                ).pack(side="left")
            if (
                self.assembly_revision.get("has_newer_wording")
                and self.on_review_updates is not None
            ):
                ttk.Button(
                    assembly_actions, text="Review updates…",
                    command=self.on_review_updates,
                ).pack(side="left", padx=(7, 0))

        self.publisher_panel = PublisherPanel(
            self.window, outer, self.app.publisher_store, self.app.publisher_store_error,
            lambda: self.inputs,
            lambda text, color: self.status.configure(text=text, foreground=color),
            self.app.manage_publisher_profiles,
            "No fields in this assembly match the saved publisher profile.",
        )

        ttk.Label(
            outer,
            text=(
                "One field is shown for each unique placeholder, even when it appears "
                "in several components or locations."
            ),
            foreground="#555555",
            wraplength=760,
        ).pack(anchor="w", pady=(0, 8))

        form = ttk.LabelFrame(outer, text="Fields to fill in", padding=8)
        form.pack(fill="both", expand=True)
        self.scroll = ScrollableFrame(form)
        self.scroll.pack(fill="both", expand=True)
        row = 0
        fields = template.field_list()
        self.publisher_panel.analyze([field.name for field in fields])
        help_map = self._field_help_map()
        starting_rules = self._field_starting_value_rules()
        for field in fields:
            control = FieldInput(
                self.scroll.inner, field, row,
                on_fill_from_publisher=self.publisher_panel.callback_for(field.name),
                help_text=field_help_for(help_map, field.name),
                starting_value_rule=starting_rules.get(
                    field_defaults.normalize_field_name(field.name)
                ),
                on_recalculate=lambda name=field.name: self._recalculate_starting_value(name),
            )
            control.set_on_value_changed(lambda _name: self._refresh_starting_values())
            self.inputs.append(control)
            row += control.rows_used
        self._refresh_starting_values()
        if not self.inputs:
            ttk.Label(
                self.scroll.inner,
                text="This assembly has no fields to fill. You can create the document as it is.",
                wraplength=690,
            ).grid(row=0, column=0, sticky="w", pady=12)

        notes = list(template.warnings)
        notes.extend(
            getattr(warning, "message", str(warning))
            for warning in self.composition_warnings
        )
        ttk.Label(
            outer,
            text=("Notes: " + " ".join(notes)) if notes else "",
            foreground="#8a5a00" if notes else "#555555",
            wraplength=760,
        ).pack(anchor="w", pady=(8, 0))

        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(12, 0))
        # The message has its own wrapping line, so a long one cannot push the
        # buttons out of the window.
        self.status = ttk.Label(footer, text="", foreground="#555555", justify="left", wraplength=700)
        self.status.pack(side="top", fill="x", anchor="w", pady=(0, 6))
        footer.bind(
            "<Configure>",
            lambda event: self.status.configure(wraplength=max(200, event.width - 20)),
        )
        buttons = ttk.Frame(footer)
        buttons.pack(side="top", fill="x")
        self.highlight_variable = tk.BooleanVar(master=self.window, value=False)
        ttk.Checkbutton(
            buttons, text="Highlight inserted text", variable=self.highlight_variable
        ).pack(side="left", padx=(5, 8))
        ttk.Button(buttons, text="Clear fields", command=self.clear_fields).pack(
            side="right", padx=(0, 7)
        )
        ttk.Button(buttons, text="Close", command=self.close).pack(side="right")
        ttk.Button(
            buttons, text="Create document…", command=self.create_document
        ).pack(side="right", padx=(0, 7))
        self._refresh_publisher_profiles()

    def _field_help_map(self):
        """Saved help text by field name (T-043-D); none if the database is unavailable."""
        store = self.app.publisher_store
        if store is None:
            return {}
        try:
            return store.field_help_map()
        except sqlite3.Error:
            return {}

    def _field_starting_value_rules(self):
        """Saved starting-value rules by normalized field name."""
        store = self.app.publisher_store
        if store is None:
            return {}
        try:
            return store.field_starting_value_rules()
        except (sqlite3.Error, ValueError):
            return {}

    def _refresh_starting_values(self):
        """Refresh every unedited calculated field after a source value changes."""
        if getattr(self, "_updating_starting_values", False) or not self.inputs:
            return
        self._updating_starting_values = True
        try:
            rules = self._field_starting_value_rules()
            # A user-edited source, including one deliberately cleared, must
            # take precedence over its saved rule for dependent fields too.
            manual_fields = {
                field_defaults.normalize_field_name(control.field.name)
                for control in self.inputs if control.manually_edited
            }
            if manual_fields:
                rules = {
                    name: rule for name, rule in rules.items()
                    if field_defaults.normalize_field_name(name) not in manual_fields
                }
            for _pass in range(len(self.inputs) + 1):
                changed = False
                values = self.collect_values()
                for control in self.inputs:
                    if not control.starting_value_rule:
                        continue
                    if control.manually_edited:
                        control.show_starting_note("")
                        continue
                    value, note = field_defaults.calculate_starting_value(
                        control.field.name, rules, values
                    )
                    control.show_starting_note(note)
                    desired = value if value is not None else ""
                    if str(control.get()) != desired:
                        control.set_calculated(desired)
                        values = self.collect_values()
                        changed = True
                if not changed:
                    break
        finally:
            self._updating_starting_values = False

    def _recalculate_starting_value(self, field_name):
        key = field_defaults.normalize_field_name(field_name)
        for control in self.inputs:
            if field_defaults.normalize_field_name(control.field.name) == key:
                control.manually_edited = False
                break
        self._refresh_starting_values()

    def _refresh_publisher_profiles(self):
        self.publisher_panel.refresh_profiles()

    def load_publisher_profile(self, field_name=None):
        """Fill the form from the chosen saved publisher (all fields, or one)."""
        resolution = self.publisher_panel.resolutions.get(field_name) if field_name else None
        self.publisher_panel.fill(resolution.party if resolution else None, field_name)

    def collect_values(self):
        return {control.field.name: control.get() for control in self.inputs}

    def clear_fields(self):
        for control in self.inputs:
            control.clear()
        self._refresh_starting_values()
        self.status.configure(text="All fields cleared.", foreground="#555555")

    def create_document(self):
        values = self.collect_values()
        problems = core.problems_with(self.template, values)
        if problems:
            messagebox.showerror(
                "Some entries need attention",
                "\n".join(f"• {name}: {reason}" for name, reason in problems),
                parent=self.window,
            )
            return
        try:
            document_bytes, report = core.render(
                self.template, values, highlight=self.highlight_variable.get()
            )
        except core.TemplateError as exc:
            messagebox.showerror(
                "Could not create the document", str(exc), parent=self.window
            )
            return
        if report.blanks:
            names = "\n".join("• " + name for name in report.blanks)
            if not messagebox.askyesno(
                "Some fields are empty",
                "These fields will be left as blank lines in the document:\n\n"
                + names + "\n\nCreate the document anyway?",
                parent=self.window,
            ):
                return

        suggested = core.suggested_name(self.template, values) + ".docx"
        if self.assembly_name:
            safe_name = "".join(
                character for character in self.assembly_name
                if character not in '<>:"/\\|?*'
            ).strip(" .")
            if safe_name:
                suggested = safe_name + ".docx"
        output = filedialog.asksaveasfilename(
            parent=self.window,
            title="Save the completed assembly",
            defaultextension=".docx",
            initialdir=str(self.shell_path.parent),
            initialfile=suggested,
            filetypes=[("Word document", "*.docx")],
        )
        if not output:
            return
        destination = pathlib.Path(output)
        try:
            if destination.resolve() == self.shell_path.resolve():
                messagebox.showerror(
                    "Choose a different file name",
                    "The completed document cannot overwrite its Word shell.",
                    parent=self.window,
                )
                return
            if destination.resolve() == self.template.path.resolve():
                messagebox.showerror(
                    "Choose a different file name",
                    "The completed document cannot overwrite the temporary assembly.",
                    parent=self.window,
                )
                return
            destination.write_bytes(document_bytes)
        except OSError as exc:
            messagebox.showerror(
                "Could not save the document", str(exc), parent=self.window
            )
            return
        self.status.configure(
            text=f"Created {destination.name} — filled {report.filled} placeholder(s).",
            foreground="#1b6e2e",
        )
        messagebox.showinfo(
            "Document created",
            f"The completed document was saved to:\n{destination}",
            parent=self.window,
        )

    def close(self):
        try:
            self.temporary_directory.cleanup()
        finally:
            self.window.destroy()
