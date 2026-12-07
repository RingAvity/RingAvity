"""Environment-driven runtime configuration for self-hosted RingAvity."""
from pathlib import Path
import os

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_ROOT = Path(os.environ.get('DATA_ROOT', str(REPO_ROOT / 'data')))
DATABASE_PATH = Path(os.environ.get('DATABASE_PATH', str(DATA_ROOT / 'db/main.sqlite')))
DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()
WEB_ROOT = Path(os.environ.get('WEB_ROOT', str(Path(__file__).resolve().parents[2] / 'web/dist')))
PUBLIC_BASE_URL = os.environ.get('PUBLIC_BASE_URL', 'http://127.0.0.1:8783').rstrip('/')

# LLM & RingAgent (any OpenAI-compatible API endpoint)
OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY', '')
OPENAI_BASE_URL = os.environ.get('OPENAI_BASE_URL', 'https://api.openai.com/v1').rstrip('/')
OPENAI_MODEL = os.environ.get('OPENAI_MODEL', 'gpt-4o-mini')
OPENAI_EMBEDDING_MODEL = os.environ.get('OPENAI_EMBEDDING_MODEL', 'text-embedding-3-small')

# Pluggable Compute Backend ('local' | 'remote_http')
COMPUTE_BACKEND = os.environ.get('RINGAVITY_COMPUTE_BACKEND', 'remote_http').strip().lower()
WORKER_URL = os.environ.get('RINGAVITY_WORKER_URL', os.environ.get('RINGAVITY_FC_HTTP_URL', '')).rstrip('/')
WORKER_TOKEN = os.environ.get('RINGAVITY_WORKER_TOKEN', os.environ.get('RINGAVITY_FC_HTTP_TOKEN', ''))
WORKER_IMAGE_DIGEST = os.environ.get('RINGAVITY_WORKER_IMAGE_DIGEST', os.environ.get('RINGAVITY_FC_IMAGE_DIGEST', '')).strip()
FC_ENABLED = os.environ.get('RINGAVITY_COMPUTE_ENABLED', os.environ.get('FC_ENABLED', 'false')).lower() == 'true'

# Optional S3-compatible object storage (default: local filesystem under DATA_ROOT)
S3_ENDPOINT_URL = os.environ.get('S3_ENDPOINT_URL', '').rstrip('/')
S3_BUCKET = os.environ.get('S3_BUCKET', '')
S3_ACCESS_KEY_ID = os.environ.get('S3_ACCESS_KEY_ID', '')
S3_SECRET_ACCESS_KEY = os.environ.get('S3_SECRET_ACCESS_KEY', '')

# Auth & self-hosted workspace settings
LOCAL_AUTH_ENABLED = os.environ.get('RINGAVITY_LOCAL_AUTH', 'false').lower() == 'true'
AUTH_BRIDGE_BASE = os.environ.get('AUTH_BRIDGE_BASE', '').rstrip('/')
AUTH_BRIDGE_SECRET = os.environ.get('AUTH_BRIDGE_SECRET', '')
ORGANIZATION_NAME = os.environ.get('RINGAVITY_ORG_NAME', 'RingAvity Open Workbench')
CONTACT_EMAIL = os.environ.get('RINGAVITY_CONTACT_EMAIL', 'contact@ringavity.org')

MAX_UPLOAD_BYTES = int(os.environ.get('MAX_UPLOAD_MB', '100')) * 1024**2
DISK_HARD_FLOOR_GB = float(os.environ.get('DISK_HARD_FLOOR_GB', '2'))
SESSION_SECONDS = 12 * 3600
COOKIE_SECURE = PUBLIC_BASE_URL.startswith('https://')
APP_ENV = os.environ.get('APP_ENV', 'production')


def prepare_directories():
    for name in ('db', 'raw', 'incoming', 'cache/api', 'cache/molecule', 'cache/structure', 'cache/paper', 'runs', 'tmp', 'artifacts'):
        (DATA_ROOT / name).mkdir(parents=True, exist_ok=True)
