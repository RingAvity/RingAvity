"""Optional local AlphaFold DB mirror adapter (falls back to live EBI AlphaFold DB API when unmounted)."""
from pathlib import Path
import os

INDEX = Path(os.getenv('AFDB_INDEX_PATH', str(Path(__file__).resolve().parents[3] / 'data/indexes/alphafold/catalog.sqlite')))


class OfflineAFDBError(RuntimeError):
    pass


def configured() -> bool:
    return INDEX.is_file()


def lookup_bytes(url: str):
    return None


def lookup_json(url: str):
    return None


def fetch_structure(accession: str):
    return None
