"use client";

import React, { useCallback, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  addEdge,
  useEdgesState,
  useNodesState,
  type Connection,
  type Edge,
  type Node,
  type ReactFlowInstance,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  ArrowRight,
  Bot,
  Download,
  FileSpreadsheet,
  FileText,
  GripVertical,
  Link2,
  Play,
  Plus,
  RotateCcw,
  Save,
  ShieldCheck,
  Sparkles,
  Trash2,
  Unlink,
  UploadCloud,
} from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
} from "@/components/ui/primitives";
import {
  compileStudioGraph,
  createDefaultStudioTemplate,
  createStudioNode,
  getCatalogMeta,
  preferredOutputExprForKind,
  STUDIO_NODE_CATALOG,
  type StudioNodeConfig,
  type StudioNodeData,
  type StudioNodeKind,
} from "@/features/multi-agent-flow/studio-graph";
import { StudioFlowNode } from "@/features/multi-agent-flow/studio-node";
import { useProjectScope } from "@/hooks/use-project-scope";
import {
  agentsApi,
  ApiClientError,
  executionsApi,
  filesApi,
  providersApi,
  workflowsApi,
} from "@/services/api";
import { useUIStore } from "@/stores/ui-store";
import type { ExecutionItem } from "@/types/platform";

const nodeTypes = { studioNode: StudioFlowNode };

