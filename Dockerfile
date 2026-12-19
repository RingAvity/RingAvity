FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/apps/api \
    DATA_ROOT=/app/data \
    WEB_ROOT=/app/apps/web/dist

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

COPY apps/api/requirements.txt /app/apps/api/requirements.txt
RUN pip install --no-cache-dir -r /app/apps/api/requirements.txt

COPY apps/api/ringavity /app/apps/api/ringavity
COPY apps/web/dist /app/apps/web/dist
COPY backend/agent /app/backend/agent
COPY packages/contracts /app/packages/contracts
COPY scripts /app/scripts
COPY data/demo/ringavity_demo.sqlite /app/data/demo/ringavity_demo.sqlite
COPY deploy/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

EXPOSE 8783
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uvicorn", "ringavity.main:app", "--host", "0.0.0.0", "--port", "8783"]
