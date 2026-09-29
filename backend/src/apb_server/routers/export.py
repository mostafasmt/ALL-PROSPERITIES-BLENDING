"""Tabular export (XLSX/CSV) of any result table assembled by the client."""

from __future__ import annotations

import io
import zipfile

from fastapi import APIRouter
from fastapi.responses import Response

from apb.io.tables import to_csv, to_xlsx
from apb_server.schemas import ExportRequest

router = APIRouter(tags=["export"])


@router.post("/export")
def export(req: ExportRequest) -> Response:
    sheets = {name: (sh.columns, sh.rows) for name, sh in req.sheets.items()}
    if req.format == "xlsx":
        return Response(to_xlsx(sheets), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{req.filename}.xlsx"'})
    if len(sheets) == 1:
        (cols, rows), = sheets.values()
        return Response(to_csv(cols, rows), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{req.filename}.csv"'})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, (cols, rows) in sheets.items():
            z.writestr(f"{name}.csv", to_csv(cols, rows))
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{req.filename}.zip"'})
