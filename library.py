"""Non-UI access to reusable components in the shared local SQLite database.

This module uses the standard library, the field rules in core.py, and the
publisher database module. It is safe to import from the desktop UI, tests,
or other application code; it contains no Tkinter code.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Iterator, Mapping, Sequence

import core
import field_defaults
import paragraph_styles
from publisher_profiles import (
    PROFILE_FIELDS,
    PublisherProfileStore,
    default_database_path,
    publisher_profile_field_definitions,
)


def _tags_json(tags: Sequence[str] | None) -> str:
    """Serialize user-defined tag labels without imposing a fixed taxonomy."""
    if tags is None:
        values = []
    elif isinstance(tags, str):
        values = [tags]
    else:
        values = list(tags)

    result = []
    seen = set()
    for value in values:
        label = str(value).strip()
        key = label.casefold()
        if label and key not in seen:
            result.append(label)
            seen.add(key)
    return json.dumps(result, ensure_ascii=False)


def _component_from_row(row: sqlite3.Row | dict) -> dict:
    component = dict(row)
    try:
        tags = json.loads(component.get("tags") or "[]")
    except (TypeError, ValueError):
        tags = []
    component["tags"] = tags if isinstance(tags, list) else []
    return component


def _field_name(name: object) -> tuple[str, str]:
    """Apply the field parser's own rules and return its display/key forms."""
    clean = core.tidy_name(name or "")
    if not clean:
        raise ValueError("Enter a field name.")

    placeholder = "{{" + clean + "}}"
    match = core.TOKEN.fullmatch(placeholder)
    if match is None or core.classify(match.group(1))[0] != "field":
        raise ValueError(
            "Enter a plain field name without braces, a format separator, or a conditional marker."
        )
    parsed_name, parsed_format, parsed_options = core.parse_field(match.group(1))
    if (
        not parsed_name
        or core.key(parsed_name) != core.key(clean)
        or parsed_format
        or parsed_options
    ):
        raise ValueError(
            "Enter a plain field name without braces or a format separator."
        )
    return clean, core.key(clean)


def _field_labels(values: Sequence[str] | None, label: str) -> list[str]:
    """Clean and de-duplicate a list of field options using core's name rules."""
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, Sequence):
        raise TypeError(f"{label} must be a list of text values.")

    result = []
    seen = set()
    for value in values:
        if not isinstance(value, str):
            raise TypeError(f"{label} must contain only text values.")
        clean = core.tidy_name(value)
        normalized = core.key(clean)
        if clean and normalized not in seen:
            result.append(clean)
            seen.add(normalized)
    return result


def _field_definition_values(
    name: object,
    description: object = "",
    group: object = "Your fields",
    default_format: object = "",
    default_options: Sequence[str] | None = None,
    allowed_values: Sequence[str] | None = None,
    publisher_profile_column: object = None,
    publisher_detail_name: object = None,
    starting_value_rule: object = None,
) -> dict:
    clean_name, name_key = _field_name(name)
    format_key = re.sub(
        r"[\s_]+", "-", str(default_format or "").strip().lower()
    )
    if format_key not in core.FORMAT_ALIASES:
        raise ValueError("Choose a field format supported by ContractBuilder.")
    normalized_format = core.FORMAT_ALIASES[format_key]

    options = _field_labels(default_options, "Default options")
    choices = _field_labels(allowed_values, "Allowed values")
    if normalized_format == "plural":
        if len(options) != 2:
            raise ValueError(
                "A singular-or-plural field needs exactly two default wordings."
            )
    elif options:
        raise ValueError("Default options are only used for singular-or-plural fields.")

    if normalized_format == "choice":
        if not choices:
            raise ValueError("A choice field needs at least one allowed value.")
    elif choices:
        raise ValueError("Allowed values are only used for choice fields.")

    column = str(publisher_profile_column or "").strip() or None
    detail = str(publisher_detail_name or "").strip() or None
    if column and detail:
        raise ValueError("Link a field to a publisher-profile column or a detail, not both.")
    if column and column not in (*PROFILE_FIELDS, "formatted_address"):
        raise ValueError("Choose a known publisher-profile field.")
    if detail:
        detail = core.tidy_name(detail)
    rule = field_defaults.normalize_rule(starting_value_rule, target_field=clean_name)
    if (
        rule
        and rule["kind"] in {"today", "date_offset"}
        and normalized_format not in field_defaults.DATE_FORMATS
    ):
        raise ValueError(
            "Today's date and date offsets can only be starting values for date fields."
        )

    return {
        "name": clean_name,
        "name_key": name_key,
        "description": str(description or "").strip(),
        "field_group": str(group or "").strip(),
        "default_format": normalized_format,
        "default_options": json.dumps(options, ensure_ascii=False),
        "allowed_values": json.dumps(choices, ensure_ascii=False),
        "publisher_profile_column": column,
        "publisher_detail_name": detail,
        "starting_value_rule": field_defaults.encode_rule(rule),
    }


