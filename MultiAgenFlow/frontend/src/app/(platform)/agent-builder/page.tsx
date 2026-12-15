"use client";

import React, { Suspense, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import dynamic from "next/dynamic";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  MiniMap,
  Position,
  ReactFlow,
  addEdge,
  useEdgesState,
  useNodesState,
  type Connection,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  Bot,
  CheckCircle2,
  Cpu,
  Database,
  FileText,
  Play,
  Save,
  ShieldAlert,
  Wrench,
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
  filesApi,
  knowledgeBasesApi,
  providersApi,
} from "@/services/api";
import { useUIStore } from "@/stores/ui-store";
import type { AgentTestRunItem } from "@/types/platform";

const MonacoEditor = dynamic(() => import("@monaco-editor/react"), { ssr: false });

const AGENT_TYPES = [
  "supervisor",
  "research",
  "document_analysis",
  "data_extraction",
  "coding",
  "sql",
  "rag",
  "validation",
  "summarization",
  "custom",
] as const;

type InspectorTab =
  | "agent_core"
  | "llm_model"
  | "knowledge_rag"
  | "files_scope"
  | "tools_mcp"
  | "guardrails_policy"
  | "sandbox";

function toSlug(v: string) {
  return v.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

interface StudioNodeData extends Record<string, unknown> {
  category: string;
  title: string;
  subtitle: string;
  accent: string;
  active?: boolean;
  isCore?: boolean;
  hasLeftHandle?: boolean;
  hasRightHandle?: boolean;
}

const NODE_ICON_MAP: Record<string, React.ComponentType<{ className?: string }>> = {
  llm_model: Cpu,
  knowledge_rag: Database,
  files_scope: FileText,
  agent_core: Bot,
  tools_mcp: Wrench,
  guardrails_policy: ShieldAlert,
};

function StudioNode({ id, data }: NodeProps<Node<StudioNodeData>>) {
  const Icon = NODE_ICON_MAP[id] || Bot;
  const isCore = Boolean(data.isCore);

  return (
    <div
      className={`group relative rounded-xl border px-3.5 py-2.5 transition-all ${
        isCore
          ? "w-[236px] bg-blue-600 text-white border-blue-400/70 shadow-lg shadow-blue-600/20"
          : "w-[216px] bg-[var(--surface)] text-[var(--foreground)] border-[var(--border)] shadow-sm hover:border-blue-400/60"
      } ${data.active ? "ring-2 ring-blue-500/50 ring-offset-1 ring-offset-[var(--bg)]" : ""}`}
    >
      {data.hasLeftHandle !== false ? (
        <Handle
          type="target"
          position={Position.Left}
          className="!h-2 !w-2 !border-0 !bg-slate-400 dark:!bg-slate-500"
        />
      ) : null}

      <div className="flex items-start gap-2.5">
        <div
          className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${
            isCore ? "bg-white/15 text-white" : data.accent
          }`}
        >
          <Icon className="h-3.5 w-3.5" />
        </div>
        <div className="min-w-0 flex-1">
          <p
            className={`text-[10px] font-semibold uppercase tracking-wider ${
              isCore ? "text-blue-100" : "text-[var(--muted-foreground)]"
            }`}
          >
            {data.category}
          </p>
          <p className="truncate text-xs font-semibold leading-tight mt-0.5">{data.title}</p>
          <p
            className={`truncate text-[11px] mt-0.5 ${
              isCore ? "text-blue-100/90" : "text-[var(--muted-foreground)]"
            }`}
          >
            {data.subtitle}
          </p>
        </div>
      </div>

      {data.hasRightHandle !== false ? (
        <Handle
          type="source"
          position={Position.Right}
          className="!h-2 !w-2 !border-0 !bg-slate-400 dark:!bg-slate-500"
        />
      ) : null}
    </div>
  );
}

const STUDIO_NODE_TYPES = { studio: StudioNode };

const INSPECTOR_TABS: Array<{
  id: InspectorTab;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { id: "agent_core", label: "Identity", icon: Bot },
  { id: "llm_model", label: "Model", icon: Cpu },
  { id: "knowledge_rag", label: "KBs", icon: Database },
  { id: "files_scope", label: "Files", icon: FileText },
  { id: "tools_mcp", label: "Tools", icon: Wrench },
  { id: "guardrails_policy", label: "Policies", icon: ShieldAlert },
  { id: "sandbox", label: "Test", icon: Play },
];

function AgentBuilderContent() {
  const searchParams = useSearchParams();
  const initialAgentId = searchParams.get("agentId");
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const theme = useUIStore((s) => s.theme);
  const { activeWorkspaceId, activeProjectId } = useProjectScope();

  const [agentId, setAgentId] = useState<string | null>(initialAgentId);
  const [activeTab, setActiveTab] = useState<InspectorTab>("agent_core");

  // Identity & Instructions
  const [name, setName] = useState("Compliance Analyst Agent");
  const [slug, setSlug] = useState("compliance-analyst");
  const [description, setDescription] = useState("Analyzes authorized docs and produces structured findings.");
  const [agentType, setAgentType] = useState<string>("rag");
  const [systemInstructions, setSystemInstructions] = useState(
    "You are an enterprise AI analyst. Rely strictly on authorized knowledge base context and cite document titles."
  );
  const [roleResponsibilities, setRoleResponsibilities] = useState(
    "Retrieve authorized context, evaluate compliance rules, and return structured answers."
  );

  // LLM & Memory
  const [modelConfigId, setModelConfigId] = useState<string>("");
  const [fallbackModelId, setFallbackModelId] = useState<string>("");
  const [temperature, setTemperature] = useState(0.2);
  const [maxTokens, setMaxTokens] = useState(2048);
  const [contextWindow, setContextWindow] = useState(128000);
  const [memoryMaxMessages, setMemoryMaxMessages] = useState(12);

  // Scopes & Permissions
  const [selectedKbIds, setSelectedKbIds] = useState<string[]>([]);
  const [selectedFileIds, setSelectedFileIds] = useState<string[]>([]);
  const [toolPermsText, setToolPermsText] = useState("search_knowledge, extract_entities");
  const [mcpPermsText, setMcpPermsText] = useState("");

  // Schemas, Retries, Limits, Guardrails
  const [inputSchemaText, setInputSchemaText] = useState(
    JSON.stringify(
      { type: "object", properties: { query: { type: "string" } }, required: ["query"] },
      null,
      2
    )
  );
  const [outputSchemaText, setOutputSchemaText] = useState(
    JSON.stringify(
      { type: "object", properties: { answer: { type: "string" }, citations: { type: "array" } } },
      null,
      2
    )
  );
  const [maxRetries, setMaxRetries] = useState(1);
  const [timeoutSeconds, setTimeoutSeconds] = useState(60);
  const [maxIterations, setMaxIterations] = useState(8);
  const [maxCostUsd, setMaxCostUsd] = useState(1.0);
  const [injectionCheck, setInjectionCheck] = useState(true);
  const [piiRedaction, setPiiRedaction] = useState(true);
  const [humanApproval, setHumanApproval] = useState(false);

  // Sandbox Test State
  const [testQuery, setTestQuery] = useState("Summarize key compliance obligations and limits.");
  const [lastTestRun, setLastTestRun] = useState<AgentTestRunItem | null>(null);

  const providersQuery = useQuery({ queryKey: ["model-providers"], queryFn: providersApi.list });
  const kbsQuery = useQuery({
    queryKey: ["knowledge-bases", activeProjectId],
    queryFn: () => knowledgeBasesApi.list(activeProjectId || undefined),
    enabled: Boolean(activeProjectId),
  });
  const filesQuery = useQuery({
    queryKey: ["files", activeProjectId],
    queryFn: () => filesApi.list({ project_id: activeProjectId || undefined }),
    enabled: Boolean(activeProjectId),
  });
  const agentQuery = useQuery({
    queryKey: ["agent", agentId],
    queryFn: () => agentsApi.get(agentId!),
    enabled: Boolean(agentId),
  });

  useEffect(() => {
    const ag = agentQuery.data;
    if (!ag) return;
    setName(ag.name);
    setSlug(ag.slug);
    setDescription(ag.description);
    setAgentType(ag.agent_type);
    const cfg = ag.active_config;
    if (!cfg) return;
    setSystemInstructions(cfg.system_instructions);
    setRoleResponsibilities(cfg.role_responsibilities);
    setModelConfigId(cfg.model_config_id || "");
    setFallbackModelId(cfg.fallback_model_config_id || "");
    setTemperature(cfg.temperature);
    setMaxTokens(cfg.max_tokens);
    setContextWindow(cfg.context_window);
    setMemoryMaxMessages(Number((cfg.memory_config_json as { max_messages?: number })?.max_messages ?? 12));
    setSelectedKbIds(cfg.knowledge_base_ids_json || []);
    setSelectedFileIds(cfg.file_access_json?.file_ids || []);
    setToolPermsText((cfg.tool_permissions_json || []).join(", "));
    setMcpPermsText((cfg.mcp_server_permissions_json || []).join(", "));
    setInputSchemaText(JSON.stringify(cfg.input_schema_json || {}, null, 2));
    setOutputSchemaText(JSON.stringify(cfg.output_schema_json || {}, null, 2));
    setMaxRetries(Number(cfg.retry_config_json?.max_retries ?? 1));
    setTimeoutSeconds(cfg.timeout_seconds);
    setMaxIterations(Number(cfg.execution_limits_json?.max_iterations ?? 8));
    setMaxCostUsd(Number(cfg.execution_limits_json?.max_cost_usd ?? 1.0));
    setInjectionCheck(Boolean(cfg.guardrails_config_json?.prompt_injection_check ?? true));
    setPiiRedaction(Boolean(cfg.guardrails_config_json?.pii_redaction ?? true));
    setHumanApproval(cfg.human_approval_required);
  }, [agentQuery.data]);

  const allModels = useMemo(() => {
    return (providersQuery.data || []).flatMap((p) =>
      p.models.map((m) => ({ ...m, providerName: p.name }))
    );
  }, [providersQuery.data]);

  const selectedModelLabel =
    allModels.find((m) => m.id === modelConfigId)?.display_name || "Unassigned Model";

  const toolCount = toolPermsText.split(",").filter((x) => x.trim()).length;
  const mcpCount = mcpPermsText.split(",").filter((x) => x.trim()).length;

  const initialNodes: Node<StudioNodeData>[] = useMemo(
    () => [
      {
        id: "llm_model",
        type: "studio",
        position: { x: 20, y: 20 },
        data: {
          category: "Model",
          title: selectedModelLabel,
          subtitle: `Temp ${temperature} · ${maxTokens} tok`,
          accent: "bg-blue-500/10 text-blue-500",
          active: activeTab === "llm_model",
          hasLeftHandle: false,
        },
      },
      {
        id: "knowledge_rag",
        type: "studio",
        position: { x: 20, y: 140 },
        data: {
          category: "Knowledge",
          title: `${selectedKbIds.length} Knowledge Base${selectedKbIds.length === 1 ? "" : "s"}`,
          subtitle: selectedKbIds.length > 0 ? "RAG retrieval enabled" : "No KBs scoped",
          accent: "bg-emerald-500/10 text-emerald-500",
          active: activeTab === "knowledge_rag",
          hasLeftHandle: false,
        },
      },
      {
        id: "files_scope",
        type: "studio",
        position: { x: 20, y: 260 },
        data: {
          category: "Files",
          title: `${selectedFileIds.length} Scoped File${selectedFileIds.length === 1 ? "" : "s"}`,
          subtitle: selectedFileIds.length > 0 ? "Direct file access" : "No files attached",
          accent: "bg-sky-500/10 text-sky-500",
          active: activeTab === "files_scope",
          hasLeftHandle: false,
        },
      },
      {
        id: "agent_core",
        type: "studio",
        position: { x: 310, y: 136 },
        data: {
          category: "Agent Core",
          title: name || "Untitled Agent",
          subtitle: `Type: ${agentType}`,
          accent: "bg-blue-500/20 text-white",
          isCore: true,
          active: activeTab === "agent_core",
        },
      },
      {
        id: "tools_mcp",
        type: "studio",
        position: { x: 615, y: 76 },
        data: {
          category: "Tools & MCP",
          title: `${toolCount} Tool${toolCount === 1 ? "" : "s"} · ${mcpCount} MCP`,
          subtitle: toolCount + mcpCount > 0 ? "Capabilities active" : "No tools granted",
          accent: "bg-purple-500/10 text-purple-500",
          active: activeTab === "tools_mcp",
          hasRightHandle: false,
        },
      },
      {
        id: "guardrails_policy",
        type: "studio",
        position: { x: 615, y: 204 },
        data: {
          category: "Guardrails",
          title: humanApproval ? "Human Approval Req" : "Autonomous Policy",
          subtitle: [injectionCheck ? "Injection" : null, piiRedaction ? "PII" : null].filter(Boolean).join(" · ") || "Standard",
          accent: "bg-amber-500/10 text-amber-500",
          active: activeTab === "guardrails_policy",
          hasRightHandle: false,
        },
      },
    ],
    [
      selectedModelLabel,
      temperature,
      maxTokens,
      selectedKbIds.length,
      selectedFileIds.length,
      name,
      agentType,
      toolCount,
      mcpCount,
      humanApproval,
      injectionCheck,
      piiRedaction,
      activeTab,
    ]
  );

  const initialEdges: Edge[] = useMemo(
    () => [
      { id: "e-llm", source: "llm_model", target: "agent_core", type: "default", animated: true, style: { stroke: "#3b82f6", strokeWidth: 2 } },
      { id: "e-kb", source: "knowledge_rag", target: "agent_core", type: "default", animated: true, style: { stroke: "#10b981", strokeWidth: 2 } },
      { id: "e-files", source: "files_scope", target: "agent_core", type: "default", style: { stroke: "#0ea5e9", strokeWidth: 2 } },
      { id: "e-tools", source: "agent_core", target: "tools_mcp", type: "default", animated: true, style: { stroke: "#a855f7", strokeWidth: 2 } },
      { id: "e-guard", source: "agent_core", target: "guardrails_policy", type: "default", style: { stroke: "#f59e0b", strokeWidth: 2 } },
    ],
    []
  );

  const [nodes, setNodes, onNodesChange] = useNodesState(initialNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(initialEdges);

  useEffect(() => {
    setNodes(initialNodes);
  }, [initialNodes, setNodes]);

  const buildConfigPayload = () => {
    let parsedInput = {};
    let parsedOutput = {};
    try {
      parsedInput = JSON.parse(inputSchemaText);
      parsedOutput = JSON.parse(outputSchemaText);
    } catch {
      throw new Error("Input or Output Schema contains invalid JSON.");
    }

    return {
      system_instructions: systemInstructions,
      role_responsibilities: roleResponsibilities,
      model_config_id: modelConfigId || null,
      fallback_model_config_id: fallbackModelId || null,
      temperature,
      max_tokens: maxTokens,
      context_window: contextWindow,
      memory_config_json: { type: "window", max_messages: memoryMaxMessages },
      tool_permissions_json: toolPermsText.split(",").map((s) => s.trim()).filter(Boolean),
      mcp_server_permissions_json: mcpPermsText.split(",").map((s) => s.trim()).filter(Boolean),
      knowledge_base_ids_json: selectedKbIds,
      file_access_json: { mode: "scoped", file_ids: selectedFileIds },
      input_schema_json: parsedInput,
      output_schema_json: parsedOutput,
      retry_config_json: { max_retries: maxRetries, backoff_seconds: 1.0 },
      timeout_seconds: timeoutSeconds,
      execution_limits_json: { max_iterations: maxIterations, max_cost_usd: maxCostUsd },
      guardrails_config_json: {
        prompt_injection_check: injectionCheck,
        pii_redaction: piiRedaction,
        untrusted_data_isolation: true,
      },
      human_approval_required: humanApproval,
      ui_graph_json: { nodes: nodes.map((n) => ({ id: n.id, position: n.position })) },
    };
  };

  const saveMut = useMutation({
    mutationFn: async () => {
      if (!activeWorkspaceId || !activeProjectId) {
        throw new Error("Select a workspace and project first.");
      }
      const cfg = buildConfigPayload();
      if (agentId) {
        return agentsApi.update(agentId, {
          name: name.trim(),
          description: description.trim(),
          agent_type: agentType,
          config: cfg,
        });
      }
      return agentsApi.create({
        workspace_id: activeWorkspaceId,
        project_id: activeProjectId,
        name: name.trim(),
        slug: toSlug(slug || name),
        description: description.trim(),
        agent_type: agentType,
        config: cfg,
      });
    },
    onSuccess: (saved) => {
      setAgentId(saved.id);
      queryClient.invalidateQueries({ queryKey: ["agents"] });
      queryClient.invalidateQueries({ queryKey: ["agent", saved.id] });
      pushToast({
        title: "Agent saved",
        description: `${saved.name} (v${saved.current_version} ${saved.status})`,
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

  const publishMut = useMutation({
    mutationFn: () => agentsApi.publish(agentId!),
    onSuccess: (pub) => {
      queryClient.invalidateQueries({ queryKey: ["agents"] });
      queryClient.invalidateQueries({ queryKey: ["agent", pub.id] });
      pushToast({ title: "Agent published", description: `v${pub.published_version} live`, variant: "success" });
    },
  });

  const testMut = useMutation({
    mutationFn: async () => {
      let targetId = agentId;
      if (!targetId) {
        const created = await saveMut.mutateAsync();
        targetId = created.id;
      }
      return agentsApi.test(targetId, { input_payload: { query: testQuery } });
    },
    onSuccess: (run) => {
      setLastTestRun(run);
      setActiveTab("sandbox");
      pushToast({
        title: run.status === "completed" ? "Sandbox test passed" : "Sandbox test failed",
        description: run.error_message || `${run.total_tokens} tokens · ${run.latency_ms}ms`,
        variant: run.status === "completed" ? "success" : "error",
      });
    },
  });

  if (!activeProjectId) {
    return (
      <EmptyState
        icon={<Bot className="h-5 w-5" />}
        title="Select an Active Project"
        description="Agents are scoped to a workspace project."
      />
    );
  }

  return (
    <div className="flex flex-col gap-3 lg:h-full lg:min-h-0">
      {/* Top Action Toolbar */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2.5">
            <h2 className="text-lg font-semibold tracking-tight">Visual Agent Builder</h2>
            {agentQuery.data ? (
              <Badge tone={agentQuery.data.status === "published" ? "success" : "warning"}>
                v{agentQuery.data.current_version} · {agentQuery.data.status}
              </Badge>
            ) : (
              <Badge tone="neutral">Draft</Badge>
            )}
          </div>
          <p className="text-xs text-[var(--muted-foreground)] mt-0.5">
            Click any node on the architecture graph to configure its prompts, models, knowledge, tools, and policies.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" onClick={() => saveMut.mutate()} disabled={saveMut.isPending}>
            <Save className="h-3.5 w-3.5" />
            {saveMut.isPending ? "Saving..." : "Save Draft"}
          </Button>
          <Button size="sm" variant="secondary" onClick={() => testMut.mutate()} disabled={testMut.isPending}>
            <Play className="h-3.5 w-3.5 text-sky-500" />
            {testMut.isPending ? "Running..." : "Test Sandbox"}
          </Button>
          {agentId ? (
            <Button size="sm" onClick={() => publishMut.mutate()} disabled={publishMut.isPending}>
              <CheckCircle2 className="h-3.5 w-3.5" />
              Publish
            </Button>
          ) : null}
        </div>
      </div>

      {/* Main Split: React Flow Canvas + Configuration Panel */}
      <div className="grid gap-3 lg:grid-cols-12 lg:flex-1 lg:min-h-0">
        <Card className="lg:col-span-7 relative overflow-hidden h-[460px] lg:h-full lg:min-h-0">
          <div className="pointer-events-none absolute left-3.5 top-3.5 z-10 flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)]/90 px-2.5 py-1 text-[11px] font-medium text-[var(--muted-foreground)] shadow-sm backdrop-blur">
            <span className="h-2 w-2 rounded-full bg-blue-500" />
            <span>{name || "Untitled Agent"}</span>
            <span className="opacity-50">·</span>
            <span>Click a node to inspect</span>
          </div>

          <div className="h-full w-full bg-[var(--bg)]">
            <ReactFlow
              colorMode={theme}
              nodes={nodes}
              edges={edges}
              nodeTypes={STUDIO_NODE_TYPES}
              defaultEdgeOptions={{ type: "default" }}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={(params: Connection) => setEdges((eds) => addEdge(params, eds))}
              onNodeClick={(_evt, node) => setActiveTab(node.id as InspectorTab)}
              fitView
              fitViewOptions={{ padding: 0.2 }}
              proOptions={{ hideAttribution: true }}
            >
              <Background
                variant={BackgroundVariant.Dots}
                gap={20}
                size={1}
                color={theme === "dark" ? "#334155" : "#cbd5e1"}
              />
              <Controls showInteractive={false} />
              <MiniMap
                pannable
                zoomable
                style={{ width: 124, height: 78 }}
                nodeColor={(n) => (n.id === "agent_core" ? "#2563eb" : theme === "dark" ? "#334155" : "#94a3b8")}
                maskColor={theme === "dark" ? "rgba(9, 13, 22, 0.7)" : "rgba(241, 245, 249, 0.7)"}
              />
            </ReactFlow>
          </div>
        </Card>

        {/* Right Side Configuration Panel */}
        <Card className="lg:col-span-5 flex flex-col overflow-hidden lg:h-full lg:min-h-0">
          <div className="border-b border-[var(--border)] bg-[var(--surface)] p-2">
            <div className="grid grid-cols-7 gap-1 rounded-lg bg-[var(--surface-muted)] p-1">
              {INSPECTOR_TABS.map((t) => {
                const Icon = t.icon;
                const isActive = activeTab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setActiveTab(t.id)}
                    className={`flex flex-col items-center justify-center gap-0.5 rounded-md py-1.5 px-1 text-[10px] font-medium leading-tight transition-colors cursor-pointer ${
                      isActive
                        ? "bg-blue-600 text-white shadow-sm"
                        : "text-[var(--muted-foreground)] hover:bg-[var(--surface)] hover:text-[var(--foreground)]"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate max-w-full">{t.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <CardContent className="studio-scroll flex-1 overflow-y-auto p-4 space-y-4 text-xs">
            {activeTab === "agent_core" ? (
              <div className="space-y-3.5">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div className="sm:col-span-2">
                    <label className="mb-1.5 block text-[11px] font-medium text-[var(--muted-foreground)]">
                      Agent Name
                    </label>
                    <Input
                      value={name}
                      onChange={(e) => {
                        setName(e.target.value);
                        if (!agentId) setSlug(toSlug(e.target.value));
                      }}
                    />
                  </div>
                  <div>
                    <label className="mb-1.5 block text-[11px] font-medium text-[var(--muted-foreground)]">
                      Agent Type
                    </label>
                    <select
                      value={agentType}
                      onChange={(e) => setAgentType(e.target.value)}
                      className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2.5 text-xs text-[var(--foreground)] focus:outline-none focus:ring-2 focus:ring-blue-500"
                    >
                      {AGENT_TYPES.map((t) => (
                        <option key={t} value={t}>
                          {t}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
                <div>
                  <label className="mb-1.5 block text-[11px] font-medium text-[var(--muted-foreground)]">
                    Slug
                  </label>
                  <Input value={slug} onChange={(e) => setSlug(toSlug(e.target.value))} disabled={Boolean(agentId)} />
                </div>
                <div>
                  <label className="mb-1.5 block text-[11px] font-medium text-[var(--muted-foreground)]">
                    Description
                  </label>
                  <textarea
                    rows={2}
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    className="w-full resize-none rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-xs leading-relaxed text-[var(--foreground)] placeholder:text-[var(--muted-foreground)] focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                </div>
                <div>
                  <label className="mb-1.5 block text-[11px] font-medium text-[var(--muted-foreground)]">
                    Role & Responsibilities
                  </label>
                  <textarea
                    rows={2}
                    value={roleResponsibilities}
                    onChange={(e) => setRoleResponsibilities(e.target.value)}
                    className="w-full resize-none rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-xs leading-relaxed text-[var(--foreground)] placeholder:text-[var(--muted-foreground)] focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                </div>
                <div>
                  <label className="mb-1.5 block text-[11px] font-medium text-[var(--muted-foreground)]">
                    System Instructions
                  </label>
                  <div className="h-44 overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--bg)]">
                    <MonacoEditor
                      height="176px"
                      defaultLanguage="markdown"
                      theme={theme === "dark" ? "vs-dark" : "light"}
                      value={systemInstructions}
                      onChange={(v) => setSystemInstructions(v || "")}
                      options={{
                        minimap: { enabled: false },
                        fontSize: 12,
                        wordWrap: "on",
                        lineNumbers: "off",
                        scrollBeyondLastLine: false,
                        padding: { top: 10, bottom: 10 },
                      }}
                    />
                  </div>
                </div>
              </div>
            ) : null}

            {activeTab === "llm_model" ? (
              <div className="space-y-3">
                <div>
                  <label className="mb-1 block font-medium">Primary Model Configuration</label>
                  <select
                    value={modelConfigId}
                    onChange={(e) => setModelConfigId(e.target.value)}
                    className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                  >
                    <option value="">Select configured model...</option>
                    {allModels.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.providerName} · {m.display_name} ({m.model_name})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-medium">Fallback Model (optional)</label>
                  <select
                    value={fallbackModelId}
                    onChange={(e) => setFallbackModelId(e.target.value)}
                    className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                  >
                    <option value="">None</option>
                    {allModels.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.providerName} · {m.display_name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="mb-1 block font-medium">Temperature ({temperature})</label>
                    <Input
                      type="number"
                      step="0.1"
                      min={0}
                      max={2}
                      value={temperature}
                      onChange={(e) => setTemperature(Number(e.target.value))}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-medium">Max Tokens</label>
                    <Input
                      type="number"
                      value={maxTokens}
                      onChange={(e) => setMaxTokens(Number(e.target.value))}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-medium">Context Window</label>
                    <Input
                      type="number"
                      value={contextWindow}
                      onChange={(e) => setContextWindow(Number(e.target.value))}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block font-medium">Memory Window (msgs)</label>
                    <Input
                      type="number"
                      value={memoryMaxMessages}
                      onChange={(e) => setMemoryMaxMessages(Number(e.target.value))}
                    />
                  </div>
                </div>
              </div>
            ) : null}

            {activeTab === "knowledge_rag" ? (
              <div className="space-y-2">
                <p className="font-medium">Authorized Knowledge Bases</p>
                {kbsQuery.data?.map((kb) => (
                  <label
                    key={kb.id}
                    className="flex items-center justify-between rounded-lg border border-[var(--border)] p-2.5 cursor-pointer"
                  >
                    <span className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={selectedKbIds.includes(kb.id)}
                        onChange={(e) =>
                          setSelectedKbIds((prev) =>
                            e.target.checked ? [...prev, kb.id] : prev.filter((x) => x !== kb.id)
                          )
                        }
                      />
                      <span>{kb.name}</span>
                    </span>
                    <Badge tone="neutral">{kb.document_count} docs</Badge>
                  </label>
                ))}
                {!kbsQuery.data?.length ? (
                  <p className="text-[var(--muted-foreground)]">No Knowledge Bases in this project yet.</p>
                ) : null}
              </div>
            ) : null}

            {activeTab === "files_scope" ? (
              <div className="space-y-2">
                <p className="font-medium">Authorized Project Files</p>
                {filesQuery.data?.map((f) => (
                  <label
                    key={f.id}
                    className="flex items-center justify-between rounded-lg border border-[var(--border)] p-2.5 cursor-pointer"
                  >
                    <span className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={selectedFileIds.includes(f.id)}
                        onChange={(e) =>
                          setSelectedFileIds((prev) =>
                            e.target.checked ? [...prev, f.id] : prev.filter((x) => x !== f.id)
                          )
                        }
                      />
                      <span>{f.filename}</span>
                    </span>
                    <Badge tone="neutral">{f.processing_status}</Badge>
                  </label>
                ))}
                {!filesQuery.data?.length ? (
                  <p className="text-[var(--muted-foreground)]">No uploaded files in this project yet.</p>
                ) : null}
              </div>
            ) : null}

            {activeTab === "tools_mcp" ? (
              <div className="space-y-3">
                <div>
                  <label className="mb-1 block font-medium">Allowed Tool Names (comma-separated)</label>
                  <Input value={toolPermsText} onChange={(e) => setToolPermsText(e.target.value)} />
                </div>
                <div>
                  <label className="mb-1 block font-medium">Allowed MCP Servers (comma-separated)</label>
                  <Input
                    placeholder="github-mcp, postgres-ro-mcp"
                    value={mcpPermsText}
                    onChange={(e) => setMcpPermsText(e.target.value)}
                  />
                </div>
              </div>
            ) : null}

            {activeTab === "guardrails_policy" ? (
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="mb-1 block font-medium">Max Retries</label>
                    <Input type="number" value={maxRetries} onChange={(e) => setMaxRetries(Number(e.target.value))} />
                  </div>
                  <div>
                    <label className="mb-1 block font-medium">Timeout (sec)</label>
                    <Input type="number" value={timeoutSeconds} onChange={(e) => setTimeoutSeconds(Number(e.target.value))} />
                  </div>
                  <div>
                    <label className="mb-1 block font-medium">Max Iterations</label>
                    <Input type="number" value={maxIterations} onChange={(e) => setMaxIterations(Number(e.target.value))} />
                  </div>
                  <div>
                    <label className="mb-1 block font-medium">Max Cost (USD)</label>
                    <Input type="number" step="0.1" value={maxCostUsd} onChange={(e) => setMaxCostUsd(Number(e.target.value))} />
                  </div>
                </div>
                <div className="space-y-1.5">
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={injectionCheck} onChange={(e) => setInjectionCheck(e.target.checked)} />
                    <span>Prompt injection defense</span>
                  </label>
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={piiRedaction} onChange={(e) => setPiiRedaction(e.target.checked)} />
                    <span>PII & secret redaction</span>
                  </label>
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={humanApproval} onChange={(e) => setHumanApproval(e.target.checked)} />
                    <span>Require human approval before sensitive actions</span>
                  </label>
                </div>
                <div>
                  <label className="mb-1 block font-medium">Input JSON Schema</label>
                  <div className="h-28 overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--bg)]">
                    <MonacoEditor
                      height="112px"
                      defaultLanguage="json"
                      theme={theme === "dark" ? "vs-dark" : "light"}
                      value={inputSchemaText}
                      onChange={(v) => setInputSchemaText(v || "{}")}
                      options={{ minimap: { enabled: false }, fontSize: 11, scrollBeyondLastLine: false }}
                    />
                  </div>
                </div>
                <div>
                  <label className="mb-1 block font-medium">Output JSON Schema</label>
                  <div className="h-28 overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--bg)]">
                    <MonacoEditor
                      height="112px"
                      defaultLanguage="json"
                      theme={theme === "dark" ? "vs-dark" : "light"}
                      value={outputSchemaText}
                      onChange={(v) => setOutputSchemaText(v || "{}")}
                      options={{ minimap: { enabled: false }, fontSize: 11, scrollBeyondLastLine: false }}
                    />
                  </div>
                </div>
              </div>
            ) : null}

            {activeTab === "sandbox" ? (
              <div className="space-y-3">
                <div>
                  <label className="mb-1 block font-medium">Sandbox Query Input</label>
                  <Input value={testQuery} onChange={(e) => setTestQuery(e.target.value)} />
                </div>
                <Button size="sm" onClick={() => testMut.mutate()} disabled={testMut.isPending}>
                  <Play className="h-3.5 w-3.5" />
                  Run Independent Agent Test
                </Button>
                {lastTestRun ? (
                  <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <Badge tone={lastTestRun.status === "completed" ? "success" : "danger"}>
                        {lastTestRun.status}
                      </Badge>
                      <span className="text-[11px] text-[var(--muted-foreground)]">
                        {lastTestRun.total_tokens} tokens · ${lastTestRun.estimated_cost_usd} · {lastTestRun.latency_ms}ms
                      </span>
                    </div>
                    {lastTestRun.error_message ? (
                      <p className="text-red-400">{lastTestRun.error_message}</p>
                    ) : (
                      <pre className="max-h-44 overflow-auto whitespace-pre-wrap text-[11px]">
                        {String(lastTestRun.output_payload_json?.answer || JSON.stringify(lastTestRun.output_payload_json, null, 2))}
                      </pre>
                    )}
                  </div>
                ) : null}
              </div>
            ) : null}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

export default function AgentBuilderPage() {
  return (
    <Suspense fallback={<div className="p-6 text-xs text-[var(--muted-foreground)]">Loading Agent Studio...</div>}>
      <AgentBuilderContent />
    </Suspense>
  );
}
