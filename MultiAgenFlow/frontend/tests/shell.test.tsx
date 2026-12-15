import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { PRIMARY_NAVIGATION } from "@/components/layout/navigation";
import { AppShell } from "@/components/layout/app-shell";
import { useAuthStore } from "@/stores/auth-store";

vi.mock("next/navigation", () => ({
  usePathname: () => "/dashboard",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

describe("Enterprise Platform Shell", () => {
  it("exposes all 20 required primary navigation destinations", () => {
    expect(PRIMARY_NAVIGATION).toHaveLength(20);
    const labels = PRIMARY_NAVIGATION.map((n) => n.label);
    expect(labels).toContain("Dashboard");
    expect(labels).toContain("Agent Builder");
    expect(labels).toContain("Multi-Agent Flow");
    expect(labels).toContain("Workflow Builder");
    expect(labels).toContain("Execution Center");
    expect(labels).toContain("MCP Servers");
    expect(labels).toContain("Guardrails and Policies");
    expect(labels).toContain("System Administration");
  });

  it("renders sidebar navigation and authenticated tenant badge", () => {
    useAuthStore.setState({
      tokens: {
        access_token: "test_token",
        refresh_token: "test_refresh",
        token_type: "bearer",
        expires_in: 900,
      },
      user: {
        id: "u1",
        tenant_id: "t1",
        tenant_name: "Acme Corp",
        tenant_slug: "acme-corp",
        email: "alice@acme.dev",
        full_name: "Alice Admin",
        is_active: true,
        is_superuser: false,
        roles: ["tenant_admin"],
        permissions: ["agent:read", "workflow:read"],
        last_login_at: null,
        created_at: new Date().toISOString(),
      },
    });

    render(
      <AppShell>
        <div>Dashboard Child Content</div>
      </AppShell>
    );

    expect(screen.getByText("Agentic Ai")).toBeInTheDocument();
    expect(screen.getByText("Agent Builder")).toBeInTheDocument();
    expect(screen.getByText("Workflow Builder")).toBeInTheDocument();
    expect(screen.getByText("acme-corp")).toBeInTheDocument();
    expect(screen.getByText("Dashboard Child Content")).toBeInTheDocument();
  });
});
