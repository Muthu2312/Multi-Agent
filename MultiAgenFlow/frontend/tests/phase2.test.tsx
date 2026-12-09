import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import WorkspacesPage from "@/app/(platform)/workspaces/page";
import FilesPage from "@/app/(platform)/files/page";
import KnowledgeBasesPage from "@/app/(platform)/knowledge-bases/page";
import { useUIStore } from "@/stores/ui-store";

vi.mock("next/navigation", () => ({
  usePathname: () => "/workspaces",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/services/api", async () => {
  const actual = await vi.importActual<typeof import("@/services/api")>("@/services/api");
  return {
    ...actual,
    workspacesApi: {
      currentTenant: vi.fn().mockResolvedValue({
        id: "t1",
        name: "My Org",
        slug: "my-org",
        status: "active",
        plan_tier: "enterprise",
        quotas_json: { max_storage_mb: 10240 },
        created_at: new Date().toISOString(),
      }),
      listWorkspaces: vi.fn().mockResolvedValue([
        {
          id: "w1",
          tenant_id: "t1",
          name: "Default Workspace",
          slug: "default",
          description: "Initial",
          status: "active",
          project_count: 1,
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        },
      ]),
      createWorkspace: vi.fn(),
      listProjects: vi.fn().mockResolvedValue([
        {
          id: "p1",
          tenant_id: "t1",
          workspace_id: "w1",
          name: "Invoice Ops",
          slug: "invoice-ops",
          description: "",
          settings_json: {},
          status: "active",
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        },
      ]),
      createProject: vi.fn(),
    },
    filesApi: {
      list: vi.fn().mockResolvedValue([]),
      upload: vi.fn(),
      versions: vi.fn().mockResolvedValue([]),
      jobs: vi.fn().mockResolvedValue([]),
      reprocess: vi.fn(),
      delete: vi.fn(),
      presignDownload: vi.fn(),
      downloadBlob: vi.fn(),
    },
    documentsApi: {
      list: vi.fn().mockResolvedValue([]),
    },
    knowledgeBasesApi: {
      list: vi.fn().mockResolvedValue([]),
      create: vi.fn(),
      attachDocuments: vi.fn(),
      query: vi.fn(),
      delete: vi.fn(),
    },
  };
});

function withProviders(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe("Phase 2 Core Platform Pages", () => {
  it("renders Workspaces and Projects page with creation forms", async () => {
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<WorkspacesPage />));
    expect(screen.getByText("Projects & Workspaces")).toBeInTheDocument();
    expect(await screen.findByText("Default Workspace")).toBeInTheDocument();
    expect(await screen.findByText("Invoice Ops")).toBeInTheDocument();
  });

  it("renders File Management drag-and-drop uploader", async () => {
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<FilesPage />));
    expect(screen.getByText("File Management")).toBeInTheDocument();
    expect(screen.getByText(/Drag and drop files here/i)).toBeInTheDocument();
  });

  it("renders Knowledge Bases & Hybrid RAG studio", async () => {
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<KnowledgeBasesPage />));
    expect(screen.getByText("Knowledge Bases & Hybrid RAG")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Create Knowledge Base/i })).toBeInTheDocument();
  });
});