def _field_definition_from_row(row: sqlite3.Row | dict) -> dict:
    definition = dict(row)
    definition["group"] = definition.pop("field_group", "")
    definition["starting_value_rule"] = field_defaults.decode_rule(
        definition.get("starting_value_rule")
    )
    for column in ("default_options", "allowed_values"):
        try:
            values = json.loads(definition.get(column) or "[]")
        except (TypeError, ValueError):
            values = []
        definition[column] = values if isinstance(values, list) else []
    return definition


def _field_name_is_used(connection: sqlite3.Connection, name_key: str) -> bool:
    """Search all immutable wording versions, including archived components."""
    rows = connection.execute(
        "SELECT markdown FROM component_versions"
    ).fetchall()
    for row in rows:
        for match in core.TOKEN.finditer(row["markdown"] or ""):
            kind, argument = core.classify(match.group(1))
            if kind != "field":
                continue
            name, _format_name, _options = core.parse_field(argument)
            if name and core.key(name) == name_key:
                return True
    return False


def _has_style_column(connection: sqlite3.Connection) -> bool:
    """True once the schema has per-paragraph styles (v6); older files lack it."""
    return any(
        row[1] == "paragraph_styles"
        for row in connection.execute("PRAGMA table_info(component_versions)")
    )


def _with_styles(row: dict) -> dict:
    """Decode the stored styles of a version row into a plain list."""
    row["paragraph_styles"] = paragraph_styles.load(row.get("paragraph_styles"))
    return row


