import logging
import os

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from app.routers import jobs

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-5s [%(name)s] %(message)s",
)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
SAMPLE_CSV = "transactions.csv"  # bundled sample at the image working dir

app = FastAPI(
    title="AI-Powered Transaction Processing Pipeline",
    description=(
        "Backend API that accepts CSV files of financial transactions, "
        "processes them asynchronously through a job queue, uses an LLM to "
        "classify transactions and flag anomalies, and generates structured "
        "summary reports."
    ),
    version="1.0.0",
)

app.include_router(jobs.router)


@app.get("/", include_in_schema=False)
async def dashboard():
    """Serve the web dashboard."""
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/sample.csv", include_in_schema=False)
async def sample_csv():
    """Serve the bundled sample dataset for the dashboard's 'Try sample' button."""
    if not os.path.exists(SAMPLE_CSV):
        raise HTTPException(status_code=404, detail="Sample dataset not bundled.")
    return FileResponse(SAMPLE_CSV, media_type="text/csv", filename="transactions.csv")


@app.get("/health", tags=["Health"])
async def health_check():
    """Liveness probe."""
    return {"status": "healthy", "service": "transaction-pipeline"}
