# Self-Hosting & Full Knowledge-Base Rebuild Guide

## 1. One-Command Local Launch (CPU / Demo KB)

```bash
git clone https://github.com/RingAvity/RingAvity.git
cd RingAvity
cp .env.example .env
docker compose up -d --build
```

Open **http://localhost:8783** in your browser. On first boot, `docker-entrypoint.sh` automatically initializes `/app/data/db/main.sqlite` from the bundled CC BY 4.0 demo knowledge base (`data/demo/ringavity_demo.sqlite`, 3.8 MB).

### Enabling RingAgent & Rational Redesign
Edit `.env` and provide any OpenAI-compatible API key and endpoint (OpenAI, DeepSeek, Ollama, vLLM, etc.):

```dotenv
OPENAI_API_KEY=your-key-here
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o-mini
```

### Enabling Local Researcher Sign-In (Zero SMTP Setup)
When `RINGAVITY_LOCAL_AUTH=true` (default in `docker-compose.yml`), you can create a local session via:

```bash
curl -c cookies.txt -X POST http://localhost:8783/api/v1/auth/local \
  -H "Content-Type: application/json" \
  -d '{"name": "Researcher", "identifier": "researcher@local"}'
```

For public multi-user deployments, set `RINGAVITY_LOCAL_AUTH=false` and configure SMTP + Turnstile variables in `.env`.

---

## 2. Enabling Local GPU Docking (GNINA) & OpenMM 8 MD/NAC

On any machine with an NVIDIA GPU and the NVIDIA Container Toolkit:

1. In `.env`, set:
   ```dotenv
   RINGAVITY_COMPUTE_ENABLED=true
   RINGAVITY_WORKER_URL=http://compute-worker:8080
   RINGAVITY_WORKER_TOKEN=<strong-random-token>
   ```
2. Launch with the `gpu` profile:
   ```bash
   docker compose --profile gpu up -d --build
   ```

Alternatively, deploy `workers/compute_worker/` on a separate Slurm / university GPU server and point `RINGAVITY_WORKER_URL` to its HTTPS endpoint.

---

## 3. Optional PostgreSQL & S3-Compatible Storage (MinIO)

```bash
# Enable MinIO S3-compatible artifact storage
docker compose --profile s3 up -d

# Enable PostgreSQL container
docker compose --profile postgres up -d
```

---

## 4. Rebuilding the Full-Scale Knowledge Base

1. **Rhea + ChEBI (CC BY 4.0)**:
   ```bash
   python scripts/import_public_sources.py --db ./data/db/main.sqlite
   ```
2. **Authorized PlantCyc / PMN BioCyc Flat Files**:
   ```bash
   python scripts/import_biocyc.py --source-dir /path/to/plantcyc/data --db ./data/db/main.sqlite
   ```
3. **Smoke Verification**:
   ```bash
   python scripts/scientific_smoke.py
   ```
