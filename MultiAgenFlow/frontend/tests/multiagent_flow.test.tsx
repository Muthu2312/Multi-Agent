import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import MultiAgentFlowPage from "@/app/(platform)/multi-agent-flow/page";
import { useUIStore } from "@/stores/ui-store";

vi.mock("next/navigation", () => ({
  usePathname: () => "/multi-agent-flow",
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
    },
    filesApi: {
      list: vi.fn().mockResolvedValue([
        {
          id: "f1",
          tenant_id: "t1",
          workspace_id: "w1",
          project_id: "p1",
          folder_path: "/contracts",
          filename: "vendor_contract.pdf",
          original_filename: "vendor_contract.pdf",
          mime_type: "application/pdf",
          file_extension: "pdf",
          size_bytes: 2048,
          checksum_sha256: "abc",
          storage_bucket: "multiagentflow-artifacts",
          storage_key: "k1",
          current_version: 1,
          processing_status: "ready",
          tags_json: [],
          metadata_json: {},
          created_at: "",
          updated_at: "",
        },
      ]),
    },
    agentsApi: { list: vi.fn().mockResolvedValue([]) },
    providersApi: {
      list: vi.fn().mockResolvedValue([
        {
          id: "prov1",
          name: "Google Gemini",
          provider_type: "google_gemini",
          base_url: "",
          has_api_key: true,
          key_hint: "AQ.A...U8Ag",
          is_default: true,
          is_enabled: true,
          rate_limit_rpm: 60,
          last_health_status: "healthy",
          settings_json: {},
          models: [
            {
              id: "m1",
              provider_id: "prov1",
              model_name: "gemini-3.5-flash-lite",
              display_name: "Gemini 3.5 Flash Lite",
              model_type: "chat",
              context_window: 128000,
              max_output_tokens: 4096,
              input_cost_per_1k: 0,
              output_cost_per_1k: 0,
              is_default: true,
              is_enabled: true,
              created_at: "",
            },
          ],
          created_at: "",
        },
      ]),
    },
  };
});

function withProviders(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe("Multi-Agent Flow Visual Studio UI", () => {
  it("renders PDF -> Guardrails -> Summarizer -> Extractor -> Excel stages and tabs", async () => {
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<MultiAgentFlowPage />));

    expect(screen.getByText("Multi-Agent Flow Studio")).toBeInTheDocument();
    expect((await screen.findAllByText(/vendor_contract\.pdf/)).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Run Multi-Agent Flow")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Guard/i }));
    expect(screen.getByText("First-Layer Document Guardrails")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Excel/i }));
    expect(screen.getByText("Tool — Export to Excel (.xlsx)")).toBeInTheDocument();
  });
});
