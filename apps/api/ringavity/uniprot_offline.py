"""Optional local UniProtKB mirror adapter (falls back to live UniProtKB REST API when unmounted)."""
from pathlib import Path
import os

SNAPSHOT = os.getenv('UNIPROT_SNAPSHOT', '2026_01')
ROOT = Path(os.getenv('UNIPROT_INDEX_ROOT', str(Path(__file__).resolve().parents[3] / 'data/indexes/uniprot' / SNAPSHOT)))


class OfflineError(RuntimeError):
    pass


class _EmptyStore:
    ready = False

    def protein(self, accession: str):
        return None

    def search_ec(self, ec: str, limit: int = 40):
        return []

    def search_text(self, query: str, limit: int = 20):
        return []


def configured() -> bool:
    return (ROOT / 'catalog.sqlite').is_file()


def lookup_json(url: str):
    return None


def get_store(cache_dir=None):
    return _EmptyStore()
