"""Structured Excel (.xlsx) generation helper for built-in tools and multi-agent pipelines."""

from __future__ import annotations

import io
import json
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.I)


def parse_structured_rows(raw_input: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """Normalize dict/list/JSON/LLM-fenced output into tabular rows and column headers."""
    data = raw_input
    if isinstance(data, str):
        text = data.strip()
        fence = JSON_FENCE_RE.search(text)
        if fence:
            text = fence.group(1).strip()
        try:
            data = json.loads(text)
        except Exception:
            # Fallback: extract non-empty bullet/text lines as structured rows
            lines = [ln.strip("-*• \t") for ln in text.splitlines() if ln.strip()]
            return [{"item": ln} for ln in lines], ["item"]

    if isinstance(data, dict):
        if isinstance(data.get("rows"), list):
            data = data["rows"]
        elif isinstance(data.get("items"), list):
            data = data["items"]
        elif isinstance(data.get("data"), list):
            data = data["data"]
        elif "answer" in data:
            return parse_structured_rows(data["answer"])
        else:
            return [data], [str(k) for k in data.keys()]

    if isinstance(data, list):
        if not data:
            return [], []
        if all(isinstance(r, dict) for r in data):
            cols: list[str] = []
            seen: set[str] = set()
            for r in data:
                for k in r.keys():
                    ks = str(k)
                    if ks not in seen:
                        seen.add(ks)
                        cols.append(ks)
            return data, cols
        if all(isinstance(r, list) for r in data):
            first = data[0]
            cols = [str(c) for c in first] if first else []
            dict_rows = []
            for r in data[1:]:
                dict_rows.append({cols[i] if i < len(cols) else f"col_{i}": val for i, val in enumerate(r)})
            return dict_rows, cols
        return [{"value": str(item)} for item in data], ["value"]

    return [{"value": str(data)}], ["value"]


def build_excel_bytes(
    *,
    rows: Any,
    columns: list[str] | None = None,
    sheet_name: str = "Extracted Data",
    summary_text: str = "",
) -> tuple[bytes, int, list[str]]:
    """Render rows (and optional summary sheet) into a styled .xlsx byte payload."""
    parsed_rows, inferred_cols = parse_structured_rows(rows)
    cols = [str(c) for c in columns] if columns else inferred_cols
    if not cols and parsed_rows:
        cols = [str(k) for k in parsed_rows[0].keys()]

    wb = Workbook()
    ws = wb.active
    ws.title = (sheet_name or "Extracted Data")[:31]

    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")

    if cols:
        ws.append(cols)
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font

    for row in parsed_rows:
        ws.append([
            json.dumps(row.get(c), ensure_ascii=False)
            if isinstance(row.get(c), (dict, list))
            else row.get(c, "")
            for c in cols
        ])

    for col_cells in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col_cells), default=10)
        ws.column_dimensions[col_cells[0].column_letter].width = min(max(max_len + 4, 14), 56)

    if summary_text.strip():
        sws = wb.create_sheet(title="Summary")
        sws.append(["Section", "Content"])
        for cell in sws[1]:
            cell.fill = header_fill
            cell.font = header_font
        for idx, para in enumerate([p.strip() for p in summary_text.split("\n\n") if p.strip()], start=1):
            sws.append([f"Summary {idx}", para])
        sws.column_dimensions["A"].width = 16
        sws.column_dimensions["B"].width = 90

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), len(parsed_rows), cols
