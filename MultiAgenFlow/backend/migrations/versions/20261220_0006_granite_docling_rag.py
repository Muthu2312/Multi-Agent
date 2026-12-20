"""Add Granite Docling V2 extraction, provenance, and structure-aware chunk metadata columns.

Revision ID: 0006_granite_docling_rag
Revises: 0005_phase5_6_mcp_tools
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006_granite_docling_rag"
down_revision = "0005_phase5_6_mcp_tools"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("file_processing_jobs") as batch_op:
        batch_op.add_column(
            sa.Column("metrics_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'"))
        )

    with op.batch_alter_table("documents") as batch_op:
        batch_op.add_column(sa.Column("extraction_engine", sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column("model_version", sa.String(length=120), nullable=True))
        batch_op.add_column(
            sa.Column("total_pages", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("total_elements", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("table_count", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("processing_duration_ms", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(sa.Column("artifact_bucket", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("artifact_key", sa.String(length=600), nullable=True))
        batch_op.add_column(sa.Column("doclang_artifact_key", sa.String(length=600), nullable=True))
        batch_op.add_column(sa.Column("markdown_artifact_key", sa.String(length=600), nullable=True))
        batch_op.add_column(sa.Column("content_checksum", sa.String(length=64), nullable=True))
        batch_op.create_index("ix_documents_content_checksum", ["content_checksum"])

    with op.batch_alter_table("document_chunks") as batch_op:
        batch_op.add_column(sa.Column("page_number", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("section_title", sa.String(length=500), nullable=True))
        batch_op.add_column(
            sa.Column(
                "heading_path_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")
            )
        )
        batch_op.add_column(
            sa.Column("element_type", sa.String(length=64), nullable=False, server_default="text")
        )
        batch_op.add_column(
            sa.Column(
                "source_element_ids_json",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )
        batch_op.add_column(sa.Column("previous_chunk_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("next_chunk_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("content_hash", sa.String(length=64), nullable=True))
        batch_op.create_index("ix_document_chunks_page_number", ["page_number"])
        batch_op.create_index("ix_document_chunks_content_hash", ["content_hash"])
        batch_op.create_index("ix_document_chunks_doc_page", ["document_id", "page_number"])
        batch_op.create_index("ix_document_chunks_tenant_eltype", ["tenant_id", "element_type"])


def downgrade() -> None:
    with op.batch_alter_table("document_chunks") as batch_op:
        batch_op.drop_index("ix_document_chunks_tenant_eltype")
        batch_op.drop_index("ix_document_chunks_doc_page")
        batch_op.drop_index("ix_document_chunks_content_hash")
        batch_op.drop_index("ix_document_chunks_page_number")
        batch_op.drop_column("content_hash")
        batch_op.drop_column("next_chunk_id")
        batch_op.drop_column("previous_chunk_id")
        batch_op.drop_column("source_element_ids_json")
        batch_op.drop_column("element_type")
        batch_op.drop_column("heading_path_json")
        batch_op.drop_column("section_title")
        batch_op.drop_column("page_number")

    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_index("ix_documents_content_checksum")
        batch_op.drop_column("content_checksum")
        batch_op.drop_column("markdown_artifact_key")
        batch_op.drop_column("doclang_artifact_key")
        batch_op.drop_column("artifact_key")
        batch_op.drop_column("artifact_bucket")
        batch_op.drop_column("processing_duration_ms")
        batch_op.drop_column("table_count")
        batch_op.drop_column("total_elements")
        batch_op.drop_column("total_pages")
        batch_op.drop_column("model_version")
        batch_op.drop_column("extraction_engine")

    with op.batch_alter_table("file_processing_jobs") as batch_op:
        batch_op.drop_column("metrics_json")
