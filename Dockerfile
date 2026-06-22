FROM python:3.12-slim

# Faster, cleaner container behaviour: no .pyc files, unbuffered stdout/stderr
# so logs stream immediately under Docker.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# psycopg2-binary and asyncpg ship prebuilt wheels, so no compiler/libpq-dev
# is needed at build time. Keeping the image free of build tools makes it
# smaller and faster to build.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run as a non-root user. Pre-create the uploads dir and chown it so the named
# volume mounted there inherits appuser ownership on first initialization
# (Docker seeds a fresh named volume from the image mount point).
RUN useradd --create-home appuser \
    && mkdir -p /app/uploads \
    && chown -R appuser /app
USER appuser

# Default command (the worker overrides this in docker-compose).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
