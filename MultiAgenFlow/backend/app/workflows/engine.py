"""LangGraph-powered Multi-Agent Workflow Compiler and Backend Execution Engine."""

from __future__ import annotations

import ast
import json
import operator
import re
import time
from datetime import datetime, timezone
from typing import Any, TypedDict

import httpx
from langgraph.graph import END, StateGraph
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.executor import execute_agent_version
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.minio_client import get_object_bytes
from app.core.redis_client import get_redis_client
from app.files.extractor import extract_content
from app.guardrails.scanner import scan_and_sanitize_text
from app.mcp.gateway import invoke_tool_through_gateway
from app.models.agents import Agent, AgentVersion, LLMProvider, ModelConfiguration
from app.models.knowledge import Document, DocumentChunk, FileRecord, KnowledgeBase
from app.models.workflows import (
    Execution,
    ExecutionCheckpoint,
    ExecutionEvent,
    ExecutionStep,
    Workflow,
    WorkflowEdge,
    WorkflowNode,
    WorkflowVersion,
)
from app.observability.logging import get_logger
from app.orchestration.supervisor import run_supervisor_orchestration
from app.rag.retriever import query_knowledge_base
from app.services.llm_gateway import invoke_with_fallback, validate_provider_url

logger = get_logger("workflow_engine")

TEMPLATE_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")


class WorkflowGraphState(TypedDict):
    execution_id: str
    tenant_id: str
    workspace_id: str
    project_id: str
    workflow_id: str
    correlation_id: str
    inputs: dict[str, Any]
    node_outputs: dict[str, dict[str, Any]]
    shared_context: dict[str, Any]
    iteration_count: int
    max_iterations: int
    step_index: int
    total_tokens: int
    estimated_cost_usd: float
    status: str
    halted_at_node: str | None
    error_message: str | None


def _lookup_path(root: dict[str, Any], dotted: str) -> Any:
    curr: Any = root
    for part in dotted.split("."):
        if isinstance(curr, dict) and part in curr:
            curr = curr[part]
        else:
            return None
    return curr


def _render_template(
    template: Any,
    state: WorkflowGraphState,
    *,
    prev_data: dict[str, Any] | None = None,
    upstream_map: dict[str, dict[str, Any]] | None = None,
) -> Any:
    prev_scope = prev_data or {}
    lookup_root = {
        "inputs": state["inputs"],
        "context": state["shared_context"],
        "nodes": state["node_outputs"],
        "prev": prev_scope,
        "json": prev_scope,
        "upstream": upstream_map if upstream_map is not None else state["node_outputs"],
    }
    if isinstance(template, str):
        # Exact single placeholder preserves non-string types (dict/list/int)
        full_match = TEMPLATE_RE.fullmatch(template.strip())
        if full_match:
            val = _lookup_path(lookup_root, full_match.group(1))
            return val if val is not None else template
        return TEMPLATE_RE.sub(
            lambda m: str(_lookup_path(lookup_root, m.group(1)) or ""),
            template,
        )
    if isinstance(template, dict):
        return {
            k: _render_template(v, state, prev_data=prev_data, upstream_map=upstream_map)
            for k, v in template.items()
        }
    if isinstance(template, list):
        return [
            _render_template(item, state, prev_data=prev_data, upstream_map=upstream_map)
            for item in template
        ]
    return template


def _safe_eval_condition(expr: str | None, scope: dict[str, Any]) -> bool:
    if not expr or not expr.strip():
        return True
    cleaned = expr.strip()
    if cleaned.lower() in {"true", "default", "always", "else"}:
        return True
    if cleaned.lower() == "false":
        return False

    for op_str, fn in [
        ("==", operator.eq),
        ("!=", operator.ne),
        (">=", operator.ge),
        ("<=", operator.le),
        (">", operator.gt),
        ("<", operator.lt),
    ]:
        if op_str in cleaned:
            left_raw, right_raw = [p.strip() for p in cleaned.split(op_str, 1)]
            left_val = _lookup_path(scope, left_raw)
            if left_val is None and left_raw in scope:
                left_val = scope[left_raw]
            right_clean = right_raw.strip("\"'")
            if right_clean.lower() == "true":
                right_val: Any = True
            elif right_clean.lower() == "false":
                right_val = False
            else:
                try:
                    right_val = float(right_clean) if "." in right_clean else int(right_clean)
                except ValueError:
                    right_val = right_clean
            try:
                return bool(fn(left_val, right_val))
            except TypeError:
                return False

    if " contains " in cleaned:
        left_raw, right_raw = [p.strip() for p in cleaned.split(" contains ", 1)]
        left_val = _lookup_path(scope, left_raw)
        return right_raw.strip("\"'").lower() in str(left_val or "").lower()

    if cleaned.startswith("exists "):
        field_name = cleaned[7:].strip()
        return _lookup_path(scope, field_name) is not None

    return bool(_lookup_path(scope, cleaned))