class ComponentLibrary:
    """CRUD access to components and their immutable Markdown versions.

    The publisher profiles and component library share one database file.
    Passing a path is useful for tests; normal application code should omit it
    so the platform's per-user application-data location is used.
    """

    def __init__(self, database_path: str | Path | None = None):
        if database_path is None:
            self.path = default_database_path()
            # Let the existing store initialize and secure the per-user file.
            self._profile_store = PublisherProfileStore()
        else:
            self.path = Path(database_path)
            self._profile_store = PublisherProfileStore(self.path)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(str(self.path), timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _insert_version(
        connection: sqlite3.Connection,
        component_id: int,
        markdown: str,
        note: str = "",
        paragraph_styles_list: Sequence[str] = (),
    ) -> dict:
        component = connection.execute(
            "SELECT status FROM components WHERE id = ?", (int(component_id),)
        ).fetchone()
        if component is None:
            raise ValueError("That component no longer exists.")
        if component["status"] != "active":
            raise ValueError("Restore the archived component before saving a new version.")

        number = connection.execute(
            "SELECT COALESCE(MAX(number), 0) + 1 "
            "FROM component_versions WHERE component_id = ?",
            (int(component_id),),
        ).fetchone()[0]
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        styled = _has_style_column(connection)
        if styled:
            cursor = connection.execute(
                "INSERT INTO component_versions "
                "(component_id, number, markdown, created, note, paragraph_styles) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (int(component_id), int(number), markdown, created,
                 str(note or "").strip(), paragraph_styles.dump(paragraph_styles_list)),
            )
        else:
            cursor = connection.execute(
                "INSERT INTO component_versions "
                "(component_id, number, markdown, created, note) VALUES (?, ?, ?, ?, ?)",
                (int(component_id), int(number), markdown, created, str(note or "").strip()),
            )
        row = connection.execute(
            "SELECT id, component_id, number, markdown, created, note"
            + (", paragraph_styles" if styled else "")
            + " FROM component_versions WHERE id = ?",
            (int(cursor.lastrowid),),
        ).fetchone()
        return _with_styles(dict(row))

    def create_component(
        self,
        name: str,
        markdown: str = "",
        description: str = "",
        category: str = "",
        tags: Sequence[str] | None = None,
        note: str = "",
        paragraph_styles: Sequence[str] = (),
    ) -> int:
        """Create a component and its first immutable wording version."""
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Enter a component name.")
        if not isinstance(markdown, str):
            raise TypeError("Component wording must be text.")

        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "INSERT INTO components (name, description, category, tags, status) "
                "VALUES (?, ?, ?, ?, 'active')",
                (
                    clean_name,
                    str(description or "").strip(),
                    str(category or "").strip(),
                    _tags_json(tags),
                ),
            )
            component_id = int(cursor.lastrowid)
            self._insert_version(connection, component_id, markdown, note, paragraph_styles)
            return component_id


    def save_component(
        self,
        component_id: int | None,
        name: str,
        markdown: str,
        description: str = "",
        category: str = "",
        tags: Sequence[str] | None = None,
        note: str = "",
        paragraph_styles: Sequence[str] = (),
    ) -> dict:
        """Atomically save component metadata and one new immutable wording version.

        ``paragraph_styles`` is the per-paragraph style list (T-061) saved with
        the wording; it is part of the version and never changes afterwards.
        """
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Enter a component name.")
        if not isinstance(markdown, str):
            raise TypeError("Component wording must be text.")

        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            is_new = component_id is None
            if is_new:
                cursor = connection.execute(
                    "INSERT INTO components (name, description, category, tags, status) "
                    "VALUES (?, ?, ?, ?, 'active')",
                    (
                        clean_name,
                        str(description or "").strip(),
                        str(category or "").strip(),
                        _tags_json(tags),
                    ),
                )
                saved_id = int(cursor.lastrowid)
            else:
                saved_id = int(component_id)
                existing = connection.execute(
                    "SELECT status FROM components WHERE id = ?", (saved_id,)
                ).fetchone()
                if existing is None:
                    raise ValueError("That component no longer exists.")
                if existing["status"] != "active":
                    raise ValueError("Restore the archived component before saving a new version.")
                connection.execute(
                    """
                    UPDATE components
                    SET name = ?, description = ?, category = ?, tags = ?
                    WHERE id = ?
                    """,
                    (
                        clean_name,
                        str(description or "").strip(),
                        str(category or "").strip(),
                        _tags_json(tags),
                        saved_id,
                    ),
                )

            version = self._insert_version(
                connection, saved_id, markdown, note, paragraph_styles
            )
            return {
                "component_id": saved_id,
                "version": version,
                "is_new": is_new,
            }

    def get_component(self, component_id: int) -> dict | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT id, name, description, category, tags, status "
                "FROM components WHERE id = ?",
                (int(component_id),),
            ).fetchone()
            return _component_from_row(row) if row is not None else None

    def list_components(
        self,
        category: str | None = None,
        tag: str | None = None,
        include_archived: bool = False,
    ) -> list[dict]:
        """List components, optionally filtered by free-text category or tag."""
        query = "SELECT id, name, description, category, tags, status FROM components"
        if not include_archived:
            query += " WHERE status = 'active'"
        query += " ORDER BY name COLLATE NOCASE, id"
        with self._connection() as connection:
            rows = connection.execute(query).fetchall()

        wanted_category = str(category).strip().casefold() if category is not None else None
        wanted_tag = str(tag).strip().casefold() if tag is not None else None
        result = []
        for row in rows:
            component = _component_from_row(row)
            if wanted_category is not None and component["category"].casefold() != wanted_category:
                continue
            if wanted_tag is not None and wanted_tag not in {
                str(value).casefold() for value in component["tags"]
            }:
                continue
            result.append(component)
        return result

    def search_components(
        self, wording: str, include_archived: bool = False
    ) -> list[dict]:
        """Search metadata and every saved wording version, newest or historical."""
        needle = str(wording or "").strip().casefold()
        if not needle:
            return self.list_components(include_archived=include_archived)

        components = self.list_components(include_archived=include_archived)
        matches = []
        with self._connection() as connection:
            for component in components:
                metadata = (
                    component["name"],
                    component["description"],
                    component["category"],
                    *component["tags"],
                )
                found = any(needle in str(value).casefold() for value in metadata)
                if not found:
                    rows = connection.execute(
                        "SELECT markdown FROM component_versions "
                        "WHERE component_id = ? ORDER BY number DESC",
                        (component["id"],),
                    ).fetchall()
                    found = any(needle in row["markdown"].casefold() for row in rows)
                if found:
                    matches.append(component)
        return matches

    def get_component_version(self, version_id: int) -> dict | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT id, component_id, number, markdown, created, note"
                + (", paragraph_styles" if _has_style_column(connection) else "")
                + " FROM component_versions WHERE id = ?",
                (int(version_id),),
            ).fetchone()
            return _with_styles(dict(row)) if row is not None else None

    def list_component_versions(self, component_id: int) -> list[dict]:
        """Return immutable versions newest first."""
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT id, component_id, number, markdown, created, note"
                + (", paragraph_styles" if _has_style_column(connection) else "")
                + " FROM component_versions WHERE component_id = ? "
                "ORDER BY number DESC",
                (int(component_id),),
            ).fetchall()
            return [_with_styles(dict(row)) for row in rows]

    def save_component_version(
        self, component_id: int, markdown: str, note: str = "",
        paragraph_styles: Sequence[str] = (),
    ) -> dict:
        """Save an edit as the next version; never update an existing version."""
        if not isinstance(markdown, str):
            raise TypeError("Component wording must be text.")
        with self._connection() as connection:
            # Serializes version-number allocation across simultaneous app
            # instances, preventing two edits from receiving the same number.
            connection.execute("BEGIN IMMEDIATE")
            return self._insert_version(connection, component_id, markdown, note, paragraph_styles)

    def list_field_definitions(
        self, include_archived: bool = False, group: str | None = None
    ) -> list[dict]:
        """List reusable field definitions, ordered by group and display name."""
        query = "SELECT * FROM field_definitions"
        conditions = []
        parameters = []
        if not include_archived:
            conditions.append("status = 'active'")
        if group is not None:
            conditions.append("field_group = ? COLLATE NOCASE")
            parameters.append(str(group).strip())
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY field_group COLLATE NOCASE, name COLLATE NOCASE, id"
        with self._connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
            return [_field_definition_from_row(row) for row in rows]

    def list_picker_fields(self) -> list[dict]:
        """Return the grouped fields available to the reusable field picker.

        Publisher fields are supplied by the saved-profile model, active user
        definitions are shown under "Your fields", and any other field name
        already present in a component version is retained under
        "Fields from your library". Scanning versions directly also preserves
        names used by archived components and older revisions.
        """
        fields = publisher_profile_field_definitions()
        seen_names = {core.key(str(field["name"])) for field in fields}

        for definition in self.list_field_definitions():
            name_key = core.key(definition["name"])
            if name_key in seen_names:
                continue
            field = dict(definition)
            field["definition_group"] = field.pop("group", "")
            field["group"] = "Your fields"
            field["source"] = "field_definition"
            fields.append(field)
            seen_names.add(name_key)

        component_fields = {}
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT markdown FROM component_versions "
                "ORDER BY component_id, number, id"
            ).fetchall()

        for row in rows:
            for match in core.TOKEN.finditer(row["markdown"] or ""):
                kind, argument = core.classify(match.group(1))
                if kind != "field":
                    continue
                name, _format_name, _options = core.parse_field(argument)
                if not name:
                    continue
                name_key = core.key(name)
                if name_key in seen_names:
                    continue
                component_fields.setdefault(
                    name_key,
                    {
                        "id": None,
                        "name": core.tidy_name(name),
                        "name_key": name_key,
                        "description": "",
                        "group": "Fields from your library",
                        "default_format": "",
                        "default_options": [],
                        "allowed_values": [],
                        "publisher_profile_column": None,
                        "publisher_detail_name": None,
                        "starting_value_rule": None,
                        "source": "component_version",
                    },
                )
                seen_names.add(name_key)

        fields.extend(component_fields.values())
        group_order = {
            "Publisher": 0,
            "Fields from your library": 1,
            "Your fields": 2,
        }
        for field in fields:
            field.setdefault("name_key", core.key(str(field["name"])))
        return sorted(
            fields,
            key=lambda field: (
                group_order.get(field["group"], 99),
                str(field["name"]).casefold(),
            ),
        )

    def get_field_definition(self, field_id: int) -> dict | None:
        """Return one field definition, including an archived definition."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM field_definitions WHERE id = ?",
                (int(field_id),),
            ).fetchone()
            return _field_definition_from_row(row) if row is not None else None

    def add_field_definition(
        self,
        name: str,
        description: str = "",
        group: str = "Your fields",
        default_format: str = "",
        default_options: Sequence[str] | None = None,
        allowed_values: Sequence[str] | None = None,
        publisher_profile_column: str | None = None,
        publisher_detail_name: str | None = None,
        starting_value_rule: object = None,
    ) -> int:
        """Create a reusable field definition and return its database ID."""
        values = _field_definition_values(
            name, description, group, default_format, default_options,
            allowed_values, publisher_profile_column, publisher_detail_name,
            starting_value_rule,
        )
        columns = (
            "name", "name_key", "description", "field_group", "default_format",
            "default_options", "allowed_values", "publisher_profile_column",
            "publisher_detail_name", "starting_value_rule",
        )
        try:
            with self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                duplicate = connection.execute(
                    "SELECT 1 FROM field_definitions WHERE name_key = ?",
                    (values["name_key"],),
                ).fetchone()
                if duplicate is not None:
                    raise ValueError(f"A field named '{values['name']}' already exists.")
                placeholders = ", ".join("?" for _ in columns)
                cursor = connection.execute(
                    f"INSERT INTO field_definitions ({', '.join(columns)}) "
                    f"VALUES ({placeholders})",
                    tuple(values[column] for column in columns),
                )
                return int(cursor.lastrowid)
        except sqlite3.IntegrityError as exc:
            if "name_key" in str(exc):
                raise ValueError(
                    f"A field named '{values['name']}' already exists."
                ) from exc
            raise

    def edit_field_definition(
        self,
        field_id: int,
        name: str,
        description: str = "",
        group: str = "Your fields",
        default_format: str = "",
        default_options: Sequence[str] | None = None,
        allowed_values: Sequence[str] | None = None,
        publisher_profile_column: str | None = None,
        publisher_detail_name: str | None = None,
        starting_value_rule: object = None,
    ) -> dict:
        """Update a definition without renaming a field already used in wording."""
        values = _field_definition_values(
            name, description, group, default_format, default_options,
            allowed_values, publisher_profile_column, publisher_detail_name,
            starting_value_rule,
        )
        assignments = (
            "name = ?, name_key = ?, description = ?, field_group = ?, "
            "default_format = ?, default_options = ?, allowed_values = ?, "
            "publisher_profile_column = ?, publisher_detail_name = ?, "
            "starting_value_rule = ?"
        )
        parameters = tuple(
            values[column] for column in (
                "name", "name_key", "description", "field_group", "default_format",
                "default_options", "allowed_values", "publisher_profile_column",
                "publisher_detail_name", "starting_value_rule",
            )
        )
        try:
            with self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                existing = connection.execute(
                    "SELECT name_key FROM field_definitions WHERE id = ?",
                    (int(field_id),),
                ).fetchone()
                if existing is None:
                    raise ValueError("That field definition no longer exists.")
                if (
                    values["name_key"] != existing["name_key"]
                    and _field_name_is_used(connection, existing["name_key"])
                ):
                    raise ValueError(
                        "This field name is used in saved component wording. "
                        "Create a new field instead of renaming it."
                    )
                duplicate = connection.execute(
                    "SELECT 1 FROM field_definitions "
                    "WHERE name_key = ? AND id != ?",
                    (values["name_key"], int(field_id)),
                ).fetchone()
                if duplicate is not None:
                    raise ValueError(f"A field named '{values['name']}' already exists.")
                connection.execute(
                    f"UPDATE field_definitions SET {assignments} WHERE id = ?",
                    (*parameters, int(field_id)),
                )
                row = connection.execute(
                    "SELECT * FROM field_definitions WHERE id = ?",
                    (int(field_id),),
                ).fetchone()
                return _field_definition_from_row(row)
        except sqlite3.IntegrityError as exc:
            if "name_key" in str(exc):
                raise ValueError(
                    f"A field named '{values['name']}' already exists."
                ) from exc
            raise

    def archive_field_definition(self, field_id: int) -> bool:
        """Archive a field without deleting its definition or saved references."""
        return self._set_status("field_definitions", field_id, "archived")

    def restore_field_definition(self, field_id: int) -> bool:
        """Restore a previously archived field definition."""
        return self._set_status("field_definitions", field_id, "active")

    def _set_status(self, table: str, record_id: int, status: str) -> bool:
        """Change only the lifecycle status of a retained library record."""
        if table not in {"components", "assemblies", "field_definitions"}:
            raise ValueError("Unsupported archive record type.")
        if status not in {"active", "archived"}:
            raise ValueError("Unsupported archive status.")
        with self._connection() as connection:
            cursor = connection.execute(
                f"UPDATE {table} SET status = ? WHERE id = ?",
                (status, int(record_id)),
            )
            return cursor.rowcount == 1

    def archive_component(self, component_id: int) -> bool:
        """Hide a component from normal browsing without deleting its history."""
        return self._set_status("components", component_id, "archived")

    def restore_component(self, component_id: int) -> bool:
        """Return an archived component to normal browsing."""
        return self._set_status("components", component_id, "active")

    def archive_assembly(self, assembly_id: int) -> bool:
        """Hide an assembly while preserving every saved revision."""
        return self._set_status("assemblies", assembly_id, "archived")

    def restore_assembly(self, assembly_id: int) -> bool:
        """Return an archived assembly to normal browsing."""
        return self._set_status("assemblies", assembly_id, "active")

    def create_assembly(self, name: str, description: str = "") -> int:
        """Create a named assembly recipe without saving a revision yet."""
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Enter an assembly name.")
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "INSERT INTO assemblies (name, description, status, created) "
                "VALUES (?, ?, 'active', ?)",
                (clean_name, str(description or "").strip(), created),
            )
            return int(cursor.lastrowid)

    def get_assembly(self, assembly_id: int) -> dict | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT id, name, description, status, created "
                "FROM assemblies WHERE id = ?",
                (int(assembly_id),),
            ).fetchone()
            return dict(row) if row is not None else None

    def list_assemblies(self, include_archived: bool = False) -> list[dict]:
        query = "SELECT id, name, description, status, created FROM assemblies"
        if not include_archived:
            query += " WHERE status = 'active'"
        query += " ORDER BY name COLLATE NOCASE, id"
        with self._connection() as connection:
            return [dict(row) for row in connection.execute(query).fetchall()]

    @staticmethod
    def _normalize_revision(
        shell_path: str,
        shell_sha256: str,
        components: Sequence[int | Mapping[str, object]],
    ) -> tuple[str, str, list[tuple[int, bool]]]:
        """Check a revision's shell and ordered component list before any write."""
        clean_path = str(shell_path or "").strip()
        if not clean_path:
            raise ValueError("Choose a Word document shell.")
        digest = str(shell_sha256 or "").strip()
        if len(digest) != 64 or any(
            character not in "0123456789abcdefABCDEF" for character in digest
        ):
            raise ValueError("The shell SHA-256 must contain exactly 64 hexadecimal characters.")
        if isinstance(components, (str, bytes)) or not isinstance(components, Sequence):
            raise TypeError("Assembly components must be an ordered sequence.")
        if not components:
            raise ValueError("Add at least one component to the assembly.")

        normalized: list[tuple[int, bool]] = []
        for item in components:
            if isinstance(item, Mapping):
                raw_id = item.get("component_version_id")
                included = item.get("included", True)
                if not isinstance(included, bool):
                    raise TypeError("Each component's included value must be Boolean.")
            else:
                raw_id = item
                included = True
            if isinstance(raw_id, bool):
                raise TypeError("Component version IDs must be integers.")
            try:
                version_id = int(raw_id)
            except (TypeError, ValueError):
                raise TypeError("Component version IDs must be integers.") from None
            if version_id < 1:
                raise ValueError("Component version IDs must be positive.")
            normalized.append((version_id, included))
        if not any(included for _, included in normalized):
            raise ValueError("Include at least one component in the assembly.")

        return clean_path, digest, normalized

    @staticmethod
    def _insert_revision(
        connection: sqlite3.Connection,
        assembly_id: int,
        clean_path: str,
        digest: str,
        normalized: Sequence[tuple[int, bool]],
        note: str = "",
    ) -> int:
        """Insert and finalize one revision inside the caller's transaction."""
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        number = connection.execute(
            "SELECT COALESCE(MAX(number), 0) + 1 "
            "FROM assembly_versions WHERE assembly_id = ?",
            (int(assembly_id),),
        ).fetchone()[0]
        cursor = connection.execute(
            """
            INSERT INTO assembly_versions
                (assembly_id, number, shell_path, shell_sha256, created, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                int(assembly_id),
                int(number),
                clean_path,
                digest.lower(),
                created,
                str(note or "").strip(),
            ),
        )
        revision_id = int(cursor.lastrowid)

        for position, (version_id, included) in enumerate(normalized):
            connection.execute(
                """
                INSERT INTO assembly_components
                    (assembly_version_id, component_version_id, position, included)
                VALUES (?, ?, ?, ?)
                """,
                (revision_id, version_id, position, int(included)),
            )

        connection.execute(
            "UPDATE assembly_versions SET finalized = 1 WHERE id = ?",
            (revision_id,),
        )
        return revision_id

    @staticmethod
    def _check_versions_active(
        connection: sqlite3.Connection, normalized: Sequence[tuple[int, bool]]
    ) -> None:
        """Refuse a revision that names a missing version or an archived component."""
        for version_id, _included in normalized:
            component = connection.execute(
                """
                SELECT components.status
                FROM component_versions
                JOIN components
                  ON components.id = component_versions.component_id
                WHERE component_versions.id = ?
                """,
                (version_id,),
            ).fetchone()
            if component is None:
                raise ValueError(
                    f"Component version {version_id} no longer exists."
                )
            if component["status"] != "active":
                raise ValueError(
                    f"Restore the archived component for version {version_id} "
                    "before adding it to a new assembly revision."
                )

    def save_assembly_revision(
        self,
        assembly_id: int,
        shell_path: str,
        shell_sha256: str,
        components: Sequence[int | Mapping[str, object]],
        note: str = "",
    ) -> dict:
        """Save a finalized revision pinned to explicit component version IDs.

        Each item in components is either a version ID or a mapping with
        component_version_id and optional Boolean included. Sequence order
        becomes the saved position. No revision uses a moving latest pointer.
        """
        clean_path, digest, normalized = self._normalize_revision(
            shell_path, shell_sha256, components
        )
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            assembly = connection.execute(
                "SELECT status FROM assemblies WHERE id = ?",
                (int(assembly_id),),
            ).fetchone()
            if assembly is None:
                raise ValueError("That assembly no longer exists.")
            if assembly["status"] != "active":
                raise ValueError("Restore the archived assembly before saving a revision.")

            self._check_versions_active(connection, normalized)

            revision_id = self._insert_revision(
                connection, assembly_id, clean_path, digest, normalized, note
            )

        revision = self.get_assembly_revision(revision_id)
        if revision is None:
            raise sqlite3.DatabaseError("The saved assembly revision could not be read back.")
        return revision

    def find_identical_component(
        self, markdown: str, paragraph_styles_list: Sequence[str] = ()
    ) -> dict | None:
        """An active component whose latest wording and styles are exactly these.

        Returns ``{"component_id", "name", "version_id", "number"}`` or None. Used
        by the whole-document import so that a section already in the library can
        be reused instead of saved twice (T-064-D).
        """
        wanted_styles = paragraph_styles.dump(paragraph_styles_list)
        with self._connection() as connection:
            styled = _has_style_column(connection)
            rows = connection.execute(
                "SELECT components.id AS component_id, components.name AS name, "
                "component_versions.id AS version_id, component_versions.number AS number"
                + (", component_versions.paragraph_styles AS styles" if styled else "")
                + """
                FROM component_versions
                JOIN components ON components.id = component_versions.component_id
                WHERE components.status = 'active'
                  AND component_versions.markdown = ?
                  AND component_versions.number = (
                      SELECT MAX(latest.number) FROM component_versions AS latest
                      WHERE latest.component_id = components.id
                  )
                ORDER BY components.id
                """,
                (str(markdown),),
            ).fetchall()
        for row in rows:
            stored = row["styles"] if styled else paragraph_styles.dump(())
            if paragraph_styles.dump(paragraph_styles.load(stored)) == wanted_styles:
                return {
                    "component_id": int(row["component_id"]),
                    "name": row["name"],
                    "version_id": int(row["version_id"]),
                    "number": int(row["number"]),
                }
        return None

    def create_components_and_assembly(
        self,
        assembly_name: str,
        shell_path: str,
        shell_sha256: str,
        pieces: Sequence[Mapping[str, object]],
        note: str = "",
    ) -> dict:
        """Save new components and an assembly revision that uses them, all or nothing.

        Each piece is a mapping, in assembly order, with ``name``, ``markdown``,
        optional ``paragraph_styles`` and optional Boolean ``included`` (default
        True). A piece with ``use_version_id`` reuses that existing component
        version instead of creating a component. Every new component gets
        version 1, the assembly gets revision 1 pinned to those versions, and if
        any step fails the database is left exactly as it was (T-064-D).

        Returns ``{"assembly_id", "revision", "created_component_ids",
        "reused_version_ids"}``.
        """
        clean_name = str(assembly_name or "").strip()
        if not clean_name:
            raise ValueError("Enter a name for the assembly.")
        if isinstance(pieces, (str, bytes)) or not isinstance(pieces, Sequence):
            raise TypeError("The pieces must be an ordered sequence.")
        if not pieces:
            raise ValueError("There is nothing to save.")
        prepared = []
        for position, piece in enumerate(pieces, start=1):
            if not isinstance(piece, Mapping):
                raise TypeError("Each piece must be a mapping.")
            included = piece.get("included", True)
            if not isinstance(included, bool):
                raise TypeError("Each piece's included value must be Boolean.")
            reuse = piece.get("use_version_id")
            if reuse is not None:
                prepared.append((None, None, (), int(reuse), included))
                continue
            name = str(piece.get("name") or "").strip()
            if not name:
                raise ValueError(f"Piece {position} has no name. Give it one before saving.")
            markdown = piece.get("markdown", "")
            if not isinstance(markdown, str):
                raise TypeError("Component wording must be text.")
            styles = tuple(piece.get("paragraph_styles") or ())
            prepared.append((name, markdown, styles, None, included))
        # Validate the shell and the inclusion rule before any write; version IDs
        # are placeholders here and are checked again once the components exist.
        clean_path, digest, _ = self._normalize_revision(
            shell_path, shell_sha256,
            [{"component_version_id": 1, "included": item[4]} for item in prepared],
        )

        created_ids: list[int] = []
        reused: list[int] = []
        normalized: list[tuple[int, bool]] = []
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for name, markdown, styles, reuse, included in prepared:
                if reuse is not None:
                    reused.append(reuse)
                    normalized.append((reuse, included))
                    continue
                cursor = connection.execute(
                    "INSERT INTO components (name, description, category, tags, status) "
                    "VALUES (?, '', '', ?, 'active')",
                    (name, _tags_json(None)),
                )
                component_id = int(cursor.lastrowid)
                version = self._insert_version(
                    connection, component_id, markdown, "Imported from Word", styles
                )
                created_ids.append(component_id)
                normalized.append((int(version["id"]), included))
            self._check_versions_active(connection, normalized)
            cursor = connection.execute(
                "INSERT INTO assemblies (name, description, status, created) "
                "VALUES (?, '', 'active', ?)",
                (clean_name, created),
            )
            assembly_id = int(cursor.lastrowid)
            revision_id = self._insert_revision(
                connection, assembly_id, clean_path, digest, normalized, note
            )

        revision = self.get_assembly_revision(revision_id)
        if revision is None:
            raise sqlite3.DatabaseError("The saved assembly revision could not be read back.")
        return {
            "assembly_id": assembly_id,
            "revision": revision,
            "created_component_ids": created_ids,
            "reused_version_ids": reused,
        }

    def get_assembly_revision(self, revision_id: int) -> dict | None:
        """Read a saved revision with its exact component versions in order."""
        with self._connection() as connection:
            revision = connection.execute(
                """
                SELECT assembly_versions.id, assembly_versions.assembly_id,
                       assemblies.name AS assembly_name,
                       assemblies.status AS assembly_status,
                       assembly_versions.number, assembly_versions.shell_path,
                       assembly_versions.shell_sha256, assembly_versions.created,
                       assembly_versions.note, assembly_versions.finalized
                FROM assembly_versions
                JOIN assemblies ON assemblies.id = assembly_versions.assembly_id
                WHERE assembly_versions.id = ?
                """,
                (int(revision_id),),
            ).fetchone()
            if revision is None:
                return None

            styles_column = (
                "component_versions.paragraph_styles,"
                if _has_style_column(connection) else ""
            )
            rows = connection.execute(
                """
                SELECT assembly_components.id,
                       assembly_components.position,
                       assembly_components.included,
                       component_versions.id AS component_version_id,
                       component_versions.number AS component_version_number,
                       component_versions.markdown,
                       """ + styles_column + """
                       component_versions.created AS version_created,
                       component_versions.note AS version_note,
                       components.id AS component_id,
                       components.name AS component_name,
                       components.status AS component_status
                FROM assembly_components
                JOIN component_versions
                  ON component_versions.id = assembly_components.component_version_id
                JOIN components
                  ON components.id = component_versions.component_id
                WHERE assembly_components.assembly_version_id = ?
                ORDER BY assembly_components.position
                """,
                (int(revision_id),),
            ).fetchall()

        result = dict(revision)
        result["finalized"] = bool(result["finalized"])
        result["components"] = []
        for row in rows:
            item = _with_styles(dict(row))
            item["included"] = bool(item["included"])
            result["components"].append(item)
        return result

    def list_assembly_revisions(self, assembly_id: int) -> list[dict]:
        """List saved assembly revisions newest first."""
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT id, assembly_id, number, shell_path, shell_sha256,
                       created, note, finalized
                FROM assembly_versions
                WHERE assembly_id = ?
                ORDER BY number DESC
                """,
                (int(assembly_id),),
            ).fetchall()
            return [dict(row) for row in rows]

    def list_newer_versions_for_revision(self, revision_id: int) -> list[dict]:
        """List newer wording options for each pinned component, without applying them."""
        with self._connection() as connection:
            exists = connection.execute(
                "SELECT 1 FROM assembly_versions WHERE id = ?",
                (int(revision_id),),
            ).fetchone()
            if exists is None:
                raise ValueError("That assembly revision no longer exists.")

            pinned_rows = connection.execute(
                """
                SELECT assembly_components.position,
                       assembly_components.included,
                       component_versions.id AS component_version_id,
                       component_versions.number AS pinned_number,
                       components.id AS component_id,
                       components.name AS component_name,
                       components.status AS component_status
                FROM assembly_components
                JOIN component_versions
                  ON component_versions.id = assembly_components.component_version_id
                JOIN components
                  ON components.id = component_versions.component_id
                WHERE assembly_components.assembly_version_id = ?
                ORDER BY assembly_components.position
                """,
                (int(revision_id),),
            ).fetchall()

            result = []
            for pinned in pinned_rows:
                item = dict(pinned)
                item["included"] = bool(item["included"])
                newer = connection.execute(
                    "SELECT id, number, markdown, created, note"
                    + (", paragraph_styles" if _has_style_column(connection) else "")
                    + " FROM component_versions"
                    " WHERE component_id = ? AND number > ?"
                    " ORDER BY number",
                    (item["component_id"], item["pinned_number"]),
                ).fetchall()
                item["newer_versions"] = [_with_styles(dict(row)) for row in newer]
                result.append(item)
            return result

