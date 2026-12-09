"""Split the municipal code Word file into one record per section.

Usage:
    uv run scripts/split_sections.py

Reads data/raw/hermosa-beach-code.docx and writes
data/processed/sections.jsonl, one JSON object per line, one line per section.

How the Word file is laid out (found by inspecting it):
    Heading 1  the whole code
    Heading 2  a Title, e.g. "TITLE 17 ZONING"
    Heading 3  a Chapter, e.g. "Chapter 17.46 General Requirements"
    Heading 4  a Section, e.g. "17.46.010 Height of roof structures."
    Normal     the section's text, then its ordinance history, e.g.
               "(Ord. 17-1379 §4, 2017; ...)", then "Effective on: 12/9/2025"

After Title 17 come reference material (statutory references, the ordinance
list, non-codified ordinances). Those are not code sections, so we stop at
the first Heading 2 that isn't a Title.

The one tricky part: subsection labels like "A.", "1." and "a." are not in
the paragraph text. Word adds them on screen from its numbering settings. A
citation like "17.46.010(A)(2)" needs those labels, so we rebuild them from
the same settings Word uses (see Numbering below).
"""

import json
import re
from pathlib import Path

import docx
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data" / "raw" / "hermosa-beach-code.docx"
LINKS = ROOT / "data" / "raw" / "toc-links.txt"
OUT = ROOT / "data" / "processed" / "sections.jsonl"
VIEWER = "https://online.encodeplus.com/regs/hermosabeach-ca/doc-viewer.aspx?secid="

TITLE_RE = re.compile(r"^TITLE (\d+)\s+(.*)$", re.IGNORECASE)
SECTION_RE = re.compile(r"^(\[Repealed\]\s*)?(\d+\.\d+\.\d+)\s*(.*)$")
HISTORY_RE = re.compile(r"^\((Ord|Prior|Res|Former|Amended|Added)", re.IGNORECASE)
EFFECTIVE_RE = re.compile(r"^Effective on:\s*(.+)$")


# ---------------------------------------------------------------- Numbering


