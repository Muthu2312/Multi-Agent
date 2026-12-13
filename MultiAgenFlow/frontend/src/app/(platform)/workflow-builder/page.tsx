"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  addEdge,
  useEdgesState,
  useNodesState,
  type Connection,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  CheckCircle2,
  GitBranch,
  Play,
  Plus,
  RotateCcw,
  Save,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
} from "@/components/ui/primitives";
import { useProjectScope } from "@/hooks/use-project-scope";
import {
  agentsApi,
  ApiClientError,
  knowledgeBasesApi,
  providersApi,
  workflowsApi,
} from "@/services/api";
import { useUIStore } from "@/stores/ui-store";
import type {
  ExecutionItem,
  WorkflowEdgeDTO,
  WorkflowNodeDTO,
  WorkflowNodeType,
  WorkflowValidationResult,
} from "@/types/platform";

const MonacoEditor = dynamic(() => import("@monaco-editor/react"), { ssr: false });

export const WORKFLOW_NODE_PALETTE: Array<{
  type: WorkflowNodeType;
  label: string;
  category: "Control Flow" | "AI & Agents" | "Data & RAG" | "Integrations & Safety";
  color: string;
}> = [
  { type: "start", label: "Start Node", category: "Control Flow", color: "#16a34a" },
  { type: "end", label: "End Node", category: "Control Flow", color: "#dc2626" },
  { type: "conditional_branch", label: "Conditional Branch", category: "Control Flow", color: "#f59e0b" },
  { type: "router", label: "Router", category: "Control Flow", color: "#f59e0b" },
  { type: "parallel_execution", label: "Parallel Execution", category: "Control Flow", color: "#0ea5e9" },
  { type: "merge", label: "Merge", category: "Control Flow", color: "#0ea5e9" },
  { type: "loop", label: "Loop", category: "Control Flow", color: "#8b5cf6" },
  { type: "retry", label: "Retry", category: "Control Flow", color: "#8b5cf6" },
  { type: "error_handler", label: "Error Handler", category: "Control Flow", color: "#ef4444" },
  { type: "agent", label: "Agent Node", category: "AI & Agents", color: "#2563eb" },
  { type: "supervisor", label: "Supervisor Node", category: "AI & Agents", color: "#4f46e5" },
  { type: "llm", label: "LLM Node", category: "AI & Agents", color: "#3b82f6" },
  { type: "file_input", label: "File Input", category: "Data & RAG", color: "#10b981" },
  { type: "document_parser", label: "Document Parser", category: "Data & RAG", color: "#10b981" },
  { type: "knowledge_retrieval", label: "Knowledge Retrieval", category: "Data & RAG", color: "#059669" },
  { type: "data_transformation", label: "Data Transformation", category: "Data & RAG", color: "#14b8a6" },
  { type: "mcp_tool", label: "MCP Tool", category: "Integrations & Safety", color: "#a855f7" },
  { type: "api_request", label: "API Request", category: "Integrations & Safety", color: "#a855f7" },
  { type: "code_execution", label: "Code Execution", category: "Integrations & Safety", color: "#ec4899" },
  { type: "human_approval", label: "Human Approval", category: "Integrations & Safety", color: "#eab308" },
];

function nodeStyle(type: WorkflowNodeType, selected: boolean) {
  const meta = WORKFLOW_NODE_PALETTE.find((n) => n.type === type);
  const borderColor = meta?.color || "#3b82f6";
  return {
    background: "#0f172a",
    color: "#f1f5f9",
    border: `${selected ? "2px" : "1px"} solid ${borderColor}`,
    borderRadius: 10,
    padding: 10,
    width: 190,
    fontSize: 12,
  };
}

