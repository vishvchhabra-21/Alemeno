from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict


# --- Job Upload ---
class JobUploadResponse(BaseModel):
    job_id: UUID
    filename: str
    status: str
    message: str


# --- Job Status ---
class SummaryBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_spend_inr: Optional[float] = None
    total_spend_usd: Optional[float] = None
    anomaly_count: Optional[int] = None
    risk_level: Optional[str] = None


class JobStatusResponse(BaseModel):
    job_id: UUID
    filename: str
    status: str
    row_count_raw: Optional[int] = None
    row_count_clean: Optional[int] = None
    created_at: datetime
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    summary: Optional[SummaryBrief] = None


# --- Job Results ---
class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    txn_id: Optional[str] = None
    date: Optional[str] = None
    merchant: Optional[str] = None
    amount: Optional[float] = None
    currency: Optional[str] = None
    status: Optional[str] = None
    category: Optional[str] = None
    account_id: Optional[str] = None
    is_anomaly: bool = False
    anomaly_reason: Optional[str] = None
    llm_category: Optional[str] = None
    llm_failed: bool = False


class AnomalyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    txn_id: Optional[str] = None
    merchant: Optional[str] = None
    amount: Optional[float] = None
    currency: Optional[str] = None
    anomaly_reason: Optional[str] = None


class CategoryBreakdown(BaseModel):
    category: str
    total_amount: float
    count: int


class SummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_spend_inr: Optional[float] = None
    total_spend_usd: Optional[float] = None
    top_merchants: Optional[Any] = None
    anomaly_count: Optional[int] = None
    narrative: Optional[str] = None
    risk_level: Optional[str] = None


class JobResultsResponse(BaseModel):
    job_id: UUID
    status: str
    transactions: list[TransactionOut]
    anomalies: list[AnomalyOut]
    category_breakdown: list[CategoryBreakdown]
    summary: Optional[SummaryOut] = None


# --- Job List ---
class JobListItem(BaseModel):
    job_id: UUID
    filename: str
    status: str
    row_count_raw: Optional[int] = None
    row_count_clean: Optional[int] = None
    created_at: datetime


class JobListResponse(BaseModel):
    jobs: list[JobListItem]
    total: int


# --- Chat (ask the LLM about a job's data) ---
class ChatMessage(BaseModel):
    role: str  # "user" or "assistant"
    content: str


class ChatRequest(BaseModel):
    question: str
    history: Optional[list[ChatMessage]] = None


class ChatResponse(BaseModel):
    answer: str


# --- CSV preview (dry run before full upload) ---
class PreviewIssue(BaseModel):
    type: str
    severity: str  # info | warning | error
    count: int
    message: str
    examples: Optional[list[str]] = None


class PreviewResponse(BaseModel):
    filename: str
    columns: list[str]
    total_rows: int
    preview_rows: list[dict[str, Any]]
    issues: list[PreviewIssue]
