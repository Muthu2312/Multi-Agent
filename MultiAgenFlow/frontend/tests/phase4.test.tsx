import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import WorkflowBuilderPage from "@/app/(platform)/workflow-builder/page";
import { WORKFLOW_NODE_PALETTE } from "@/features/workflows/node-palette";
import ExecutionCenterPage from "@/app/(platform)/executions/page";
import { useUIStore } from "@/stores/ui-store";

vi.mock("next/navigation", () => ({
  usePathname: () => "/workflow-builder",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/services/api", async () => {
  const actual = await vi.importActual<typeof import("@/services/api")>("@/services/api");
  return {
    ...actual,
    workspacesApi: {
      currentTenant: vi.fn(),
      listWorkspaces: vi.fn().mockResolvedValue([
        { id: "w1", tenant_id: "t1", name: "Default", slug: "default", description: "", status: "active", project_count: 1, created_at: "", updated_at: "" },
      ]),
      listProjects: vi.fn().mockResolvedValue([
        { id: "p1", tenant_id: "t1", workspace_id: "w1", name: "Core AI", slug: "core-ai", description: "", settings_json: {}, status: "active", created_at: "", updated_at: "" },
      ]),
      createWorkspace: vi.fn(),
      createProject: vi.fn(),
    },
    workflowsApi: {
      list: vi.fn().mockResolvedValue([]),
      get: vi.fn(),
      create: vi.fn(),
      update: vi.fn(),
      validate: vi.fn(),
      publish: vi.fn(),
      versions: vi.fn(),
      rollback: vi.fn(),
      execute: vi.fn(),
      delete: vi.fn(),
    },
    agentsApi: { list: vi.fn().mockResolvedValue([]) },
    knowledgeBasesApi: { list: vi.fn().mockResolvedValue([]) },
    providersApi: { list: vi.fn().mockResolvedValue([]) },
    executionsApi: {
      list: vi.fn().mockResolvedValue([
        {
          id: "exec-12345678",
          tenant_id: "t1",
          workspace_id: "w1",
          project_id: "p1",
          workflow_id: "wf1",
          workflow_version_id: "wv1",
          correlation_id: "req_123",
          status: "waiting_approval",
          input_payload_json: { query: "test" },
          output_payload_json: {},
          state_json: {},
          total_tokens: 42,
          estimated_cost_usd: 0.001,
          duration_ms: 120,
          error_message: null,
          started_at: null,
          completed_at: null,
          created_at: "",
          steps: [],
          events: [],
        },
      ]),
      approve: vi.fn(),
      retry: vi.fn(),
      cancel: vi.fn(),
    },
  };
});

function withProviders(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe("Phase 4 Workflow Builder & Execution Center UI", () => {
  it("exposes all workflow node types in palette including First-Layer Guardrail", () => {
    expect(WORKFLOW_NODE_PALETTE).toHaveLength(21);
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<WorkflowBuilderPage />));
    expect(screen.getByText("Node Palette")).toBeInTheDocument();
    expect(screen.getByText("First-Layer Guardrail")).toBeInTheDocument();
    expect(screen.getByText("Supervisor Node")).toBeInTheDocument();
    expect(screen.getByText("Human Approval")).toBeInTheDocument();
    expect(screen.getByText("Knowledge Retrieval")).toBeInTheDocument();
  });

  it("renders Execution Center with HITL Approve/Reject controls", async () => {
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<ExecutionCenterPage />));
    expect(screen.getByText("Execution Center")).toBeInTheDocument();
    expect(await screen.findByText("waiting_approval")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Approve/i })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Reject/i })).toBeInTheDocument();
  });
});
