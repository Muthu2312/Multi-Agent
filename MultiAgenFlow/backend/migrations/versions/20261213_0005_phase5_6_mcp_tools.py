"""Phase 5/6 tables: mcp_servers, mcp_tools, tool_executions with RLS.

Revision ID: 0005_phase5_6_mcp_tools
Revises: 0004_phase4_workflows_executions
Create Date: 2026-12-13
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_phase5_6_mcp_tools"
down_revision = "0004_phase4_workflows_executions"
branch_labels = None
depends_on = None

RLS_TABLES = ["mcp_servers", "mcp_tools", "tool_executions"]


def upgrade() -> None:
    op.create_table(
        "mcp_servers",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("transport", sa.String(length=32), nullable=False),
        sa.Column("server_url", sa.String(length=500), nullable=True),
        sa.Column("stdio_command", sa.String(length=200), nullable=True),
        sa.Column("stdio_args_json", sa.JSON(), nullable=False),
        sa.Column("auth_type", sa.String(length=32), nullable=False),
        sa.Column("encrypted_credentials", sa.Text(), nullable=False),
        sa.Column("credential_hint", sa.String(length=32), nullable=False),
        sa.Column("allowlisted", sa.Boolean(), nullable=False),
        sa.Column("network_policy_json", sa.JSON(), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("max_retries", sa.Integer(), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("health_status", sa.String(length=32), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mcp_servers")),
        sa.UniqueConstraint("project_id", "slug", name="uq_mcp_servers_project_slug"),
    )
    op.create_index("ix_mcp_servers_tenant_project", "mcp_servers", ["tenant_id", "project_id"])
    op.create_index(op.f("ix_mcp_servers_project_id"), "mcp_servers", ["project_id"])
    op.create_index(op.f("ix_mcp_servers_tenant_id"), "mcp_servers", ["tenant_id"])
    op.create_index(op.f("ix_mcp_servers_workspace_id"), "mcp_servers", ["workspace_id"])

    op.create_table(
        "mcp_tools",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("mcp_server_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("input_schema_json", sa.JSON(), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("max_retries", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["mcp_server_id"], ["mcp_servers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mcp_tools")),
        sa.UniqueConstraint("mcp_server_id", "name", name="uq_mcp_tools_server_name"),
    )
    op.create_index(op.f("ix_mcp_tools_mcp_server_id"), "mcp_tools", ["mcp_server_id"])
    op.create_index(op.f("ix_mcp_tools_tenant_id"), "mcp_tools", ["tenant_id"])

    op.create_table(
        "tool_executions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("execution_id", sa.String(length=36), nullable=True),
        sa.Column("agent_id", sa.String(length=36), nullable=True),
        sa.Column("mcp_server_id", sa.String(length=36), nullable=True),
        sa.Column("mcp_tool_id", sa.String(length=36), nullable=True),
        sa.Column("tool_name", sa.String(length=150), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("input_arguments_json", sa.JSON(), nullable=False),
        sa.Column("output_payload_json", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("executed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["executed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["mcp_server_id"], ["mcp_servers.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["mcp_tool_id"], ["mcp_tools.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tool_executions")),
    )
    op.create_index("ix_tool_execs_exec_id", "tool_executions", ["execution_id"])
    op.create_index("ix_tool_execs_tenant_created", "tool_executions", ["tenant_id", "created_at"])
    op.create_index(op.f("ix_tool_execs_project_id"), "tool_executions", ["project_id"])
    op.create_index(op.f("ix_tool_execs_tenant_id"), "tool_executions", ["tenant_id"])

    if op.get_bind().dialect.name == "postgresql":
        for tbl in RLS_TABLES:
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
            op.execute(
                f"CREATE POLICY tenant_isolation_{tbl} ON {tbl} "
                f"USING (current_setting('app.current_tenant_id', true) IS NULL "
                f"OR current_setting('app.current_tenant_id', true) = '' "
                f"OR tenant_id = current_setting('app.current_tenant_id', true))"
            )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for tbl in RLS_TABLES:
            op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{tbl} ON {tbl}")
            op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY")

    op.drop_table("tool_executions")
    op.drop_table("mcp_tools")
    op.drop_table("mcp_servers")
