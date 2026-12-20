import type { Edge, Node } from "@xyflow/react";
import type { WorkflowGraphPayload, WorkflowNodeDTO, WorkflowEdgeDTO } from "@/types/platform";

export type StudioNodeKind =
  | "pdf"
  | "guardrail"
  | "summarizer"
  | "extractor"
  | "excel"
  | "llm"
  | "transform";

export interface StudioNodeConfig {
  // PDF Input
  fileId?: string;
  // Guardrail
  checkInjection?: boolean;
  checkSecrets?: boolean;
  checkPii?: boolean;
  guardAction?: "redact" | "block";
  maxChars?: number;
  // Agents & LLM
  agentId?: string;
  modelId?: string;
  prompt?: string;
  systemPrompt?: string;
  columnsHint?: string;
  // Excel Export
  excelFilename?: string;
  excelSheetName?: string;
  includeSummarySheet?: boolean;
  // Transform
  targetKey?: string;
  // n8n-style upstream mapping expression (e.g. "{{prev.clean_text}}")
  inputExpr?: string;
}

export interface StudioNodeData extends Record<string, unknown> {
  kind: StudioNodeKind;
  title: string;
  subtitle: string;
  accent: string;
  config: StudioNodeConfig;
  upstreamLabels?: string[];
  defaultInputExpr?: string;
  execStatus?: string;
  execMeta?: string;
  onConfigure?: (nodeId: string) => void;
  onDelete?: (nodeId: string) => void;
}

export interface StudioCatalogItem {
  kind: StudioNodeKind;
  title: string;
  shortLabel: string;
  subtitle: string;
  accent: string;
  backendNodeType: WorkflowNodeDTO["node_type"];
  outputFields: string[];
  defaultInputExpr: string;
}

export const STUDIO_NODE_CATALOG: StudioCatalogItem[] = [
  {
    kind: "pdf",
    title: "PDF / Document Input",
    shortLabel: "PDF",
    subtitle: "Load or upload PDF/DOCX text",
    accent: "#10b981",
    backendNodeType: "document_parser",
    outputFields: ["text", "file_id", "filename", "title"],
    defaultInputExpr: "{{inputs.file_id}}",
  },
  {
    kind: "guardrail",
    title: "First-Layer Guardrails",
    shortLabel: "Guard",
    subtitle: "Redact/block injection, PII & secrets",
    accent: "#f97316",
    backendNodeType: "guardrail",
    outputFields: ["clean_text", "text", "action_taken", "redactions"],
    defaultInputExpr: "{{prev.text}}",
  },
  {
    kind: "summarizer",
    title: "Summarizer Agent",
    shortLabel: "Sum",
    subtitle: "Condense previous node content",
    accent: "#3b82f6",
    backendNodeType: "agent",
    outputFields: ["answer", "model", "provider"],
    defaultInputExpr: "{{prev.clean_text}}",
  },
  {
    kind: "extractor",
    title: "Extractor Agent",
    shortLabel: "Extract",
    subtitle: "Extract JSON rows from upstream",
    accent: "#6366f1",
    backendNodeType: "agent",
    outputFields: ["answer", "model"],
    defaultInputExpr: "{{prev.answer}}",
  },
  {
    kind: "excel",
    title: "Excel Export Tool",
    shortLabel: "Excel",
    subtitle: "Save upstream rows to .xlsx",
    accent: "#a855f7",
    backendNodeType: "mcp_tool",
    outputFields: ["output.file_id", "output.filename", "output.rows_written"],
    defaultInputExpr: "{{prev.answer}}",
  },
  {
    kind: "llm",
    title: "Custom LLM Prompt",
    shortLabel: "LLM",
    subtitle: "Transform upstream text with AI",
    accent: "#0ea5e9",
    backendNodeType: "llm",
    outputFields: ["answer", "model", "provider"],
    defaultInputExpr: "{{prev.answer}}",
  },
  {
    kind: "transform",
    title: "Data Mapper",
    shortLabel: "Map",
    subtitle: "Remap fields from previous node",
    accent: "#14b8a6",
    backendNodeType: "data_transformation",
    outputFields: ["payload"],
    defaultInputExpr: "{{prev.answer}}",
  },
];

export function getCatalogMeta(kind: StudioNodeKind): StudioCatalogItem {
  return STUDIO_NODE_CATALOG.find((c) => c.kind === kind) || STUDIO_NODE_CATALOG[0];
}

