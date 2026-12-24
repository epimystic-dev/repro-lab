"""Read one file into a Table, or refuse it. Nothing is repaired or cut off."""
from __future__ import annotations

import codecs
import csv
import io
import json
import os
import re
from collections import Counter
from typing import Any, Dict, List, Sequence, Tuple

from . import numerals, words
from .model import Cell, Options, Refused, Row, Table

BLANK, NULL, NO_KEY, NO_CELL, LIMIT = "<blank>", "<null>", "<no key>", "<no cell>", "<limit>"
LIST, OBJECT = "(list)", "(object)"
DELIMITERS = {"comma": ",", "semicolon": ";", "tab": "\t"}
DELIMITED = (".csv", ".tsv", ".tab")
RECORDS = (".jsonl", ".ndjson")
MAX_DEPTH = 20
MAX_CELLS = 10_000_000
MAX_SPARSE = 500_000        # the same for a table with fewer than one filled cell in twenty
_PIECE = 1 << 20
_SEPARATOR_LINE = re.compile(r'"?sep=(.)"?\Z')
_DECIMAL_COMMA = re.compile(r"[+-]?(?:0,[0-9]+|[0-9]+,(?:[0-9]{1,2}|[0-9]{4,}))%?\Z")
_ONE_COMMA = re.compile(r"[+-]?[1-9][0-9]{0,2},[0-9]{3}%?\Z")    # 1,234: a group or a fraction
_DECIMAL_POINT = re.compile(r"[+-]?[0-9]*\.[0-9]+%?\Z")
_MARKS = (("UTF-8", codecs.BOM_UTF8), ("UTF-16", codecs.BOM_UTF16_LE),
          ("UTF-16", codecs.BOM_UTF16_BE))

Record = Tuple[int, List[str]]          # line number and fields


def load(path: str, options: Options) -> Table:
    kind = os.path.splitext(path)[1].lower()
    if kind not in DELIMITED + RECORDS and not os.path.isdir(path):
        raise Refused("this is not a .csv, .tsv, .tab, .jsonl or .ndjson file",
                      "save the table as .csv or .tsv, or the records as .jsonl")
    text = decode(read_bytes(path, options.max_bytes, " (--max-bytes)"), options.encoding)
    if kind in RECORDS:
        return read_jsonl(text, path)
    return read_delimited(text, path, options)


def _check_size(rows: int, columns: int, filled: int) -> None:
    if rows * columns > MAX_SPARSE and 20 * filled < rows * columns:
        raise Refused("%d rows and %d columns hold only %d filled cells; so sparse a table is not "
                      "read, and nothing was checked" % (rows, columns, filled),
                      "check fewer rows at a time, or leave out the columns that few rows use")
    if rows * columns > MAX_CELLS:
        raise Refused("%d rows and %d columns make more than %d cells; nothing was checked"
                      % (rows, columns, MAX_CELLS))


def read_bytes(path: str, limit: int, option: str = "") -> bytes:
    if os.path.isdir(path):
        raise Refused("this is a folder; name the files to check", "name the files one by one")
    data = bytearray()
    try:
        with open(path, "rb") as f:
            while len(data) <= limit:
                piece = f.read(min(_PIECE, limit + 1 - len(data)))
                if not piece:
                    return bytes(data)
                data += piece
    except (OSError, ValueError) as e:              # ValueError: a NUL character in the path
        raise Refused("the file cannot be read: %s" % (getattr(e, "strerror", None) or e),
                      "check the name of the file and the right to read it")
    raise Refused("the file is larger than %d bytes%s; nothing was checked" % (limit, option),
                  "check a smaller file, or raise the limit")


def decode(data: bytes, encoding: str = "") -> str:
    if not data:
        raise Refused("the file is empty")
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        raise Refused("the file looks like UTF-32; save it as UTF-8")
    marked = next((name for name, mark in _MARKS if data.startswith(mark)), "")
    if marked and encoding and marked.lower() != encoding:
        raise Refused("the file starts with the byte-order mark of %s, but --encoding says %s"
                      % (marked, encoding))
    name = encoding or marked.lower() or "utf-8"
    codec = _utf_16_order(data) if name == "utf-16" and not marked else name
    try:
        text = data.decode(codec)
    except UnicodeDecodeError as e:
        raise Refused("byte %d is not valid %s; if the file has another encoding, name it with "
                      "--encoding" % (e.start + 1, name))
    if text.startswith("\ufeff"):
        text = text[1:]
    if "\x00" in text:
        raise Refused("character %d is NUL, so this is not a text table; if it is UTF-16 without a "
                      "byte-order mark, pass --encoding utf-16" % (text.index("\x00") + 1))
    if not text.strip():
        raise Refused("the file holds only white space")
    return text


