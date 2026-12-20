"""Built-in deterministic, sandboxed tools available across agents and workflows."""

from __future__ import annotations

import ast
import operator
import re
from typing import Any

from app.core.exceptions import AppError
from app.tools.excel_export import build_excel_bytes

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
AMOUNT_RE = re.compile(r"\$[0-9,]+(?:\.[0-9]{2})?")
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
PERCENT_RE = re.compile(r"\b\d+(?:\.\d+)?%")

BUILTIN_TOOLS_CATALOG: list[dict[str, Any]] = [
    {
        "name": "calculate",
        "description": "Safely evaluate basic arithmetic expressions (+, -, *, /, %, **).",
        "input_schema_json": {
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
        },
    },
    {
        "name": "extract_entities",
        "description": "Extract emails, monetary amounts, dates, and percentages from text.",
        "input_schema_json": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "json_query",
        "description": "Extract a nested field from a JSON object using a dotted path.",
        "input_schema_json": {
            "type": "object",
            "properties": {
                "data": {"type": "object"},
                "path": {"type": "string"},
            },
            "required": ["data", "path"],
        },
    },
    {
        "name": "export_excel",
        "description": "Convert extracted rows/JSON into a styled Excel (.xlsx) file and save it to object storage.",
        "input_schema_json": {
            "type": "object",
            "properties": {
                "rows": {"description": "Array of row objects or JSON string extracted by an agent"},
                "columns": {"type": "array", "items": {"type": "string"}},
                "filename": {"type": "string", "default": "extracted_report.xlsx"},
                "sheet_name": {"type": "string", "default": "Extracted Data"},
                "summary_text": {"type": "string"},
            },
            "required": ["rows"],
        },
    },
    {
        "name": "get_document_status",
        "description": "Inspect ingestion status, processing stage, metrics, and errors for a document.",
        "input_schema_json": {
            "type": "object",
            "properties": {"document_id": {"type": "string"}},
            "required": ["document_id"],
        },
    },
    {
        "name": "get_extracted_content",
        "description": "Retrieve normalized Markdown, extracted tables, and optional DocLang XML for a document.",
        "input_schema_json": {
            "type": "object",
            "properties": {
                "document_id": {"type": "string"},
                "include_doclang": {"type": "boolean", "default": False},
            },
            "required": ["document_id"],
        },
    },
    {
        "name": "get_document_chunks",
        "description": "Fetch paginated structure-aware chunks with page and section metadata.",
        "input_schema_json": {
            "type": "object",
            "properties": {
                "document_id": {"type": "string"},
                "limit": {"type": "integer", "default": 20},
                "offset": {"type": "integer", "default": 0},
                "element_type": {"type": "string"},
                "page_number": {"type": "integer"},
            },
            "required": ["document_id"],
        },
    },
    {
        "name": "search_documents",
        "description": "Run hybrid pgvector + full-text RRF search across authorized project documents.",
        "input_schema_json": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "default": 5},
                "document_ids": {"type": "array", "items": {"type": "string"}},
                "element_types": {"type": "array", "items": {"type": "string"}},
                "page_numbers": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["query"],
        },
    },
    {
        "name": "query_documents",
        "description": "Generate a grounded RAG answer with exact document/page citations.",
        "input_schema_json": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "knowledge_base_id": {"type": "string"},
                "top_k": {"type": "integer", "default": 5},
                "document_ids": {"type": "array", "items": {"type": "string"}},
                "element_types": {"type": "array", "items": {"type": "string"}},
                "page_numbers": {"type": "array", "items": {"type": "integer"}},
                "model_id": {"type": "string"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "reprocess_document",
        "description": "Trigger re-extraction and re-indexing for an existing document.",
        "input_schema_json": {
            "type": "object",
            "properties": {
                "document_id": {"type": "string"},
                "process_async": {"type": "boolean", "default": True},
            },
            "required": ["document_id"],
        },
    },
]

_MATH_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}


def _eval_math_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_math_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval_math_node(node.operand)
    if isinstance(node, ast.BinOp) and type(node.op) in _MATH_OPS:
        left = _eval_math_node(node.left)
        right = _eval_math_node(node.right)
        return float(_MATH_OPS[type(node.op)](left, right))
    raise AppError("UNSAFE_EXPRESSION", "Only numeric arithmetic expressions are allowed.", 400)


def execute_builtin_tool(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if tool_name == "calculate":
        expr = str(arguments.get("expression", "")).strip()
        if not expr:
            raise AppError("MISSING_ARGUMENT", "Missing 'expression' argument.", 400)
        tree = ast.parse(expr, mode="eval")
        return {"expression": expr, "result": _eval_math_node(tree)}

    if tool_name == "extract_entities":
        text = str(arguments.get("text", ""))
        return {
            "emails": sorted(set(EMAIL_RE.findall(text))),
            "monetary_amounts": sorted(set(AMOUNT_RE.findall(text))),
            "dates": sorted(set(DATE_RE.findall(text))),
            "percentages": sorted(set(PERCENT_RE.findall(text))),
        }

    if tool_name == "json_query":
        data = arguments.get("data", {})
        path = str(arguments.get("path", ""))
        curr: Any = data
        for part in path.split("."):
            if isinstance(curr, dict) and part in curr:
                curr = curr[part]
            else:
                curr = None
                break
        return {"path": path, "value": curr}

    if tool_name == "export_excel":
        filename = str(arguments.get("filename") or "extracted_report.xlsx").strip()
        if not filename.lower().endswith(".xlsx"):
            filename = f"{filename}.xlsx"
        xlsx_bytes, rows_written, cols = build_excel_bytes(
            rows=arguments.get("rows", []),
            columns=arguments.get("columns"),
            sheet_name=str(arguments.get("sheet_name") or "Extracted Data"),
            summary_text=str(arguments.get("summary_text") or ""),
        )
        return {
            "filename": filename,
            "sheet_name": str(arguments.get("sheet_name") or "Extracted Data"),
            "rows_written": rows_written,
            "columns": cols,
            "size_bytes": len(xlsx_bytes),
        }

    raise AppError("UNKNOWN_BUILTIN_TOOL", f"Built-in tool '{tool_name}' not found.", 404)
