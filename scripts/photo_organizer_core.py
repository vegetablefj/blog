"""Read-only image and Markdown helpers for the local photo organizer.

This module only reads image files and article text. The UI exports the user's
organization decisions; applying them is a separate, explicit step.
"""

from __future__ import annotations

import json
from pathlib import Path, PureWindowsPath
import re
from typing import NamedTuple
from urllib.parse import unquote, urlsplit


IMAGE_SUFFIXES = frozenset({
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff",
    ".heic", ".heif",
})
_ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?)|[ \t]*)$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_PHOTO = re.compile(r"\{\{[<%]\s*photo\b(?P<attrs>.*?)\s*[>%]\}\}", re.DOTALL)
_SRC = re.compile(r"\bsrc\s*=\s*([\"'])(.*?)\1", re.DOTALL)
_MARKDOWN_IMAGE = re.compile(
    r"!\[[^\]\n]*\]\(\s*(?:<(?P<angle>[^>\n]+)>|(?P<plain>[^\s)]+))"
    r"(?:[ \t]+[\"'][^\n]*?[\"'])?\s*\)"
)


class _Heading(NamedTuple):
    name: str
    start: int
    body: int
    level: int


def image_number(name: str) -> int | None:
    """Read the final numeric chunk of a camera filename."""
    trailing = re.search(r"(\d+)\D*$", Path(name).stem)
    return int(trailing[1]) if trailing else None


def _natural_key(name: str) -> tuple:
    """Camera prefixes can differ; compare the final numeric chunk first."""
    chunks = tuple((0, int(part)) if part.isdecimal() else (1, part.casefold())
                   for part in re.split(r"(\d+)", name) if part)
    number = image_number(name)
    return (0, number, chunks, name) if number is not None else (1, 0, chunks, name)


def list_images(folder: Path) -> list[Path]:
    """Return direct-child image candidates in natural numeric order.

    Only extensions/file metadata are checked; image decoding belongs to the UI.
    HEIC/HEIF are included even if the installed preview decoder cannot read them.
    No recursive scan or symlink following is performed.
    """
    folder = Path(folder)
    if not folder.is_dir():
        raise NotADirectoryError(folder)
    found = []
    for path in folder.iterdir():
        if path.suffix.lower() not in IMAGE_SUFFIXES or path.is_symlink() or not path.is_file():
            continue
        found.append(path)
    return sorted(found, key=lambda path: _natural_key(path.name))


def _body_start(text: str) -> int:
    """Skip YAML/TOML/JSON Hugo front matter without changing its bytes."""
    lines = text.splitlines(keepends=True)
    if not lines:
        return 0
    first = lines[0].lstrip("\ufeff").strip()
    if first in {"---", "+++"}:
        offset = len(lines[0])
        closers = {first, "..."} if first == "---" else {first}
        for line in lines[1:]:
            offset += len(line)
            if line.strip() in closers:
                return offset
        raise ValueError("文章的 front matter 没有结束标记，未写入。")
    beginning = len(text) - len(text.lstrip("\ufeff \t\r\n"))
    if text[beginning:].startswith("{"):
        try:
            value, length = json.JSONDecoder().raw_decode(text[beginning:])
            if isinstance(value, dict):
                return beginning + length
        except json.JSONDecodeError:
            pass
    return 0


def _heading_name(name: str) -> str:
    name = re.sub(r"[ \t]+\{#[^{}\r\n]+\}[ \t]*$", "", name).strip()
    name = re.sub(r"[ \t]+#+[ \t]*$", "", name).strip()
    return name


