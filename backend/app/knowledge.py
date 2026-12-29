"""Document training: an admin uploads a glossary or business notes and the assistant learns its words.

Supported: CSV/TSV with a header (term, meaning, table, column, synonyms), JSON (a list of such
objects, or {"term": "meaning"}), and text or Markdown written as "Term: meaning" lines, "## Term"
headings followed by a paragraph, or Markdown tables. Nothing is sent to a model: terms are extracted
by rules, then linked to the tables and columns of the workspace's sources they mention.

When a question uses a term (or one of its synonyms), the planner is told what it means and the
table it points at is offered first, so "show AR over 90 days" can find the receivables table even
though no table or column is called "AR".
"""
import csv
import io
import json
import re

MAX_TERMS = 500
_FIELDS = {
    "term": ("term", "name", "word", "phrase", "business term", "keyword"),
    "meaning": ("meaning", "definition", "description", "explanation", "means", "details"),
    "table": ("table", "table name", "entity", "report"),
    "column": ("column", "field", "column name", "attribute"),
    "synonyms": ("synonyms", "synonym", "aliases", "alias", "also known as", "aka", "other names"),
}
_LINE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?(?:\*\*|__)?(?P<term>[^:=|\n*_]{2,60}?)(?:\*\*|__)?\s*"
                   r"(?::|=|\s[-\u2013\u2014]\s)\s*(?P<meaning>\S.{1,600})$")
_HEADING = re.compile(r"^\s*#{1,4}\s+(?P<term>.{2,60}?)\s*#*\s*$")
_SYNONYMS = re.compile(r"\b(?:also (?:called|known as)|aka|a\.k\.a\.|synonyms?:?|same as|or simply)\s+"
                       r"(?P<names>[^.;()\n]{2,120})", re.I)
