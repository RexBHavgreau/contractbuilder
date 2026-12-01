"""Split imported Word blocks into named, reusable component drafts (T-064-B).

The functions in this module are deliberately independent of Tkinter. A piece
keeps the original blocks, so moving a boundary never reparses or rewrites the
source wording. Rejoining the pieces always gives the original block sequence.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Sequence

from docx_to_markdown import (
    DocxBlock,
    DocxImportWarning,
    _KNOWN_PARAGRAPH_STYLES,
    _importable_styles,
)


@dataclass(frozen=True)
class ImportPiece:
    """A consecutive run of imported Word blocks ready to save as a component."""

    name: str
    blocks: tuple[DocxBlock, ...]

    @property
    def markdown(self) -> str:
        """The piece's blocks joined in the same way as the whole document."""
        return "\n\n".join(block.markdown for block in self.blocks)

    @property
    def paragraph_styles(self) -> tuple[str, ...]:
        """Supported paragraph styles, aligned with this piece's Markdown."""
        names = [
            _KNOWN_PARAGRAPH_STYLES.get(block.style.casefold(), "")
            for block in self.blocks
            if block.kind == "paragraph"
        ]
        return _importable_styles(self.markdown, names)

    @property
    def warnings(self) -> tuple[DocxImportWarning, ...]:
        """Warnings that belong to blocks in this piece, in document order."""
        return tuple(warning for block in self.blocks for warning in block.warnings)


def _plain_line(markdown: str) -> str:
    """Turn a block's first useful line into a readable component name."""
    for line in (markdown or "").splitlines():
        text = line.strip()
        if not text:
            continue
        text = re.sub(r"^#{1,6}\s+", "", text)
        text = re.sub(r"^\s*(?:[-+*]|\d+[.)])\s+", "", text)
        text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
        text = re.sub(r"[*_~`]", "", text)
        text = re.sub(r"\\([\\`*_{}\[\]()#+.!|>~-])", r"\1", text)
        text = re.sub(r"\s+", " ", text)
        return text.strip(" \t|#")
    return ""


def _suggested_name(blocks: Sequence[DocxBlock]) -> str:
    """Prefer a heading in the piece; otherwise use its first visible words."""
    for block in blocks:
        if block.kind == "heading":
            heading = _plain_line(block.markdown)
            if heading:
                return heading
    for block in blocks:
        text = _plain_line(block.markdown)
        if text:
            return text
    return "Untitled component"


def _unique_name(name: str, used: set[str]) -> str:
    """Make a name unique without changing the first occurrence."""
    base = (name or "").strip() or "Untitled component"
    candidate = base
    suffix = 2
    while candidate.casefold() in used:
        candidate = f"{base} ({suffix})"
        suffix += 1
    used.add(candidate.casefold())
    return candidate


def _make_piece(blocks: Sequence[DocxBlock], used: set[str]) -> ImportPiece:
    chosen = tuple(blocks)
    return ImportPiece(_unique_name(_suggested_name(chosen), used), chosen)


def _pieces_from_boundaries(
    blocks: Sequence[DocxBlock], boundaries: Sequence[int]
) -> list[ImportPiece]:
    used: set[str] = set()
    starts = [0, *boundaries]
    ends = [*boundaries, len(blocks)]
    return [
        _make_piece(blocks[start:end], used)
        for start, end in zip(starts, ends)
    ]


def split_by_heading(
    blocks: Sequence[DocxBlock], heading_level: int = 1
) -> list[ImportPiece]:
    """Cut before every heading at `heading_level`.

    Material before the first matching heading remains a piece of its own.
    With no matching headings (or an empty document), the result is one piece.
    """
    if not isinstance(heading_level, int) or heading_level < 1:
        raise ValueError("Heading level must be a positive whole number.")

    source = tuple(blocks)
    if not source:
        return [_make_piece((), set())]

    boundaries = [
        index
        for index, block in enumerate(source)
        if block.kind == "heading" and block.level == heading_level and index > 0
    ]
    return _pieces_from_boundaries(source, boundaries)


def _flatten(pieces: Sequence[ImportPiece]) -> tuple[DocxBlock, ...]:
    return tuple(block for piece in pieces for block in piece.blocks)


def _current_boundaries(pieces: Sequence[ImportPiece]) -> list[int]:
    total = 0
    boundaries = []
    for piece in pieces[:-1]:
        total += len(piece.blocks)
        boundaries.append(total)
    return boundaries


def move_cut(
    pieces: Sequence[ImportPiece], piece_index: int, boundary: int
) -> list[ImportPiece]:
    """Move the cut after `piece_index` to an absolute block boundary.

    `boundary` is the number of blocks that will remain before the next piece.
    It must leave at least one block in both adjacent pieces and must not cross
    either neighbouring cut.
    """
    if not 0 <= piece_index < len(pieces) - 1:
        raise IndexError("Choose a cut between two existing pieces.")
    blocks = _flatten(pieces)
    boundaries = _current_boundaries(pieces)
    lower = boundaries[piece_index - 1] + 1 if piece_index else 1
    upper = boundaries[piece_index + 1] - 1 if piece_index + 1 < len(boundaries) else len(blocks) - 1
    if not lower <= boundary <= upper:
        raise ValueError("Move the cut without leaving an empty piece or crossing another cut.")
    boundaries[piece_index] = boundary
    return _pieces_from_boundaries(blocks, boundaries)


def merge_with_next(
    pieces: Sequence[ImportPiece], piece_index: int
) -> list[ImportPiece]:
    """Merge one piece with its immediate neighbour to the right."""
    if not 0 <= piece_index < len(pieces) - 1:
        raise IndexError("Choose a piece that has a neighbour below it.")
    blocks = _flatten(pieces)
    boundaries = _current_boundaries(pieces)
    del boundaries[piece_index]
    return _pieces_from_boundaries(blocks, boundaries)


def split_piece_at(
    pieces: Sequence[ImportPiece], piece_index: int, boundary: int
) -> list[ImportPiece]:
    """Split a piece at a local block boundary (the count kept in its first half)."""
    if not 0 <= piece_index < len(pieces):
        raise IndexError("Choose a piece to split.")
    piece = pieces[piece_index]
    if not 1 <= boundary < len(piece.blocks):
        raise ValueError("Choose a position between two blocks in the piece.")
    blocks = _flatten(pieces)
    boundaries = _current_boundaries(pieces)
    absolute_boundary = sum(len(item.blocks) for item in pieces[:piece_index]) + boundary
    boundaries.insert(piece_index, absolute_boundary)
    return _pieces_from_boundaries(blocks, boundaries)


def joined_markdown(pieces: Sequence[ImportPiece]) -> str:
    """Rejoin every piece; this must equal the original import's Markdown."""
    return "\n\n".join(block.markdown for block in _flatten(pieces))