def _scan(text: str) -> tuple[list[_Heading], str]:
    """Find top-level Markdown headings and blank out code/comments for refs."""
    start = _body_start(text)
    visible = list(text)
    for index in range(start):
        if visible[index] not in "\r\n":
            visible[index] = " "
    headings = []
    fence_char = ""
    fence_length = 0
    comment = False
    offset = start
    previous = None
    for line in text[start:].splitlines(keepends=True):
        plain = line.rstrip("\r\n")
        fence = _FENCE.match(plain)
        hidden = False
        if fence_char:
            hidden = True
            if fence and fence[1][0] == fence_char and len(fence[1]) >= fence_length and not fence[2].strip():
                fence_char = ""
        elif fence and not (fence[1][0] == "`" and "`" in fence[2]):
            hidden = True
            fence_char, fence_length = fence[1][0], len(fence[1])
        elif comment or "<!--" in plain:
            # Comments cannot supply headings or active image shortcodes.
            hidden = True
            comment = "-->" not in plain[plain.find("<!--") + 4:] if not comment else "-->" not in plain
        elif plain.startswith("    ") or plain.startswith("\t"):
            hidden = True

        if hidden:
            for index in range(offset, offset + len(line)):
                if visible[index] not in "\r\n":
                    visible[index] = " "
            previous = None
        else:
            heading = _ATX.match(plain)
            if heading:
                headings.append(_Heading(_heading_name(heading[2] or ""), offset,
                                         offset + len(line), len(heading[1])))
                previous = None
            elif re.fullmatch(r" {0,3}-+[ \t]*", plain) and previous is not None:
                title, title_offset = previous
                headings.append(_Heading(_heading_name(title), title_offset, offset + len(line), 2))
                previous = None
            else:
                stripped = plain.strip()
                previous = (stripped, offset) if stripped and not re.match(r"^(?:>|[-+*][ \t]|\d+[.)][ \t])", stripped) else None
        offset += len(line)
    return headings, "".join(visible)


def existing_tags(text: str) -> list[str]:
    """Return unique H2 labels in article order, excluding front matter/code."""
    headings, _ = _scan(text)
    return list(dict.fromkeys(h.name for h in headings if h.level == 2 and h.name))


def _validate_filename(name: str) -> str:
    if not isinstance(name, str) or not name or name in {".", ".."}:
        raise ValueError("图片文件名无效。")
    if (name != name.strip() or name.endswith(".") or
            any(ord(char) < 32 or ord(char) == 127 for char in name) or
            any(char in name for char in '<>:"/\\|?*{}') or
            PureWindowsPath(name).name != name or Path(name).suffix.lower() not in IMAGE_SUFFIXES):
        raise ValueError(f"只能引用当前文件夹内的图片文件：{name!r}")
    return name


def _local_name(source: str) -> str | None:
    try:
        parsed = urlsplit(source)
        if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
            return None
        name = unquote(parsed.path)
        if name.startswith("./"):
            name = name[2:]
        return _validate_filename(name)
    except ValueError:
        return None


def _references(text: str) -> list[str]:
    found = []
    for match in _PHOTO.finditer(text):
        if re.search(r"\bpage\s*=", match["attrs"]):
            continue
        source = _SRC.search(match["attrs"])
        if source and (name := _local_name(source[2])):
            found.append((match.start(), name))
    for match in _MARKDOWN_IMAGE.finditer(text):
        if name := _local_name(match["angle"] or match["plain"]):
            found.append((match.start(), name))
    return list(dict.fromkeys(name for _, name in sorted(found)))


def _sections(headings: list[_Heading], length: int) -> list[tuple[_Heading, int]]:
    relevant = [heading for heading in headings if heading.level <= 2]
    return [(heading, relevant[index + 1].start if index + 1 < len(relevant) else length)
            for index, heading in enumerate(relevant) if heading.level == 2]


def existing_assignments(text: str) -> dict[str, list[str]]:
    """Map H2 labels to local photo/Markdown image basenames, in source order."""
    headings, visible = _scan(text)
    result: dict[str, list[str]] = {}
    for heading, end in _sections(headings, len(text)):
        if not heading.name:
            continue
        group = result.setdefault(heading.name, [])
        group.extend(name for name in _references(visible[heading.body:end]) if name not in group)
    return result
