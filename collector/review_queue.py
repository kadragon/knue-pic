"""What counts as a damaged ``review_candidates.csv``, decided once for everything that reads it.

The build and the gate read the queue (``collector/validate.py`` -> ``read_queue``), and the
collection skill's scripts read it and write it back (``geocode_candidates.py`` ->
``load_existing``). Each has its own words for the operator, because a script that rewrites the file
also has to say that it left it alone. What each refuses is the same, so it is found here: a damaged
file that one of them accepts publishes a verdict nobody gave, or loses one on the rewrite.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


@dataclass(frozen=True)
class QueueDamage:
    """One reason not to trust the file.

    ``kind`` says what ``found`` holds:

    - ``empty`` -- no header row; the required columns, all of them absent.
    - ``repeated`` -- the column names the header gives more than once, sorted.
    - ``missing`` -- the required columns the header lacks, in the order they were required.
    - ``not-csv``, ``not-utf8`` -- the last line that was read whole; ``cause`` is the error.
    - ``overlong``, ``short`` -- the lines whose row has more, or fewer, cells than the header.
    """

    kind: str
    found: tuple[str, ...]
    cause: Exception | None = None


@dataclass(frozen=True)
class QueueScan:
    """The file as read. Use ``header`` and ``rows`` only when ``damage`` is empty."""

    header: list[str]
    # Each row with its line in the file.
    rows: list[tuple[int, dict[str, Any]]]
    # Header first, then the read itself, then the rows.
    damage: list[QueueDamage]


def scan_queue(path: Path, required: Iterable[str]) -> QueueScan:
    """Read the whole queue and report everything wrong with it. ``OSError`` is the caller's.

    ``required`` names the columns the caller uses.

    A row's line is where the row ends. Counting rows would drift from it after a blank line or a
    line break inside a cell, and send the operator to the wrong row.
    """
    header: list[str] | None = None
    rows: list[tuple[int, dict[str, Any]]] = []
    overlong: list[str] = []
    short: list[str] = []
    broken: QueueDamage | None = None
    header_read = False
    read_to = 0  # last line of the last complete row; line_num runs on past a bad one

    # Excel's "CSV UTF-8" starts with a BOM, which plain utf-8 leaves glued to the first column
    # name: `status` would read as an unknown column and every verdict as blank.
    with path.open(encoding="utf-8-sig", newline="") as handle:
        # strict: the default reader ends an open quote at the end of the file without a word, and
        # every row after it is lost inside one cell.
        reader = csv.DictReader(handle, strict=True)
        try:
            header = None if reader.fieldnames is None else list(reader.fieldnames)
            header_read = True
            read_to = reader.line_num
            for row in reader:
                read_to = reader.line_num
                rows.append((read_to, row))
                # One stray comma shifts every later cell right, so `status` can read as blank and
                # an approved place drops out unreported. A deleted cell shifts them left.
                if None in row:  # where DictReader puts the cells past the header
                    overlong.append(str(read_to))
                elif None in row.values():  # what DictReader fills a missing cell with
                    short.append(str(read_to))
        except csv.Error as cause:
            broken = QueueDamage("not-csv", (str(read_to),), cause)
        except UnicodeDecodeError as cause:
            # Excel on a Korean Windows PC saves plain "CSV" as CP949.
            broken = QueueDamage("not-utf8", (str(read_to),), cause)

    damage: list[QueueDamage] = []
    if header_read:
        names = header or []
        # DictReader keeps the last of two same-named columns, so a second `status` would override
        # the verdict in the first.
        repeated = tuple(sorted({name for name in names if names.count(name) > 1}))
        if repeated:
            damage.append(QueueDamage("repeated", repeated))
        missing = tuple(name for name in required if name not in names)
        if missing:
            damage.append(QueueDamage("empty" if header is None else "missing", missing))
    if broken:
        damage.append(broken)
    if overlong:
        damage.append(QueueDamage("overlong", tuple(overlong)))
    if short:
        damage.append(QueueDamage("short", tuple(short)))
    return QueueScan(header or [], rows, damage)
