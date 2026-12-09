"""ORM model registry exported for SQLAlchemy and Alembic."""

from app.core.database import Base
from app.models.agents import (
    Agent,
    AgentTestRun,
    AgentVersion,
    LLMProvider,
    ModelConfiguration,
)
from app.models.identity import (
    APIKey,
    AuditLog,
    Permission,
    Project,
    RefreshSession,
    Role,
    RolePermission,
    Tenant,
    User,
    UserRole,
    Workspace,
)
from app.models.knowledge import (
    Document,
    DocumentChunk,
    EmbeddingRecord,
    FileProcessingJob,
    FileRecord,
    FileVersion,
    KnowledgeBase,
    KnowledgeBaseDocument,
)

__all__ = [
    "Base",
    "Tenant",
    "User",
    "Role",
    "Permission",
    "RolePermission",
    "UserRole",
    "RefreshSession",
    "APIKey",
    "Workspace",
    "Project",
    "AuditLog",
    "FileRecord",
    "FileVersion",
    "FileProcessingJob",
    "Document",
    "DocumentChunk",
    "EmbeddingRecord",
    "KnowledgeBase",
    "KnowledgeBaseDocument",
    "LLMProvider",
    "ModelConfiguration",
    "Agent",
    "AgentVersion",
    "AgentTestRun",
]
