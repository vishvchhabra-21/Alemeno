import asyncio
import csv
import io
import json
import os
import re
import uuid
from collections import defaultdict
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import Job, JobSummary, Transaction
from app.schemas import (
    AnomalyOut,
    CategoryBreakdown,
    ChatRequest,
    ChatResponse,
    JobListItem,
    JobListResponse,
    JobResultsResponse,
    JobStatusResponse,
    JobUploadResponse,
    PreviewResponse,
    SummaryBrief,
    SummaryOut,
    TransactionOut,
)
from app.services.llm_service import answer_question
from app.services.preview import preview_csv
from app.worker.celery_app import celery_app

router = APIRouter(prefix="/jobs", tags=["Jobs"])

REQUIRED_COLUMNS = {"date", "merchant", "amount", "currency", "status"}


def _validate_csv_header(contents: bytes) -> None:
    """Cheap up-front validation so we reject bad files before enqueuing work."""
    try:
        # utf-8-sig transparently strips a BOM if present.
        first_line = contents.split(b"\n", 1)[0].decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File must be UTF-8 encoded CSV.")

    headers = {h.strip().lower() for h in first_line.replace("\r", "").split(",")}
    missing = REQUIRED_COLUMNS - headers
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"CSV missing required columns: {', '.join(sorted(missing))}",
        )


async def _prune_old_jobs(db: AsyncSession) -> None:
    """
    Retention policy: keep only the most recent ``settings.MAX_RECENT_JOBS``
    jobs. Older jobs (and their transactions + summary) are deleted so the
    'recent jobs' history and the database stay bounded.
    """
    result = await db.execute(
        select(Job.id)
        .order_by(Job.created_at.desc())
        .offset(settings.MAX_RECENT_JOBS)
    )
    old_ids = [row[0] for row in result.all()]
    if not old_ids:
        return
    await db.execute(delete(Transaction).where(Transaction.job_id.in_(old_ids)))
    await db.execute(delete(JobSummary).where(JobSummary.job_id.in_(old_ids)))
    await db.execute(delete(Job).where(Job.id.in_(old_ids)))
    await db.commit()


@router.post("/upload", response_model=JobUploadResponse, status_code=201)
async def upload_csv(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """Validate a CSV upload, create a pending Job, persist the file, enqueue processing."""
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only CSV files are accepted.")

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(contents) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {settings.MAX_UPLOAD_BYTES} byte limit.",
        )

    _validate_csv_header(contents)

    # Persist to the shared volume; the worker reads it back by path.
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    file_path = os.path.join(settings.UPLOAD_DIR, f"{uuid.uuid4()}.csv")
    with open(file_path, "wb") as f:
        f.write(contents)

    job = Job(filename=file.filename, status="pending")
    db.add(job)
    await db.commit()
    await db.refresh(job)

    await _prune_old_jobs(db)

    celery_app.send_task("app.worker.tasks.process_job", args=[str(job.id), file_path])

    return JobUploadResponse(
        job_id=job.id,
        filename=file.filename,
        status="pending",
        message="File uploaded successfully. Processing has been queued.",
    )


@router.post("/preview", response_model=PreviewResponse)
async def preview_upload(file: UploadFile = File(...)):
    """
    Dry-run a CSV: return the first rows and detected data-quality issues
    without creating a job. Lets the client sanity-check before committing.
    """
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only CSV files are accepted.")

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(contents) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {settings.MAX_UPLOAD_BYTES} byte limit.",
        )

    try:
        text = contents.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File must be UTF-8 encoded CSV.")

    try:
        result = preview_csv(text)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return PreviewResponse(filename=file.filename, **result)


async def _get_job_or_404(job_id: uuid.UUID, db: AsyncSession) -> Job:
    job = await db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@router.get("/{job_id}/status", response_model=JobStatusResponse)