_REFERENCE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\b")
_GENERIC = {"note", "notes", "example", "examples", "summary", "introduction", "overview", "glossary", "contents",
            "table of contents", "see also", "description", "definition", "term", "meaning"}


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", str(text).lower())


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[`*_#>\[\]\"]", "", str(text))).strip(" -:\u2013\u2014")


def _field(row: dict, name: str) -> str:
    for key, value in row.items():
        if str(key or "").strip().lower() in _FIELDS[name]:
            return str(value or "").strip()
    return ""


def _split_names(text: str) -> list[str]:
    return [_clean(part) for part in re.split(r"\s*(?:[,;|/]|\bor\b)\s*", text) if _clean(part)]


def _rows_from_table(lines: list[str]) -> list[dict]:
    """Rows of a Markdown table (header row, separator row, body rows)."""
    cells = [[_clean(c) for c in line.strip().strip("|").split("|")] for line in lines]
    cells = [row for row in cells if not all(re.fullmatch(r":?-{2,}:?", c or "-") for c in row)]
    if len(cells) < 2:
        return []
    header = [c.lower() for c in cells[0]]
    return [dict(zip(header, row)) for row in cells[1:]]


def _parse(name: str, content: str) -> list[dict]:
    """Raw {term, meaning, table, column, synonyms} rows from a document."""
    extension = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    text = content.lstrip("\ufeff")
    if extension == "json" or (not extension and text.lstrip()[:1] in "[{"):
        data = json.loads(text)
        if isinstance(data, dict):
            return [{"term": k, "meaning": v if isinstance(v, str) else json.dumps(v)} for k, v in data.items()]
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
    first = text.splitlines()[0].lower() if text.strip() else ""
    if extension in ("csv", "tsv") or (any(sep in first for sep in ",\t;") and any(w in first for w in _FIELDS["term"])):
        dialect = "excel-tab" if extension == "tsv" or "\t" in first else "excel"
        delimiter = ";" if dialect == "excel" and first.count(";") > first.count(",") else None
        reader = csv.DictReader(io.StringIO(text), dialect=dialect, **({"delimiter": delimiter} if delimiter else {}))
        return [{k: _field(row, k) for k in _FIELDS} for row in reader]
    rows, lines, index = [], text.splitlines(), 0
    while index < len(lines):
        line = lines[index]
        if line.strip().startswith("|"):
            block = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                block.append(lines[index]); index += 1
            rows += [{k: _field(row, k) for k in _FIELDS} for row in _rows_from_table(block)]
            continue
        heading = _HEADING.match(line)
        if heading:
            paragraph, index = [], index + 1
            while index < len(lines) and lines[index].strip() and not _HEADING.match(lines[index]):
                paragraph.append(lines[index].strip()); index += 1
            if paragraph:
                rows.append({"term": heading["term"], "meaning": " ".join(paragraph)})
            continue
        match = _LINE.match(line)
        if match:
            rows.append({"term": match["term"], "meaning": match["meaning"]})
        index += 1
    return rows


def _schema_names(sources: list[dict]) -> dict[str, tuple[int, str, dict[str, str]]]:
    """lower table name -> (source id, table name, {lower column: column})."""
    names = {}
    for source in sources:
        for table in source.get("tables") or []:
            if isinstance(table, dict) and table.get("name"):
                columns = {str(c.get("name")).lower(): str(c.get("name")) for c in table.get("columns", [])
                           if isinstance(c, dict) and c.get("name")}
                names.setdefault(str(table["name"]).lower(), (source["id"], str(table["name"]), columns))
    return names


def _link(term: dict, schema: dict) -> dict:
    """Fill in table/column from the schema when the document names them, or mentions them in the meaning."""
    table, column = term.get("table", "").strip(), term.get("column", "").strip()
    if "." in table and not column:
        table, column = table.split(".", 1)
    found = schema.get(table.lower()) if table else None
    if not found:
        for ref_table, ref_column in _REFERENCE.findall(term["meaning"]):
            if ref_table.lower() in schema and ref_column.lower() in schema[ref_table.lower()][2]:
                found, column = schema[ref_table.lower()], ref_column
                break
    if not found and not table:
        mentioned = set(_words(term["meaning"])) | {"_".join(_words(term["meaning"]))}
        candidates = [name for name in schema if name in mentioned or name.rstrip("s") in mentioned]
        found = schema[candidates[0]] if candidates else None
    if found:
        source_id, table, columns = found
        term["source_id"] = source_id
        if column and column.lower() not in columns:
            column = ""
        if not column:
            mentioned = set(_words(term["meaning"]))
            column = next((c for low, c in columns.items() if low in mentioned or " ".join(_words(low)) in term["meaning"].lower()), "")
        column = columns.get(column.lower(), column)
    term["table"], term["column"], term["linked"] = table, column, bool(found)
    return term


def extract_terms(name: str, content: str, sources: list[dict]) -> list[dict]:
    """Terms found in a document, linked to the given planner metadata (sources with tables)."""
    try:
        raw = _parse(name, content)
    except (ValueError, csv.Error) as exc:
        raise ValueError(f"Could not read {name}: {exc}") from exc
    schema, terms, seen = _schema_names(sources), [], set()
    for row in raw:
        term, meaning = _clean(row.get("term", "")), _clean(row.get("meaning", ""))[:400]
        if not term or not meaning or len(_words(term)) > 6 or term.lower() in _GENERIC or term.lower() in seen:
            continue
        synonyms = _split_names(str(row.get("synonyms") or ""))
        if not synonyms:
            found = _SYNONYMS.search(meaning)
            synonyms = _split_names(found["names"]) if found else []
        synonyms = [s for s in dict.fromkeys(synonyms) if s.lower() != term.lower() and len(_words(s)) <= 6][:8]
        seen.add(term.lower())
        terms.append(_link({"term": term, "meaning": meaning, "synonyms": synonyms,
                            "table": str(row.get("table") or ""), "column": str(row.get("column") or "")}, schema))
        if len(terms) >= MAX_TERMS:
            break
    return terms


def relink(terms: list[dict], sources: list[dict]) -> list[dict]:
    """Link terms again against the current schema (sources added later, columns hidden by a rule)."""
    schema = _schema_names(sources)
    return [_link(dict(term), schema) for term in terms]


def match_terms(question: str, terms: list[dict], limit: int = 6) -> list[dict]:
    """Terms whose name or a synonym appears in the question as whole words, longest match first."""
    padded = " " + " ".join(_words(question)) + " "
    matches = []
    for term in terms:
        for phrase in [term["term"], *term.get("synonyms", [])]:
            words = _words(phrase)
            if words and f" {' '.join(words)} " in padded:
                matches.append((len(words), phrase, term))
                break
    matches.sort(key=lambda item: -item[0])
    result, seen = [], set()
    for _, phrase, term in matches:
        if term["term"].lower() not in seen:
            seen.add(term["term"].lower())
            result.append({**term, "matched": phrase})
    return result[:limit]
