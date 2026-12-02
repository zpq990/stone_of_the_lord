"""Import all ORM models so Alembic sees them on Base.metadata."""

from app.auth.models import ApiKey, AuditLog, User
from app.data_layer.models.embedding import EmbeddingDoc
from app.data_layer.models.generation import AgentTask, Copywriting, ResearchReport
from app.data_layer.models.material import Material
from app.data_layer.models.ops import EventLog
from app.data_layer.models.sales import CustomerCard, VisitPlan, VisitRecord

__all__ = [
    "AgentTask",
    "ApiKey",
    "AuditLog",
    "Copywriting",
    "CustomerCard",
    "EmbeddingDoc",
    "EventLog",
    "Material",
    "ResearchReport",
    "User",
    "VisitPlan",
    "VisitRecord",
]
