"""Table-format registry and dispatch for Basic mode and research history.

Roundweft reads result tables without third-party runtime dependencies.  Three
families are supported:

* delimited text (``.csv`` with ``,``; ``.tsv`` and ``.tab`` with tabs), decoded
  as UTF-8 (with or without BOM) or UTF-16 with BOM;
* Excel workbooks (``.xlsx`` and macro-enabled ``.xlsm``), read as OOXML ZIP
  archives.  The first worksheet is parsed; formulas use their cached values;
* Stata ``.dta`` files, read from the binary release header and data section.

The binary readers live in :mod:`roundweft.xlsx_table` and
:mod:`roundweft.dta_table`.  They apply their own ZIP/XML/row-count protections
and raise ``ValueError`` with a user-readable reason for malformed, encrypted,
truncated or too-large input.  This module only selects the reader and keeps
the list of parseable formats in one place.
"""

from __future__ import annotations

from typing import Any

#: Delimited formats and their field separators.
DELIMITED_FORMATS: dict[str, str] = {"csv": ",", "tsv": "\t", "tab": "\t"}

#: Binary table formats parsed by dedicated readers.
BINARY_TABLE_FORMATS: frozenset[str] = frozenset({"xlsx", "xlsm", "dta"})

#: Every table extension that has a parser.  Order is stable for reports and
#: for the public ``TABLE_FORMATS`` constant re-exported by ``table_diff``.
TABLE_FORMATS: tuple[str, ...] = ("csv", "tsv", "tab", "xlsx", "xlsm", "dta")

#: Extensions that are recognisably result-table formats but have no parser.
UNPARSED_TABLE_FORMATS: frozenset[str] = frozenset(
    {
        "xls",
        "ods",
        "parquet",
        "feather",
        "arrow",
        "sav",
        "por",
        "rds",
        "rdata",
        "rda",
        "jsonl",
        "ndjson",
        "sas7bdat",
        "xpt",
        "h5",
        "hdf5",
        "orc",
        "avro",
    }
)


def is_parseable_format(extension: str) -> bool:
    """Whether ``extension`` (lower-case, without the dot) has a parser."""
    return str(extension).strip().lower() in TABLE_FORMATS


def parse_binary_table(
    data: bytes | bytearray | memoryview,
    extension: str,
    *,
    max_rows: int,
    max_columns: int,
) -> dict[str, Any]:
    """Parse one binary table into ``header``/``rows`` and format metadata.

    ``extension`` must be one of :data:`BINARY_TABLE_FORMATS`.  Reader errors
    propagate as ``ValueError``.  The returned mapping contains at least
    ``header``, ``rows`` and ``blank``; XLSX also includes ``sheet``,
    ``sheet_count``, ``header_row`` and ``row_numbers``; DTA includes
    ``version`` and ``row_numbers``.
    """

    if isinstance(data, (bytearray, memoryview)):
        data = bytes(data)
    if not isinstance(data, bytes):
        raise ValueError("table content is not bytes")
    key = str(extension).strip().lower()
    if key in ("xlsx", "xlsm"):
        from .xlsx_table import parse_xlsx_table

        return parse_xlsx_table(data, max_rows=max_rows, max_columns=max_columns)
    if key == "dta":
        from .dta_table import parse_dta_table

        return parse_dta_table(data, max_rows=max_rows, max_columns=max_columns)
    raise ValueError(
        f"format '{extension}' is not parsed by the binary table readers "
        f"(supported: {', '.join(sorted(BINARY_TABLE_FORMATS))})"
    )
