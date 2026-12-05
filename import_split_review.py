"""The rules behind the "Split into components and an assembly" review (T-064-D).

Pure Python, no Tkinter. A ``SplitPlan`` holds one Word import cut into pieces
(``import_split.ImportPiece``) plus what the user has changed: names, pieces left
out, the order of the assembly, and pieces that reuse an identical component
already in the library. The window (``import_split_dialog.py``) only draws it.

Each piece is known by the position of its first block in the document (its
*key*). Cutting and merging always follow the document; the assembly order is a
separate list of keys, so a piece can be moved up or down without changing what
is in it. When pieces are cut again, names, ticks and order are kept for every
piece whose first block did not change, and a new piece goes straight after the
piece it came from.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

import import_split
from docx_to_markdown import DocxImport, DocxImportWarning

# find_identical(markdown, paragraph_styles) -> {"version_id", "name", ...} or None
IdenticalLookup = Callable[[str, Sequence[str]], Optional[Mapping[str, object]]]


def default_heading_level(blocks) -> int:
    """Cut at Heading 1, or Heading 2 when the document has no Heading 1."""
    levels = {block.level for block in blocks if block.kind == "heading"}
    if 1 in levels or 2 not in levels:
        return 1
    return 2


def heading_levels(blocks) -> list[int]:
    """The heading levels present in the document, smallest first."""
    return sorted({block.level for block in blocks if block.kind == "heading" and block.level})


def default_assembly_name(file_path) -> str:
    return Path(str(file_path)).stem.strip() or "Imported contract"


class SplitPlan:
    """A Word document cut into pieces, with the user's names, ticks and order."""

    def __init__(
        self,
        imported: DocxImport,
        heading_level: Optional[int] = None,
        find_identical: Optional[IdenticalLookup] = None,
    ):
        self.blocks = tuple(imported.blocks)
        attached = {id(w) for block in self.blocks for w in block.warnings}
        self.document_warnings: tuple[DocxImportWarning, ...] = tuple(
            w for w in imported.warnings
            if id(w) not in attached and not w.location.startswith("style ")
        )
        self.find_identical = find_identical
        self.heading_level = heading_level or default_heading_level(self.blocks)
        self.names: dict[int, str] = {}
        self.left_out: set[int] = set()
        self.keep_new: set[int] = set()       # identical exists, but save a new one anyway
        self.identical: dict[int, Mapping[str, object]] = {}
        self.order: list[int] = []
        self._pieces: dict[int, import_split.ImportPiece] = {}
        self._apply(import_split.split_by_heading(self.blocks, self.heading_level))

    # -- structure ------------------------------------------------------------------

    @staticmethod
    def _keys(pieces) -> list[int]:
        keys, start = [], 0
        for piece in pieces:
            keys.append(start)
            start += len(piece.blocks)
        return keys

    def _document_pieces(self) -> list[import_split.ImportPiece]:
        return [self._pieces[key] for key in sorted(self._pieces)]

    def _apply(self, pieces) -> None:
        keys = self._keys(pieces)
        self._pieces = dict(zip(keys, pieces))
        surviving = [key for key in self.order if key in self._pieces]
        for key in keys:                       # ascending: parents come first
            if key in surviving:
                continue
            before = [k for k in surviving if k < key]
            if before:
                surviving.insert(surviving.index(max(before)) + 1, key)
            else:
                surviving.insert(0, key)
        self.order = surviving
        for store in (self.names, self.identical):
            for key in list(store):
                if key not in self._pieces:
                    del store[key]
        self.left_out &= set(self._pieces)
        self.keep_new &= set(self._pieces)
        self._refresh_identical()

    def _refresh_identical(self) -> None:
        self.identical = {}
        if self.find_identical is None:
            return
        for key, piece in self._pieces.items():
            match = self.find_identical(piece.markdown, piece.paragraph_styles)
            if match:
                self.identical[key] = match

    def _key(self, index: int) -> int:
        if not 0 <= index < len(self.order):
            raise IndexError("Choose a piece in the list.")
        return self.order[index]

    # -- what the window shows ------------------------------------------------------

    def __len__(self) -> int:
        return len(self.order)

    def piece(self, index: int) -> import_split.ImportPiece:
        return self._pieces[self._key(index)]

    def name(self, index: int) -> str:
        key = self._key(index)
        return self.names.get(key, self._pieces[key].name)

    def included(self, index: int) -> bool:
        return self._key(index) not in self.left_out

    def identical_match(self, index: int) -> Optional[Mapping[str, object]]:
        """The identical library component this piece would reuse, if any."""
        return self.identical.get(self._key(index))

    def reuses_existing(self, index: int) -> bool:
        key = self._key(index)
        return key in self.identical and key not in self.keep_new

    def can_merge_with_next(self, index: int) -> bool:
        if not 0 <= index < len(self.order) - 1:
            return False
        key, following = self.order[index], self.order[index + 1]
        return key + len(self._pieces[key].blocks) == following

    # -- changes --------------------------------------------------------------------

    def set_heading_level(self, level: int) -> None:
        """Cut the whole document again at another heading level."""
        self.heading_level = int(level)
        self._apply(import_split.split_by_heading(self.blocks, self.heading_level))

    def merge_with_next(self, index: int) -> None:
        if not self.can_merge_with_next(index):
            raise ValueError(
                "Only a piece and the one straight after it in the Word document can be "
                "merged. Move them next to each other in their original order first."
            )
        document = self._document_pieces()
        position = sorted(self._pieces).index(self.order[index])
        self._apply(import_split.merge_with_next(document, position))

    def split_here(self, index: int, block_offset: int) -> None:
        """Start a new piece at block ``block_offset`` of piece ``index``."""
        document = self._document_pieces()
        position = sorted(self._pieces).index(self._key(index))
        self._apply(import_split.split_piece_at(document, position, int(block_offset)))

    def move(self, index: int, step: int) -> int:
        """Move a piece up (-1) or down (+1); return its new position."""
        self._key(index)
        target = max(0, min(len(self.order) - 1, index + int(step)))
        key = self.order.pop(index)
        self.order.insert(target, key)
        return target

    def rename(self, index: int, name: str) -> None:
        self.names[self._key(index)] = str(name or "").strip()

    def set_included(self, index: int, included: bool) -> None:
        key = self._key(index)
        (self.left_out.discard if included else self.left_out.add)(key)

    def set_reuse_existing(self, index: int, reuse: bool) -> None:
        key = self._key(index)
        (self.keep_new.discard if reuse else self.keep_new.add)(key)

    # -- checking and saving -------------------------------------------------------

    def notes(self, existing_names: Sequence[str] = ()) -> tuple[list[str], list[str]]:
        """(problems that stop Save, things worth knowing), in plain English."""
        problems, notes = [], []
        included = [i for i in range(len(self)) if self.included(i)]
        if not included:
            problems.append("Tick at least one piece to include in the assembly.")
        library = {str(name).strip().casefold() for name in existing_names}
        seen: dict[str, int] = {}
        for index in included:
            if self.reuses_existing(index):
                match = self.identical_match(index)
                notes.append(
                    f"Piece {index + 1} is the same as “{match['name']}” already in your "
                    "library, so the assembly will use that one instead of a copy."
                )
                continue
            name = self.name(index)
            if not name:
                problems.append(f"Piece {index + 1} has no name. Type one in the Name box.")
                continue
            folded = name.casefold()
            if folded in library:
                notes.append(
                    f"“{name}” is already the name of a component in your library. "
                    "Both will be kept; rename this one if you want to tell them apart."
                )
            if folded in seen:
                notes.append(
                    f"Pieces {seen[folded] + 1} and {index + 1} are both called “{name}”."
                )
            else:
                seen[folded] = index
        if any(self.order[i] > self.order[i + 1] for i in range(len(self.order) - 1)):
            notes.append(
                "The pieces are no longer in the Word document's order, so the "
                "assembly will read differently from the original."
            )
        return problems, notes

    def save_pieces(self) -> list[dict]:
        """The included pieces in assembly order, as ``library.create_components_and_assembly``
        takes them. A piece left out is not saved at all."""
        result = []
        for index in range(len(self)):
            if not self.included(index):
                continue
            piece = self.piece(index)
            item = {
                "name": self.name(index),
                "markdown": piece.markdown,
                "paragraph_styles": list(piece.paragraph_styles),
            }
            if self.reuses_existing(index):
                item["use_version_id"] = int(self.identical_match(index)["version_id"])
            result.append(item)
        return result

    def included_markdown(self) -> str:
        """The included pieces joined in assembly order (the assembly's wording)."""
        return "\n\n".join(
            self.piece(i).markdown for i in range(len(self)) if self.included(i)
        )
