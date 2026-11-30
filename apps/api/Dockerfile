FROM python:3.12.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app
COPY apps/api/pyproject.toml apps/api/requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY apps/api/ ./
COPY docs/strategy.md /app/strategy.md
RUN useradd --uid 10001 --create-home advisor && mkdir -p /data/archive && chown -R advisor:advisor /data /app
USER advisor
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
