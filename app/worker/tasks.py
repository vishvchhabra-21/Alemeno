import logging
import os
import uuid
from datetime import datetime, timezone

from celery.signals import worker_process_init
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.models import Job, JobSummary, Transaction
from app.services.anomaly_detector import detect_anomalies
from app.services.csv_parser import parse_csv
from app.services.data_cleaner import clean_transactions
from app.services.llm_service import classify_transactions, generate_summary
from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)

# Synchronous engine for the Celery worker (Celery tasks are not async).
# pool_pre_ping recovers from connections dropped by the DB while the worker
# was idle. The pool is modest because the worker is LLM/IO-bound, not
# DB-bound: it holds a connection only for the brief read/write at each end.
sync_engine = create_engine(
    settings.DATABASE_URL_SYNC,
    echo=False,
    pool_pre_ping=True,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_recycle=1800,
)
SyncSession = sessionmaker(bind=sync_engine, expire_on_commit=False)


@worker_process_init.connect
def _reset_engine_pool(**_kwargs) -> None:
    """
    Dispose the connection pool inherited from the parent process after a
    prefork fork. Sharing TCP connections across forked children corrupts the
    protocol stream; each child must open its own. Without this, running the
    worker with --concurrency > 1 (prefork) is unsafe.
    """
    sync_engine.dispose()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@celery_app.task(name="app.worker.tasks.process_job", bind=True)
def process_job(self, job_id: str, file_path: str):
    """
    Full processing pipeline for one uploaded CSV:
        parse -> clean -> detect anomalies -> LLM classify -> LLM summary -> persist.

    LLM failures degrade gracefully (rows marked llm_failed); only an
    unrecoverable error marks the whole job 'failed'.
    """
    job_uuid = uuid.UUID(job_id)
    session = SyncSession()
    try:
        job = session.get(Job, job_uuid)
        if not job:
            logger.error("Job %s not found", job_id)
            return

        job.status = "processing"
        session.commit()
        logger.info("Starting processing for job %s", job_id)

        # Step 1: parse.
        raw_rows = parse_csv(file_path)
        job.row_count_raw = len(raw_rows)
        session.commit()
        logger.info("Parsed %d raw rows", len(raw_rows))

        # Step 2: clean (normalise, dedup).
        cleaned_rows = clean_transactions(raw_rows)
        job.row_count_clean = len(cleaned_rows)
        session.commit()
        logger.info(
            "Cleaned to %d rows (removed %d duplicates)",
            len(cleaned_rows), len(raw_rows) - len(cleaned_rows),
        )

        # Step 3: anomalies.
        detect_anomalies(cleaned_rows)

        # Step 4: LLM classification (batched).
        classify_transactions(cleaned_rows)

        # Step 5: LLM narrative summary (single call).
        summary_data = generate_summary(cleaned_rows)

        # Step 6: persist. Make the write idempotent so a redelivered task
        # (task_acks_late) does not duplicate rows.
        session.execute(delete(Transaction).where(Transaction.job_id == job_uuid))
        session.execute(delete(JobSummary).where(JobSummary.job_id == job_uuid))

        session.bulk_insert_mappings(
            Transaction,
            [
                {
                    "id": uuid.uuid4(),
                    "job_id": job_uuid,
                    "txn_id": row.get("txn_id") or None,
                    "date": row.get("date") or None,
                    "merchant": row.get("merchant") or None,
                    "amount": row.get("amount") or 0,
                    "currency": row.get("currency") or None,
                    "status": row.get("status") or None,
                    "category": row.get("category") or None,
                    "account_id": row.get("account_id") or None,
                    "is_anomaly": row.get("is_anomaly", False),
                    "anomaly_reason": row.get("anomaly_reason") or None,
                    "llm_category": row.get("llm_category"),
                    "llm_raw_response": row.get("llm_raw_response"),
                    "llm_failed": row.get("llm_failed", False),
                }
                for row in cleaned_rows
            ],
        )

        session.add(
            JobSummary(
                job_id=job_uuid,
                total_spend_inr=summary_data.get("total_spend_inr", 0),
                total_spend_usd=summary_data.get("total_spend_usd", 0),
                top_merchants=summary_data.get("top_merchants"),
                anomaly_count=summary_data.get("anomaly_count", 0),
                narrative=summary_data.get("narrative", ""),
                risk_level=summary_data.get("risk_level", "medium"),
            )
        )

        job.status = "completed"
        job.completed_at = _utcnow()
        session.commit()
        logger.info("Job %s completed successfully", job_id)

    except Exception as e:
        logger.exception("Job %s failed: %s", job_id, e)
        session.rollback()
        try:
            job = session.get(Job, job_uuid)
            if job:
                job.status = "failed"
                job.error_message = str(e)
                job.completed_at = _utcnow()
                session.commit()
        except Exception:
            logger.exception("Failed to update job status to failed")
    finally:
        session.close()
        # The raw upload is only needed during processing. Removing it here
        # bounds the uploads volume. On a hard crash this `finally` is skipped,
        # so a redelivered task still finds the file.
        try:
            os.remove(file_path)
        except OSError:
            pass