def _safe_eval_ast_expression(code_expr: str, input_data: dict[str, Any]) -> Any:
    """Safely evaluate restricted Python expressions for data_transformation/code_execution."""
    tree = ast.parse(code_expr.strip(), mode="eval")
    allowed_nodes = (
        ast.Expression,
        ast.Dict,
        ast.List,
        ast.Tuple,
        ast.Set,
        ast.Constant,
        ast.Name,
        ast.Load,
        ast.Subscript,
        ast.Slice,
        ast.BinOp,
        ast.UnaryOp,
        ast.Compare,
        ast.BoolOp,
        ast.IfExp,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.Mod,
        ast.And,
        ast.Or,
        ast.Not,
        ast.Eq,
        ast.NotEq,
        ast.Lt,
        ast.LtE,
        ast.Gt,
        ast.GtE,
        ast.In,
        ast.NotIn,
        ast.Call,
        ast.Attribute,
    )
    safe_funcs = {"len": len, "str": str, "int": int, "float": float, "bool": bool, "min": min, "max": max, "sum": sum, "sorted": sorted}
    safe_methods = {"get", "keys", "values", "items", "lower", "upper", "strip", "split", "join"}

    for node in ast.walk(tree):
        if not isinstance(node, allowed_nodes):
            raise AppError(
                code="UNSAFE_CODE_EXPRESSION",
                message=f"Disallowed syntax '{type(node).__name__}' in code expression.",
                status_code=400,
            )
        if isinstance(node, ast.Attribute) and (
            node.attr.startswith("_") or node.attr not in safe_methods
        ):
            raise AppError(
                code="UNSAFE_CODE_EXPRESSION",
                message=f"Attribute '{node.attr}' is not permitted in sandboxed code node.",
                status_code=400,
            )
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id not in safe_funcs:
                raise AppError(
                    code="UNSAFE_CODE_EXPRESSION",
                    message=f"Function '{node.func.id}' is not permitted in sandboxed code node.",
                    status_code=400,
                )

    env = {"__builtins__": {}, **safe_funcs, "data": input_data, "inputs": input_data}
    return eval(compile(tree, "<sandbox>", "eval"), env, {})


