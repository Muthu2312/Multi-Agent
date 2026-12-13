import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import MCPServersPage from "@/app/(platform)/mcp-servers/page";
import ToolRegistryPage from "@/app/(platform)/tools/page";
import ExecutionHistoryPage from "@/app/(platform)/history/page";
import { useUIStore } from "@/stores/ui-store";

vi.mock("next/navigation", () => ({
  usePathname: () => "/mcp-servers",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@monaco-editor/react", () => ({
  default: ({ value }: { value?: string }) => (
    <pre data-testid="monaco-mock">{value}</pre>
  ),
}));

vi.mock("@/services/api", async () => {
  const actual = await vi.importActual<typeof import("@/services/api")>("@/services/api");
  return {
    ...actual,
    workspacesApi: {
      currentTenant: vi.fn(),
      listWorkspaces: vi.fn().mockResolvedValue([
        {
          id: "w1",
          tenant_id: "t1",
          name: "Default",
          slug: "default",
          description: "",
          status: "active",
          project_count: 1,
          created_at: "",
          updated_at: "",
        },
      ]),
      listProjects: vi.fn().mockResolvedValue([
        {
          id: "p1",
          tenant_id: "t1",
          workspace_id: "w1",
          name: "Core AI",
          slug: "core-ai",
          description: "",
          settings_json: {},
          status: "active",
          created_at: "",
          updated_at: "",
        },
      ]),
    },
    mcpApi: {
      listServers: vi.fn().mockResolvedValue([
        {
          id: "srv1",
          tenant_id: "t1",
          workspace_id: "w1",
          project_id: "p1",
          name: "Local Math MCP",
          slug: "local-math-mcp",
          description: "Test stdio server",
          transport: "stdio",
          server_url: null,
          stdio_command: "python",
          stdio_args_json: ["-m", "math_mcp"],
          auth_type: "none",
          has_credentials: false,
          credential_hint: "",
          allowlisted: true,
          network_policy_json: {},
          timeout_seconds: 30,
          max_retries: 1,
          requires_approval: false,
          is_enabled: true,
          health_status: "healthy",
          last_checked_at: null,
          tools: [
            {
              id: "t1",
              mcp_server_id: "srv1",
              name: "echo_upper",
              description: "Uppercase text",
              input_schema_json: { type: "object", properties: { text: { type: "string" } } },
              is_enabled: true,
              requires_approval: false,
              timeout_seconds: 30,
              max_retries: 1,
              created_at: "",
            },
          ],
          created_at: "",
        },
      ]),
      createServer: vi.fn(),
      updateServer: vi.fn(),
      discoverTools: vi.fn(),
      testServer: vi.fn(),
      deleteServer: vi.fn(),
      listTools: vi.fn().mockResolvedValue([
        {
          id: "t1",
          mcp_server_id: "srv1",
          name: "echo_upper",
          description: "Uppercase text",
          input_schema_json: { type: "object", properties: { text: { type: "string" } } },
          is_enabled: true,
          requires_approval: true,
          timeout_seconds: 30,
          max_retries: 1,
          created_at: "",
        },
      ]),
      updateTool: vi.fn(),
      testMcpTool: vi.fn(),
      listBuiltinTools: vi.fn().mockResolvedValue([
        {
          name: "calculate",
          description: "Evaluate arithmetic safely",
          source_type: "builtin",
          input_schema_json: { type: "object", properties: { expression: { type: "string" } } },
        },
      ]),
      testBuiltinTool: vi.fn(),
      listToolExecutions: vi.fn().mockResolvedValue([
        {
          id: "te1",
          tenant_id: "t1",
          project_id: "p1",
          execution_id: null,
          agent_id: null,
          mcp_server_id: null,
          mcp_tool_id: null,
          tool_name: "calculate",
          source_type: "builtin",
          correlation_id: "tool_abc123",
          status: "completed",
          input_arguments_json: { expression: "2+2" },
          output_payload_json: { result: 4 },
          error_message: null,
          duration_ms: 2,
          created_at: "",
        },
      ]),
    },
    executionsApi: {
      list: vi.fn().mockResolvedValue([
        {
          id: "exec-99887766",
          tenant_id: "t1",
          workspace_id: "w1",
          project_id: "p1",
          workflow_id: "wf1",
          workflow_version_id: "wv1",
          correlation_id: "wf_replay_01",
          status: "completed",
          input_payload_json: { query: "status" },
          output_payload_json: { answer: "ok" },
          state_json: {},
          total_tokens: 120,
          estimated_cost_usd: 0.0025,
          duration_ms: 410,
          error_message: null,
          started_at: null,
          completed_at: null,
          created_at: "",
          steps: [
            {
              id: "st1",
              node_key: "sup_1",
              node_type: "supervisor",
              agent_id: null,
              status: "completed",
              iteration: 1,
              input_payload_json: {},
              output_payload_json: {},
              total_tokens: 120,
              estimated_cost_usd: 0.0025,
              duration_ms: 390,
              error_message: null,
              started_at: "",
              completed_at: "",
            },
          ],
          events: [],
        },
      ]),
      replay: vi.fn(),
      report: vi.fn(),
    },
  };
});

function withProviders(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe("Phase 5 & 6 MCP Servers, Tool Registry & Execution History UI", () => {
  it("renders registered MCP servers and transport configuration form", async () => {
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<MCPServersPage />));
    expect(screen.getByText("MCP Server Registry & Gateway")).toBeInTheDocument();
    expect(await screen.findByText("Local Math MCP")).toBeInTheDocument();
    expect(screen.getByText("Discover Tools")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("MCP Transport"), { target: { value: "stdio" } });
    expect(
      screen.getByText(/Allowlisted executables: python, python3, node, npx, uvx/i)
    ).toBeInTheDocument();
  });

  it("renders built-in tools, discovered MCP tools, and audit logs in Tool Registry", async () => {
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<ToolRegistryPage />));
    expect(screen.getByText("Tool Registry & Policy Inspector")).toBeInTheDocument();
    expect(await screen.findByText("echo_upper")).toBeInTheDocument();
    expect(screen.getAllByText("calculate").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("tool_abc123")).toBeInTheDocument();
  });

  it("renders Execution History with safe replay controls and report exports", async () => {
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<ExecutionHistoryPage />));
    expect(screen.getByText("Execution History & Replay Archive")).toBeInTheDocument();
    expect(await screen.findByText("wf_replay_01")).toBeInTheDocument();
    expect(screen.getByText("Safe Replay (Side Effects Skipped)")).toBeInTheDocument();
    expect(screen.getByText("Replay Execution")).toBeInTheDocument();
    expect(screen.getByText("Report (.md)")).toBeInTheDocument();
  });
});
