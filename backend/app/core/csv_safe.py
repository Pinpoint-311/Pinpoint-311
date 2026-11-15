"""CSV writers that a spreadsheet cannot run as formulas (CSV injection).

Every export holds text a resident or staffer typed -- descriptions, names,
addresses, comments -- and a cell that starts with `=`, `+`, `-` or `@` is a
formula to Excel and Sheets (`=HYPERLINK(...)`, `=cmd|...`). One rule for every
writer, so a new export cannot forget it: use `writer` / `DictWriter` from here
instead of the csv module's.
"""

import csv
import re
from typing import Any

_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")
# A plain number is data, not a formula: "-74.12" and "+1" stay as they are.
_NUMBER = re.compile(r"[+-]?\d+(\.\d+)?([eE][+-]?\d+)?")


def safe_cell(value: Any) -> Any:
    """The value, with a leading `'` if a spreadsheet would read it as a formula."""
    if not isinstance(value, str):
        return value
    if value[:1] in _TRIGGERS and not _NUMBER.fullmatch(value):
        return "'" + value
    return value


class writer:
    """csv.writer, with every cell passed through `safe_cell`."""

    def __init__(self, f, *args, **kwargs):
        self._w = csv.writer(f, *args, **kwargs)

    def writerow(self, row):
        return self._w.writerow([safe_cell(v) for v in row])

    def writerows(self, rows):
        for row in rows:
            self.writerow(row)


class DictWriter(csv.DictWriter):
    """csv.DictWriter, with every value passed through `safe_cell`."""

    def writerow(self, rowdict):
        return super().writerow({k: safe_cell(v) for k, v in rowdict.items()})

    def writerows(self, rowdicts):
        for row in rowdicts:
            self.writerow(row)