def _utf_16_order(data: bytes) -> str:
    """Latin letters and digits have their zero byte second in little-endian order."""
    return "utf-16-be" if data[::2].count(0) > data[1::2].count(0) else "utf-16-le"


# ------------------------------------------------------------------ CSV and TSV

def read_delimited(text: str, path: str, options: Options) -> Table:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    skip = (options.header_line or 1) - 1
    delimiter = DELIMITERS.get(options.delimiter, "")
    asked = _SEPARATOR_LINE.match(lines[0])
    if asked:
        delimiter = delimiter or asked.group(1)
        skip = max(skip, 1)
    if skip >= len(lines):
        raise Refused("there is no line %d for the column names" % (skip + 1))
    delimiter = delimiter or _guess_delimiter(lines[skip:], path)
    if delimiter not in ",;\t|":
        raise Refused('line 1 asks for the separator "%s", which is not supported' % delimiter)
    records = _records(lines[skip:], skip, delimiter)
    head_line, header = records.pop(0)
    width = max(i + 1 for i, h in enumerate(header) if h.strip())
    _check_width(records, width, head_line)
    _check_size(len(records), width, sum(1 for _, fields in records for f in fields if f.strip()))
    comma = options.decimal == "comma" or (
        options.decimal == "auto" and delimiter != "," and _uses_decimal_comma(records))
    if options.header_line is None:
        _check_names(header, comma, head_line)
    if options.units:
        _drop_units(records, comma)
    return Table(path, _names([h.strip() for h in header[:width]]),
                 [_row(line, fields, width, comma) for line, fields in records],
                 _comma_note(records, comma, delimiter, options.decimal), comma=comma)


def _check_names(header: Sequence[str], comma: bool, line: int) -> None:
    """Refuse a first line that is a label followed only by numbers and gap marks: taken for names,
    a row of results would vanish. Years and thresholds look the same, so the user has to say.
    """
    names = [h.strip() for h in header if h.strip()]
    numbers = [numerals.parse(h, comma) is not None for h in names]
    first = numbers.index(True) if any(numbers) else 1
    labels = [h for h in names[1:first] if not words.is_mark(h)]
    rest = [h for h, is_number in zip(names[first:], numbers[first:]) if not is_number]
    # Without any number, only NA, - and the like are sure to be no names: x or failed may be one.
    if len(labels) < 2 and all(map(words.is_mark, rest)) and (any(numbers) or rest and all(
            len(h) > 1 and h.isupper() or not h.isalpha() for h in rest)):
        raise Refused("line %d should hold the column names, but it is a label followed only by "
                      "numbers and gaps, like a row of results" % line,
                      "add a line of names; if these are the names, pass --header-line %d" % line)


def _comma_note(records: Sequence[Record], comma: bool, delimiter: str, decimal: str) -> List[str]:
    if comma:
        return ["numbers are read with a decimal comma"]
    if delimiter != "," and decimal == "auto":
        for line, fields in records:
            for f in map(str.strip, fields):
                if _ONE_COMMA.match(f):
                    return ["the comma in %s (line %d) is read as a mark between thousands; if it "
                            "is the decimal sign, pass --decimal comma" % (f, line)]
    return []


def _guess_delimiter(lines: Sequence[str], path: str) -> str:
    head = next((x for x in lines if x.strip()), "")
    if path.lower().endswith((".tsv", ".tab")) or ("\t" in head and "," not in head):
        return "\t"
    return ";" if ";" in head and "," not in head else ","


def _records(lines: Sequence[str], skipped: int, delimiter: str) -> List[Record]:
    """The names and the rows, without blank lines at either end."""
    reader = csv.reader(io.StringIO("\n".join(lines), newline=""), delimiter=delimiter, strict=True)
    records: List[Record] = []
    first = skipped + 1
    try:
        for fields in reader:
            records.append((first, fields))
            first = skipped + reader.line_num + 1
    except csv.Error as e:
        raise Refused("line %d is not valid CSV: %s" % (skipped + reader.line_num, e))
    filled = [i for i, (_, fields) in enumerate(records) if _any_text(fields)]
    if not filled:
        raise Refused("there is no line with column names")
    if len(filled) == 1:
        raise Refused("line %d holds the column names and there is no row under them"
                      % records[filled[0]][0])
    return records[filled[0]:filled[-1] + 1]


def _any_text(fields: Sequence[str]) -> bool:
    return any(f.strip() for f in fields)


def _check_width(records: Sequence[Record], width: int, head_line: int) -> None:
    for line, fields in records:
        if _any_text(fields[width:]):
            raise Refused("line %d has %d fields and the column names in line %d only %d; if the "
                          "names stand further down, pass --header-line"
                          % (line, len(fields), head_line, width))


def _uses_decimal_comma(records: Sequence[Record]) -> bool:
    seen = False
    for _, fields in records:
        for f in fields:
            f = f.strip()
            if _DECIMAL_POINT.match(f):
                return False
            seen = seen or bool(_DECIMAL_COMMA.match(f))
    return seen


