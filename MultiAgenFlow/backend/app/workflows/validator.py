"""Workflow DAG, cycle policy, node configuration, and edge mapping validator."""

from __future__ import annotations

from collections import defaultdict, deque

from app.schemas.workflows import (
    WorkflowEdgeInput,
    WorkflowNodeInput,
    WorkflowValidationIssue,
    WorkflowValidationResponse,
)
from app.services.llm_gateway import validate_provider_url


def validate_workflow_graph(
    *,
    nodes: list[WorkflowNodeInput],
    edges: list[WorkflowEdgeInput],
    cycle_policy: str = "disallow",
    max_iterations: int = 25,
) -> WorkflowValidationResponse:
    """Validate structural integrity, reachability, cycle policies, and node configs."""
    issues: list[WorkflowValidationIssue] = []

    if not nodes:
        issues.append(
            WorkflowValidationIssue(
                severity="error",
                code="EMPTY_WORKFLOW",
                message="Workflow must contain at least a Start node and an End node.",
            )
        )
        return WorkflowValidationResponse(valid=False, issues=issues)

    node_map: dict[str, WorkflowNodeInput] = {}
    for n in nodes:
        if n.node_key in node_map:
            issues.append(
                WorkflowValidationIssue(
                    severity="error",
                    code="DUPLICATE_NODE_KEY",
                    message=f"Duplicate node_key '{n.node_key}'.",
                    node_key=n.node_key,
                )
            )
        node_map[n.node_key] = n

    starts = [n for n in nodes if n.node_type == "start"]
    ends = [n for n in nodes if n.node_type == "end"]
    if len(starts) != 1:
        issues.append(
            WorkflowValidationIssue(
                severity="error",
                code="INVALID_START_COUNT",
                message=f"Workflow must have exactly 1 start node (found {len(starts)}).",
            )
        )
    if len(ends) < 1:
        issues.append(
            WorkflowValidationIssue(
                severity="error",
                code="MISSING_END_NODE",
                message="Workflow must have at least 1 end node.",
            )
        )

    adj: dict[str, list[str]] = defaultdict(list)
    indegree: dict[str, int] = {k: 0 for k in node_map}

    for e in edges:
        if e.source_node_key not in node_map or e.target_node_key not in node_map:
            issues.append(
                WorkflowValidationIssue(
                    severity="error",
                    code="ORPHAN_EDGE",
                    message=f"Edge '{e.edge_key}' references unknown node(s).",
                    edge_key=e.edge_key,
                )
            )
            continue
        if e.source_node_key == e.target_node_key:
            issues.append(
                WorkflowValidationIssue(
                    severity="error",
                    code="SELF_LOOP",
                    message=f"Self-loop edge on '{e.source_node_key}' is not permitted.",
                    edge_key=e.edge_key,
                )
            )
            continue
        adj[e.source_node_key].append(e.target_node_key)
        indegree[e.target_node_key] += 1

    # Reachability from start node
    if len(starts) == 1:
        visited: set[str] = set()
        queue = deque([starts[0].node_key])
        while queue:
            curr = queue.popleft()
            if curr in visited:
                continue
            visited.add(curr)
            for nxt in adj[curr]:
                if nxt not in visited:
                    queue.append(nxt)
        for n in nodes:
            if n.node_key not in visited:
                issues.append(
                    WorkflowValidationIssue(
                        severity="warning",
                        code="UNREACHABLE_NODE",
                        message=f"Node '{n.label}' ({n.node_key}) is not reachable from Start.",
                        node_key=n.node_key,
                    )
                )

    # Kahn topological sort to detect cycles
    indeg_copy = dict(indegree)
    zero_q = deque([k for k, d in indeg_copy.items() if d == 0])
    processed = 0
    while zero_q:
        curr = zero_q.popleft()
        processed += 1
        for nxt in adj[curr]:
            indeg_copy[nxt] -= 1
            if indeg_copy[nxt] == 0:
                zero_q.append(nxt)

    has_cycle = processed < len(node_map)
    if has_cycle:
        if cycle_policy == "disallow":
            issues.append(
                WorkflowValidationIssue(
                    severity="error",
                    code="CYCLE_DISALLOWED",
                    message="Cycle detected in workflow graph while cycle_policy is 'disallow'.",
                )
            )
        else:
            has_loop_ctrl = any(n.node_type in {"loop", "retry"} for n in nodes)
            if not has_loop_ctrl or max_iterations < 1:
                issues.append(
                    WorkflowValidationIssue(
                        severity="error",
                        code="UNBOUNDED_CYCLE",
                        message="Bounded cycles require at least one 'loop' or 'retry' node and max_iterations >= 1.",
                    )
                )

    # Node-specific configuration validation
    for n in nodes:
        cfg = n.config_json or {}
        if n.node_type in {"agent", "supervisor"} and not cfg.get("agent_id"):
            issues.append(
                WorkflowValidationIssue(
                    severity="error",
                    code="MISSING_AGENT_ID",
                    message=f"Node '{n.label}' ({n.node_type}) must select an agent.",
                    node_key=n.node_key,
                )
            )
        elif n.node_type == "knowledge_retrieval" and not cfg.get("knowledge_base_id"):
            issues.append(
                WorkflowValidationIssue(
                    severity="error",
                    code="MISSING_KB_ID",
                    message=f"Knowledge Retrieval node '{n.label}' must select a knowledge base.",
                    node_key=n.node_key,
                )
            )
        elif n.node_type == "api_request":
            url = cfg.get("url")
            if not url:
                issues.append(
                    WorkflowValidationIssue(
                        severity="error",
                        code="MISSING_API_URL",
                        message=f"API Request node '{n.label}' requires a target URL.",
                        node_key=n.node_key,
                    )
                )
            else:
                try:
                    validate_provider_url(str(url))
                except Exception as exc:
                    issues.append(
                        WorkflowValidationIssue(
                            severity="error",
                            code="INVALID_API_URL",
                            message=str(exc),
                            node_key=n.node_key,
                        )
                    )

    has_errors = any(i.severity == "error" for i in issues)
    return WorkflowValidationResponse(valid=not has_errors, issues=issues)
