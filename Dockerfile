FROM python:3.12-slim AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY api_models.py .
COPY ipfs_node/ ipfs_node/
COPY uploader/ uploader/

FROM base AS tests
COPY requirements-dev.txt pytest.ini ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests/ tests/
USER 10001:10001
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS runtime
USER 10001:10001
CMD ["python", "-m", "uvicorn", "ipfs_node.main:app", "--host", "0.0.0.0", "--port", "8000"]