export function defaultConfigForKind(kind: StudioNodeKind): StudioNodeConfig {
  switch (kind) {
    case "pdf":
      return { fileId: "", inputExpr: "{{inputs.file_id}}" };
    case "guardrail":
      return {
        checkInjection: true,
        checkSecrets: true,
        checkPii: true,
        guardAction: "redact",
        maxChars: 24000,
        inputExpr: "{{prev.text}}",
      };
    case "summarizer":
      return {
        agentId: "",
        modelId: "",
        prompt:
          "Summarize the upstream document concisely, highlighting purpose, key obligations, risks, dates, and financial figures.",
        inputExpr: "{{prev.clean_text}}",
      };
    case "extractor":
      return {
        agentId: "",
        modelId: "",
        columnsHint: "Category, KeyPoint, Value, Owner, RiskLevel",
        prompt:
          "Extract the most important structured items from the previous node data. Return ONLY a valid JSON array of objects with clear column keys.",
        inputExpr: "{{prev.answer}}",
      };
    case "excel":
      return {
        excelFilename: "extracted_summary.xlsx",
        excelSheetName: "Extracted Items",
        includeSummarySheet: true,
        inputExpr: "{{prev.answer}}",
      };
    case "llm":
      return {
        modelId: "",
        systemPrompt: "You are a helpful workflow processing node.",
        prompt: "Analyze and refine the previous node output:\n{{prev.answer}}",
        inputExpr: "{{prev.answer}}",
      };
    case "transform":
      return {
        targetKey: "payload",
        inputExpr: "{{prev.answer}}",
      };
  }
}

export function createStudioNode(
  kind: StudioNodeKind,
  position: { x: number; y: number },
  existingIds: Set<string>,
  customId?: string
): Node<StudioNodeData> {
  const meta = getCatalogMeta(kind);
  let id = customId || `${kind}_1`;
  if (!customId) {
    let idx = 1;
    while (existingIds.has(`${kind}_${idx}`)) {
      idx += 1;
    }
    id = `${kind}_${idx}`;
  }

  return {
    id,
    type: "studioNode",
    position,
    data: {
      kind,
      title: meta.title,
      subtitle: meta.subtitle,
      accent: meta.accent,
      config: defaultConfigForKind(kind),
      defaultInputExpr: meta.defaultInputExpr,
      upstreamLabels: [],
    },
  };
}

export function createDefaultStudioTemplate(): {
  nodes: Node<StudioNodeData>[];
  edges: Edge[];
} {
  const ids = new Set<string>();
  const pdf = createStudioNode("pdf", { x: 20, y: 80 }, ids, "pdf_1");
  ids.add(pdf.id);
  const guard = createStudioNode("guardrail", { x: 270, y: 80 }, ids, "guard_1");
  ids.add(guard.id);
  const sum = createStudioNode("summarizer", { x: 520, y: 80 }, ids, "sum_1");
  ids.add(sum.id);
  const ext = createStudioNode("extractor", { x: 270, y: 245 }, ids, "ext_1");
  ids.add(ext.id);
  const excel = createStudioNode("excel", { x: 520, y: 245 }, ids, "excel_1");
  ids.add(excel.id);

  return {
    nodes: [pdf, guard, sum, ext, excel],
    edges: [
      { id: "e-pdf-guard", source: "pdf_1", target: "guard_1", animated: true },
      { id: "e-guard-sum", source: "guard_1", target: "sum_1", animated: true },
      { id: "e-sum-ext", source: "sum_1", target: "ext_1", animated: true },
      { id: "e-ext-excel", source: "ext_1", target: "excel_1", animated: true },
    ],
  };
}

export function preferredOutputExprForKind(kind: StudioNodeKind): string {
  switch (kind) {
    case "pdf":
      return "{{prev.text}}";
    case "guardrail":
      return "{{prev.clean_text}}";
    case "summarizer":
    case "extractor":
    case "llm":
      return "{{prev.answer}}";
    case "transform":
      return "{{prev.payload}}";
    case "excel":
      return "{{prev.output}}";
  }
}

