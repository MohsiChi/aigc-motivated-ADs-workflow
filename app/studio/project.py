"""Content-addressed objects and a single writer. Only the receipt chain from HEAD is committed."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from pydantic import ValidationError

from .models import Asset, Head, MoveRequest, Revision, StudioError, digest, require


def local(root: Path, name: str) -> Path:
    """Project-internal paths have portable spelling. Reject links even to another in-tree file."""
    value = str(name).replace("\\", "/")
    parts = value.split("/")
    if (PureWindowsPath(value).drive or any(c in value for c in (":", "\0", "\n", "\r"))
            or any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in parts)
            or any(re.fullmatch(r"(?i)(?:con|prn|aux|nul|conin\$|conout\$|com[1-9]|lpt[1-9])(?:\..*)?", part)
                   for part in parts)):
        raise StudioError("UNSAFE_PATH", "仅允许工程内的普通相对路径", exit_code=2, path=value)
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise StudioError("UNSAFE_PATH", "工程路径含链接", exit_code=2, path=value)
    if not path.resolve().is_relative_to(root):
        raise StudioError("UNSAFE_PATH", "路径越出工程", exit_code=2, path=value)
    return path


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while data := stream.read(1024 * 1024):
            h.update(data)
    return h.hexdigest()


def write_json(path: Path, data: dict):
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(data, out, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def read_json(path: Path, *, request=False, external=False) -> dict:
    try:
        if request and path.stat().st_size > 65536:
            raise ValueError("request too large")
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
        if not isinstance(data, dict):
            raise ValueError("expected JSON object")
    except (OSError, ValueError, RecursionError) as exc:
        raise StudioError("INVALID_REQUEST" if request else "INTEGRITY_ERROR", "无法读取 JSON 对象",
                          exit_code=2 if request else 4, file=str(path), reason=str(exc)) from exc
    if not request and not external and (type(data.get("schema_version")) is not int or data["schema_version"] != 1):
        raise StudioError("UNSUPPORTED_SCHEMA", "工程格式版本不受支持", exit_code=2, file=str(path))
    return data


def validated(model, path):
    try:
        return model.model_validate(read_json(path))
    except ValidationError as exc:
        raise StudioError("INTEGRITY_ERROR", "工程记录不符合契约", exit_code=4,
                          file=str(path), reason=str(exc)[:500]) from exc


def check_file(root, name, expected, size=None):
    path = local(root, name)
    require(path.is_file(), "所需文件不存在", file=name)
    if size is not None:
        require(path.stat().st_size == size, "文件大小不符", file=name, expected_bytes=size,
                actual_bytes=path.stat().st_size)
    actual = sha(path)
    require(actual == expected, "文件摘要不符", file=name, expected=expected, actual=actual)
    return path


@dataclass(frozen=True)
class Snapshot:
    record: Revision
    receipt: dict
    receipt_sha256: str
    plan: dict | None
    directory: Path


class Repository:
    def __init__(self, root):
        self.root = Path(root).resolve()

    def path(self, name):
        return local(self.root, name)

    def request(self, name):
        return MoveRequest.parse(read_json(self.path(name), request=True))

    def put(self, source: Path, kind: str, origin: str) -> Asset:
        asset = Asset(kind=kind, source=origin, sha256=sha(source), bytes=source.stat().st_size,
                      use="check" if kind == "reference" else "render")
        dest = self.path(asset.path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            check_file(self.root, asset.path, asset.sha256, asset.bytes)
            source.unlink()
        else:
            source.rename(dest)
        return asset

    @contextlib.contextmanager
    def writer(self, *, initialize=False):
        if initialize:
            self.root.mkdir(parents=True, exist_ok=True)
            if any(self.root.iterdir()):
                raise StudioError("NOT_EMPTY", "演示工程需要空目录，请另选目录")
        elif not self.path("HEAD").is_file():
            raise StudioError("NOT_INITIALIZED", "没有已提交的 HEAD", exit_code=2)
        lock = self.path(".studio.lock")
        try:
            handle = lock.open("x+b" if initialize else "r+b")
        except FileExistsError as exc:
            raise StudioError("NOT_EMPTY", "演示工程已存在") from exc
        # Kernel locks are released automatically on process exit, including a hard crash.
        with handle:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise StudioError("WRITER_BUSY", "另一个进程正在修改工程", retryable=True) from exc
            yield

    def head(self):
        return validated(Head, self.path("HEAD"))

    def chain(self) -> dict[str, tuple[dict, str]]:
        head = self.head()
        revision, expected = head.revision, head.receipt_sha256
        chain = {}
        while revision is not None:
            require(isinstance(revision, str) and re.fullmatch(r"r[0-9]{4,10}", revision)
                    and revision not in chain, "版本链无效", revision=revision)
            name = f"revisions/{revision}/receipt.json"
            receipt = read_json(check_file(self.root, name, expected))
            require(receipt.get("revision") == revision and "parent" in receipt
                    and "parent_receipt" in receipt and isinstance(receipt.get("files"), dict),
                    "版本收据无效", file=name)
            chain[revision] = receipt, expected
            revision, expected = receipt["parent"], receipt["parent_receipt"]
        require(expected is None, "根版本收据错误")
        return chain

    def load(self, revision, chain) -> Snapshot:
        if revision not in chain:
            raise StudioError("UNCOMMITTED_REVISION", "版本不在 HEAD 的已提交链上", revision=revision)
        receipt, receipt_hash = chain[revision]
        prefix = f"revisions/{revision}"
        directory = self.path(prefix)
        files = receipt["files"]
        required = {"project.json", "final.mp4", "verification.json", "frames.json"}
        if receipt.get("format") == "timeline/2":
            required.add("review/index.html")
        if receipt["parent"] is not None:
            required.update({"plan.json", "review/index.html"})
        require(required <= files.keys(), "收据缺少交付项", file=f"{prefix}/receipt.json",
                missing=sorted(required - files.keys()))
        for name, expected in files.items():
            check_file(self.root, f"{prefix}/{name}", expected)
        if receipt.get("format") == "timeline/2":
            from .timeline.schema import SequenceRevision

            record = validated(SequenceRevision, directory / "project.json")
        else:
            require("format" not in receipt, "不支持此工程格式", code="UNSUPPORTED_SCHEMA")
            record = validated(Revision, directory / "project.json")
        require(record.revision == revision and record.parent == receipt["parent"]
                and record.creative.project_id == receipt.get("project_id"),
                "收据与工程身份不一致", file=f"{prefix}/project.json")
        for asset in record.assets():
            check_file(self.root, asset.path, asset.sha256, asset.bytes)
        plan = read_json(directory / "plan.json") if record.parent else None
        if plan:
            require(receipt.get("plan_id") == plan.get("plan_id") ==
                    digest({k: v for k, v in plan.items() if k != "plan_id"}),
                    "计划摘要不一致", file=f"{prefix}/plan.json")
        return Snapshot(record, receipt, receipt_hash, plan, directory)

    def pending(self, chain):
        revisions = self.path("revisions")
        orphans = [p.name for p in revisions.iterdir()
                   if re.fullmatch(r"r[0-9]{4,10}", p.name) and p.name not in chain]
        runs = self.path("runs")
        committed = {r["run_id"] for r, _ in chain.values()}
        interrupted = [p.name for p in runs.iterdir() if p.name not in committed
                       and re.fullmatch("[a-f0-9]{32}", p.name)
                       and not self.path(f"runs/{p.name}/failure.json").exists()]
        return {"orphan_revisions": sorted(orphans), "interrupted_runs": sorted(interrupted)}

    @contextlib.contextmanager
    def build(self):
        run = self.path(f"runs/{uuid.uuid4().hex}")
        stage = run / "candidate"
        stage.mkdir(parents=True)
        try:
            yield stage
        except BaseException as exc:
            failure = exc.as_dict() if isinstance(exc, StudioError) else dict(
                schema_version=1, code=type(exc).__name__, message=str(exc))
            with contextlib.suppress(OSError):
                write_json(run / "failure.json", failure)
            if isinstance(exc, StudioError):
                exc.details["run"] = f"runs/{run.name}"
            raise

    def publish(self, stage: Path, receipt: dict):
        """Directory first, HEAD last. A crash in between leaves an unreachable candidate."""
        revision = receipt["revision"]
        parent = receipt["parent"]
        run = stage.parent
        if parent:
            head = self.head()
            require((parent, receipt["parent_receipt"]) == (head.revision, head.receipt_sha256),
                    "构建期间基线已变", code="BASE_CHANGED")
        files = {p.relative_to(stage).as_posix(): sha(p) for p in sorted(stage.rglob("*")) if p.is_file()}
        write_json(stage / "receipt.json", {**receipt, "files": files})
        new_head = Head(schema_version=1, revision=revision, receipt_sha256=sha(stage / "receipt.json"))
        write_json(run / "HEAD.next", new_head.model_dump())
        dest = self.path(f"revisions/{revision}")
        dest.parent.mkdir(exist_ok=True)
        if dest.exists():
            # Only quarantine a previously staged revision with a receipt for this parent.
            old = read_json(self.path(f"revisions/{revision}/receipt.json"))
            require(parent and old.get("parent_receipt") == receipt["parent_receipt"]
                    and old.get("revision") == revision, "存在未知的同名版本，请检查", revision=revision)
            dest.rename(run / "uncommitted")
        stage.rename(dest)
        # Read the sealed revision back through the same interface a fresh process will use.
        sealed = read_json(dest / "receipt.json")
        self.load(revision, {revision: (sealed, new_head.receipt_sha256)})
        require(sha(dest / "receipt.json") == new_head.receipt_sha256, "待发布收据发生变化",
                file=f"revisions/{revision}/receipt.json")
        if parent:
            require(self.head() == head, "提交前基线已变", code="BASE_CHANGED")
        self._replace_head(run / "HEAD.next")

    def _replace_head(self, source):
        os.replace(source, self.path("HEAD"))
