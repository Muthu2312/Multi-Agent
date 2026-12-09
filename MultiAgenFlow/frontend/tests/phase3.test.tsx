import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import ModelProvidersPage from "@/app/(platform)/providers/page";
import AgentRegistryPage from "@/app/(platform)/agents/page";
import { useUIStore } from "@/stores/ui-store";

vi.mock("next/navigation", () => ({
  usePathname: () => "/agents",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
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
    providersApi: {
      list: vi.fn().mockResolvedValue([
        {
          id: "prov1",
          tenant_id: "t1",
          name: "Primary OpenAI",
          provider_type: "openai",
          base_url: null,
          has_api_key: true,
          key_hint: "sk-p...1234",
          is_enabled: true,
          is_default: true,
          rate_limit_rpm: 60,
          settings_json: {},
          last_health_status: "healthy",
          last_checked_at: null,
          models: [],
          created_at: "",
        },
      ]),
      create: vi.fn(),
      test: vi.fn(),
      addModel: vi.fn(),
      delete: vi.fn(),
    },
    agentsApi: {
      list: vi.fn().mockResolvedValue([
        {
          id: "ag1",
          tenant_id: "t1",
          workspace_id: "w1",
          project_id: "p1",
          name: "Compliance Analyst",
          slug: "compliance-analyst",
          description: "Checks SLA clauses",
          agent_type: "rag",
          status: "published",
          current_version: 1,
          published_version: 1,
          active_config: {
            knowledge_base_ids_json: ["kb1"],
            tool_permissions_json: ["search_knowledge"],
          },
          created_at: "",
          updated_at: "",
        },
      ]),
      publish: vi.fn(),
      disable: vi.fn(),
      clone: vi.fn(),
      delete: vi.fn(),
    },
  };
});

function withProviders(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe("Phase 3 Model Providers & Agent Registry UI", () => {
  it("renders Model Providers page with masked key hint", async () => {
    render(withProviders(<ModelProvidersPage />));
    expect(screen.getByText("Model Providers")).toBeInTheDocument();
    expect(await screen.findByText("Primary OpenAI")).toBeInTheDocument();
    expect(await screen.findByText("key: sk-p...1234")).toBeInTheDocument();
  });

  it("renders Agent Registry with published agent card", async () => {
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<AgentRegistryPage />));
    expect(screen.getByText("Agent Registry")).toBeInTheDocument();
    expect(await screen.findByText("Compliance Analyst")).toBeInTheDocument();
    expect(await screen.findByText("published")).toBeInTheDocument();
  });
});