def _drop_units(records: List[Record], comma: bool) -> None:
    line, fields = records.pop(0)
    if not _any_text(fields) or any(numerals.parse(f, comma) is not None for f in fields):
        raise Refused("line %d does not give units (--units)" % line)
    if not records:
        raise Refused("there is no row under the units in line %d" % line)


def _names(raw: Sequence[str]) -> List[str]:
    """A name for every column; repeated and missing ones get their position."""
    names: List[str] = []
    count = Counter(raw)
    for i, h in enumerate(raw, 1):
        if not h:
            h = "column %d" % i
        elif count[h] > 1:
            h = "%s (column %d)" % (h, i)
        names.append(h)
    return names


def _row(line: int, fields: Sequence[str], width: int, comma: bool) -> Row:
    if not _any_text(fields):
        return Row(line, [])
    cells = [_cell(f, comma) for f in fields[:width]]
    cells += [Cell("", "gap", mark=NO_CELL) for _ in range(width - len(cells))]
    return Row(line, cells)


def _cell(text: str, comma: bool) -> Cell:
    t = text.strip()
    if not t:
        return Cell("", "gap", mark=BLANK)
    n = numerals.parse(t, comma)
    if n is not None:
        return Cell(t, "number", n)
    return Cell(t, "bool" if t.lower() in ("true", "false") else "text")


# ------------------------------------------------------------------ JSON

class _Written(str):
    """A JSON number, kept exactly as written."""


def _object(pairs: Sequence[Tuple[str, Any]]) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    for key, value in pairs:
        if key in d:
            raise Refused('the key "%s" stands twice in one object' % key)
        d[key] = value
    return d


def _constant(name: str) -> None:
    raise Refused("%s is not a JSON value (RFC 8259, section 6); write null" % name)


def parse_json(text: str) -> Any:
    """Strict JSON. Numbers come back as text, exactly as written."""
    try:
        return json.loads(text, object_pairs_hook=_object, parse_constant=_constant,
                          parse_float=_Written, parse_int=_Written)
    except RecursionError:
        raise Refused("the JSON is nested too deeply to read")
    except ValueError as e:
        raise Refused("this is not valid JSON: %s" % getattr(e, "msg", e))


def is_one(value: Any) -> bool:
    """Is this the JSON number 1, and not true or "1"?"""
    return isinstance(value, _Written) and value == "1"


def read_jsonl(text: str, path: str) -> Table:
    records: List[Tuple[int, Dict[str, Any]]] = []
    names: Dict[str, None] = {}             # in the order of their first use
    for i, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        if not line.strip():
            continue
        flat: Dict[str, Any] = {}
        try:
            record = parse_json(line)
            if not isinstance(record, dict):
                raise Refused("this is not an object with named fields")
            _flatten(record, "", 1, flat)
            records.append((i, {k: _json_cell(v) for k, v in flat.items()}))
        except Refused as e:
            raise Refused("line %d: %s" % (i, e))
        names.update(dict.fromkeys(flat))
    if not names:
        raise Refused("there is no named field")
    _check_size(len(records), len(names), sum(len(cells) for _, cells in records))
    rows = [Row(i, [cells.get(k) or Cell("", "gap", mark=NO_KEY) for k in names])
            for i, cells in records]
    return Table(path, list(names), rows, records=True)


def _flatten(record: Dict[str, Any], prefix: str, depth: int, out: Dict[str, Any]) -> None:
    _check_depth(depth)
    for key, value in record.items():
        name = prefix + key
        if isinstance(value, dict) and value:
            _flatten(value, name + ".", depth + 1, out)
            continue
        if name in out:
            raise Refused('two different paths lead to the name "%s"' % name)
        if isinstance(value, list):
            _walk(value, depth + 1)
        out[name] = value


def _walk(value: Any, depth: int) -> None:
    if isinstance(value, (list, dict)):
        _check_depth(depth)
        for v in value.values() if isinstance(value, dict) else value:
            _walk(v, depth + 1)


def _check_depth(depth: int) -> None:
    if depth > MAX_DEPTH:
        raise Refused("the values are nested more than %d levels deep" % MAX_DEPTH)


def _json_cell(value: Any) -> Cell:
    if value is None:
        return Cell("", "gap", mark=NULL)
    if isinstance(value, bool):
        return Cell("true" if value else "false", "bool")
    if isinstance(value, _Written):
        n = numerals.parse(value)
        if n is None:
            raise Refused("the number %s... is too long or out of range" % value[:20])
        return Cell(str(value), "number", n)
    if isinstance(value, str):
        t = value.strip()
        return Cell(t, "text") if t else Cell("", "gap", mark=BLANK)
    return Cell(LIST if isinstance(value, list) else OBJECT, "text")
