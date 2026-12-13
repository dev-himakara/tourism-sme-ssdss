FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/dss/src DSS_PIPELINE_ROOT=/app/pipeline \
    DSS_SNAPSHOTS_DIR=/var/lib/tourism-dss/snapshots

WORKDIR /app/dss
COPY tourism-sme-ssdss/requirements*.txt ./
COPY Map-API-data-pipeline/requirements.txt /app/pipeline/requirements.txt
RUN pip install --no-cache-dir -r requirements-app.txt -r /app/pipeline/requirements.txt \
    && useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/dss/outputs/logs /app/dss/data/processed/mcda_results /var/lib/tourism-dss/snapshots \
    && chown -R appuser:appuser /app/dss/outputs /app/dss/data /var/lib/tourism-dss

COPY tourism-sme-ssdss/src ./src
COPY tourism-sme-ssdss/config/settings.yaml ./config/settings.yaml
COPY tourism-sme-ssdss/configs ./configs
COPY Map-API-data-pipeline/src /app/pipeline/src
COPY Map-API-data-pipeline/config /app/pipeline/config
COPY Map-API-data-pipeline/input/category_queries.csv Map-API-data-pipeline/input/ds_division_selection.csv /app/pipeline/input/

USER appuser
CMD ["python", "-m", "uvicorn", "tourism_ssdss.application.api:app", "--host", "0.0.0.0", "--port", "8000"]