def to_letters(n: int) -> str:
    """1 -> A, 26 -> Z, 27 -> AA (how Word counts past Z)."""
    letter = chr(ord("A") + (n - 1) % 26)
    return letter * ((n - 1) // 26 + 1)


def to_roman(n: int) -> str:
    out = ""
    for value, numeral in [
        (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
        (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
        (5, "V"), (4, "IV"), (1, "I"),
    ]:
        while n >= value:
            out += numeral
            n -= value
    return out


def format_number(n: int, fmt: str) -> str:
    if fmt == "decimal":
        return str(n)
    if fmt == "upperLetter":
        return to_letters(n)
    if fmt == "lowerLetter":
        return to_letters(n).lower()
    if fmt == "upperRoman":
        return to_roman(n)
    if fmt == "lowerRoman":
        return to_roman(n).lower()
    return str(n)


class Numbering:
    """Rebuilds the labels Word shows for numbered paragraphs.

    Each numbered paragraph points at a list (numId) and a level in it
    (ilvl). The list's settings give each level a format, such as upper
    letters, and a pattern, such as "%1." or "(%2)". Counting works like an
    outline: a paragraph at level 1 adds one to level 1's count and resets
    the deeper levels.
    """

    def __init__(self, document):
        self.levels = {}  # numId -> {ilvl: (format, pattern, start)}
        part = document.part.numbering_part.element
        abstract = {}
        for a in part.findall(qn("w:abstractNum")):
            levels = {}
            for lvl in a.findall(qn("w:lvl")):
                def val(tag, default=None):
                    el = lvl.find(qn(tag))
                    return el.get(qn("w:val")) if el is not None else default
                levels[int(lvl.get(qn("w:ilvl")))] = (
                    val("w:numFmt", "decimal"),
                    val("w:lvlText", ""),
                    int(val("w:start", "1")),
                )
            abstract[a.get(qn("w:abstractNumId"))] = levels
        for num in part.findall(qn("w:num")):
            abstract_id = num.find(qn("w:abstractNumId")).get(qn("w:val"))
            self.levels[num.get(qn("w:numId"))] = abstract.get(abstract_id, {})
        self.counts = {}  # numId -> {ilvl: current count}

    def label(self, paragraph: Paragraph) -> tuple[str, int]:
        """Return (label, level) for a paragraph, or ("", -1) if unnumbered."""
        num_pr = paragraph._p.find(".//" + qn("w:numPr"))
        if num_pr is None:
            return "", -1
        num_el, lvl_el = num_pr.find(qn("w:numId")), num_pr.find(qn("w:ilvl"))
        if num_el is None:
            return "", -1
        num_id = num_el.get(qn("w:val"))
        ilvl = int(lvl_el.get(qn("w:val"))) if lvl_el is not None else 0
        levels = self.levels.get(num_id)
        if num_id == "0" or not levels or ilvl not in levels:
            return "", -1

        counts = self.counts.setdefault(num_id, {})
        fmt, pattern, start = levels[ilvl]
        counts[ilvl] = counts.get(ilvl, start - 1) + 1
        for deeper in [k for k in counts if k > ilvl]:
            del counts[deeper]

        if fmt == "none":
            return "", ilvl
        if fmt == "bullet":
            return "•", ilvl

        def fill(match):
            level = int(match.group(1)) - 1
            level_fmt, _, level_start = levels.get(level, ("decimal", "", 1))
            return format_number(counts.get(level, level_start), level_fmt)

        return re.sub(r"%(\d)", fill, pattern or ""), ilvl


# ---------------------------------------------------------------- Tables


def table_to_text(table: Table) -> str:
    """Render a table as one line per row, cells separated by " | ".

    Merged cells show up as the same text repeated in a row, so repeats
    next to each other are dropped.
    """
    lines = []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            text = " ".join(cell.text.split())
            if not cells or text != cells[-1]:
                cells.append(text)
        if any(cells):
            lines.append(" | ".join(cells))
    return "\n".join(lines)


# ---------------------------------------------------------------- History


def split_trailing_history(line: str) -> tuple[str, list[str]]:
    """Pull ordinance-history parentheses off the end of a line.

    Returns the line without them, and the history pieces in order. History
    can contain its own parentheses, e.g. "(Ord. 00-1199 §4 (part), 2000)",
    so we match brackets from the end instead of using a simple pattern.
    Only parentheses that start like history ("(Ord", "(Prior code", ...)
    are removed; a sentence ending in "(see Section 17.46.210)" is left alone.
    """
    found = []
    while line.rstrip().endswith(")"):
        end = len(line.rstrip()) - 1
        depth = 0
        for start in range(end, -1, -1):
            if line[start] == ")":
                depth += 1
            elif line[start] == "(":
                depth -= 1
                if depth == 0:
                    break
        else:
            break  # unbalanced; leave the line as it is
        candidate = line[start:end + 1]
        if not HISTORY_RE.match(candidate):
            break
        found.insert(0, candidate)
        line = line[:start].rstrip()
    return line, found


# ---------------------------------------------------------------- Splitting


def iter_body(document):
    """Yield paragraphs and tables in the order they appear."""
    for el in document.element.body.iterchildren():
        if el.tag == qn("w:p"):
            yield Paragraph(el, document)
        elif el.tag == qn("w:tbl"):
            yield Table(el, document)


def split(document) -> list[dict]:
    numbering = Numbering(document)
    sections = []
    title = chapter = None
    current = None
    in_code = False

    def finish():
        if current is None:
            return
        lines = current.pop("lines")
        # Older sections put their history at the end of the last paragraph
        # instead of on its own line, e.g. "... may be so cited. (Ord. 00-1199
        # §4 (part), 2000; prior code Appx. A, § 4-3)". Move it to history.
        if lines:
            lines[-1], trailing = split_trailing_history(lines[-1])
            current["history"] = trailing + current["history"]
            if not lines[-1].strip():
                lines.pop()
        current["text"] = "\n".join(lines).strip()
        current["word_count"] = len(current["text"].split())
        # Placeholders like "3.08.020 Reserved." or "5.04.210 This section
        # repealed 11/13/2007" have a heading but no text.
        if not current["text"] and current["status"] == "in_force":
            heading = current["heading"].lower()
            current["status"] = "repealed" if "repealed" in heading else "reserved"
        sections.append(current)

    for block in iter_body(document):
        if isinstance(block, Table):
            if current is not None:
                current["lines"].append(table_to_text(block))
                current["table_count"] += 1
            continue

        style = block.style.name if block.style is not None else ""
        text = " ".join(block.text.split())

        if style == "Heading 2":
            finish()
            current = None
            match = TITLE_RE.match(text)
            in_code = match is not None
            if not in_code:
                if sections:
                    break  # reference material after Title 17
                continue
            title = {"number": int(match.group(1)), "name": match.group(2).title()}
            chapter = None
            continue
        if not in_code:
            continue

        # One section (17.29.020) is styled as a chapter heading in the source
        # file by mistake, so a Heading 3 that starts with a section number
        # is treated as a section.
        is_section_heading = style == "Heading 4" or (
            style == "Heading 3" and SECTION_RE.match(text)
        )

        if style == "Heading 3" and not is_section_heading:
            finish()
            current = None
            chapter = text
            continue

        if is_section_heading:
            finish()
            match = SECTION_RE.match(text)
            if not match:
                current = None
                print(f"Skipping a heading that isn't a section number: {text!r}")
                continue
            current = {
                "id": match.group(2),
                "heading": match.group(3).strip(" .") + ".",
                "title_number": title["number"],
                "title": f"Title {title['number']} {title['name']}",
                "chapter": chapter,
                "status": "repealed" if match.group(1) else "in_force",
                "history": [],
                "effective": None,
                "url": None,  # filled in by add_links()
                "table_count": 0,
                "lines": [],
            }
            continue

        if current is None:
            continue

        label, level = numbering.label(block)
        if not text:
            continue
        if HISTORY_RE.match(text):
            current["history"].append(text)
            continue
        effective = EFFECTIVE_RE.match(text)
        if effective:
            current["effective"] = effective.group(1).strip()
            continue

        indent = "  " * max(level, 0)
        current["lines"].append(f"{indent}{label} {text}" if label else f"{indent}{text}")

    finish()
    return sections


# ---------------------------------------------------------------- Links


def load_links() -> dict[str, str]:
    """Map "17.46.010", "C17.46" and "T17" to their page on enCodePlus.

    toc-links.txt was read from the site's table of contents. Two long
    sections (3.14.010 and 17.40.240) are listed twice because the site
    splits them over two pages ("... Continued."); we link to the first.
    """
    links = {}
    for line in LINKS.open():
        if line.startswith("#"):
            continue
        for token in line.split():
            key, secid = token.split("=")
            links.setdefault(key, VIEWER + secid.rstrip("R"))
    return links


def add_links(sections: list[dict]) -> None:
    links = load_links()
    for s in sections:
        chapter = s["id"].rsplit(".", 1)[0]
        s["url"] = links.get(s["id"])
        s["chapter_url"] = links.get(f"C{chapter}")
        s["title_url"] = links.get(f"T{s['title_number']}")


def main() -> None:
    document = docx.Document(SOURCE)
    sections = split(document)
    add_links(sections)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w") as f:
        for section in sections:
            f.write(json.dumps(section, ensure_ascii=False) + "\n")
    print(f"Wrote {len(sections):,} sections to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
