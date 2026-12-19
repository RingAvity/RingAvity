"""Pluggable artifact storage: local filesystem (default) or optional S3-compatible bucket.

Compatible with local Docker volumes, MinIO, AWS S3, and any S3-compatible service.
"""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import os
from . import settings

PREFIX_ROOT = 'ringavity/'


class AssetStoreError(RuntimeError):
    """Stable public error code; raw SDK messages must not leak to API responses."""
    def __init__(self, code: str, detail: str = ''):
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class StoredObject:
    key: str
    sha256: str
    size: int


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


class LocalAssetStore:
    """Default zero-config artifact storage backed by DATA_ROOT/artifacts."""
    def __init__(self, root: Path | None = None):
        self.root = (root or (settings.DATA_ROOT / 'artifacts')).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, key: str) -> Path:
        clean = key.lstrip('/')
        if '..' in clean.split('/'):
            raise AssetStoreError('ASSET_KEY_INVALID')
        target = (self.root / clean).resolve()
        if not target.is_relative_to(self.root):
            raise AssetStoreError('ASSET_KEY_INVALID')
        return target

    def put_file(self, key: str, source: Path) -> StoredObject:
        target = self._safe_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        data = source.read_bytes()
        target.write_bytes(data)
        return StoredObject(key=key, sha256=hashlib.sha256(data).hexdigest(), size=len(data))

    def put_bytes(self, key: str, data: bytes) -> StoredObject:
        target = self._safe_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return StoredObject(key=key, sha256=hashlib.sha256(data).hexdigest(), size=len(data))

    def get_bytes(self, key: str, max_bytes: int = 100_000_000) -> bytes:
        target = self._safe_path(key)
        if not target.is_file():
            raise AssetStoreError('ASSET_NOT_FOUND')
        if target.stat().st_size > max_bytes:
            raise AssetStoreError('ASSET_TOO_LARGE')
        return target.read_bytes()

    def exists(self, key: str) -> bool:
        try:
            return self._safe_path(key).is_file()
        except AssetStoreError:
            return False


class S3AssetStore:
    """Optional S3-compatible object storage (MinIO / AWS S3 / R2) via boto3."""
    def __init__(self):
        if not (settings.S3_ENDPOINT_URL and settings.S3_BUCKET and settings.S3_ACCESS_KEY_ID and settings.S3_SECRET_ACCESS_KEY):
            raise AssetStoreError('S3_NOT_CONFIGURED')
        try:
            import boto3
        except ImportError as exc:
            raise AssetStoreError('S3_SDK_MISSING', 'Install boto3 to enable S3-compatible storage') from exc
        self.bucket = settings.S3_BUCKET
        self.client = boto3.client(
            's3',
            endpoint_url=settings.S3_ENDPOINT_URL,
            aws_access_key_id=settings.S3_ACCESS_KEY_ID,
            aws_secret_access_key=settings.S3_SECRET_ACCESS_KEY,
        )

    def put_file(self, key: str, source: Path) -> StoredObject:
        digest = sha256_file(source)
        self.client.upload_file(str(source), self.bucket, key)
        return StoredObject(key=key, sha256=digest, size=source.stat().st_size)

    def put_bytes(self, key: str, data: bytes) -> StoredObject:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data)
        return StoredObject(key=key, sha256=hashlib.sha256(data).hexdigest(), size=len(data))

    def get_bytes(self, key: str, max_bytes: int = 100_000_000) -> bytes:
        obj = self.client.get_object(Bucket=self.bucket, Key=key)
        data = obj['Body'].read(max_bytes + 1)
        if len(data) > max_bytes:
            raise AssetStoreError('ASSET_TOO_LARGE')
        return data

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False


def get_store():
    if settings.S3_ENDPOINT_URL and settings.S3_BUCKET:
        return S3AssetStore()
    return LocalAssetStore()


def configured() -> bool:
    return bool(settings.S3_ENDPOINT_URL and settings.S3_BUCKET)


AssetStore = LocalAssetStore