function toSlug(v: string) {
  return v.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

export default function MultiAgentFlowPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const { activeWorkspaceId, activeProjectId } = useProjectScope();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const canvasWrapperRef = useRef<HTMLDivElement | null>(null);
  const rfInstanceRef = useRef<ReactFlowInstance<Node<StudioNodeData>, Edge> | null>(null);

  const defaultTemplate = useMemo(() => createDefaultStudioTemplate(), []);
  const [nodes, setNodes, onNodesChange] = useNodesState<Node<StudioNodeData>>(
    defaultTemplate.nodes
  );
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>(defaultTemplate.edges);

  const [selectedNodeId, setSelectedNodeId] = useState<string>("pdf_1");
  const [viewMode, setViewMode] = useState<"node" | "results">("node");
  const [flowName, setFlowName] = useState("PDF Guardrail -> Summarize -> Excel Flow");
  const [savedWorkflowId, setSavedWorkflowId] = useState<string | null>(null);
  const [lastExecution, setLastExecution] = useState<ExecutionItem | null>(null);

  const filesQuery = useQuery({
    queryKey: ["files", activeProjectId],
    queryFn: () => filesApi.list({ project_id: activeProjectId || undefined }),
    enabled: Boolean(activeProjectId),
  });

  const agentsQuery = useQuery({
    queryKey: ["agents", activeProjectId],
    queryFn: () => agentsApi.list({ project_id: activeProjectId || undefined }),
    enabled: Boolean(activeProjectId),
  });

  const providersQuery = useQuery({
    queryKey: ["model-providers"],
    queryFn: providersApi.list,
  });

  const allModels = useMemo(
    () =>
      (providersQuery.data || []).flatMap((p) =>
        p.models
          .filter((m) => m.model_type === "chat")
          .map((m) => ({
            id: m.id,
            label: `${p.name} · ${m.model_name}`,
          }))
      ),
    [providersQuery.data]
  );

  const fallbackModelId = allModels[0]?.id || "";
  const fallbackFileId = filesQuery.data?.[0]?.id || "";

  const deleteNode = useCallback(
    (nodeId: string) => {
      setNodes((prev) => prev.filter((n) => n.id !== nodeId));
      setEdges((prev) => prev.filter((e) => e.source !== nodeId && e.target !== nodeId));
      setSelectedNodeId((curr) => (curr === nodeId ? "" : curr));
    },
    [setNodes, setEdges]
  );

  const updateNodeConfig = useCallback(
    (nodeId: string, patch: Partial<StudioNodeConfig>) => {
      setNodes((prev) =>
        prev.map((n) =>
          n.id === nodeId
            ? {
                ...n,
                data: {
                  ...n.data,
                  config: { ...n.data.config, ...patch },
                },
              }
            : n
        )
      );
    },
    [setNodes]
  );

  const updateNodeTitle = useCallback(
    (nodeId: string, title: string) => {
      setNodes((prev) =>
        prev.map((n) => (n.id === nodeId ? { ...n, data: { ...n.data, title } } : n))
      );
    },
    [setNodes]
  );

  const addNodeToCanvas = useCallback(
    (kind: StudioNodeKind, position?: { x: number; y: number }) => {
      const existingIds = new Set(nodes.map((n) => n.id));
      const pos = position || {
        x: 90 + (nodes.length % 4) * 190,
        y: 85 + Math.floor(nodes.length / 4) * 155,
      };
      const created = createStudioNode(kind, pos, existingIds);
      setNodes((prev) => [...prev, created]);
      setSelectedNodeId(created.id);
      setViewMode("node");
      return created;
    },
    [nodes, setNodes]
  );

  const handleDragStart = (event: React.DragEvent, kind: StudioNodeKind) => {
    event.dataTransfer?.setData("application/maf-studio-node", kind);
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = "move";
    }
  };

  const handleCanvasDragOver = (event: React.DragEvent) => {
    event.preventDefault();
    if (event.dataTransfer) {
      event.dataTransfer.dropEffect = "move";
    }
  };

  const handleCanvasDrop = (event: React.DragEvent) => {
    event.preventDefault();
    const kind = event.dataTransfer?.getData("application/maf-studio-node") as StudioNodeKind;
    if (!kind || !STUDIO_NODE_CATALOG.some((c) => c.kind === kind)) return;

    let position = { x: 180, y: 140 };
    if (rfInstanceRef.current) {
      position = rfInstanceRef.current.screenToFlowPosition({
        x: event.clientX,
        y: event.clientY,
      });
    } else if (canvasWrapperRef.current) {
      const bounds = canvasWrapperRef.current.getBoundingClientRect();
      position = {
        x: Math.max(20, event.clientX - bounds.left - 110),
        y: Math.max(20, event.clientY - bounds.top - 30),
      };
    }
    addNodeToCanvas(kind, position);
  };

  const onConnect = useCallback(
    (conn: Connection) => {
      if (!conn.source || !conn.target || conn.source === conn.target) return;
      const sourceNode = nodes.find((n) => n.id === conn.source);
      setEdges((eds) =>
        addEdge(
          {
            ...conn,
            animated: true,
            markerEnd: { type: MarkerType.ArrowClosed },
          },
          eds
        )
      );
      // Automatically update target node's default upstream expression to match the newly wired node
      if (sourceNode) {
        const autoExpr = preferredOutputExprForKind(sourceNode.data.kind);
        setNodes((prev) =>
          prev.map((n) =>
            n.id === conn.target
              ? {
                  ...n,
                  data: {
                    ...n.data,
                    config: {
                      ...n.data.config,
                      inputExpr: n.data.config.inputExpr || autoExpr,
                    },
                  },
                }
              : n
          )
        );
      }
    },
    [nodes, setEdges, setNodes]
  );

  // Enrich nodes cleanly for rendering without mutating React Flow position state
  const renderedNodes = useMemo<Node<StudioNodeData>[]>(() => {
    const nodeTitleById = new Map(nodes.map((n) => [n.id, n.data.title]));
    const filesById = new Map((filesQuery.data || []).map((f) => [f.id, f.filename]));
    const stepsByNodeKey = new Map(
      (lastExecution?.steps || []).map((st) => [st.node_key, st])
    );

    return nodes.map((n) => {
      const incoming = edges.filter((e) => e.target === n.id);
      const upstreamLabels = incoming
        .map((e) => nodeTitleById.get(e.source))
        .filter((lbl): lbl is string => Boolean(lbl));

      let dynamicSubtitle = n.data.subtitle;
      if (n.data.kind === "pdf") {
        const fid = n.data.config.fileId || fallbackFileId;
        dynamicSubtitle = filesById.get(fid) || "Select or upload PDF";
      } else if (n.data.kind === "guardrail") {
        dynamicSubtitle = `Mode: ${(n.data.config.guardAction || "redact").toUpperCase()} · Injection/PII/Secrets`;
      } else if (n.data.kind === "excel") {
        dynamicSubtitle = n.data.config.excelFilename || "extracted_summary.xlsx";
      }

      const step = stepsByNodeKey.get(n.id);
      return {
        ...n,
        selected: viewMode === "node" && n.id === selectedNodeId,
        data: {
          ...n.data,
          subtitle: dynamicSubtitle,
          upstreamLabels,
          execStatus: step?.status,
          onDelete: deleteNode,
        },
      };
    });
  }, [nodes, edges, filesQuery.data, fallbackFileId, lastExecution, selectedNodeId, viewMode, deleteNode]);

  const renderedEdges = useMemo(
    () =>
      edges.map((e) => ({
        ...e,
        animated: true,
        markerEnd: { type: MarkerType.ArrowClosed },
      })),
    [edges]
  );

  const selectedNode = useMemo(
    () => nodes.find((n) => n.id === selectedNodeId) || nodes[0] || null,
    [nodes, selectedNodeId]
  );

  const upstreamConnections = useMemo(() => {
    if (!selectedNode) return [];
    return edges
      .filter((e) => e.target === selectedNode.id)
      .map((edge) => {
        const sourceNode = nodes.find((n) => n.id === edge.source);
        const step = lastExecution?.steps.find((s) => s.node_key === edge.source) || null;
        return { edge, sourceNode, step };
      })
      .filter((item): item is { edge: Edge; sourceNode: Node<StudioNodeData>; step: NonNullable<ExecutionItem["steps"]>[number] | null } =>
        Boolean(item.sourceNode)
      );
  }, [selectedNode, edges, nodes, lastExecution]);

  const selectedNodeStep = useMemo(() => {
    if (!selectedNode || !lastExecution) return null;
    return lastExecution.steps.find((s) => s.node_key === selectedNode.id) || null;
  }, [selectedNode, lastExecution]);

  const uploadPdfMut = useMutation({
    mutationFn: async (file: File) => {
      if (!activeWorkspaceId || !activeProjectId) {
        throw new Error("Select a workspace and project first.");
      }
      const fd = new FormData();
      fd.append("workspace_id", activeWorkspaceId);
      fd.append("project_id", activeProjectId);
      fd.append("folder_path", "/multi-agent-flows");
      fd.append("process_async", "false");
      fd.append("file", file);
      return filesApi.upload(fd);
    },
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["files"] });
      if (selectedNode && selectedNode.data.kind === "pdf") {
        updateNodeConfig(selectedNode.id, { fileId: res.id });
      }
      pushToast({ title: `Uploaded & parsed ${res.filename}`, variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Upload failed",
        description: err instanceof ApiClientError ? err.message : String(err),
        variant: "error",
      });
    },
  });

  async function ensureFlowAgents(): Promise<Record<string, string>> {
    if (!activeWorkspaceId || !activeProjectId) {
      throw new Error("Select a workspace and project first.");
    }
    const resolved: Record<string, string> = {};
    let cachedSumId = (agentsQuery.data || []).find((a) => a.slug === "flow-pdf-summarizer")?.id || "";
    let cachedExtId = (agentsQuery.data || []).find((a) => a.slug === "flow-excel-extractor")?.id || "";

    for (const node of nodes) {
      const { kind, config } = node.data;
      if (kind !== "summarizer" && kind !== "extractor") continue;
      if (config.agentId) {
        resolved[node.id] = config.agentId;
        continue;
      }

      const modelId = config.modelId || fallbackModelId;
      if (!modelId) {
        throw new Error("Configure a chat model in Model Providers first.");
      }

      if (kind === "summarizer") {
        if (!cachedSumId) {
          const created = await agentsApi.create({
            workspace_id: activeWorkspaceId,
            project_id: activeProjectId,
            name: node.data.title || "Flow PDF Summarizer",
            slug: `flow-pdf-summarizer-${Date.now().toString(36)}`,
            description: "Summarizes upstream document text.",
            agent_type: "summarization",
            config: {
              model_config_id: modelId,
              role_responsibilities: "Document summarizer processing upstream node output.",
              system_instructions:
                config.prompt ||
                "Summarize the upstream document concisely, highlighting purpose, obligations, and risks.",
              temperature: 0.2,
              max_tokens: 1500,
            },
          });
          cachedSumId = created.id;
        }
        resolved[node.id] = cachedSumId;
        updateNodeConfig(node.id, { agentId: cachedSumId });
      } else {
        if (!cachedExtId) {
          const created = await agentsApi.create({
            workspace_id: activeWorkspaceId,
            project_id: activeProjectId,
            name: node.data.title || "Flow Excel Extractor",
            slug: `flow-excel-extractor-${Date.now().toString(36)}`,
            description: "Extracts structured rows for Excel export.",
            agent_type: "data_extraction",
            config: {
              model_config_id: modelId,
              role_responsibilities: "Structured data extractor outputting clean JSON arrays.",
              system_instructions: `${
                config.prompt || "Extract structured items as JSON array."
              }\nTarget Excel columns: ${config.columnsHint || "Category, KeyPoint, Value"}`,
              temperature: 0.1,
              max_tokens: 2048,
            },
          });
          cachedExtId = created.id;
        }
        resolved[node.id] = cachedExtId;
        updateNodeConfig(node.id, { agentId: cachedExtId });
      }
    }

    queryClient.invalidateQueries({ queryKey: ["agents"] });
    return resolved;
  }

  const saveAndRunMut = useMutation({
    mutationFn: async (runNow: boolean) => {
      if (!activeWorkspaceId || !activeProjectId) {
        throw new Error("Select a workspace and project first.");
      }
      if (nodes.length === 0) {
        throw new Error("Drag at least one node onto the Studio canvas first.");
      }
      const pdfNodes = nodes.filter((n) => n.data.kind === "pdf");
      const primaryFileId = pdfNodes[0]?.data.config.fileId || fallbackFileId;
      if (pdfNodes.length > 0 && !primaryFileId) {
        throw new Error("Select or upload a PDF/document on your PDF Input node first.");
      }

      const resolvedAgentIds = await ensureFlowAgents();
      const graph = compileStudioGraph({
        nodes,
        edges,
        fallbackFileId,
        fallbackModelId,
        resolvedAgentIds,
      });

      let wfId = savedWorkflowId;
      if (!wfId) {
        const created = await workflowsApi.create({
          workspace_id: activeWorkspaceId,
          project_id: activeProjectId,
          name: flowName.trim() || "Multi-Agent Studio Flow",
          slug: `${toSlug(flowName || "studio-flow")}-${Date.now().toString(36)}`,
          description: "Connected multi-agent flow built in Multi-Agent Flow Studio",
          graph,
        });
        wfId = created.id;
        setSavedWorkflowId(wfId);
      } else {
        await workflowsApi.update(wfId, { name: flowName.trim(), graph });
      }

      if (!runNow) return null;
      let exec = await workflowsApi.execute(wfId, {
        input_payload: primaryFileId ? { file_id: primaryFileId } : {},
        execute_async: true,
      });
      setLastExecution(exec);
      setViewMode("results");

      const deadline = Date.now() + 300_000;
      while (
        (exec.status === "queued" || exec.status === "running") &&
        Date.now() < deadline
      ) {
        await new Promise((resolve) => setTimeout(resolve, 1500));
        exec = await executionsApi.get(exec.id);
        setLastExecution(exec);
      }
      return exec;
    },
    onSuccess: (exec) => {
      queryClient.invalidateQueries({ queryKey: ["workflows"] });
      queryClient.invalidateQueries({ queryKey: ["files"] });
      if (exec) {
        setLastExecution(exec);
        setViewMode("results");
        pushToast({
          title: `Flow ${exec.status}`,
          description:
            exec.error_message || `${exec.steps.length} steps · ${exec.total_tokens} tokens`,
          variant: exec.status === "completed" ? "success" : "error",
        });
      } else {
        pushToast({ title: "Multi-Agent Flow saved to Workflows", variant: "success" });
      }
    },
    onError: (err) => {
      pushToast({
        title: "Flow failed",
        description: err instanceof Error ? err.message : "Execution error",
        variant: "error",
      });
    },
  });

  // Helper to jump to a node of a given kind (for top quick-stage bar & existing test ergonomics)
  const focusStageKind = (kind: StudioNodeKind) => {
    setViewMode("node");
    const match = nodes.find((n) => n.data.kind === kind);
    if (match) {
      setSelectedNodeId(match.id);
    } else {
      addNodeToCanvas(kind);
    }
  };

  const guardSteps = (lastExecution?.steps || []).filter((s) => s.node_type === "guardrail");
  const excelSteps = (lastExecution?.steps || []).filter(
    (s) => s.node_type === "mcp_tool" && s.output_payload_json?.tool_name === "export_excel"
  );
  const agentOrLlmSteps = (lastExecution?.steps || []).filter(
    (s) => s.node_type === "agent" || s.node_type === "llm"
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-lg font-semibold">Multi-Agent Flow Studio</h2>
            {lastExecution ? (
              <Badge
                tone={
                  lastExecution.status === "completed"
                    ? "success"
                    : lastExecution.status === "queued" || lastExecution.status === "running"
                      ? "info"
                      : "danger"
                }
              >
                {lastExecution.status}
              </Badge>
            ) : (
              <Badge tone="info">Drag & Connect · n8n-Style Data Flow</Badge>
            )}
          </div>
          <p className="text-xs text-[var(--muted-foreground)]">
            Drag blocks onto the studio canvas, connect handles left-to-right, and pass data automatically from each previous node.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Input
            className="w-56"
            value={flowName}
            onChange={(e) => setFlowName(e.target.value)}
            placeholder="Flow Name"
          />
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              const tpl = createDefaultStudioTemplate();
              setNodes(tpl.nodes);
              setEdges(tpl.edges);
              setSelectedNodeId("pdf_1");
              setViewMode("node");
            }}
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Template
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              setNodes([]);
              setEdges([]);
              setSelectedNodeId("");
              setLastExecution(null);
            }}
          >
            <Trash2 className="h-3.5 w-3.5" />
            Clear
          </Button>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => saveAndRunMut.mutate(false)}
            disabled={saveAndRunMut.isPending}
          >
            <Save className="h-3.5 w-3.5" />
            Save Flow
          </Button>
          <Button
            size="sm"
            onClick={() => saveAndRunMut.mutate(true)}
            disabled={saveAndRunMut.isPending}
          >
            <Play className="h-3.5 w-3.5" />
            {saveAndRunMut.isPending ? "Running..." : "Run Multi-Agent Flow"}
          </Button>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-12">
        {/* Left Palette: Drag-and-Drop Building Blocks */}
        <Card className="lg:col-span-2">
          <CardHeader className="border-b border-[var(--border)] py-3 px-3">
            <CardTitle className="text-xs">Building Blocks</CardTitle>
            <p className="text-[11px] text-[var(--muted-foreground)]">
              Drag onto canvas or click +
            </p>
          </CardHeader>
          <CardContent className="space-y-2 p-3">
            {STUDIO_NODE_CATALOG.map((item) => (
              <div
                key={item.kind}
                draggable
                onDragStart={(e) => handleDragStart(e, item.kind)}
                onClick={() => addNodeToCanvas(item.kind)}
                style={{ borderLeftColor: item.accent }}
                className="group flex cursor-grab items-center justify-between gap-2 rounded-lg border border-l-4 border-[var(--border)] bg-[var(--surface-muted)] p-2 text-left transition-colors hover:border-blue-500/60 hover:bg-[var(--surface)] active:cursor-grabbing"
              >
                <div className="flex items-center gap-1.5 min-w-0">
                  <GripVertical className="h-3.5 w-3.5 shrink-0 text-[var(--muted-foreground)]" />
                  <div className="min-w-0">
                    <p className="truncate text-[11px] font-semibold">{item.title}</p>
                    <p className="truncate text-[10px] text-[var(--muted-foreground)]">
                      {item.subtitle}
                    </p>
                  </div>
                </div>
                <Plus className="h-3.5 w-3.5 shrink-0 text-[var(--muted-foreground)] group-hover:text-blue-400" />
              </div>
            ))}
          </CardContent>
        </Card>

        {/* Center Canvas: React Flow Drag/Drop & Edge Connections */}
        <Card className="lg:col-span-6 overflow-hidden">
          <CardHeader className="border-b border-[var(--border)] py-3">
            <div className="flex items-center justify-between">
              <CardTitle>
                Pipeline Graph ({nodes.length} nodes · {edges.length} connections)
              </CardTitle>
              <span className="text-[11px] text-[var(--muted-foreground)]">
                Drag from right ● to left ● to connect
              </span>
            </div>
          </CardHeader>
          <div
            ref={canvasWrapperRef}
            onDragOver={handleCanvasDragOver}
            onDrop={handleCanvasDrop}
            data-testid="studio-flow-canvas"
            className="h-[540px] w-full"
          >
            <ReactFlow<Node<StudioNodeData>, Edge>
              nodes={renderedNodes}
              edges={renderedEdges}
              nodeTypes={nodeTypes}
              onInit={(instance) => {
                rfInstanceRef.current = instance;
              }}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={onConnect}
              onNodeClick={(_e, node) => {
                setSelectedNodeId(node.id);
                setViewMode("node");
              }}
              deleteKeyCode={["Backspace", "Delete"]}
              fitView
              fitViewOptions={{ padding: 0.25 }}
              minZoom={0.35}
            >
              <Background />
              <Controls />
              <MiniMap />
            </ReactFlow>
          </div>
        </Card>

        {/* Right Inspector: n8n-style Previous Node Data + Node Config + Results */}
        <Card className="lg:col-span-4">
          <CardHeader className="border-b border-[var(--border)] pb-3">
            <div className="grid grid-cols-6 gap-1 text-[11px]">
              {[
                { key: "pdf" as const, label: "PDF", icon: FileText },
                { key: "guardrail" as const, label: "Guard", icon: ShieldCheck },
                { key: "summarizer" as const, label: "Sum", icon: Sparkles },
                { key: "extractor" as const, label: "Extract", icon: Bot },
                { key: "excel" as const, label: "Excel", icon: FileSpreadsheet },
              ].map((t) => {
                const Icon = t.icon;
                const active = viewMode === "node" && selectedNode?.data.kind === t.key;
                return (
                  <button
                    key={t.key}
                    type="button"
                    onClick={() => focusStageKind(t.key)}
                    className={`flex flex-col items-center gap-1 rounded-lg py-1.5 font-medium transition-colors ${
                      active
                        ? "bg-blue-600 text-white"
                        : "text-[var(--muted-foreground)] hover:bg-[var(--surface-muted)]"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    {t.label}
                  </button>
                );
              })}
              <button
                type="button"
                onClick={() => setViewMode("results")}
                className={`flex flex-col items-center gap-1 rounded-lg py-1.5 font-medium transition-colors ${
                  viewMode === "results"
                    ? "bg-blue-600 text-white"
                    : "text-[var(--muted-foreground)] hover:bg-[var(--surface-muted)]"
                }`}
              >
                <Play className="h-3.5 w-3.5" />
                Result
              </button>
            </div>
          </CardHeader>

          <CardContent className="space-y-4 pt-4 text-xs max-h-[540px] overflow-y-auto">
            {viewMode === "node" && selectedNode ? (
              <div className="space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <Input
                    value={selectedNode.data.title}
                    onChange={(e) => updateNodeTitle(selectedNode.id, e.target.value)}
                    className="h-8 text-xs font-semibold"
                    aria-label="Node Title"
                  />
                  <Button
                    size="sm"
                    variant="ghost"
                    className="text-red-400 shrink-0"
                    onClick={() => deleteNode(selectedNode.id)}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>

                {/* n8n-style Previous Node Input Data Box */}
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-muted)] p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="flex items-center gap-1.5 font-semibold text-sky-400">
                      <Link2 className="h-3.5 w-3.5" />
                      Input from Previous Node
                    </span>
                    <Badge tone={upstreamConnections.length > 0 ? "success" : "neutral"}>
                      {upstreamConnections.length} connected
                    </Badge>
                  </div>

                  {upstreamConnections.length === 0 ? (
                    <p className="text-[11px] text-[var(--muted-foreground)]">
                      {selectedNode.data.kind === "pdf"
                        ? "Entry node — reads the selected or uploaded document."
                        : "No previous node connected yet. Drag a wire from an upstream node's right handle into this node's left handle."}
                    </p>
                  ) : (
                    <div className="space-y-2">
                      {upstreamConnections.map(({ edge, sourceNode, step }) => {
                        const meta = getCatalogMeta(sourceNode.data.kind);
                        return (
                          <div
                            key={edge.id}
                            className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-2 space-y-1.5"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="flex items-center gap-1 font-medium text-emerald-400 truncate">
                                <ArrowRight className="h-3 w-3 shrink-0" />
                                {sourceNode.data.title} ({sourceNode.id})
                              </span>
                              <button
                                type="button"
                                onClick={() =>
                                  setEdges((prev) => prev.filter((item) => item.id !== edge.id))
                                }
                                title="Disconnect wire"
                                className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-red-400 hover:bg-red-500/15"
                              >
                                <Unlink className="h-2.5 w-2.5" />
                                Unlink
                              </button>
                            </div>
                            <div className="flex flex-wrap gap-1">
                              {meta.outputFields.map((field) => {
                                const expr = `{{prev.${field}}}`;
                                return (
                                  <button
                                    key={field}
                                    type="button"
                                    onClick={() =>
                                      updateNodeConfig(selectedNode.id, { inputExpr: expr })
                                    }
                                    className="rounded border border-[var(--border)] bg-[var(--surface-muted)] px-1.5 py-0.5 font-mono text-[10px] text-sky-300 hover:border-blue-500"
                                  >
                                    {expr}
                                  </button>
                                );
                              })}
                            </div>
                            {step?.output_payload_json ? (
                              <pre className="max-h-20 overflow-auto rounded bg-[var(--bg)] p-1.5 text-[10px] text-[var(--muted-foreground)]">
                                {JSON.stringify(step.output_payload_json, null, 2)}
                              </pre>
                            ) : null}
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {selectedNode.data.kind !== "pdf" ? (
                    <div>
                      <label className="text-[10px] text-[var(--muted-foreground)]">
                        Upstream Data Expression (passed automatically from previous node)
                      </label>
                      <Input
                        value={selectedNode.data.config.inputExpr || ""}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { inputExpr: e.target.value })
                        }
                        placeholder="{{prev.answer}} or {{prev.clean_text}}"
                        className="mt-1 h-8 font-mono text-[11px]"
                      />
                    </div>
                  ) : null}
                </div>

                {/* Node-specific Configuration */}
                {selectedNode.data.kind === "pdf" ? (
                  <div className="space-y-3">
                    <p className="font-semibold">Select Existing PDF / Document</p>
                    <select
                      aria-label="Select Source Document"
                      value={selectedNode.data.config.fileId || fallbackFileId}
                      onChange={(e) =>
                        updateNodeConfig(selectedNode.id, { fileId: e.target.value })
                      }
                      className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
                    >
                      <option value="">-- Choose uploaded document --</option>
                      {(filesQuery.data || []).map((f) => (
                        <option key={f.id} value={f.id}>
                          {f.filename} ({f.file_extension}) · {f.processing_status}
                        </option>
                      ))}
                    </select>

                    <div className="rounded-xl border border-dashed border-[var(--border)] p-4 text-center space-y-2">
                      <UploadCloud className="mx-auto h-6 w-6 text-emerald-400" />
                      <p className="text-[var(--muted-foreground)]">
                        Or upload a fresh PDF / DOCX / TXT directly into this flow:
                      </p>
                      <input
                        ref={fileInputRef}
                        type="file"
                        accept=".pdf,.docx,.txt,.md,.csv"
                        className="hidden"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) uploadPdfMut.mutate(f);
                        }}
                      />
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => fileInputRef.current?.click()}
                        disabled={uploadPdfMut.isPending}
                      >
                        {uploadPdfMut.isPending ? "Uploading..." : "Upload PDF File"}
                      </Button>
                    </div>
                  </div>
                ) : null}

                {selectedNode.data.kind === "guardrail" ? (
                  <div className="space-y-3">
                    <p className="font-semibold">First-Layer Document Guardrails</p>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={selectedNode.data.config.checkInjection ?? true}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { checkInjection: e.target.checked })
                        }
                      />
                      <span>Block / Filter Prompt Injection Directives</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={selectedNode.data.config.checkSecrets ?? true}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { checkSecrets: e.target.checked })
                        }
                      />
                      <span>Detect & Redact API Keys / Bearer Secrets</span>
                    </label>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={selectedNode.data.config.checkPii ?? true}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { checkPii: e.target.checked })
                        }
                      />
                      <span>Detect & Redact PII (Emails, SSNs, Phones)</span>
                    </label>

                    <div className="space-y-1">
                      <label className="text-[11px] text-[var(--muted-foreground)]">
                        Enforcement Action
                      </label>
                      <select
                        aria-label="Guardrail Action"
                        value={selectedNode.data.config.guardAction || "redact"}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, {
                            guardAction: e.target.value as "redact" | "block",
                          })
                        }
                        className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
                      >
                        <option value="redact">Sanitize & Redact (continue safely to agents)</option>
                        <option value="block">Strict Block (halt pipeline on high-risk findings)</option>
                      </select>
                    </div>

                    <div>
                      <label className="text-[11px] text-[var(--muted-foreground)]">
                        Max Characters
                      </label>
                      <Input
                        type="number"
                        min={1000}
                        max={100000}
                        value={selectedNode.data.config.maxChars || 24000}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, {
                            maxChars: Number(e.target.value) || 24000,
                          })
                        }
                      />
                    </div>
                  </div>
                ) : null}

                {selectedNode.data.kind === "summarizer" ? (
                  <div className="space-y-3">
                    <p className="font-semibold">Agent 1 — Document Summarizer</p>
                    <select
                      aria-label="Summarizer Agent"
                      value={selectedNode.data.config.agentId || ""}
                      onChange={(e) =>
                        updateNodeConfig(selectedNode.id, { agentId: e.target.value })
                      }
                      className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
                    >
                      <option value="">Auto-create / reuse Flow Summarizer Agent</option>
                      {(agentsQuery.data || []).map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.name} ({a.agent_type})
                        </option>
                      ))}
                    </select>

                    {!selectedNode.data.config.agentId ? (
                      <div>
                        <label className="text-[11px] text-[var(--muted-foreground)]">
                          Chat Model
                        </label>
                        <select
                          aria-label="Flow Chat Model"
                          value={selectedNode.data.config.modelId || fallbackModelId}
                          onChange={(e) =>
                            updateNodeConfig(selectedNode.id, { modelId: e.target.value })
                          }
                          className="mt-1 h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
                        >
                          {allModels.map((m) => (
                            <option key={m.id} value={m.id}>
                              {m.label}
                            </option>
                          ))}
                        </select>
                      </div>
                    ) : null}

                    <div>
                      <label className="text-[11px] text-[var(--muted-foreground)]">
                        Summarizer Instructions
                      </label>
                      <textarea
                        className="mt-1 h-24 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5 text-xs"
                        value={selectedNode.data.config.prompt || ""}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { prompt: e.target.value })
                        }
                      />
                    </div>
                  </div>
                ) : null}

                {selectedNode.data.kind === "extractor" ? (
                  <div className="space-y-3">
                    <p className="font-semibold">Agent 2 — Structured Excel Extractor</p>
                    <select
                      aria-label="Extractor Agent"
                      value={selectedNode.data.config.agentId || ""}
                      onChange={(e) =>
                        updateNodeConfig(selectedNode.id, { agentId: e.target.value })
                      }
                      className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
                    >
                      <option value="">Auto-create / reuse Flow Excel Extractor Agent</option>
                      {(agentsQuery.data || []).map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.name} ({a.agent_type})
                        </option>
                      ))}
                    </select>
                    <div>
                      <label className="text-[11px] text-[var(--muted-foreground)]">
                        Excel Columns Hint
                      </label>
                      <Input
                        value={selectedNode.data.config.columnsHint || ""}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { columnsHint: e.target.value })
                        }
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-[var(--muted-foreground)]">
                        Extractor Instructions
                      </label>
                      <textarea
                        className="mt-1 h-24 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5 text-xs"
                        value={selectedNode.data.config.prompt || ""}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { prompt: e.target.value })
                        }
                      />
                    </div>
                  </div>
                ) : null}

                {selectedNode.data.kind === "excel" ? (
                  <div className="space-y-3">
                    <p className="font-semibold">Tool — Export to Excel (.xlsx)</p>
                    <div>
                      <label className="text-[11px] text-[var(--muted-foreground)]">
                        Output Filename
                      </label>
                      <Input
                        value={selectedNode.data.config.excelFilename || ""}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { excelFilename: e.target.value })
                        }
                        placeholder="extracted_summary.xlsx"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-[var(--muted-foreground)]">
                        Primary Sheet Name
                      </label>
                      <Input
                        value={selectedNode.data.config.excelSheetName || ""}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { excelSheetName: e.target.value })
                        }
                        placeholder="Extracted Items"
                      />
                    </div>
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={selectedNode.data.config.includeSummarySheet ?? true}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, {
                            includeSummarySheet: e.target.checked,
                          })
                        }
                      />
                      <span>Include upstream Summary in a second &ldquo;Summary&rdquo; tab</span>
                    </label>
                  </div>
                ) : null}

                {selectedNode.data.kind === "llm" ? (
                  <div className="space-y-3">
                    <p className="font-semibold">Custom LLM Prompt Node</p>
                    <div>
                      <label className="text-[11px] text-[var(--muted-foreground)]">
                        Chat Model
                      </label>
                      <select
                        value={selectedNode.data.config.modelId || fallbackModelId}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { modelId: e.target.value })
                        }
                        className="mt-1 h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
                      >
                        {allModels.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="text-[11px] text-[var(--muted-foreground)]">
                        System Prompt
                      </label>
                      <Input
                        value={selectedNode.data.config.systemPrompt || ""}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { systemPrompt: e.target.value })
                        }
                      />
                    </div>
                    <div>
                      <label className="text-[11px] text-[var(--muted-foreground)]">
                        User Prompt Template (supports {"{{prev.answer}}"})
                      </label>
                      <textarea
                        className="mt-1 h-24 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5 text-xs"
                        value={selectedNode.data.config.prompt || ""}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { prompt: e.target.value })
                        }
                      />
                    </div>
                  </div>
                ) : null}

                {selectedNode.data.kind === "transform" ? (
                  <div className="space-y-3">
                    <p className="font-semibold">Data Mapper Node</p>
                    <div>
                      <label className="text-[11px] text-[var(--muted-foreground)]">
                        Target Output Key
                      </label>
                      <Input
                        value={selectedNode.data.config.targetKey || "payload"}
                        onChange={(e) =>
                          updateNodeConfig(selectedNode.id, { targetKey: e.target.value })
                        }
                      />
                    </div>
                  </div>
                ) : null}

                {selectedNodeStep ? (
                  <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5 space-y-1">
                    <div className="flex items-center justify-between font-semibold">
                      <span>Latest Node Output</span>
                      <Badge tone={selectedNodeStep.status === "completed" ? "success" : "danger"}>
                        {selectedNodeStep.status} · {selectedNodeStep.duration_ms}ms
                      </Badge>
                    </div>
                    <pre className="max-h-28 overflow-auto whitespace-pre-wrap text-[10px]">
                      {JSON.stringify(selectedNodeStep.output_payload_json, null, 2)}
                    </pre>
                  </div>
                ) : null}
              </div>
            ) : viewMode === "node" ? (
              <p className="text-[var(--muted-foreground)]">
                Drag a building block from the left palette onto the canvas to begin.
              </p>
            ) : null}

            {viewMode === "results" ? (
              <div className="space-y-3">
                {!lastExecution ? (
                  <p className="text-[var(--muted-foreground)]">
                    Connect your nodes and click &ldquo;Run Multi-Agent Flow&rdquo; to execute the pipeline.
                  </p>
                ) : (
                  <>
                    {lastExecution.status === "queued" || lastExecution.status === "running" ? (
                      <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 p-2.5 text-blue-300">
                        Running pipeline in background ({lastExecution.steps.length} step
                        {lastExecution.steps.length === 1 ? "" : "s"} recorded so far)...
                      </div>
                    ) : null}

                    {lastExecution.error_message ? (
                      <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-2.5 text-red-400">
                        {lastExecution.error_message}
                      </div>
                    ) : null}

                    {guardSteps.map((gs) => (
                      <div
                        key={gs.id}
                        className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5"
                      >
                        <div className="flex items-center justify-between font-semibold">
                          <span>Guardrails Scan ({gs.node_key})</span>
                          <Badge tone="info">
                            {String(gs.output_payload_json.action_taken || "passed")} ·{" "}
                            {String(gs.output_payload_json.redactions || 0)} redactions
                          </Badge>
                        </div>
                      </div>
                    ))}

                    {excelSteps.map((es) => {
                      const out = (es.output_payload_json?.output || null) as {
                        file_id?: string;
                        filename?: string;
                        rows_written?: number;
                        columns?: string[];
                      } | null;
                      if (!out?.file_id) return null;
                      return (
                        <div
                          key={es.id}
                          className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 flex items-center justify-between"
                        >
                          <div>
                            <p className="font-semibold text-emerald-300">{out.filename}</p>
                            <p className="text-[11px] text-[var(--muted-foreground)]">
                              {out.rows_written} rows · columns: {(out.columns || []).join(", ")}
                            </p>
                          </div>
                          <Button
                            size="sm"
                            onClick={async () => {
                              try {
                                await filesApi.downloadBlob(
                                  out.file_id!,
                                  out.filename || "export.xlsx"
                                );
                              } catch (err) {
                                pushToast({
                                  title: "Download failed",
                                  description: String(err),
                                  variant: "error",
                                });
                              }
                            }}
                          >
                            <Download className="h-3.5 w-3.5" />
                            Download .xlsx
                          </Button>
                        </div>
                      );
                    })}

                    {agentOrLlmSteps.map((st) => (
                      <div key={st.id}>
                        <p className="mb-1 font-semibold">
                          {st.node_key} Output ({st.total_tokens} tok)
                        </p>
                        <pre className="max-h-28 overflow-auto whitespace-pre-wrap rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2 text-[11px]">
                          {String(st.output_payload_json.answer || "")}
                        </pre>
                      </div>
                    ))}
                  </>
                )}
              </div>
            ) : null}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
