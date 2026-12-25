#!/usr/bin/env python3
"""RunWorkspace and provenance manifest engine for the HeritageGraph pipeline.

Standardizes run directory lifecycle, stage-prefixed artifacts, and manifest.json
provenance tracking across skills 00_heritage-to-rdf through 04_heritage-shacl-validate.
Aligned with ADR-0003 and GLOSSARY.md.
"""
import functools
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Union

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNS_DIR = REPO_ROOT / "runs"

STAGE_ARTIFACTS = {
    0: "00_preprocessed.json",
    1: "01_extracted.json",
    2: "02_resolved.json",
    3: "03_graph.ttl",
    4: "04_shacl_report.json",
    5: "05_diff_report.json",
    6: "06_contribution_bundle",
}

# Stage 1 provenance sidecar: hashed as an input of Stage 2 so that changing it marks later stages stale.
EXTRACTION_PROVENANCE_FILE = "01_extraction_provenance.json"

STAGE_NAMES = {
    0: "ingest",
    1: "extract",
    2: "resolve",
    3: "map",
    4: "validate",
    5: "diff",
    6: "bundle",
}


def _current_umask() -> int:
    if os.name == "nt":
        return 0
    mask = os.umask(0)
    os.umask(mask)
    return mask


_UMASK = _current_umask()  # read once at import: os.umask() is process-wide and not thread-safe


def _replace_with_retry(src: Union[str, Path], dst: Union[str, Path]) -> None:
    """os.replace, retrying briefly on Windows PermissionError (a reader holds the target open)."""
    deadline = time.monotonic() + 2.0
    delay = 0.005
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if os.name != "nt" or time.monotonic() > deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.1)


def atomic_write(
    path: Union[str, Path],
    writer: Callable[[Any], None],
    binary: bool = False,
) -> None:
    """Atomically write `path` by calling `writer(fileobj)`.

    Writes to a uniquely named temp file beside the target, flushes and fsyncs it, then
    os.replace()s it over the target. If `writer` raises, the previous target is untouched
    and the temp file is removed.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=f".{target.name}.", suffix=f".{os.getpid()}.tmp"
    )
    try:
        os.close(fd)
        with open(tmp_name, "wb" if binary else "w", **({} if binary else {"encoding": "utf-8", "newline": ""})) as f:
            writer(f)
            f.flush()
            os.fsync(f.fileno())
        if os.name != "nt":
            # mkstemp creates 0600; keep the target's mode, else the umask-derived default.
            try:
                mode = target.stat().st_mode & 0o7777
            except OSError:
                mode = 0o666 & ~_UMASK
            os.chmod(tmp_name, mode)
        _replace_with_retry(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_write_text(path: Union[str, Path], text: str) -> None:
    """Atomically write UTF-8 text."""
    atomic_write(path, lambda f: f.write(text))


def atomic_write_bytes(path: Union[str, Path], data: bytes) -> None:
    """Atomically write bytes."""
    atomic_write(path, lambda f: f.write(data), binary=True)


def atomic_write_json(path: Union[str, Path], obj: Any, indent: Optional[int] = 2) -> None:
    """Atomically write JSON, streaming through json.dump."""
    atomic_write(path, lambda f: json.dump(obj, f, indent=indent, ensure_ascii=False))


def atomic_copy(src: Union[str, Path], dst: Union[str, Path]) -> None:
    """Atomically copy src to dst."""
    atomic_write_bytes(dst, Path(src).read_bytes())


def compute_sha256(file_path: Union[str, Path]) -> str:
    """Compute hex SHA-256 digest of a file in 64KB chunks."""
    p = Path(file_path)
    if not p.is_file():
        raise FileNotFoundError(f"File not found for checksum: {file_path}")
    hasher = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def slugify(text: str) -> str:
    """Normalize a string to a clean filesystem slug."""
    text = Path(text).stem
    # Replace non-alphanumeric characters with hyphens
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return s[:40] or "source"


def generate_run_id(source_name: str) -> str:
    """Generate a chronological run ID combining ISO date and normalized source slug."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    slug = slugify(source_name)
    return f"{today}_{slug}"