async def get_job_status(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Return the current job status, plus brief summary stats once completed."""
    job = await _get_job_or_404(job_id, db)

    summary_brief = None
    if job.status == "completed" and job.summary:
        summary_brief = SummaryBrief.model_validate(job.summary)

    return JobStatusResponse(
        job_id=job.id,
        filename=job.filename,
        status=job.status,
        row_count_raw=job.row_count_raw,
        row_count_clean=job.row_count_clean,
        created_at=job.created_at,
        completed_at=job.completed_at,
        error_message=job.error_message,
        summary=summary_brief,
    )


@router.get("/{job_id}/results", response_model=JobResultsResponse)
async def get_job_results(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Return the full structured output for a completed job."""
    job = await _get_job_or_404(job_id, db)

    if job.status != "completed":
        raise HTTPException(
            status_code=400,
            detail=f"Job is not completed yet. Current status: {job.status}",
        )

    transactions = [TransactionOut.model_validate(t) for t in job.transactions]
    anomalies = [AnomalyOut.model_validate(t) for t in job.transactions if t.is_anomaly]

    # Per-category spend breakdown (LLM category takes precedence over the raw one).
    cat_map: dict[str, dict] = defaultdict(lambda: {"total": 0.0, "count": 0})
    for t in job.transactions:
        cat = t.llm_category or t.category or "Uncategorised"
        cat_map[cat]["total"] += t.amount or 0
        cat_map[cat]["count"] += 1

    category_breakdown = [
        CategoryBreakdown(
            category=cat, total_amount=round(data["total"], 2), count=data["count"]
        )
        for cat, data in sorted(cat_map.items())
    ]

    summary_out = SummaryOut.model_validate(job.summary) if job.summary else None

    return JobResultsResponse(
        job_id=job.id,
        status=job.status,
        transactions=transactions,
        anomalies=anomalies,
        category_breakdown=category_breakdown,
        summary=summary_out,
    )


@router.get("", response_model=JobListResponse)
async def list_jobs(
    status: Optional[str] = Query(None, description="Filter by job status"),
    db: AsyncSession = Depends(get_db),
):
    """List all jobs, newest first, optionally filtered by status."""
    query = select(Job).order_by(Job.created_at.desc())
    if status:
        query = query.where(Job.status == status)

    result = await db.execute(query)
    jobs = result.scalars().all()

    return JobListResponse(
        jobs=[
            JobListItem(
                job_id=j.id,
                filename=j.filename,
                status=j.status,
                row_count_raw=j.row_count_raw,
                row_count_clean=j.row_count_clean,
                created_at=j.created_at,
            )
            for j in jobs
        ],
        total=len(jobs),
    )


def _csv_safe(value) -> str:
    """
    Neutralise CSV/formula injection. A spreadsheet treats a cell beginning with
    = + - @ (or tab/CR) as a formula, so a malicious uploaded field like
    '=cmd|...' could execute when the exported CSV is opened. Prefix such cells
    with a single quote so they are treated as literal text.
    """
    s = "" if value is None else str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


@router.get("/{job_id}/download")
async def download_cleaned_csv(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Download the cleaned, enriched transactions of a completed job as CSV."""
    job = await _get_job_or_404(job_id, db)
    if job.status != "completed":
        raise HTTPException(
            status_code=400,
            detail=f"Job is not completed yet. Current status: {job.status}",
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "txn_id", "date", "merchant", "amount", "currency", "status",
            "category", "llm_category", "account_id", "is_anomaly",
            "anomaly_reason",
        ]
    )
    for t in job.transactions:
        writer.writerow(
            [
                _csv_safe(t.txn_id),
                _csv_safe(t.date),
                _csv_safe(t.merchant),
                t.amount if t.amount is not None else "",
                _csv_safe(t.currency),
                _csv_safe(t.status),
                _csv_safe(t.category),
                _csv_safe(t.llm_category),
                _csv_safe(t.account_id),
                "yes" if t.is_anomaly else "no",
                _csv_safe(t.anomaly_reason),
            ]
        )

    # Sanitise: the filename is attacker-controlled (uploaded name). Reduce to a
    # bare basename of safe characters so it cannot inject headers (CRLF) or
    # path separators into the Content-Disposition value.
    base = os.path.basename(job.filename or "transactions.csv")
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", base) or "transactions.csv"
    filename = f"cleaned_{safe_name}"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _build_chat_context(job: Job) -> str:
    """Compact text dump of a job's analyzed data, used to ground the chat LLM."""
    txns = job.transactions
    lines: list[str] = []

    s = job.summary
    if s:
        lines.append(f"Total spend INR: {s.total_spend_inr}; Total spend USD: {s.total_spend_usd}")
        lines.append(f"Risk level: {s.risk_level}; Anomaly count: {s.anomaly_count}")
        if s.narrative:
            lines.append(f"Narrative: {s.narrative}")
        if s.top_merchants:
            lines.append("Top merchants: " + json.dumps(s.top_merchants))
    lines.append(f"Row counts: raw={job.row_count_raw}, cleaned={job.row_count_clean}")

    cat: dict[str, list] = defaultdict(lambda: [0.0, 0])
    for t in txns:
        c = t.llm_category or t.category or "Uncategorised"
        cat[c][0] += t.amount or 0
        cat[c][1] += 1
    lines.append(
        "Category breakdown (category: total amount, count): "
        + "; ".join(f"{k}: {round(v[0], 2)} ({v[1]})" for k, v in sorted(cat.items()))
    )

    anomalies = [t for t in txns if t.is_anomaly]
    if anomalies:
        lines.append("Flagged anomalies:")
        for t in anomalies:
            lines.append(
                f"  - {t.txn_id or '(no id)'} | {t.merchant} | {t.amount} {t.currency} "
                f"| account {t.account_id} | {t.anomaly_reason}"
            )

    lines.append(
        "All transactions (txn_id | date | merchant | amount currency | status | category | account):"
    )
    for t in txns:
        c = t.llm_category or t.category or "Uncategorised"
        lines.append(
            f"  {t.txn_id or '-'} | {t.date} | {t.merchant} | {t.amount} {t.currency} "
            f"| {t.status} | {c} | {t.account_id}"
        )

    return "\n".join(lines)


@router.post("/{job_id}/chat", response_model=ChatResponse)
async def chat_about_job(
    job_id: uuid.UUID,
    body: ChatRequest,
    db: AsyncSession = Depends(get_db),
):
    """Answer a free-form question grounded in a completed job's analyzed data."""
    question = (body.question or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question must not be empty.")
    if len(question) > 2000:
        raise HTTPException(status_code=400, detail="Question is too long (max 2000 chars).")

    job = await _get_job_or_404(job_id, db)
    if job.status != "completed":
        raise HTTPException(
            status_code=400,
            detail=f"Job is not completed yet. Current status: {job.status}",
        )

    context = _build_chat_context(job)
    history = [m.model_dump() for m in (body.history or [])]
    # _call_groq is blocking (httpx + sleep); run it off the event loop.
    answer = await asyncio.to_thread(answer_question, context, history, question)
    return ChatResponse(answer=answer)