function toSlug(v: string) {
  return v.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

export default function WorkflowBuilderPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const { activeWorkspaceId, activeProjectId } = useProjectScope();

  const [selectedWfId, setSelectedWfId] = useState<string | null>(null);
  const [wfName, setWfName] = useState("Multi-Agent Compliance Flow");
  const [wfSlug, setWfSlug] = useState("multi-agent-compliance");
  const [maxIterations, setMaxIterations] = useState(25);
  const [cyclePolicy, setCyclePolicy] = useState<"disallow" | "allow_bounded">("disallow");

  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([
    {
      id: "start_1",
      position: { x: 60, y: 150 },
      data: { label: "Start", nodeType: "start", config_json: {}, input_mapping_json: {}, output_mapping_json: {} },
      style: nodeStyle("start", false),
    },
    {
      id: "end_1",
      position: { x: 520, y: 150 },
      data: { label: "End", nodeType: "end", config_json: {}, input_mapping_json: {}, output_mapping_json: {} },
      style: nodeStyle("end", false),
    },
  ]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([
    { id: "e_start_end", source: "start_1", target: "end_1", animated: true, data: { condition_expr: "", input_mapping_json: {} } },
  ]);

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [nodeConfigJson, setNodeConfigJson] = useState("{}");
  const [edgeMappingJson, setEdgeMappingJson] = useState("{}");
  const [validationResult, setValidationResult] = useState<WorkflowValidationResult | null>(null);
  const [execInputJson, setExecInputJson] = useState('{\n  "query": "Analyze compliance obligations"\n}');
  const [lastExecution, setLastExecution] = useState<ExecutionItem | null>(null);

  const workflowsQuery = useQuery({
    queryKey: ["workflows", activeProjectId],
    queryFn: () => workflowsApi.list(activeProjectId || undefined),
    enabled: Boolean(activeProjectId),
  });
  const agentsQuery = useQuery({
    queryKey: ["agents", activeProjectId],
    queryFn: () => agentsApi.list({ project_id: activeProjectId || undefined }),
    enabled: Boolean(activeProjectId),
  });
  const kbsQuery = useQuery({
    queryKey: ["knowledge-bases", activeProjectId],
    queryFn: () => knowledgeBasesApi.list(activeProjectId || undefined),
    enabled: Boolean(activeProjectId),
  });
  const providersQuery = useQuery({
    queryKey: ["model-providers"],
    queryFn: providersApi.list,
  });

  const activeWf = useMemo(
    () => (workflowsQuery.data || []).find((w) => w.id === selectedWfId) || null,
    [workflowsQuery.data, selectedWfId]
  );

  const loadWorkflowIntoCanvas = useCallback(
    (wfId: string) => {
      const wf = (workflowsQuery.data || []).find((w) => w.id === wfId);
      if (!wf) return;
      setSelectedWfId(wf.id);
      setWfName(wf.name);
      setWfSlug(wf.slug);
      setValidationResult(null);
      const ver = wf.active_version;
      if (!ver) return;
      setMaxIterations(ver.max_iterations);
      setCyclePolicy(ver.cycle_policy);
      setNodes(
        ver.nodes.map((n) => ({
          id: n.node_key,
          position: { x: n.position_x, y: n.position_y },
          data: {
            label: n.label,
            nodeType: n.node_type,
            config_json: n.config_json,
            input_mapping_json: n.input_mapping_json,
            output_mapping_json: n.output_mapping_json,
          },
          style: nodeStyle(n.node_type, false),
        }))
      );
      setEdges(
        ver.edges.map((e) => ({
          id: e.edge_key,
          source: e.source_node_key,
          target: e.target_node_key,
          label: e.condition_expr || e.label || undefined,
          animated: true,
          data: {
            condition_expr: e.condition_expr || "",
            input_mapping_json: e.input_mapping_json || {},
          },
        }))
      );
    },
    [workflowsQuery.data, setNodes, setEdges]
  );

  const selectedNode = useMemo(
    () => nodes.find((n) => n.id === selectedNodeId) || null,
    [nodes, selectedNodeId]
  );
  const selectedEdge = useMemo(
    () => edges.find((e) => e.id === selectedEdgeId) || null,
    [edges, selectedEdgeId]
  );

  useEffect(() => {
    if (selectedNode) {
      setNodeConfigJson(JSON.stringify(selectedNode.data.config_json || {}, null, 2));
    }
  }, [selectedNode]);

  useEffect(() => {
    if (selectedEdge) {
      setEdgeMappingJson(JSON.stringify((selectedEdge.data as { input_mapping_json?: Record<string, unknown> })?.input_mapping_json || {}, null, 2));
    }
  }, [selectedEdge]);

  const addNodeToCanvas = (type: WorkflowNodeType, label: string) => {
    const key = `${type}_${Date.now().toString().slice(-4)}`;
    const newNode: Node = {
      id: key,
      position: { x: 180 + (nodes.length % 4) * 90, y: 80 + (nodes.length % 5) * 65 },
      data: {
        label,
        nodeType: type,
        config_json: {},
        input_mapping_json: {},
        output_mapping_json: {},
      },
      style: nodeStyle(type, false),
    };
    setNodes((nds) => [...nds, newNode]);
    setSelectedNodeId(key);
    setSelectedEdgeId(null);
  };

  const buildGraphPayload = () => {
    const wfNodes: WorkflowNodeDTO[] = nodes.map((n) => ({
      node_key: n.id,
      node_type: (n.data.nodeType as WorkflowNodeType) || "data_transformation",
      label: String(n.data.label || n.id),
      position_x: n.position.x,
      position_y: n.position.y,
      config_json: (n.data.config_json as Record<string, unknown>) || {},
      input_mapping_json: (n.data.input_mapping_json as Record<string, unknown>) || {},
      output_mapping_json: (n.data.output_mapping_json as Record<string, unknown>) || {},
    }));
    const wfEdges: WorkflowEdgeDTO[] = edges.map((e) => {
      const edata = (e.data as { condition_expr?: string; input_mapping_json?: Record<string, unknown> }) || {};
      return {
        edge_key: e.id,
        source_node_key: e.source,
        target_node_key: e.target,
        condition_expr: edata.condition_expr || null,
        input_mapping_json: edata.input_mapping_json || {},
        label: String(e.label || ""),
      };
    });
    return {
      max_iterations: maxIterations,
      timeout_seconds: 300,
      cycle_policy: cyclePolicy,
      input_schema_json: {},
      output_schema_json: {},
      graph_metadata_json: {},
      nodes: wfNodes,
      edges: wfEdges,
    };
  };

  const saveMut = useMutation({
    mutationFn: async () => {
      if (!activeWorkspaceId || !activeProjectId) {
        throw new Error("Select an active workspace and project first.");
      }
      const graph = buildGraphPayload();
      if (selectedWfId) {
        return workflowsApi.update(selectedWfId, { name: wfName.trim(), graph });
      }
      return workflowsApi.create({
        workspace_id: activeWorkspaceId,
        project_id: activeProjectId,
        name: wfName.trim(),
        slug: toSlug(wfSlug || wfName) || `wf-${Date.now().toString().slice(-4)}`,
        description: "Built with Visual Workflow Studio",
        graph,
      });
    },
    onSuccess: (wf) => {
      setSelectedWfId(wf.id);
      queryClient.invalidateQueries({ queryKey: ["workflows"] });
      pushToast({
        title: "Workflow saved",
        description: `${wf.name} v${wf.current_version}`,
        variant: "success",
      });
    },
    onError: (err) => {
      pushToast({
        title: "Save failed",
        description: err instanceof ApiClientError ? err.message : String(err),
        variant: "error",
      });
    },
  });

  const validateMut = useMutation({
    mutationFn: async () => {
      const wf = await saveMut.mutateAsync();
      return workflowsApi.validate(wf.id);
    },
    onSuccess: (res) => {
      setValidationResult(res);
      pushToast({
        title: res.valid ? "Graph valid" : "Validation issues found",
        variant: res.valid ? "success" : "error",
      });
    },
  });

  const publishMut = useMutation({
    mutationFn: async () => {
      const wf = await saveMut.mutateAsync();
      return workflowsApi.publish(wf.id);
    },
    onSuccess: (wf) => {
      queryClient.invalidateQueries({ queryKey: ["workflows"] });
      pushToast({
        title: "Workflow published",
        description: `v${wf.published_version} active`,
        variant: "success",
      });
    },
    onError: (err) => {
      pushToast({
        title: "Publish blocked",
        description: err instanceof ApiClientError ? err.message : String(err),
        variant: "error",
      });
    },
  });

  const executeMut = useMutation({
    mutationFn: async () => {
      const wf = await saveMut.mutateAsync();
      const parsed = JSON.parse(execInputJson);
      return workflowsApi.execute(wf.id, { input_payload: parsed, execute_async: false });
    },
    onSuccess: (ex) => {
      setLastExecution(ex);
      queryClient.invalidateQueries({ queryKey: ["executions"] });
      pushToast({
        title: `Workflow ${ex.status}`,
        description: `${ex.steps.length} steps · ${ex.duration_ms}ms`,
        variant: ex.status === "completed" ? "success" : ex.status === "waiting_approval" ? "info" : "error",
      });
    },
    onError: (err) => {
      pushToast({
        title: "Execution failed",
        description: err instanceof ApiClientError ? err.message : String(err),
        variant: "error",
      });
    },
  });

  const rollbackMut = useMutation({
    mutationFn: (verNum: number) => workflowsApi.rollback(selectedWfId!, verNum),
    onSuccess: (wf) => {
      queryClient.invalidateQueries({ queryKey: ["workflows"] });
      loadWorkflowIntoCanvas(wf.id);
      pushToast({ title: `Rolled back to v${wf.current_version}`, variant: "info" });
    },
  });

  const allModels = useMemo(
    () => (providersQuery.data || []).flatMap((p) => p.models.map((m) => ({ ...m, providerName: p.name }))),
    [providersQuery.data]
  );

  if (!activeProjectId) {
    return (
      <EmptyState
        icon={<GitBranch className="h-5 w-5" />}
        title="Select an Active Project"
        description="Workflows are scoped to a workspace project."
      />
    );
  }

  return (
    <div className="space-y-4">
      {/* Top Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={selectedWfId || ""}
            onChange={(e) => {
              if (e.target.value) loadWorkflowIntoCanvas(e.target.value);
              else setSelectedWfId(null);
            }}
            className="h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-xs"
          >
            <option value="">+ New Workflow</option>
            {workflowsQuery.data?.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name} (v{w.current_version} · {w.status})
              </option>
            ))}
          </select>
          <Input
            className="w-56"
            value={wfName}
            onChange={(e) => {
              setWfName(e.target.value);
              if (!selectedWfId) setWfSlug(toSlug(e.target.value));
            }}
            placeholder="Workflow Name"
          />
          {activeWf ? (
            <Badge tone={activeWf.status === "published" ? "success" : "warning"}>
              v{activeWf.current_version} · {activeWf.status}
            </Badge>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <Button size="sm" variant="secondary" onClick={() => validateMut.mutate()}>
            <ShieldCheck className="h-3.5 w-3.5 text-sky-400" />
            Validate
          </Button>
          <Button size="sm" variant="secondary" onClick={() => saveMut.mutate()}>
            <Save className="h-3.5 w-3.5" />
            Save
          </Button>
          <Button size="sm" variant="secondary" onClick={() => publishMut.mutate()}>
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
            Publish
          </Button>
          {activeWf && activeWf.current_version > 1 ? (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => rollbackMut.mutate(activeWf.current_version - 1)}
              title="Rollback to previous version"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Rollback
            </Button>
          ) : null}
          <Button size="sm" onClick={() => executeMut.mutate()} disabled={executeMut.isPending}>
            <Play className="h-3.5 w-3.5" />
            {executeMut.isPending ? "Executing..." : "Run Graph"}
          </Button>
        </div>
      </div>

      {validationResult && validationResult.issues.length > 0 ? (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs space-y-1">
          {validationResult.issues.map((iss, idx) => (
            <div key={idx} className={iss.severity === "error" ? "text-red-400" : "text-amber-300"}>
              [{iss.severity.toUpperCase()}] {iss.code}: {iss.message}
            </div>
          ))}
        </div>
      ) : null}

      {/* Main Studio Grid */}
      <div className="grid gap-4 lg:grid-cols-12">
        {/* Left Node Palette (All 20 Node Types) */}
        <Card className="lg:col-span-3 max-h-[560px] overflow-y-auto">
          <CardHeader className="pb-2">
            <CardTitle>Node Palette (20 Types)</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            {(["Control Flow", "AI & Agents", "Data & RAG", "Integrations & Safety"] as const).map(
              (cat) => (
                <div key={cat} className="space-y-1">
                  <p className="font-semibold text-[10px] uppercase tracking-wider text-[var(--muted-foreground)]">
                    {cat}
                  </p>
                  <div className="grid grid-cols-1 gap-1">
                    {WORKFLOW_NODE_PALETTE.filter((n) => n.category === cat).map((item) => (
                      <button
                        key={item.type}
                        draggable
                        onDragStart={(e) => {
                          e.dataTransfer.setData("application/maf-node-type", item.type);
                          e.dataTransfer.setData("application/maf-node-label", item.label);
                        }}
                        onClick={() => addNodeToCanvas(item.type, item.label)}
                        className="flex items-center justify-between rounded-md border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 text-left hover:border-blue-500/50 cursor-pointer"
                      >
                        <span>{item.label}</span>
                        <Plus className="h-3 w-3 text-[var(--muted-foreground)]" />
                      </button>
                    ))}
                  </div>
                </div>
              )
            )}
          </CardContent>
        </Card>

        {/* Center React Flow Canvas */}
        <Card className="lg:col-span-5 overflow-hidden">
          <div
            className="h-[560px] w-full bg-[#070b14]"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const ntype = e.dataTransfer.getData("application/maf-node-type") as WorkflowNodeType;
              const nlabel = e.dataTransfer.getData("application/maf-node-label");
              if (ntype) addNodeToCanvas(ntype, nlabel || ntype);
            }}
          >
            <ReactFlow
              nodes={nodes}
              edges={edges}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={(params: Connection) =>
                setEdges((eds) =>
                  addEdge(
                    {
                      ...params,
                      id: `e_${params.source}_${params.target}_${Date.now().toString().slice(-3)}`,
                      animated: true,
                      data: { condition_expr: "", input_mapping_json: {} },
                    },
                    eds
                  )
                )
              }
              onNodeClick={(_evt, node) => {
                setSelectedNodeId(node.id);
                setSelectedEdgeId(null);
              }}
              onEdgeClick={(_evt, edge) => {
                setSelectedEdgeId(edge.id);
                setSelectedNodeId(null);
              }}
              fitView
            >
              <Background />
              <Controls />
              <MiniMap />
            </ReactFlow>
          </div>
        </Card>

        {/* Right Inspector & Runner */}
        <Card className="lg:col-span-4 max-h-[560px] overflow-y-auto">
          <CardHeader className="pb-2">
            <CardTitle>
              {selectedNode
                ? `Node: ${String(selectedNode.data.label)}`
                : selectedEdge
                ? `Edge: ${selectedEdge.source} → ${selectedEdge.target}`
                : "Workflow Execution & Settings"}
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            {selectedNode ? (
              <>
                <div className="flex items-center justify-between">
                  <Badge tone="info">{String(selectedNode.data.nodeType)}</Badge>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="text-red-400"
                    onClick={() => {
                      setNodes((nds) => nds.filter((n) => n.id !== selectedNode.id));
                      setEdges((eds) =>
                        eds.filter(
                          (e) => e.source !== selectedNode.id && e.target !== selectedNode.id
                        )
                      );
                      setSelectedNodeId(null);
                    }}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    Remove
                  </Button>
                </div>

                <div>
                  <label className="mb-1 block font-medium">Label</label>
                  <Input
                    value={String(selectedNode.data.label || "")}
                    onChange={(e) =>
                      setNodes((nds) =>
                        nds.map((n) =>
                          n.id === selectedNode.id
                            ? { ...n, data: { ...n.data, label: e.target.value } }
                            : n
                        )
                      )
                    }
                  />
                </div>

                {(selectedNode.data.nodeType === "agent" ||
                  selectedNode.data.nodeType === "supervisor") && (
                  <div>
                    <label className="mb-1 block font-medium">Assign Agent</label>
                    <select
                      value={String((selectedNode.data.config_json as { agent_id?: string })?.agent_id || "")}
                      onChange={(e) => {
                        const nextCfg = {
                          ...(selectedNode.data.config_json as Record<string, unknown>),
                          agent_id: e.target.value,
                        };
                        setNodes((nds) =>
                          nds.map((n) =>
                            n.id === selectedNode.id
                              ? { ...n, data: { ...n.data, config_json: nextCfg } }
                              : n
                          )
                        );
                      }}
                      className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                    >
                      <option value="">Select Agent...</option>
                      {agentsQuery.data?.map((ag) => (
                        <option key={ag.id} value={ag.id}>
                          {ag.name} ({ag.agent_type})
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                {selectedNode.data.nodeType === "knowledge_retrieval" && (
                  <div>
                    <label className="mb-1 block font-medium">Knowledge Base</label>
                    <select
                      value={String(
                        (selectedNode.data.config_json as { knowledge_base_id?: string })
                          ?.knowledge_base_id || ""
                      )}
                      onChange={(e) => {
                        const nextCfg = {
                          ...(selectedNode.data.config_json as Record<string, unknown>),
                          knowledge_base_id: e.target.value,
                        };
                        setNodes((nds) =>
                          nds.map((n) =>
                            n.id === selectedNode.id
                              ? { ...n, data: { ...n.data, config_json: nextCfg } }
                              : n
                          )
                        );
                      }}
                      className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                    >
                      <option value="">Select KB...</option>
                      {kbsQuery.data?.map((kb) => (
                        <option key={kb.id} value={kb.id}>
                          {kb.name}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                {selectedNode.data.nodeType === "llm" && (
                  <div>
                    <label className="mb-1 block font-medium">Model Configuration</label>
                    <select
                      value={String(
                        (selectedNode.data.config_json as { model_config_id?: string })
                          ?.model_config_id || ""
                      )}
                      onChange={(e) => {
                        const nextCfg = {
                          ...(selectedNode.data.config_json as Record<string, unknown>),
                          model_config_id: e.target.value,
                        };
                        setNodes((nds) =>
                          nds.map((n) =>
                            n.id === selectedNode.id
                              ? { ...n, data: { ...n.data, config_json: nextCfg } }
                              : n
                          )
                        );
                      }}
                      className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                    >
                      <option value="">Select Model...</option>
                      {allModels.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.providerName} · {m.display_name}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                <div>
                  <label className="mb-1 block font-medium">Node Config JSON (Monaco)</label>
                  <div className="h-40 overflow-hidden rounded-lg border border-[var(--border)]">
                    <MonacoEditor
                      height="160px"
                      defaultLanguage="json"
                      theme="vs-dark"
                      value={nodeConfigJson}
                      onChange={(v) => {
                        setNodeConfigJson(v || "{}");
                        try {
                          const parsed = JSON.parse(v || "{}");
                          setNodes((nds) =>
                            nds.map((n) =>
                              n.id === selectedNode.id
                                ? { ...n, data: { ...n.data, config_json: parsed } }
                                : n
                            )
                          );
                        } catch {
                          // wait for valid json
                        }
                      }}
                      options={{ minimap: { enabled: false }, fontSize: 11 }}
                    />
                  </div>
                </div>
              </>
            ) : selectedEdge ? (
              <>
                <div>
                  <label className="mb-1 block font-medium">
                    Condition Expression (e.g. <code>risk == high</code> or <code>default</code>)
                  </label>
                  <Input
                    value={String(
                      (selectedEdge.data as { condition_expr?: string })?.condition_expr || ""
                    )}
                    onChange={(e) =>
                      setEdges((eds) =>
                        eds.map((edge) =>
                          edge.id === selectedEdge.id
                            ? {
                                ...edge,
                                label: e.target.value || undefined,
                                data: { ...(edge.data || {}), condition_expr: e.target.value },
                              }
                            : edge
                        )
                      )
                    }
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium">
                    Edge Input Mapping Contract (JSON)
                  </label>
                  <div className="h-36 overflow-hidden rounded-lg border border-[var(--border)]">
                    <MonacoEditor
                      height="144px"
                      defaultLanguage="json"
                      theme="vs-dark"
                      value={edgeMappingJson}
                      onChange={(v) => {
                        setEdgeMappingJson(v || "{}");
                        try {
                          const parsed = JSON.parse(v || "{}");
                          setEdges((eds) =>
                            eds.map((edge) =>
                              edge.id === selectedEdge.id
                                ? {
                                    ...edge,
                                    data: { ...(edge.data || {}), input_mapping_json: parsed },
                                  }
                                : edge
                            )
                          );
                        } catch {
                          // ignore until valid json
                        }
                      }}
                      options={{ minimap: { enabled: false }, fontSize: 11 }}
                    />
                  </div>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  className="text-red-400"
                  onClick={() => {
                    setEdges((eds) => eds.filter((e) => e.id !== selectedEdge.id));
                    setSelectedEdgeId(null);
                  }}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Delete Connection
                </Button>
              </>
            ) : (
              <>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="mb-1 block font-medium">Max Iterations</label>
                    <Input
                      type="number"
                      min={1}
                      max={200}
                      value={maxIterations}
                      onChange={(e) => setMaxIterations(Number(e.target.value))}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-medium">Cycle Policy</label>
                    <select
                      value={cyclePolicy}
                      onChange={(e) =>
                        setCyclePolicy(e.target.value as "disallow" | "allow_bounded")
                      }
                      className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                    >
                      <option value="disallow">disallow</option>
                      <option value="allow_bounded">allow_bounded</option>
                    </select>
                  </div>
                </div>

                <div>
                  <label className="mb-1 block font-medium">Execution Input Payload</label>
                  <div className="h-28 overflow-hidden rounded-lg border border-[var(--border)]">
                    <MonacoEditor
                      height="112px"
                      defaultLanguage="json"
                      theme="vs-dark"
                      value={execInputJson}
                      onChange={(v) => setExecInputJson(v || "{}")}
                      options={{ minimap: { enabled: false }, fontSize: 11 }}
                    />
                  </div>
                </div>

                {lastExecution ? (
                  <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3 space-y-2">
                    <div className="flex items-center justify-between">
                      <Badge
                        tone={
                          lastExecution.status === "completed"
                            ? "success"
                            : lastExecution.status === "waiting_approval"
                            ? "warning"
                            : "danger"
                        }
                      >
                        {lastExecution.status}
                      </Badge>
                      <span className="text-[11px] text-[var(--muted-foreground)]">
                        {lastExecution.steps.length} steps · {lastExecution.duration_ms}ms
                      </span>
                    </div>
                    <pre className="max-h-36 overflow-auto text-[11px]">
                      {JSON.stringify(lastExecution.output_payload_json, null, 2)}
                    </pre>
                  </div>
                ) : null}
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