export function compileStudioGraph(params: {
  nodes: Node<StudioNodeData>[];
  edges: Edge[];
  fallbackFileId: string;
  fallbackModelId: string;
  resolvedAgentIds: Record<string, string>;
}): WorkflowGraphPayload {
  const { nodes, edges, fallbackFileId, fallbackModelId, resolvedAgentIds } = params;
  const nodeMap = new Map(nodes.map((n) => [n.id, n]));
  const incomingMap = new Map<string, Edge[]>();
  const outgoingMap = new Map<string, Edge[]>();
  for (const n of nodes) {
    incomingMap.set(n.id, []);
    outgoingMap.set(n.id, []);
  }
  for (const e of edges) {
    if (nodeMap.has(e.source) && nodeMap.has(e.target)) {
      incomingMap.get(e.target)?.push(e);
      outgoingMap.get(e.source)?.push(e);
    }
  }

  // BFS ancestors helper so Excel export can locate an upstream Summarizer automatically if present
  const getAncestors = (nodeId: string): string[] => {
    const visited = new Set<string>();
    const queue = [...(incomingMap.get(nodeId) || []).map((e) => e.source)];
    const order: string[] = [];
    while (queue.length > 0) {
      const curr = queue.shift()!;
      if (visited.has(curr)) continue;
      visited.add(curr);
      order.push(curr);
      for (const parentEdge of incomingMap.get(curr) || []) {
        queue.push(parentEdge.source);
      }
    }
    return order;
  };

  const wfNodes: WorkflowNodeDTO[] = [
    {
      node_key: "start_1",
      node_type: "start",
      label: "Start",
      position_x: -140,
      position_y: 120,
      config_json: {},
      input_mapping_json: {},
      output_mapping_json: {},
    },
  ];

  for (const n of nodes) {
    const { kind, title, config } = n.data;
    const meta = getCatalogMeta(kind);
    const incoming = incomingMap.get(n.id) || [];
    const primaryUpstream = incoming[0] ? nodeMap.get(incoming[0].source) : undefined;
    const autoExpr = primaryUpstream
      ? preferredOutputExprForKind(primaryUpstream.data.kind)
      : meta.defaultInputExpr;
    const chosenExpr = (config.inputExpr || "").trim() || autoExpr;

    let config_json: Record<string, unknown> = {};
    let input_mapping_json: Record<string, unknown> = {};

    if (kind === "pdf") {
      config_json = { file_id: config.fileId || fallbackFileId };
    } else if (kind === "guardrail") {
      config_json = {
        check_prompt_injection: config.checkInjection ?? true,
        check_secrets: config.checkSecrets ?? true,
        check_pii: config.checkPii ?? true,
        action: config.guardAction || "redact",
        max_chars: config.maxChars || 24000,
        input_text: chosenExpr,
      };
    } else if (kind === "summarizer") {
      const agentId = resolvedAgentIds[n.id] || config.agentId || "";
      config_json = { agent_id: agentId };
      input_mapping_json = {
        query: config.prompt || "Summarize the previous node content.",
        source_data: chosenExpr,
      };
    } else if (kind === "extractor") {
      const agentId = resolvedAgentIds[n.id] || config.agentId || "";
      config_json = { agent_id: agentId };
      input_mapping_json = {
        query: `${config.prompt || "Extract key structured items as JSON rows."} Columns: ${
          config.columnsHint || "Category, KeyPoint, Value"
        }`,
        source_data: chosenExpr,
      };
    } else if (kind === "excel") {
      const ancestors = getAncestors(n.id);
      const upstreamSummarizerId = ancestors.find(
        (id) => nodeMap.get(id)?.data.kind === "summarizer"
      );
      config_json = {
        tool_name: "export_excel",
        arguments: {
          rows: chosenExpr,
          filename: config.excelFilename || "extracted_summary.xlsx",
          sheet_name: config.excelSheetName || "Extracted Items",
          summary_text:
            config.includeSummarySheet !== false && upstreamSummarizerId
              ? `{{nodes.${upstreamSummarizerId}.answer}}`
              : "",
        },
      };
    } else if (kind === "llm") {
      config_json = {
        model_config_id: config.modelId || fallbackModelId,
        system_prompt: config.systemPrompt || "You are a helpful workflow node.",
        user_prompt: config.prompt || `Process previous node output:\n${chosenExpr}`,
      };
    } else if (kind === "transform") {
      config_json = {
        mapping: {
          [config.targetKey || "payload"]: chosenExpr,
        },
      };
    }

    wfNodes.push({
      node_key: n.id,
      node_type: meta.backendNodeType,
      label: title,
      position_x: n.position.x,
      position_y: n.position.y,
      config_json,
      input_mapping_json,
      output_mapping_json: {},
    });
  }

  wfNodes.push({
    node_key: "end_1",
    node_type: "end",
    label: "End",
    position_x: 920,
    position_y: 120,
    config_json: {},
    input_mapping_json: {},
    output_mapping_json: {},
  });

  const wfEdges: WorkflowEdgeDTO[] = [];
  let edgeCounter = 1;

  // Wire Start -> every root node (no incoming user edges)
  const rootNodes = nodes.filter((n) => (incomingMap.get(n.id) || []).length === 0);
  for (const r of rootNodes) {
    wfEdges.push({
      edge_key: `e_start_${edgeCounter++}`,
      source_node_key: "start_1",
      target_node_key: r.id,
      input_mapping_json: {},
      label: "",
    });
  }

  // User-created studio connections
  for (const e of edges) {
    if (!nodeMap.has(e.source) || !nodeMap.has(e.target)) continue;
    wfEdges.push({
      edge_key: e.id || `e_studio_${edgeCounter++}`,
      source_node_key: e.source,
      target_node_key: e.target,
      input_mapping_json: {},
      label: typeof e.label === "string" ? e.label : "",
    });
  }

  // Wire every leaf node (no outgoing user edges) -> End
  const leafNodes = nodes.filter((n) => (outgoingMap.get(n.id) || []).length === 0);
  for (const leaf of leafNodes) {
    wfEdges.push({
      edge_key: `e_end_${edgeCounter++}`,
      source_node_key: leaf.id,
      target_node_key: "end_1",
      input_mapping_json: {},
      label: "",
    });
  }

  return {
    max_iterations: 25,
    timeout_seconds: 300,
    cycle_policy: "disallow",
    input_schema_json: {},
    output_schema_json: {},
    graph_metadata_json: {
      studio_mode: "n8n_drag_drop",
      studio_nodes: nodes.map((n) => ({ id: n.id, kind: n.data.kind })),
    },
    nodes: wfNodes,
    edges: wfEdges,
  };
}
