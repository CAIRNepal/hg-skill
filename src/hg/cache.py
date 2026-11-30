"""Single source of truth for the HeritageGraph local cache location and snapshot lookup."""
import os
from pathlib import Path
from typing import Optional, Union

ENV_CACHE_DIR = "HG_CACHE_DIR"
DEFAULT_BUCKET = "cair-nepal-heritagegraph-opendata"
MANIFEST_RELPATH = Path("snapshots") / "latest-manifest.json"


def resolve_cache_dir(cache_dir: Optional[Union[str, Path]] = None) -> Path:
    """Resolve the cache directory: explicit argument, then HG_CACHE_DIR, then per-user default."""
    if cache_dir:
        return Path(cache_dir)
    env = os.environ.get(ENV_CACHE_DIR)
    if env:
        return Path(env)
    return Path.home() / ".cache" / "heritagegraph"


def resolve_mirror_snapshot(cache_dir: Optional[Union[str, Path]] = None) -> Path:
    """Return the snapshot named by the cached latest-manifest.json, verified against its SHA-256.

    Raises:
        FileNotFoundError: manifest or the snapshot it names is not cached.
        ValueError: manifest invalid.
        ChecksumMismatchError: snapshot does not match the manifest checksum.
    """
    from hg.sync import ChecksumMismatchError, compute_sha256, validate_manifest

    root = resolve_cache_dir(cache_dir)
    manifest_path = root / MANIFEST_RELPATH
    manifest = validate_manifest(manifest_path)
    snap = manifest_path.parent / Path(str(manifest["snapshot_file"])).name
    if not snap.is_file():
        raise FileNotFoundError(f"Snapshot named in manifest not cached: {snap}")
    checksum = str(manifest["checksum"])
    expected = (checksum.split(":", 1)[1] if ":" in checksum else checksum).strip().lower()
    actual = compute_sha256(snap).lower()
    if actual != expected:
        raise ChecksumMismatchError(
            f"Snapshot {snap.name} checksum mismatch: expected {expected}, got {actual}"
        )
    return snap