async def _publish_event(
    session: AsyncSession,
    *,
    execution_id: str,
    tenant_id: str,
    event_type: str,
    node_key: str | None,
    message: str,
    payload: dict[str, Any] | None = None,
) -> None:
    evt = ExecutionEvent(
        execution_id=execution_id,
        tenant_id=tenant_id,
        event_type=event_type,
        node_key=node_key,
        message=message,
        payload_json=payload or {},
    )
    session.add(evt)
    await session.flush()

    try:
        redis = get_redis_client()
        await redis.publish(
            f"execution_events:{execution_id}",
            json.dumps(
                {
                    "id": evt.id,
                    "execution_id": execution_id,
                    "event_type": event_type,
                    "node_key": node_key,
                    "message": message,
                    "payload_json": payload or {},
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
            ),
        )
    except Exception:
        pass


async def _load_execution_and_graph(
    session: AsyncSession, execution_id: str
) -> tuple[Execution, WorkflowVersion, list[WorkflowNode], list[WorkflowEdge]]:
    execution = (
        await session.execute(select(Execution).where(Execution.id == execution_id))
    ).scalar_one()
    wf_ver = (
        await session.execute(
            select(WorkflowVersion).where(WorkflowVersion.id == execution.workflow_version_id)
        )
    ).scalar_one()
    nodes = list(
        (
            await session.execute(
                select(WorkflowNode).where(WorkflowNode.workflow_version_id == wf_ver.id)
            )
        )
        .scalars()
        .all()
    )
    edges = list(
        (
            await session.execute(
                select(WorkflowEdge).where(WorkflowEdge.workflow_version_id == wf_ver.id)
            )
        )
        .scalars()
        .all()
    )
    return execution, wf_ver, nodes, edges


def _collect_upstream_data(
    incoming_edges: list[WorkflowEdge],
    state: WorkflowGraphState,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    upstream_map: dict[str, dict[str, Any]] = {}
    prev_data: dict[str, Any] = {}
    for edge in incoming_edges:
        src_out = state["node_outputs"].get(edge.source_node_key)
        if not isinstance(src_out, dict):
            continue
        upstream_map[edge.source_node_key] = src_out
        if edge.input_mapping_json:
            for target_k, source_expr in edge.input_mapping_json.items():
                if isinstance(source_expr, str) and source_expr.startswith("{{"):
                    prev_data[target_k] = _render_template(source_expr, state)
                elif isinstance(source_expr, str) and source_expr in src_out:
                    prev_data[target_k] = src_out[source_expr]
                else:
                    prev_data[target_k] = _render_template(source_expr, state)
        else:
            prev_data.update(src_out)
        prev_data["_source_node"] = edge.source_node_key
    return prev_data, upstream_map


def _assemble_node_input(
    node: WorkflowNode,
    incoming_edges: list[WorkflowEdge],
    state: WorkflowGraphState,
) -> dict[str, Any]:
    prev_data, upstream_map = _collect_upstream_data(incoming_edges, state)
    assembled: dict[str, Any] = dict(state["inputs"])
    assembled.update(state["shared_context"])
    assembled.update(prev_data)

    if node.input_mapping_json:
        mapped = {
            target_k: _render_template(
                expr,
                state,
                prev_data=prev_data,
                upstream_map=upstream_map,
            )
            for target_k, expr in node.input_mapping_json.items()
        }
        assembled.update(mapped)

    return assembled


async def _execute_node_logic(
    session: AsyncSession,
    node: WorkflowNode,
    node_input: dict[str, Any],
    state: WorkflowGraphState,
) -> tuple[dict[str, Any], int, float, str | None]:
    """Execute a single workflow node and return (output_dict, tokens, cost_usd, agent_id)."""
    ntype = node.node_type
    cfg = node.config_json or {}

    if ntype == "start":
        return dict(state["inputs"]), 0, 0.0, None

    if ntype == "end":
        output = (
            _render_template(cfg["output_template"], state)
            if "output_template" in cfg
            else dict(node_input)
        )
        if not isinstance(output, dict):
            output = {"result": output}
        return output, 0, 0.0, None

    if ntype in {"agent", "supervisor"}:
        agent_id = cfg.get("agent_id")
        if not agent_id:
            raise AppError("MISSING_AGENT_ID", f"Node '{node.node_key}' has no agent_id.", 400)
        worker_ids = list(cfg.get("worker_agent_ids") or [])
        if ntype == "supervisor" and worker_ids:
            out_dict, tokens, cost = await run_supervisor_orchestration(
                session,
                tenant_id=state["tenant_id"],
                workflow_id=state["workflow_id"],
                execution_id=state["execution_id"],
                supervisor_agent_id=agent_id,
                worker_agent_ids=worker_ids,
                node_input=node_input,
                delegation_mode=str(cfg.get("delegation_mode", "sequential")),
                max_handoffs=int(cfg.get("max_handoffs", 5)),
            )
            return out_dict, tokens, cost, agent_id

        agent = (
            await session.execute(
                select(Agent).where(Agent.id == agent_id, Agent.tenant_id == state["tenant_id"])
            )
        ).scalar_one_or_none()
        if agent is None:
            raise AppError("AGENT_NOT_FOUND", f"Authorized agent '{agent_id}' not found.", 404)
        ver_num = agent.published_version or agent.current_version
        ver = (
            await session.execute(
                select(AgentVersion).where(
                    AgentVersion.agent_id == agent.id, AgentVersion.version_number == ver_num
                )
            )
        ).scalar_one()
        run = await execute_agent_version(
            session,
            agent=agent,
            version=ver,
            input_payload=node_input,
            workflow_id=state["workflow_id"],
            parent_execution_id=state["execution_id"],
        )
        if run.status == "failed":
            raise AppError(
                "AGENT_EXECUTION_FAILED",
                run.error_message or f"Agent '{agent.name}' failed.",
                502,
            )
        return dict(run.output_payload_json), run.total_tokens, run.estimated_cost_usd, agent.id

    if ntype == "llm":
        model_id = cfg.get("model_config_id")
        row = (
            await session.execute(
                select(LLMProvider, ModelConfiguration)
                .join(ModelConfiguration, ModelConfiguration.provider_id == LLMProvider.id)
                .where(
                    ModelConfiguration.id == model_id,
                    ModelConfiguration.tenant_id == state["tenant_id"],
                )
            )
        ).first()
        if row is None:
            raise AppError("MODEL_NOT_FOUND", "Configured model_config_id not found.", 404)
        sys_prompt = str(
            _render_template(
                cfg.get("system_prompt", "You are a helpful AI node."),
                state,
                prev_data=node_input,
            )
        )
        user_prompt = str(
            _render_template(
                cfg.get("user_prompt", json.dumps(node_input, ensure_ascii=False)),
                state,
                prev_data=node_input,
            )
        )
        res = await invoke_with_fallback(
            primary=(row[0], row[1]),
            fallback=None,
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=float(cfg.get("temperature", 0.2)),
            max_tokens=int(cfg.get("max_tokens", 1024)),
            timeout_seconds=int(cfg.get("timeout_seconds", 60)),
        )
        return (
            {"answer": res.content, "model": res.model_name, "provider": res.provider_name},
            res.total_tokens,
            res.estimated_cost_usd,
            None,
        )

    if ntype == "knowledge_retrieval":
        kb_id = cfg.get("knowledge_base_id")
        kb = (
            await session.execute(
                select(KnowledgeBase).where(
                    KnowledgeBase.id == kb_id,
                    KnowledgeBase.tenant_id == state["tenant_id"],
                    KnowledgeBase.project_id == state["project_id"],
                )
            )
        ).scalar_one_or_none()
        if kb is None:
            raise AppError("KB_NOT_FOUND", f"Authorized Knowledge Base '{kb_id}' not found.", 404)
        query_str = str(
            _render_template(
                cfg.get("query_template", "{{inputs.query}}"),
                state,
                prev_data=node_input,
            )
            or node_input.get("query")
            or ""
        )
        hits = await query_knowledge_base(
            session, kb=kb, query=query_str, top_k=int(cfg.get("top_k", kb.top_k))
        )
        return (
            {
                "query": query_str,
                "chunks": [h.model_dump() for h in hits],
                "context_text": "\n\n".join(h.content for h in hits),
            },
            0,
            0.0,
            None,
        )

    if ntype in {"file_input", "document_parser"}:
        file_id = cfg.get("file_id") or node_input.get("file_id")
        if not file_id:
            return {"file_id": None, "text": "", "chunks": []}, 0, 0.0, None
        doc = (
            await session.execute(
                select(Document).where(
                    Document.file_id == file_id,
                    Document.tenant_id == state["tenant_id"],
                    Document.project_id == state["project_id"],
                )
            )
        ).scalar_one_or_none()
        if doc is not None:
            chunks = (
                await session.execute(
                    select(DocumentChunk)
                    .where(DocumentChunk.document_id == doc.id)
                    .order_by(DocumentChunk.chunk_index.asc())
                    .limit(40)
                )
            ).scalars().all()
            if chunks:
                return (
                    {
                        "file_id": doc.file_id,
                        "document_id": doc.id,
                        "title": doc.title,
                        "text": "\n".join(c.content for c in chunks),
                        "chunk_count": doc.chunk_count,
                    },
                    0,
                    0.0,
                    None,
                )

        f_rec = (
            await session.execute(
                select(FileRecord).where(
                    FileRecord.id == file_id, FileRecord.tenant_id == state["tenant_id"]
                )
            )
        ).scalar_one_or_none()
        if f_rec is None:
            raise AppError("FILE_NOT_FOUND", f"Authorized file '{file_id}' not found.", 404)

        extracted_text = ""
        try:
            raw_bytes = get_object_bytes(
                bucket=f_rec.storage_bucket or get_settings().minio_default_bucket,
                object_key=f_rec.storage_key,
            )
            extracted = extract_content(
                filename=f_rec.filename,
                extension=f_rec.file_extension,
                data=raw_bytes,
            )
            extracted_text = extracted.text
        except Exception as exc:
            logger.warning("inline_file_extract_failed", file_id=f_rec.id, error=str(exc))

        return (
            {
                "file_id": f_rec.id,
                "filename": f_rec.filename,
                "title": f_rec.original_filename,
                "status": f_rec.processing_status,
                "text": extracted_text,
            },
            0,
            0.0,
            None,
        )

    if ntype == "guardrail":
        source_text = str(
            _render_template(cfg.get("input_text", ""), state, prev_data=node_input)
            or node_input.get("clean_text")
            or node_input.get("text")
            or node_input.get("answer")
            or json.dumps(node_input, ensure_ascii=False)
        )
        res = scan_and_sanitize_text(source_text, policy=cfg)
        result_dict = res.to_dict()
        result_dict["text"] = res.clean_text
        return result_dict, 0, 0.0, None

    if ntype == "api_request":
        if state["shared_context"].get("__replay_mode") and not state["shared_context"].get(
            "__allow_side_effects"
        ):
            return {
                "skipped_replay_side_effect": True,
                "node_key": node.node_key,
                "message": "External api_request skipped during safe replay (allow_side_effects=false).",
            }, 0, 0.0, None
        url = validate_provider_url(str(_render_template(cfg.get("url", ""), state)))
        if not url:
            raise AppError("MISSING_API_URL", "API Request node requires a valid URL.", 400)
        method = str(cfg.get("method", "GET")).upper()
        req_body = _render_template(cfg.get("body", {}), state) if method in {"POST", "PUT", "PATCH"} else None
        async with httpx.AsyncClient(timeout=float(cfg.get("timeout_seconds", 15))) as client:
            resp = await client.request(method, url, json=req_body)
            try:
                body_out: Any = resp.json()
            except Exception:
                body_out = resp.text[:4000]
            return {"status_code": resp.status_code, "response": body_out}, 0, 0.0, None

    if ntype == "data_transformation":
        mapping = cfg.get("mapping", {})
        if mapping:
            transformed = _render_template(mapping, state, prev_data=node_input)
            return (transformed if isinstance(transformed, dict) else {"value": transformed}), 0, 0.0, None
        return dict(node_input), 0, 0.0, None

    if ntype == "code_execution":
        expr = str(cfg.get("expression", "data"))
        val = _safe_eval_ast_expression(expr, node_input)
        return (val if isinstance(val, dict) else {"result": val}), 0, 0.0, None

    if ntype in {"conditional_branch", "router", "parallel_execution", "merge", "loop", "retry", "error_handler"}:
        return {**node_input, "control_node": ntype}, 0, 0.0, None

    if ntype == "mcp_tool":
        if state["shared_context"].get("__replay_mode") and not state["shared_context"].get(
            "__allow_side_effects"
        ):
            return {
                "skipped_replay_side_effect": True,
                "tool_name": cfg.get("tool_name", "unassigned"),
                "message": "External mcp_tool skipped during safe replay (allow_side_effects=false).",
            }, 0, 0.0, None
        tool_name = str(cfg.get("tool_name", "")).strip()
        if not tool_name:
            raise AppError("MISSING_TOOL_NAME", f"MCP Tool node '{node.node_key}' requires tool_name.", 400)
        rendered_args = _render_template(cfg.get("arguments", {}), state, prev_data=node_input)
        if not isinstance(rendered_args, dict):
            rendered_args = {"input": rendered_args}
        if tool_name == "export_excel":
            raw_rows = rendered_args.get("rows")
            if not raw_rows or (isinstance(raw_rows, str) and raw_rows.strip().startswith("{{")):
                rendered_args["rows"] = (
                    node_input.get("rows")
                    or node_input.get("answer")
                    or node_input.get("clean_text")
                    or node_input.get("text")
                    or node_input
                )
            raw_summary = rendered_args.get("summary_text")
            if isinstance(raw_summary, str) and raw_summary.strip().startswith("{{"):
                rendered_args["summary_text"] = node_input.get("summary") or ""
        tool_exec = await invoke_tool_through_gateway(
            session,
            tenant_id=state["tenant_id"],
            workspace_id=state["workspace_id"],
            project_id=state["project_id"],
            tool_name=tool_name,
            arguments=rendered_args,
            execution_id=state["execution_id"],
            mcp_tool_id=cfg.get("mcp_tool_id"),
            allowed_mcp_servers=cfg.get("allowed_mcp_servers"),
            approval_granted=bool(
                cfg.get("approval_granted")
                or state["shared_context"].get(f"__approved_{node.node_key}")
            ),
        )
        return {
            "tool_execution_id": tool_exec.id,
            "tool_name": tool_exec.tool_name,
            "status": tool_exec.status,
            "output": tool_exec.output_payload_json,
        }, 0, 0.0, None

    if ntype == "human_approval":
        return {
            "approval_prompt": cfg.get("prompt", "Human approval required to continue workflow."),
            "approved": bool(state["shared_context"].get(f"__approved_{node.node_key}", False)),
        }, 0, 0.0, None

    return dict(node_input), 0, 0.0, None


async def run_workflow_execution(
    session: AsyncSession,
    *,
    execution_id: str,
    resume_from_node: str | None = None,
) -> Execution:
    """Compile the workflow version into a LangGraph StateGraph and execute it with checkpoints."""
    execution, wf_ver, nodes, edges = await _load_execution_and_graph(session, execution_id)

    node_map = {n.node_key: n for n in nodes}
    incoming_map: dict[str, list[WorkflowEdge]] = {n.node_key: [] for n in nodes}
    outgoing_map: dict[str, list[WorkflowEdge]] = {n.node_key: [] for n in nodes}
    for e in edges:
        if e.source_node_key in outgoing_map:
            outgoing_map[e.source_node_key].append(e)
        if e.target_node_key in incoming_map:
            incoming_map[e.target_node_key].append(e)

    start_node = next((n for n in nodes if n.node_type == "start"), None)
    if start_node is None:
        raise AppError("INVALID_WORKFLOW", "Workflow does not contain a start node.", 400)

    execution.status = "running"
    if execution.started_at is None:
        execution.started_at = datetime.now(timezone.utc)
    await _publish_event(
        session,
        execution_id=execution.id,
        tenant_id=execution.tenant_id,
        event_type="execution_resumed" if resume_from_node else "execution_started",
        node_key=resume_from_node or start_node.node_key,
        message="LangGraph workflow execution started",
    )
    await session.commit()

    # Build LangGraph StateGraph dynamically from persisted WorkflowNode/WorkflowEdge rows
    graph = StateGraph(WorkflowGraphState)

    def make_node_runner(wf_node: WorkflowNode):
        async def _run_node(state: WorkflowGraphState) -> dict[str, Any]:
            # Check cancellation
            latest_exec = (
                await session.execute(select(Execution.status).where(Execution.id == execution.id))
            ).scalar_one()
            if latest_exec == "cancelled":
                return {"status": "cancelled", "halted_at_node": wf_node.node_key}

            if state["iteration_count"] >= state["max_iterations"]:
                return {
                    "status": "failed",
                    "error_message": f"Execution exceeded max_iterations ({state['max_iterations']}).",
                }

            # HITL pause check
            if wf_node.node_type == "human_approval" and not state["shared_context"].get(
                f"__approved_{wf_node.node_key}"
            ):
                await _publish_event(
                    session,
                    execution_id=execution.id,
                    tenant_id=execution.tenant_id,
                    event_type="approval_requested",
                    node_key=wf_node.node_key,
                    message=wf_node.config_json.get(
                        "prompt", f"Human approval required at '{wf_node.label}'"
                    ),
                )
                step_idx = state["step_index"] + 1
                session.add(
                    ExecutionCheckpoint(
                        execution_id=execution.id,
                        tenant_id=execution.tenant_id,
                        step_index=step_idx,
                        node_key=wf_node.node_key,
                        state_snapshot_json={
                            "inputs": state["inputs"],
                            "node_outputs": state["node_outputs"],
                            "shared_context": state["shared_context"],
                        },
                    )
                )
                await session.commit()
                return {
                    "status": "waiting_approval",
                    "halted_at_node": wf_node.node_key,
                    "step_index": step_idx,
                }

            node_input = _assemble_node_input(wf_node, incoming_map[wf_node.node_key], state)
            step = ExecutionStep(
                execution_id=execution.id,
                tenant_id=execution.tenant_id,
                node_key=wf_node.node_key,
                node_type=wf_node.node_type,
                status="running",
                iteration=state["iteration_count"] + 1,
                input_payload_json=node_input,
            )
            session.add(step)
            await _publish_event(
                session,
                execution_id=execution.id,
                tenant_id=execution.tenant_id,
                event_type="node_started",
                node_key=wf_node.node_key,
                message=f"Executing {wf_node.node_type} node '{wf_node.label}'",
            )
            await session.commit()

            t0 = time.perf_counter()
            try:
                out_dict, tokens, cost, agent_id = await _execute_node_logic(
                    session, wf_node, node_input, state
                )
                dur_ms = int((time.perf_counter() - t0) * 1000)

                step.status = "completed"
                step.agent_id = agent_id
                step.output_payload_json = out_dict
                step.total_tokens = tokens
                step.estimated_cost_usd = cost
                step.duration_ms = dur_ms
                step.completed_at = datetime.now(timezone.utc)

                new_outputs = dict(state["node_outputs"])
                new_outputs[wf_node.node_key] = out_dict

                new_shared = dict(state["shared_context"])
                if wf_node.output_mapping_json:
                    for shared_k, out_field in wf_node.output_mapping_json.items():
                        if isinstance(out_field, str) and out_field in out_dict:
                            new_shared[shared_k] = out_dict[out_field]
                        else:
                            new_shared[shared_k] = out_dict
                else:
                    new_shared.update(out_dict)

                next_step_idx = state["step_index"] + 1
                session.add(
                    ExecutionCheckpoint(
                        execution_id=execution.id,
                        tenant_id=execution.tenant_id,
                        step_index=next_step_idx,
                        node_key=wf_node.node_key,
                        state_snapshot_json={
                            "inputs": state["inputs"],
                            "node_outputs": new_outputs,
                            "shared_context": new_shared,
                        },
                    )
                )
                await _publish_event(
                    session,
                    execution_id=execution.id,
                    tenant_id=execution.tenant_id,
                    event_type="node_completed",
                    node_key=wf_node.node_key,
                    message=f"Completed '{wf_node.label}' in {dur_ms}ms",
                    payload={"tokens": tokens, "duration_ms": dur_ms},
                )
                await session.commit()

                return {
                    "node_outputs": new_outputs,
                    "shared_context": new_shared,
                    "iteration_count": state["iteration_count"] + 1,
                    "step_index": next_step_idx,
                    "total_tokens": state["total_tokens"] + tokens,
                    "estimated_cost_usd": round(state["estimated_cost_usd"] + cost, 6),
                }
            except Exception as exc:
                dur_ms = int((time.perf_counter() - t0) * 1000)
                step.status = "failed"
                step.error_message = str(exc)
                step.duration_ms = dur_ms
                step.completed_at = datetime.now(timezone.utc)
                await _publish_event(
                    session,
                    execution_id=execution.id,
                    tenant_id=execution.tenant_id,
                    event_type="node_failed",
                    node_key=wf_node.node_key,
                    message=str(exc),
                )
                await session.commit()
                return {
                    "status": "failed",
                    "error_message": str(exc),
                    "halted_at_node": wf_node.node_key,
                }

        return _run_node

    for wf_node in nodes:
        graph.add_node(wf_node.node_key, make_node_runner(wf_node))

    entry_key = resume_from_node or start_node.node_key
    graph.set_entry_point(entry_key)

    for wf_node in nodes:
        out_edges = outgoing_map[wf_node.node_key]
        if wf_node.node_type == "end" or not out_edges:
            graph.add_edge(wf_node.node_key, END)
            continue

        if len(out_edges) == 1 and not out_edges[0].condition_expr:
            target = out_edges[0].target_node_key

            def make_guard_router(src_key: str, tgt_key: str):
                def _route(state: WorkflowGraphState) -> str:
                    if state["status"] in {"failed", "cancelled", "waiting_approval"}:
                        return END
                    return tgt_key

                return _route

            graph.add_conditional_edges(
                wf_node.node_key,
                make_guard_router(wf_node.node_key, target),
                {target: target, END: END},
            )
        else:
            target_map = {e.target_node_key: e.target_node_key for e in out_edges}
            target_map[END] = END

            def make_cond_router(src_key: str, candidate_edges: list[WorkflowEdge]):
                def _cond_route(state: WorkflowGraphState) -> str:
                    if state["status"] in {"failed", "cancelled", "waiting_approval"}:
                        return END
                    scope = {
                        **state["inputs"],
                        **state["shared_context"],
                        **state["node_outputs"].get(src_key, {}),
                        "nodes": state["node_outputs"],
                    }
                    # Evaluate explicit non-default conditions first, then fallback edge
                    fallback_target: str | None = None
                    for edge in candidate_edges:
                        expr = (edge.condition_expr or "").strip()
                        if not expr or expr.lower() in {"default", "else"}:
                            fallback_target = edge.target_node_key
                            continue
                        if _safe_eval_condition(expr, scope):
                            return edge.target_node_key
                    return fallback_target or END

                return _cond_route

            graph.add_conditional_edges(
                wf_node.node_key,
                make_cond_router(wf_node.node_key, out_edges),
                target_map,
            )

    compiled = graph.compile()

    initial_state: WorkflowGraphState = {
        "execution_id": execution.id,
        "tenant_id": execution.tenant_id,
        "workspace_id": execution.workspace_id,
        "project_id": execution.project_id,
        "workflow_id": execution.workflow_id,
        "correlation_id": execution.correlation_id,
        "inputs": dict(execution.input_payload_json or {}),
        "node_outputs": dict((execution.state_json or {}).get("node_outputs", {})),
        "shared_context": dict((execution.state_json or {}).get("shared_context", {})),
        "iteration_count": 0,
        "max_iterations": wf_ver.max_iterations,
        "step_index": int((execution.state_json or {}).get("step_index", 0)),
        "total_tokens": execution.total_tokens,
        "estimated_cost_usd": execution.estimated_cost_usd,
        "status": "running",
        "halted_at_node": None,
        "error_message": None,
    }

    t_start = time.perf_counter()
    final_state = await compiled.ainvoke(
        initial_state,
        config={"recursion_limit": max(25, wf_ver.max_iterations * 2)},
    )
    total_dur = int((time.perf_counter() - t_start) * 1000)

    final_status = final_state["status"]
    if final_status == "running":
        final_status = "completed"

    execution.status = final_status
    execution.state_json = {
        "node_outputs": final_state["node_outputs"],
        "shared_context": final_state["shared_context"],
        "step_index": final_state["step_index"],
        "halted_at_node": final_state.get("halted_at_node"),
    }
    execution.total_tokens = final_state["total_tokens"]
    execution.estimated_cost_usd = final_state["estimated_cost_usd"]
    execution.duration_ms += total_dur
    execution.error_message = final_state.get("error_message")

    end_nodes = [n.node_key for n in nodes if n.node_type == "end"]
    end_out = next(
        (final_state["node_outputs"][k] for k in end_nodes if k in final_state["node_outputs"]),
        final_state["shared_context"],
    )
    execution.output_payload_json = end_out if isinstance(end_out, dict) else {"result": end_out}

    if final_status in {"completed", "failed", "cancelled"}:
        execution.completed_at = datetime.now(timezone.utc)

    await _publish_event(
        session,
        execution_id=execution.id,
        tenant_id=execution.tenant_id,
        event_type=f"execution_{final_status}",
        node_key=final_state.get("halted_at_node"),
        message=execution.error_message or f"Workflow {final_status}",
        payload={"total_tokens": execution.total_tokens, "duration_ms": execution.duration_ms},
    )
    await session.commit()
    await session.refresh(execution)
    return execution