def resolve_run_dir(
    source_path: Union[str, Path],
    run_dir: Optional[Union[str, Path]] = None,
    base_dir: Optional[Union[str, Path]] = None,
) -> Path:
    """Resolve an isolated run directory.

    If run_dir is provided, ensures it exists and returns it.
    Otherwise creates a new folder under base_dir (default: REPO_ROOT/runs).
    """
    if run_dir:
        p = Path(run_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    base = Path(base_dir) if base_dir else DEFAULT_RUNS_DIR
    base.mkdir(parents=True, exist_ok=True)

    src_name = Path(source_path).name if source_path else "batch"
    run_id = generate_run_id(src_name)

    # Exclusive creation: mkdir fails if another run already claimed the name, so concurrent
    # callers can never share a directory. Append an incremental suffix until one wins.
    counter = 0
    while True:
        target = base / (run_id if counter == 0 else f"{run_id}_{counter:02d}")
        try:
            target.mkdir()
            return target
        except FileExistsError:
            counter += 1


class RunExistsError(FileExistsError):
    """Raised when initialising a run directory that already holds a manifest."""


_LOCK_STALE_SECONDS = 60.0
_LOCK_TIMEOUT_SECONDS = 30.0
_thread_lock = threading.RLock()
_held = threading.local()


def _break_stale_lock(path: Path) -> None:
    """Break a stale lock without letting two waiters both win.

    The lock is renamed (atomic) to a name unique to this caller; only one waiter's rename can
    succeed. Ownership is then re-checked: if what we moved is actually fresh (another waiter
    already broke the stale lock and took a new one), it is put back with an atomic link.
    """
    grabbed = path.with_name(f"{path.name}.stale.{os.getpid()}.{threading.get_ident()}.{time.time_ns()}")
    try:
        os.rename(path, grabbed)
    except OSError:
        return  # someone else broke or released it first
    try:
        if time.time() - grabbed.stat().st_mtime <= _LOCK_STALE_SECONDS:
            try:
                os.link(grabbed, path)  # fails if a new lock already exists; then it is theirs
            except OSError:
                pass
    finally:
        try:
            os.unlink(grabbed)
        except OSError:
            pass


@contextmanager
def file_lock(lock_path: Union[str, Path]) -> Iterator[None]:
    """Cross-process, reentrant lock using exclusive creation of `lock_path`.

    A lock file older than _LOCK_STALE_SECONDS is assumed to belong to a dead process and is
    broken. Reentrant within a thread so nested manifest read-modify-write calls compose.
    """
    path = Path(lock_path)
    held = getattr(_held, "paths", None)
    if held is None:
        held = _held.paths = {}
    key = str(path)
    if held.get(key, 0):
        held[key] += 1
        try:
            yield
        finally:
            held[key] -= 1
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    with _thread_lock:
        deadline = time.monotonic() + _LOCK_TIMEOUT_SECONDS
        while True:
            try:
                fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                break
            except FileExistsError:
                try:
                    if time.time() - path.stat().st_mtime > _LOCK_STALE_SECONDS:
                        _break_stale_lock(path)
                        continue
                except OSError:
                    continue
                if time.monotonic() > deadline:
                    raise TimeoutError(f"Timed out waiting for lock: {path}")
                time.sleep(0.01)
        held[key] = 1
        try:
            yield
        finally:
            held[key] = 0
            try:
                os.unlink(path)
            except OSError:
                pass


def get_git_commit() -> Optional[str]:
    """Attempt to resolve the current git commit hash."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return None


def get_git_dirty() -> Optional[bool]:
    """True if the repo working tree has uncommitted changes; None if git is unavailable."""
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            return bool(res.stdout.strip())
    except Exception:
        pass
    return None


def read_schema_version() -> Optional[str]:
    """Read the LinkML ``version:`` from schemas/HeritageGraph.yaml."""
    try:
        text = (REPO_ROOT / "schemas" / "HeritageGraph.yaml").read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r"^version:\s*['\"]?([^\s'\"#]+)", text, re.M)
    return m.group(1) if m else None


def _repo_relative(path: Union[str, Path]) -> str:
    """Return path relative to the repo root (posix), or just its file name if outside it."""
    p = Path(path).resolve()
    try:
        return p.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return p.name


def _serialized(method):
    """Run a manifest read-modify-write method under the run's manifest lock."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock():
            return method(self, *args, **kwargs)
    return wrapper


class StageHandle:
    """Mutable result holder yielded by RunWorkspace.stage()."""

    def __init__(self) -> None:
        self.status: str = "success"
        self.error: Optional[str] = None
        self.metrics: Dict[str, Any] = {}
        self.outputs: List[Union[str, Path]] = []


class RunWorkspace:
    """Manages an isolated pipeline run directory and its manifest.json."""

    def __init__(self, run_dir: Union[str, Path]):
        self.run_dir = Path(run_dir).resolve()
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.run_dir / "manifest.json"

    @classmethod
    def init(
        cls,
        source_path: Union[str, Path],
        run_dir: Optional[Union[str, Path]] = None,
        base_dir: Optional[Union[str, Path]] = None,
        schema_version: Optional[str] = None,
        force: bool = False,
    ) -> "RunWorkspace":
        """Initialize a new RunWorkspace with a fresh manifest.json.

        Raises RunExistsError if the directory already has a manifest, unless ``force`` is
        True, in which case the previous manifest is moved to ``archive/`` first.
        """
        resolved = resolve_run_dir(source_path, run_dir=run_dir, base_dir=base_dir)
        ws = cls(resolved)
        with ws._lock():
            if ws.manifest_path.exists():
                if not force:
                    raise RunExistsError(
                        f"Run directory {resolved} already has a manifest.json; "
                        "pass --force to archive it and start over."
                    )
                old_sha = ws.load_manifest().get("source", {}).get("sha256")
                ws._archive_manifest()
                src_p = Path(source_path) if source_path else None
                new_sha = compute_sha256(src_p) if src_p and src_p.is_file() else None
                if old_sha != new_sha:
                    ws._archive_stage_artifacts()
            ws._write_initial_manifest(source_path, schema_version)
        return ws

    def _lock(self):
        return file_lock(self.run_dir / "manifest.json.lock")

    def _archive_manifest(self) -> Path:
        """Move the current manifest.json into archive/manifest.<utc-stamp>.json."""
        archive = self.run_dir / "archive"
        archive.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        dest = archive / f"manifest.{stamp}.json"
        n = 1
        while dest.exists():
            dest = archive / f"manifest.{stamp}-{n}.json"
            n += 1
        os.replace(self.manifest_path, dest)
        return dest

    def _archive_stage_artifacts(self) -> None:
        """Move derived artifacts 01-06 of a previous, different source into archive/.

        Without this a re-initialised run would validate and map outputs of the old source.
        """
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        dest = self.run_dir / "archive" / f"artifacts.{stamp}"
        for idx in range(1, 7):
            p = self.artifact_path(idx)
            if idx == 1:
                # Stage 1 sidecars describe the old extraction; they are meaningless for a new source.
                for name in (EXTRACTION_PROVENANCE_FILE, "01_evidence.json"):
                    sidecar = self.run_dir / name
                    if sidecar.exists():
                        dest.mkdir(parents=True, exist_ok=True)
                        os.replace(sidecar, dest / sidecar.name)
            if p.exists():
                dest.mkdir(parents=True, exist_ok=True)
                os.replace(p, dest / p.name)

    def _write_initial_manifest(self, source_path, schema_version: str) -> None:
        resolved = self.run_dir
        ws = self

        src = Path(source_path).resolve() if source_path else None
        now_iso = datetime.now(timezone.utc).isoformat()

        source_info = {}
        if src and src.exists():
            source_info = {
                "file_path": str(src),
                "file_name": src.name,
                "byte_size": src.stat().st_size,
                "sha256": compute_sha256(src),
            }
        elif source_path:
            source_info = {
                "file_path": str(source_path),
                "file_name": Path(source_path).name,
            }

        manifest = {
            "run_id": resolved.name,
            "created_at": now_iso,
            "updated_at": now_iso,
            "status": "in_progress",
            "source": source_info,
            "environment": {
                "schema_version": schema_version or read_schema_version(),
                "git_commit": get_git_commit(),
                "git_dirty": get_git_dirty(),
                "python_version": sys.version.split()[0],
            },
            "stages": {},
            "summary": {},
        }
        ws.save_manifest(manifest)

    @classmethod
    def find(cls, run_dir: Union[str, Path]) -> "RunWorkspace":
        """Load an existing RunWorkspace from an existing directory."""
        p = Path(run_dir).resolve()
        if not p.is_dir():
            raise FileNotFoundError(f"Run directory does not exist: {run_dir}")
        return cls(p)

    def load_manifest(self) -> Dict[str, Any]:
        """Load manifest.json data, returning empty dict if missing."""
        if not self.manifest_path.exists():
            return {}
        with open(self.manifest_path, "r", encoding="utf-8") as f:
            return json.load(f)

    @_serialized
    def save_manifest(self, data: Dict[str, Any]) -> None:
        """Atomically persist manifest.json."""
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write_json(self.manifest_path, data)

    def artifact_path(self, stage_idx: int) -> Path:
        """Return the canonical file path for a stage artifact."""
        filename = STAGE_ARTIFACTS.get(stage_idx)
        if not filename:
            raise ValueError(f"Unknown stage index: {stage_idx}")
        return self.run_dir / filename

    @staticmethod
    def _stage_key(stage_idx: int, stage_name: Optional[str]) -> tuple:
        name = stage_name or STAGE_NAMES.get(stage_idx, f"stage_{stage_idx:02d}")
        return name, f"stage_{stage_idx:02d}_{name}"

    def _file_ref(self, path: Union[str, Path]) -> Dict[str, Any]:
        """Return {path, sha256} for a file (sha256 is None if the file is absent)."""
        p = Path(path)
        try:
            shown = str(p.resolve().relative_to(self.run_dir)).replace("\\", "/")
        except ValueError:
            shown = str(p)
        return {"path": shown, "sha256": compute_sha256(p) if p.is_file() else None}

    def last_success_attempt(self, stage_idx: int) -> Optional[Dict[str, Any]]:
        """Return the most recent successful attempt of a stage, or None."""
        name, key = self._stage_key(stage_idx, None)
        stage = self.load_manifest().get("stages", {}).get(key, {})
        for att in reversed(stage.get("attempts", [])):
            if att.get("status") == "success":
                return att
        return None

    def changed_inputs(self, stage_idx: int) -> Optional[List[str]]:
        """Compare a stage's last successful attempt's input hashes with the files now on disk.

        Returns the run-relative paths whose current sha256 differs from the recorded one
        (empty list = up to date), or None if the stage has no successful attempt to compare.
        """
        att = self.last_success_attempt(stage_idx)
        if att is None:
            return None
        return [
            ref["path"] for ref in att.get("inputs", [])
            if self._file_ref(self.run_dir / ref["path"])["sha256"] != ref.get("sha256")
        ]

    def recorded_input_sha(self, stage_idx: int, filename: str) -> Optional[str]:
        """sha256 of `filename` as consumed by the last successful attempt of a stage."""
        att = self.last_success_attempt(stage_idx)
        for ref in (att or {}).get("inputs", []):
            if ref["path"] == filename:
                return ref.get("sha256")
        return None

    @_serialized
    def record_stage_start(
        self,
        stage_idx: int,
        stage_name: Optional[str] = None,
        meta: Optional[Dict[str, Any]] = None,
        inputs: Optional[List[Union[str, Path]]] = None,
    ) -> None:
        """Open a new attempt for a stage in manifest.json (appended to attempts[])."""
        m = self.load_manifest()
        name, key = self._stage_key(stage_idx, stage_name)
        started = datetime.now(timezone.utc).isoformat()

        prev = m.setdefault("stages", {}).get(key, {})
        attempts = list(prev.get("attempts", []))
        attempts.append({
            "started_at": started,
            "ended_at": None,
            "status": "in_progress",
            "inputs": [self._file_ref(p) for p in (inputs or [])],
            "outputs": [],
            "metrics": {},
        })
        m["stages"][key] = {
            "stage_index": stage_idx,
            "stage_name": name,
            "started_at": started,
            "status": "in_progress",
            "metadata": meta or {},
            "attempts": attempts,
        }
        self.save_manifest(m)

    @_serialized
    def record_stage_finish(
        self,
        stage_idx: int,
        stage_name: Optional[str] = None,
        status: str = "success",
        metrics: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        outputs: Optional[List[Union[str, Path]]] = None,
    ) -> None:
        """Close the open attempt of a stage and update the stage summary."""
        m = self.load_manifest()
        name, key = self._stage_key(stage_idx, stage_name)

        stage_data = m.setdefault("stages", {}).setdefault(key, {
            "stage_index": stage_idx, "stage_name": name, "metadata": {},
            "started_at": datetime.now(timezone.utc).isoformat(), "attempts": [],
        })
        attempts = stage_data.setdefault("attempts", [])
        if not attempts or attempts[-1].get("status") != "in_progress":
            attempts.append({
                "started_at": stage_data.get("started_at"), "ended_at": None,
                "status": "in_progress", "inputs": [], "outputs": [], "metrics": {},
            })
        attempt = attempts[-1]

        ended = datetime.now(timezone.utc)
        try:
            duration = round(
                (ended - datetime.fromisoformat(attempt["started_at"])).total_seconds(), 3
            )
        except (TypeError, ValueError, KeyError):
            duration = None

        attempt.update({
            "ended_at": ended.isoformat(),
            "status": status,
            "metrics": metrics or {},
        })
        if outputs:
            attempt["outputs"] = [self._file_ref(p) for p in outputs]
        if error:
            attempt["error"] = error
        else:
            attempt.pop("error", None)

        stage_data.update(
            {
                "status": status,
                "started_at": attempt["started_at"],
                "finished_at": ended.isoformat(),
                "duration_seconds": duration,
                "metrics": metrics or {},
            }
        )
        if error:
            stage_data["error"] = error
        else:
            stage_data.pop("error", None)

        if metrics:
            if "evidence_spans_count" in metrics:
                m.setdefault("summary", {})["evidence_spans_count"] = metrics["evidence_spans_count"]
                m["evidence_spans_count"] = metrics["evidence_spans_count"]
            if "sensitivity_breakdown" in metrics:
                m.setdefault("summary", {})["sensitivity_breakdown"] = metrics["sensitivity_breakdown"]
                m["sensitivity_breakdown"] = metrics["sensitivity_breakdown"]
            if "restricted_distribution" in metrics:
                m.setdefault("summary", {})["restricted_distribution"] = metrics["restricted_distribution"]
                m["restricted_distribution"] = metrics["restricted_distribution"]

        self.save_manifest(m)

    def _event(self, message: str) -> None:
        """Plain-language activity line in events.jsonl (see hg.decisions)."""
        line = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "message": message}
        with open(self.run_dir / "events.jsonl", "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

    @contextmanager
    def stage(
        self,
        stage_idx: int,
        stage_name: Optional[str] = None,
        meta: Optional[Dict[str, Any]] = None,
        inputs: Optional[List[Union[str, Path]]] = None,
    ) -> Iterator["StageHandle"]:
        """Run a stage inside a recorded attempt.

        Entry appends an in_progress attempt. A normal exit records ``handle.status``
        (default "success") with ``handle.metrics``/``handle.outputs``. Any exception
        records "failed" with the error message and is re-raised, so a stage is never
        left in_progress. Set ``handle.status = "violations"`` (and optionally
        ``handle.error``) to record a non-exception outcome.
        """
        handle = StageHandle()
        self.record_stage_start(stage_idx, stage_name, meta, inputs=inputs)
        try:
            yield handle
        except BaseException as exc:
            msg = str(exc) or type(exc).__name__
            if isinstance(exc, SystemExit):
                msg = f"exited with code {exc.code}"
            self.record_stage_finish(
                stage_idx, stage_name, status="failed", metrics=handle.metrics,
                error=msg, outputs=handle.outputs,
            )
            raise
        self.record_stage_finish(
            stage_idx, stage_name, status=handle.status, metrics=handle.metrics,
            error=handle.error, outputs=handle.outputs,
        )
        counts = ", ".join(f"{k} {v}" for k, v in handle.metrics.items() if isinstance(v, int) and v)
        self._event(f"Stage {stage_idx} {stage_name or ''}: {handle.status}" + (f" ({counts})" if counts else ""))

    @_serialized
    def close_open_stages(self, error: str) -> None:
        """Mark any stage still in_progress as failed (e.g. its process was killed)."""
        m = self.load_manifest()
        for st in m.get("stages", {}).values():
            if st.get("status") == "in_progress":
                self.record_stage_finish(
                    st["stage_index"], st.get("stage_name"), status="failed", error=error
                )
                m = self.load_manifest()

    @_serialized
    def record_provenance(
        self,
        mapping: Optional[Union[str, Path]] = None,
        shapes: Optional[Union[str, Path]] = None,
        gazetteers_dir: Optional[Union[str, Path]] = None,
    ) -> None:
        """Record SHA-256 hashes of the mapping, SHACL shapes and gazetteer files used by the run.

        Paths are stored relative to the repo root (file name only if outside it).
        """
        def ref(p: Union[str, Path]) -> Dict[str, Any]:
            return {"path": _repo_relative(p), "sha256": compute_sha256(p) if Path(p).is_file() else None}

        prov: Dict[str, Any] = {}
        if mapping:
            prov["mapping"] = ref(mapping)
        if shapes:
            prov["shapes"] = ref(shapes)
        if gazetteers_dir and Path(gazetteers_dir).is_dir():
            prov["gazetteers"] = [ref(f) for f in sorted(Path(gazetteers_dir).glob("*.csv"))]
        m = self.load_manifest()
        m.setdefault("provenance", {}).update(prov)
        self.save_manifest(m)

    @_serialized
    def record_extraction_provenance(self, fields: Dict[str, Any]) -> Dict[str, Any]:
        """Record Stage 1 (LLM extraction) provenance in the manifest and the hashed sidecar file.

        Absent optional fields are stored as None. Stage 2 hashes the sidecar as an input,
        so a changed record makes later stages stale.
        """
        record = {
            "model_id": None, "model_version": None, "agent": None, "harness": None,
            "skill_sha256": None, "prompt_sha256": None,
            "started_at": None, "finished_at": None,
        }
        record.update(fields)
        record["sampling"] = {
            "temperature": None, "top_p": None, "max_tokens": None, **(fields.get("sampling") or {})
        }
        record["tokens"] = {"input": None, "output": None, **(fields.get("tokens") or {})}
        atomic_write_json(self.run_dir / EXTRACTION_PROVENANCE_FILE, record)
        m = self.load_manifest()
        m.setdefault("provenance", {})["extraction"] = record
        self.save_manifest(m)
        return record

    @_serialized
    def record_mirror(self, snapshot: Union[str, Path], verification: str) -> None:
        """Record the mirror snapshot used (file name, SHA-256, verification status)."""
        m = self.load_manifest()
        m["mirror"] = {
            "path": Path(snapshot).name,
            "sha256": compute_sha256(snapshot),
            "verification": verification,
        }
        self.save_manifest(m)

    @_serialized
    def record_evidence_and_rights(
        self,
        items_or_summary: Union[List[Dict[str, Any]], Dict[str, Any]],
        stage_idx: int = 1,
    ) -> Dict[str, Any]:
        """Record evidence spans count and sensitivity breakdown into manifest.json.

        Flags runs with restricted-sacred or guthi-internal content for restricted distribution.
        """
        m = self.load_manifest()

        if isinstance(items_or_summary, list):
            items = items_or_summary
            spans_count = sum(1 for it in items if it.get("evidence_span"))
            breakdown = {
                "public": sum(1 for it in items if it.get("sensitivity", "public") == "public"),
                "restricted-sacred": sum(1 for it in items if it.get("sensitivity") == "restricted-sacred"),
                "guthi-internal": sum(1 for it in items if it.get("sensitivity") == "guthi-internal"),
            }
            has_restricted = (
                breakdown["restricted-sacred"] > 0 or breakdown["guthi-internal"] > 0
            )
        elif isinstance(items_or_summary, dict):
            spans_count = items_or_summary.get(
                "evidence_spans_count",
                items_or_summary.get("total_evidence_spans", 0),
            )
            breakdown = items_or_summary.get(
                "sensitivity_breakdown",
                {
                    "public": items_or_summary.get("public", 0),
                    "restricted-sacred": items_or_summary.get("restricted-sacred", 0),
                    "guthi-internal": items_or_summary.get("guthi-internal", 0),
                },
            )
            has_restricted = items_or_summary.get(
                "restricted_distribution",
                (breakdown.get("restricted-sacred", 0) > 0 or breakdown.get("guthi-internal", 0) > 0),
            )
        else:
            raise TypeError("items_or_summary must be a list of records or a summary dict")

        summary_data = {
            "evidence_spans_count": spans_count,
            "sensitivity_breakdown": breakdown,
            "restricted_distribution": has_restricted,
        }

        m.setdefault("summary", {}).update(summary_data)
        m["evidence_spans_count"] = spans_count
        m["sensitivity_breakdown"] = breakdown
        m["restricted_distribution"] = has_restricted

        stage_name = STAGE_NAMES.get(stage_idx, f"stage_{stage_idx:02d}")
        key = f"stage_{stage_idx:02d}_{stage_name}"
        if key in m.get("stages", {}):
            m["stages"][key].setdefault("metrics", {}).update(summary_data)

        self.save_manifest(m)
        return summary_data

    @_serialized
    def finalize(
        self, status: str = "completed", summary: Optional[Dict[str, Any]] = None
    ) -> None:
        """Mark the overall pipeline run as completed or failed."""
        m = self.load_manifest()
        m["status"] = status
        m["completed_at"] = datetime.now(timezone.utc).isoformat()
        if summary:
            m.setdefault("summary", {}).update(summary)
            for k in ("evidence_spans_count", "sensitivity_breakdown", "restricted_distribution"):
                if k in summary:
                    m[k] = summary[k]
        self.save_manifest(m)
