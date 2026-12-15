"use client";

import React, { useMemo, useRef, useState } from "react";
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
  Bot,
  Download,
  FileSpreadsheet,
  FileText,
  Play,
  Plus,
  Save,
  ShieldCheck,
  Sparkles,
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
import type { ExecutionItem, WorkflowGraphPayload } from "@/types/platform";

type InspectorTab = "pdf" | "guardrail" | "summarizer" | "extractor" | "excel" | "results";

function toSlug(v: string) {
  return v.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

export default function MultiAgentFlowPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const { activeWorkspaceId, activeProjectId } = useProjectScope();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [tab, setTab] = useState<InspectorTab>("pdf");
  const [flowName, setFlowName] = useState("PDF Guardrail -> Summarize -> Excel Flow");
  const [savedWorkflowId, setSavedWorkflowId] = useState<string | null>(null);

  // Stage 1: PDF source
  const [selectedFileId, setSelectedFileId] = useState<string>("");

  // Stage 2: First-Layer Guardrail policy
  const [guardInjection, setGuardInjection] = useState(true);
  const [guardSecrets, setGuardSecrets] = useState(true);
  const [guardPii, setGuardPii] = useState(true);
  const [guardAction, setGuardAction] = useState<"redact" | "block">("redact");
  const [guardMaxChars, setGuardMaxChars] = useState(24000);

  // Stage 3 & 4: Agents (use existing or auto-provision)
  const [selectedModelId, setSelectedModelId] = useState<string>("");
  const [summarizerAgentId, setSummarizerAgentId] = useState<string>("");
  const [summarizerPrompt, setSummarizerPrompt] = useState(
    "Summarize the sanitized document concisely, highlighting purpose, key obligations, risks, dates, and financial figures."
  );
  const [extractorAgentId, setExtractorAgentId] = useState<string>("");
  const [excelColumnsHint, setExcelColumnsHint] = useState("Category, KeyPoint, Value, Owner, RiskLevel");
  const [extractorPrompt, setExtractorPrompt] = useState(
    "Extract the most important structured items from the document and summary. Return ONLY a valid JSON array of objects with clear column keys."
  );

  // Stage 5: Excel export tool settings
  const [excelFilename, setExcelFilename] = useState("extracted_summary.xlsx");
  const [excelSheetName, setExcelSheetName] = useState("Extracted Items");
  const [includeSummarySheet, setIncludeSummarySheet] = useState(true);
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

  const effectiveModelId = selectedModelId || allModels[0]?.id || "";
  const effectiveFileId = selectedFileId || filesQuery.data?.[0]?.id || "";
  const selectedFile = (filesQuery.data || []).find((f) => f.id === effectiveFileId) || null;

  const nodeBoxStyle = (active: boolean, accent: string) => ({
    background: "var(--surface)",
    color: "var(--foreground)",
    borderStyle: "solid",
    borderTopWidth: active ? 2 : 1,
    borderRightWidth: active ? 2 : 1,
    borderBottomWidth: active ? 2 : 1,
    borderLeftWidth: 4,
    borderTopColor: active ? accent : "var(--border)",
    borderRightColor: active ? accent : "var(--border)",
    borderBottomColor: active ? accent : "var(--border)",
    borderLeftColor: accent,
    borderRadius: 12,
    padding: 12,
    fontSize: 12,
  });

  const initialNodes: Node[] = useMemo(
    () => [
      {
        id: "pdf_1",
        position: { x: 20, y: 40 },
        data: {
          label: `1. PDF Input\n${selectedFile ? selectedFile.filename : "Select or upload PDF"}`,
        },
        style: { ...nodeBoxStyle(tab === "pdf", "#10b981"), width: 195 },
      },
      {
        id: "guard_1",
        position: { x: 250, y: 40 },
        data: {
          label: `2. First-Layer Guardrails\nMode: ${guardAction.toUpperCase()} · Injection/PII/Secrets`,
        },
        style: { ...nodeBoxStyle(tab === "guardrail", "#f97316"), width: 210 },
      },
      {
        id: "sum_1",
        position: { x: 495, y: 40 },
        data: {
          label: "3. Summarizer Agent\nCondense key takeaways",
        },
        style: { ...nodeBoxStyle(tab === "summarizer", "#3b82f6"), width: 195 },
      },
      {
        id: "ext_1",
        position: { x: 250, y: 190 },
        data: {
          label: "4. Extractor Agent\nStructure key rows for Excel",
        },
        style: { ...nodeBoxStyle(tab === "extractor", "#6366f1"), width: 210 },
      },
      {
        id: "excel_1",
        position: { x: 495, y: 190 },
        data: {
          label: `5. Tool: Export Excel\n${excelFilename || "extracted_summary.xlsx"}`,
        },
        style: { ...nodeBoxStyle(tab === "excel", "#a855f7"), width: 195 },
      },
    ],
    [selectedFile, guardAction, excelFilename, tab]
  );

  const [nodes, setNodes, onNodesChange] = useNodesState<Node>(initialNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([
    { id: "e-pdf-guard", source: "pdf_1", target: "guard_1", animated: true },
    { id: "e-guard-sum", source: "guard_1", target: "sum_1", animated: true },
    { id: "e-sum-ext", source: "sum_1", target: "ext_1", animated: true },
    { id: "e-ext-excel", source: "ext_1", target: "excel_1", animated: true },
  ]);

  React.useEffect(() => {
    setNodes((prev) => {
      const posMap = new Map(prev.map((n) => [n.id, n.position]));
      return initialNodes.map((n) => ({
        ...n,
        position: posMap.get(n.id) || n.position,
      }));
    });
  }, [initialNodes, setNodes]);

  const onConnect = (conn: Connection) =>
    setEdges((eds) => addEdge({ ...conn, animated: true }, eds));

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
      setSelectedFileId(res.id);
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

  async function ensureFlowAgents(): Promise<{ sumId: string; extId: string }> {
    if (!activeWorkspaceId || !activeProjectId) {
      throw new Error("Select a workspace and project first.");
    }
    let sumId = summarizerAgentId;
    let extId = extractorAgentId;

    if (!sumId) {
      const existing = (agentsQuery.data || []).find((a) => a.slug === "flow-pdf-summarizer");
      if (existing) {
        sumId = existing.id;
      } else {
        if (!effectiveModelId) {
          throw new Error("Configure a chat model in Model Providers first.");
        }
        const created = await agentsApi.create({
          workspace_id: activeWorkspaceId,
          project_id: activeProjectId,
          name: "Flow PDF Summarizer",
          slug: `flow-pdf-summarizer-${Date.now().toString(36)}`,
          description: "Summarizes guarded document text.",
          agent_type: "summarization",
          config: {
            model_config_id: effectiveModelId,
            role_responsibilities: "Document summarizer after first-layer guardrails.",
            system_instructions: summarizerPrompt,
            temperature: 0.2,
            max_tokens: 1500,
          },
        });
        sumId = created.id;
      }
      setSummarizerAgentId(sumId);
    }

    if (!extId) {
      const existing = (agentsQuery.data || []).find((a) => a.slug === "flow-excel-extractor");
      if (existing) {
        extId = existing.id;
      } else {
        if (!effectiveModelId) {
          throw new Error("Configure a chat model in Model Providers first.");
        }
        const created = await agentsApi.create({
          workspace_id: activeWorkspaceId,
          project_id: activeProjectId,
          name: "Flow Excel Extractor",
          slug: `flow-excel-extractor-${Date.now().toString(36)}`,
          description: "Extracts structured rows for Excel export.",
          agent_type: "data_extraction",
          config: {
            model_config_id: effectiveModelId,
            role_responsibilities: "Structured data extractor outputting clean JSON arrays.",
            system_instructions: `${extractorPrompt}\nTarget Excel columns: ${excelColumnsHint}`,
            temperature: 0.1,
            max_tokens: 2048,
          },
        });
        extId = created.id;
      }
      setExtractorAgentId(extId);
    }

    queryClient.invalidateQueries({ queryKey: ["agents"] });
    return { sumId, extId };
  }

  function buildGraphPayload(sumId: string, extId: string): WorkflowGraphPayload {
    return {
      max_iterations: 20,
      timeout_seconds: 300,
      cycle_policy: "disallow",
      input_schema_json: {},
      output_schema_json: {},
      graph_metadata_json: { template: "pdf_guardrail_summarize_extract_excel" },
      nodes: [
        {
          node_key: "start_1",
          node_type: "start",
          label: "Start",
          position_x: 0,
          position_y: 120,
          config_json: {},
          input_mapping_json: {},
          output_mapping_json: {},
        },
        {
          node_key: "pdf_1",
          node_type: "document_parser",
          label: "PDF Input",
          position_x: 160,
          position_y: 120,
          config_json: { file_id: effectiveFileId },
          input_mapping_json: {},
          output_mapping_json: {},
        },
        {
          node_key: "guard_1",
          node_type: "guardrail",
          label: "First-Layer Guardrails",
          position_x: 340,
          position_y: 120,
          config_json: {
            check_prompt_injection: guardInjection,
            check_secrets: guardSecrets,
            check_pii: guardPii,
            action: guardAction,
            max_chars: guardMaxChars,
          },
          input_mapping_json: {},
          output_mapping_json: {},
        },
        {
          node_key: "sum_1",
          node_type: "agent",
          label: "Summarizer Agent",
          position_x: 540,
          position_y: 60,
          config_json: { agent_id: sumId },
          input_mapping_json: {
            query: summarizerPrompt,
            clean_text: "{{nodes.guard_1.clean_text}}",
          },
          output_mapping_json: {},
        },
        {
          node_key: "ext_1",
          node_type: "agent",
          label: "Extractor Agent",
          position_x: 540,
          position_y: 200,
          config_json: { agent_id: extId },
          input_mapping_json: {
            query: `${extractorPrompt} Columns: ${excelColumnsHint}`,
            summary: "{{nodes.sum_1.answer}}",
            clean_text: "{{nodes.guard_1.clean_text}}",
          },
          output_mapping_json: {},
        },
        {
          node_key: "excel_1",
          node_type: "mcp_tool",
          label: "Export Excel Tool",
          position_x: 760,
          position_y: 120,
          config_json: {
            tool_name: "export_excel",
            arguments: {
              rows: "{{nodes.ext_1.answer}}",
              filename: excelFilename || "extracted_summary.xlsx",
              sheet_name: excelSheetName || "Extracted Items",
              summary_text: includeSummarySheet ? "{{nodes.sum_1.answer}}" : "",
            },
          },
          input_mapping_json: {},
          output_mapping_json: {},
        },
        {
          node_key: "end_1",
          node_type: "end",
          label: "End",
          position_x: 960,
          position_y: 120,
          config_json: {},
          input_mapping_json: {},
          output_mapping_json: {},
        },
      ],
      edges: [
        { edge_key: "e1", source_node_key: "start_1", target_node_key: "pdf_1", input_mapping_json: {}, label: "" },
        { edge_key: "e2", source_node_key: "pdf_1", target_node_key: "guard_1", input_mapping_json: {}, label: "" },
        { edge_key: "e3", source_node_key: "guard_1", target_node_key: "sum_1", input_mapping_json: {}, label: "" },
        { edge_key: "e4", source_node_key: "sum_1", target_node_key: "ext_1", input_mapping_json: {}, label: "" },
        { edge_key: "e5", source_node_key: "ext_1", target_node_key: "excel_1", input_mapping_json: {}, label: "" },
        { edge_key: "e6", source_node_key: "excel_1", target_node_key: "end_1", input_mapping_json: {}, label: "" },
      ],
    };
  }

  const saveAndRunMut = useMutation({
    mutationFn: async (runNow: boolean) => {
      if (!activeWorkspaceId || !activeProjectId) {
        throw new Error("Select a workspace and project first.");
      }
      if (!effectiveFileId) {
        throw new Error("Select or upload a PDF/document first.");
      }
      const { sumId, extId } = await ensureFlowAgents();
      const graph = buildGraphPayload(sumId, extId);

      let wfId = savedWorkflowId;
      if (!wfId) {
        const created = await workflowsApi.create({
          workspace_id: activeWorkspaceId,
          project_id: activeProjectId,
          name: flowName.trim() || "Multi-Agent PDF Flow",
          slug: `${toSlug(flowName || "pdf-flow")}-${Date.now().toString(36)}`,
          description: "PDF -> Guardrails -> Summarizer -> Extractor -> Excel Export",
          graph,
        });
        wfId = created.id;
        setSavedWorkflowId(wfId);
      } else {
        await workflowsApi.update(wfId, { name: flowName.trim(), graph });
      }

      if (!runNow) return null;
      let exec = await workflowsApi.execute(wfId, {
        input_payload: { file_id: effectiveFileId },
        execute_async: true,
      });
      setLastExecution(exec);
      setTab("results");

      // Poll execution until terminal status to avoid HTTP proxy 30s timeouts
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
        setTab("results");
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

  const guardStep = lastExecution?.steps.find((s) => s.node_key === "guard_1");
  const sumStep = lastExecution?.steps.find((s) => s.node_key === "sum_1");
  const extStep = lastExecution?.steps.find((s) => s.node_key === "ext_1");
  const excelStep = lastExecution?.steps.find((s) => s.node_key === "excel_1");
  const excelOutput = (excelStep?.output_payload_json?.output || null) as
    | {
        file_id?: string;
        filename?: string;
        rows_written?: number;
        columns?: string[];
      }
    | null;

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
              <Badge tone="info">PDF → Guardrails → Agents → Excel</Badge>
            )}
          </div>
          <p className="text-xs text-[var(--muted-foreground)]">
            Click any node on the pipeline graph to configure PDF input, first-layer guardrails, summarizer/extractor agents, and Excel export.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Input
            className="w-64"
            value={flowName}
            onChange={(e) => setFlowName(e.target.value)}
            placeholder="Flow Name"
          />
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
        <Card className="lg:col-span-7 overflow-hidden">
          <CardHeader className="border-b border-[var(--border)] py-3">
            <div className="flex items-center justify-between">
              <CardTitle>Pipeline Graph ({nodes.length} stages)</CardTitle>
              <Button
                size="sm"
                variant="ghost"
                onClick={() =>
                  setNodes((prev) => [
                    ...prev,
                    {
                      id: `extra_${prev.length + 1}`,
                      position: { x: 260, y: 310 },
                      data: { label: `Custom Stage ${prev.length + 1}` },
                      style: {
                        background: "var(--surface)",
                        color: "var(--foreground)",
                        border: "1px dashed var(--border)",
                        borderRadius: 10,
                        padding: 10,
                        width: 180,
                        fontSize: 12,
                      },
                    },
                  ])
                }
              >
                <Plus className="h-3.5 w-3.5" />
                Add Stage
              </Button>
            </div>
          </CardHeader>
          <div className="h-[520px] w-full">
            <ReactFlow
              nodes={nodes}
              edges={edges}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={onConnect}
              onNodeClick={(_e, node) => {
                if (node.id === "pdf_1") setTab("pdf");
                else if (node.id === "guard_1") setTab("guardrail");
                else if (node.id === "sum_1") setTab("summarizer");
                else if (node.id === "ext_1") setTab("extractor");
                else if (node.id === "excel_1") setTab("excel");
              }}
              fitView
              fitViewOptions={{ padding: 0.2 }}
              minZoom={0.35}
            >
              <Background />
              <Controls />
              <MiniMap />
            </ReactFlow>
          </div>
        </Card>

        <Card className="lg:col-span-5">
          <CardHeader className="border-b border-[var(--border)] pb-3">
            <div className="grid grid-cols-6 gap-1 text-[11px]">
              {[
                { key: "pdf", label: "PDF", icon: FileText },
                { key: "guardrail", label: "Guard", icon: ShieldCheck },
                { key: "summarizer", label: "Sum", icon: Sparkles },
                { key: "extractor", label: "Extract", icon: Bot },
                { key: "excel", label: "Excel", icon: FileSpreadsheet },
                { key: "results", label: "Result", icon: Play },
              ].map((t) => {
                const Icon = t.icon;
                return (
                  <button
                    key={t.key}
                    onClick={() => setTab(t.key as InspectorTab)}
                    className={`flex flex-col items-center gap-1 rounded-lg py-1.5 font-medium transition-colors ${
                      tab === t.key
                        ? "bg-blue-600 text-white"
                        : "text-[var(--muted-foreground)] hover:bg-[var(--surface-muted)]"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    {t.label}
                  </button>
                );
              })}
            </div>
          </CardHeader>

          <CardContent className="space-y-4 pt-4 text-xs">
            {tab === "pdf" ? (
              <div className="space-y-3">
                <p className="font-semibold">Select Existing PDF / Document</p>
                <select
                  aria-label="Select Source Document"
                  value={effectiveFileId}
                  onChange={(e) => setSelectedFileId(e.target.value)}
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

            {tab === "guardrail" ? (
              <div className="space-y-3">
                <p className="font-semibold">First-Layer Document Guardrails</p>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={guardInjection}
                    onChange={(e) => setGuardInjection(e.target.checked)}
                  />
                  <span>Block / Filter Prompt Injection Directives</span>
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={guardSecrets}
                    onChange={(e) => setGuardSecrets(e.target.checked)}
                  />
                  <span>Detect & Redact API Keys / Bearer Secrets</span>
                </label>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={guardPii}
                    onChange={(e) => setGuardPii(e.target.checked)}
                  />
                  <span>Detect & Redact PII (Emails, SSNs, Phones)</span>
                </label>

                <div className="space-y-1">
                  <label className="text-[11px] text-[var(--muted-foreground)]">Enforcement Action</label>
                  <select
                    aria-label="Guardrail Action"
                    value={guardAction}
                    onChange={(e) => setGuardAction(e.target.value as "redact" | "block")}
                    className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
                  >
                    <option value="redact">Sanitize & Redact (continue safely to agents)</option>
                    <option value="block">Strict Block (halt pipeline on high-risk findings)</option>
                  </select>
                </div>

                <div>
                  <label className="text-[11px] text-[var(--muted-foreground)]">Max Characters</label>
                  <Input
                    type="number"
                    min={1000}
                    max={100000}
                    value={guardMaxChars}
                    onChange={(e) => setGuardMaxChars(Number(e.target.value) || 24000)}
                  />
                </div>
              </div>
            ) : null}

            {tab === "summarizer" ? (
              <div className="space-y-3">
                <p className="font-semibold">Agent 1 — Document Summarizer</p>
                <select
                  aria-label="Summarizer Agent"
                  value={summarizerAgentId}
                  onChange={(e) => setSummarizerAgentId(e.target.value)}
                  className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
                >
                  <option value="">Auto-create / reuse Flow Summarizer Agent</option>
                  {(agentsQuery.data || []).map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} ({a.agent_type})
                    </option>
                  ))}
                </select>

                {!summarizerAgentId ? (
                  <div>
                    <label className="text-[11px] text-[var(--muted-foreground)]">Chat Model</label>
                    <select
                      aria-label="Flow Chat Model"
                      value={effectiveModelId}
                      onChange={(e) => setSelectedModelId(e.target.value)}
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
                  <label className="text-[11px] text-[var(--muted-foreground)]">Summarizer Instructions</label>
                  <textarea
                    className="mt-1 h-28 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5 text-xs"
                    value={summarizerPrompt}
                    onChange={(e) => setSummarizerPrompt(e.target.value)}
                  />
                </div>
              </div>
            ) : null}

            {tab === "extractor" ? (
              <div className="space-y-3">
                <p className="font-semibold">Agent 2 — Structured Excel Extractor</p>
                <select
                  aria-label="Extractor Agent"
                  value={extractorAgentId}
                  onChange={(e) => setExtractorAgentId(e.target.value)}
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
                  <label className="text-[11px] text-[var(--muted-foreground)]">Excel Columns Hint</label>
                  <Input
                    value={excelColumnsHint}
                    onChange={(e) => setExcelColumnsHint(e.target.value)}
                  />
                </div>
                <div>
                  <label className="text-[11px] text-[var(--muted-foreground)]">Extractor Instructions</label>
                  <textarea
                    className="mt-1 h-28 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5 text-xs"
                    value={extractorPrompt}
                    onChange={(e) => setExtractorPrompt(e.target.value)}
                  />
                </div>
              </div>
            ) : null}

            {tab === "excel" ? (
              <div className="space-y-3">
                <p className="font-semibold">Tool — Export to Excel (.xlsx)</p>
                <div>
                  <label className="text-[11px] text-[var(--muted-foreground)]">Output Filename</label>
                  <Input
                    value={excelFilename}
                    onChange={(e) => setExcelFilename(e.target.value)}
                    placeholder="extracted_summary.xlsx"
                  />
                </div>
                <div>
                  <label className="text-[11px] text-[var(--muted-foreground)]">Primary Sheet Name</label>
                  <Input
                    value={excelSheetName}
                    onChange={(e) => setExcelSheetName(e.target.value)}
                    placeholder="Extracted Items"
                  />
                </div>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={includeSummarySheet}
                    onChange={(e) => setIncludeSummarySheet(e.target.checked)}
                  />
                  <span>Include Agent 1 Summary in a second &ldquo;Summary&rdquo; worksheet tab</span>
                </label>
              </div>
            ) : null}

            {tab === "results" ? (
              <div className="space-y-3 max-h-[460px] overflow-y-auto">
                {!lastExecution ? (
                  <p className="text-[var(--muted-foreground)]">
                    Click &ldquo;Run Multi-Agent Flow&rdquo; to execute the PDF → Guardrails → Summarizer → Extractor → Excel pipeline.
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

                    {guardStep ? (
                      <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5">
                        <div className="flex items-center justify-between font-semibold">
                          <span>Guardrails Scan</span>
                          <Badge tone="info">
                            {String(guardStep.output_payload_json.action_taken || "passed")} ·{" "}
                            {String(guardStep.output_payload_json.redactions || 0)} redactions
                          </Badge>
                        </div>
                      </div>
                    ) : null}

                    {excelOutput?.file_id ? (
                      <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 flex items-center justify-between">
                        <div>
                          <p className="font-semibold text-emerald-300">{excelOutput.filename}</p>
                          <p className="text-[11px] text-[var(--muted-foreground)]">
                            {excelOutput.rows_written} rows · columns: {(excelOutput.columns || []).join(", ")}
                          </p>
                        </div>
                        <Button
                          size="sm"
                          onClick={async () => {
                            try {
                              await filesApi.downloadBlob(
                                excelOutput.file_id!,
                                excelOutput.filename || "export.xlsx"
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
                    ) : null}

                    {sumStep ? (
                      <div>
                        <p className="mb-1 font-semibold">Summarizer Output</p>
                        <pre className="max-h-28 overflow-auto whitespace-pre-wrap rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2 text-[11px]">
                          {String(sumStep.output_payload_json.answer || "")}
                        </pre>
                      </div>
                    ) : null}

                    {extStep ? (
                      <div>
                        <p className="mb-1 font-semibold">Extracted Structured Data</p>
                        <pre className="max-h-28 overflow-auto whitespace-pre-wrap rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2 text-[11px]">
                          {String(extStep.output_payload_json.answer || "")}
                        </pre>
                      </div>
                    ) : null}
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
