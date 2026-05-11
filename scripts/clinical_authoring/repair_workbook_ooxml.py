#!/usr/bin/env python3
"""Strip OOXML stubs from ``xl/workbook.xml`` that trigger Excel repair dialogs.

OpenPyXL (and some other writers) emit empty ``<workbookProtection />``,
``<workbookPr />``, and ``<definedNames />`` elements. Several Excel builds —
often on macOS — treat those as damaged structure and prompt to recover.

Usage::

    python repair_workbook_ooxml.py path/to/workbook.xlsx

Overwrites the file in place.
"""

from __future__ import annotations

import argparse
import zipfile
from io import BytesIO
from pathlib import Path


def repair_xlsx(path: Path) -> None:
    buf = BytesIO()
    with zipfile.ZipFile(path, "r") as zin:
        items = list(zin.infolist())
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for item in items:
                data = zin.read(item.filename)
                if item.filename == "xl/workbook.xml":
                    text = data.decode("utf-8")
                    text = text.replace("<workbookProtection />", "")
                    text = text.replace("<workbookPr />", "")
                    text = text.replace("<definedNames />", "")
                    data = text.encode("utf-8")
                    zi = zipfile.ZipInfo(filename=item.filename)
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    zi.date_time = item.date_time
                    zout.writestr(zi, data)
                else:
                    zout.writestr(item, data)
    path.write_bytes(buf.getvalue())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("workbook", type=Path, help=".xlsx path")
    args = ap.parse_args()
    repair_xlsx(args.workbook)
    print(f"Repaired: {args.workbook}")


if __name__ == "__main__":
    main()
