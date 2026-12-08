"""M4 异步作业基础：SQLite 持久化、协作式取消与线程池执行。"""

from __future__ import annotations

import builtins
import json
import os
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import wait as wait_for_futures
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

from pydantic import Field

from .errors import GeoBoundaryError, NotFoundError
from .models import GeoModel, utc_now
from .security import redact_secrets


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATUSES: Final[frozenset[JobStatus]] = frozenset(
    {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}
)

_ALLOWED_TRANSITIONS: Final[dict[JobStatus, frozenset[JobStatus]]] = {
    JobStatus.QUEUED: frozenset({JobStatus.RUNNING, JobStatus.FAILED, JobStatus.CANCELLED}),
    JobStatus.RUNNING: frozenset(
        {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}
    ),
    JobStatus.SUCCEEDED: frozenset(),
    JobStatus.FAILED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}

_SCHEMA: Final[str] = """
CREATE TABLE IF NOT EXISTS jobs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL,
    progress REAL NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    parameters TEXT NOT NULL,
    result TEXT,
    error TEXT,
    executor_pid INTEGER
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
"""

_UNSET: Final[object] = object()

ProgressCallback = Callable[[float, str], None]
CancelCheck = Callable[[], bool]
JobFunction = Callable[[dict[str, Any], ProgressCallback, CancelCheck], Any]


class JobError(GeoBoundaryError):
    """作业层结构化错误；code 区分状态冲突、进度非法、结果不可序列化等。"""

    def __init__(self, message: str, *, code: str = "job_error", **kwargs: Any) -> None:
        super().__init__(code=code, message=message, **kwargs)


class JobRecord(GeoModel):
    """持久化的作业记录；终态（succeeded/failed/cancelled）之后不可再变更。"""

    job_id: str
    status: JobStatus
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    message: str = ""
    created_at: datetime
    updated_at: datetime
    parameters: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    error: dict[str, Any] | None = None
    executor_pid: int | None = None


class JobResult(GeoModel):
    """作业结果快照，供调用方或 MCP 工具读取结果与结构化错误。"""

    job_id: str
    status: JobStatus
    progress: float = Field(ge=0.0, le=1.0)
    message: str = ""
    created_at: datetime
    updated_at: datetime
    result: Any = None
    error: dict[str, Any] | None = None

    @classmethod
    def from_record(cls, record: JobRecord) -> JobResult:
        return cls(
            job_id=record.job_id,
            status=record.status,
            progress=record.progress,
            message=record.message,
            created_at=record.created_at,
            updated_at=record.updated_at,
            result=record.result,
            error=record.error,
        )


def default_jobs_path() -> Path:
    """默认作业库位置：GEOBOUNDARY_HOME（或 ~/.geoboundary）下的 jobs.sqlite3。"""

    home = Path(os.environ.get("GEOBOUNDARY_HOME", "~/.geoboundary")).expanduser()
    return home / "jobs.sqlite3"


def _dump_json(value: Any, *, what: str) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise JobError(
            f"{what} is not JSON-serializable: {exc}",
            code=f"invalid_{what}",
            recoverable=True,
            suggestions=[
                f"Provide {what} using only JSON types: dict, list, str, int, float, bool, None."
            ],
        ) from exc


def _row_to_record(row: sqlite3.Row) -> JobRecord:
    return JobRecord(
        job_id=str(row["job_id"]),
        status=JobStatus(row["status"]),
        progress=float(row["progress"]),
        message=str(row["message"]),
        created_at=datetime.fromisoformat(str(row["created_at"])),
        updated_at=datetime.fromisoformat(str(row["updated_at"])),
        parameters=json.loads(row["parameters"]),
        result=json.loads(row["result"]) if row["result"] is not None else None,
        error=json.loads(row["error"]) if row["error"] is not None else None,
        executor_pid=(
            int(row["executor_pid"]) if row["executor_pid"] is not None else None
        ),
    )


def read_job(path: str | Path, job_id: str) -> JobRecord:
    """以只读连接读取作业，不创建数据库、不建表、不执行恢复。"""
    resolved = Path(path).expanduser()
    if not resolved.is_file():
        raise NotFoundError(f"job {job_id!r} does not exist")
    try:
        uri = resolved.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.OperationalError as exc:
        raise JobError(
            "job store cannot be opened read-only; retry after recovery",
            code="job_store_unreadable",
            recoverable=True,
        ) from exc
    conn.row_factory = sqlite3.Row
    try:
        try:
            row = conn.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc).casefold():
                raise NotFoundError(f"job {job_id!r} does not exist") from exc
            raise JobError(
                "job store cannot be read; retry after recovery",
                code="job_store_unreadable",
                recoverable=True,
            ) from exc
    finally:
        conn.close()
    if row is None:
        raise NotFoundError(f"job {job_id!r} does not exist")
    return _row_to_record(row)


def _pid_alive(pid: int) -> bool:
    """跨平台判断进程是否仍存活；不支持的平台按存活处理以避免误杀。"""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        process_query_limited_information = 0x1000
        still_active = 259
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return True
        kernel32 = windll.kernel32
        handle = kernel32.OpenProcess(
            process_query_limited_information, False, pid
        )
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return True
            return exit_code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _interrupted_error() -> dict[str, Any]:
    return {
        "code": "interrupted",
        "message": (
            "Job was still marked running when the store was recovered; "
            "the process likely stopped before the job finished."
        ),
        "recoverable": True,
        "suggestions": [
            "Re-submit the job with the same parameters; treat any partial output as incomplete."
        ],
    }


def _exception_to_error(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, GeoBoundaryError):
        payload = exc.to_dict()
        payload["message"] = redact_secrets(str(payload.get("message", "")))
        suggestions = payload.get("suggestions")
        if isinstance(suggestions, list):
            payload["suggestions"] = [
                redact_secrets(str(item)) for item in suggestions
            ]
        return payload
    return {
        "code": "job_failed",
        "message": redact_secrets(str(exc) or type(exc).__name__),
        "recoverable": False,
        "suggestions": ["Inspect the job parameters and retry if the failure is transient."],
        "exception_type": type(exc).__name__,
    }


class JobStore:
    """SQLite 作业存储：WAL、单连接加锁串行访问、重启后状态可恢复。"""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path).expanduser() if path is not None else default_jobs_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._closed = False
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        # 多进程首次同时打开时，切 WAL 会短暂拿不到排他锁；重试而不是直接失败。
        for attempt in range(20):
            try:
                self._conn.execute("PRAGMA journal_mode=WAL")
                break
            except sqlite3.OperationalError:
                if attempt == 19:
                    raise
                time.sleep(0.05)
        self._conn.executescript(_SCHEMA)
        columns = {
            str(row["name"])
            for row in self._conn.execute("PRAGMA table_info(jobs)").fetchall()
        }
        if "executor_pid" not in columns:
            self._conn.execute("ALTER TABLE jobs ADD COLUMN executor_pid INTEGER")
        self._conn.commit()

    def __enter__(self) -> JobStore:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._conn.close()
                self._closed = True

    def _ensure_open(self) -> None:
        if self._closed:
            raise JobError("job store is closed", code="store_closed")

    def create(
        self,
        parameters: dict[str, Any] | None = None,
        *,
        job_id: str | None = None,
    ) -> JobRecord:
        """创建 queued 作业；参数必须是 JSON 可序列化的数据。"""

        self._ensure_open()
        encoded = _dump_json(dict(parameters or {}), what="parameters")
        now = utc_now()
        record = JobRecord(
            job_id=job_id or uuid.uuid4().hex,
            status=JobStatus.QUEUED,
            progress=0.0,
            message="queued",
            created_at=now,
            updated_at=now,
            parameters=json.loads(encoded),
        )
        with self._lock, self._conn:
            try:
                self._conn.execute(
                    "INSERT INTO jobs (job_id, status, progress, message, created_at,"
                    " updated_at, parameters, result, error)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
                    (
                        record.job_id,
                        record.status.value,
                        record.progress,
                        record.message,
                        record.created_at.isoformat(),
                        record.updated_at.isoformat(),
                        encoded,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise JobError(
                    f"job id {record.job_id!r} already exists",
                    code="job_exists",
                    suggestions=["Choose a different job id or query the existing job."],
                ) from exc
        return record

    def get(self, job_id: str) -> JobRecord:
        self._ensure_open()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError(f"job {job_id!r} does not exist")
        return _row_to_record(row)

    def list(
        self,
        *,
        status: JobStatus | None = None,
        limit: int | None = None,
    ) -> builtins.list[JobRecord]:
        """按创建顺序倒序返回作业（最新在前），可按状态过滤与限制数量。"""

        self._ensure_open()
        if limit is not None and limit < 1:
            raise JobError(
                f"limit must be >= 1, got {limit}",
                code="invalid_limit",
                recoverable=True,
            )
        query = "SELECT * FROM jobs"
        params: builtins.list[Any] = []
        if status is not None:
            query += " WHERE status = ?"
            params.append(status.value)
        query += " ORDER BY seq DESC"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [_row_to_record(row) for row in rows]

    def update(
        self,
        job_id: str,
        *,
        status: JobStatus | None = None,
        progress: float | None = None,
        message: str | None = None,
        result: Any = _UNSET,
        error: Any = _UNSET,
    ) -> JobRecord:
        """部分更新作业；终态不可变，非法状态转移抛出 invalid_job_state。"""

        self._ensure_open()
        if progress is not None and not 0.0 <= progress <= 1.0:
            raise JobError(
                f"progress must be within [0.0, 1.0], got {progress!r}",
                code="invalid_progress",
                recoverable=True,
                suggestions=["Pass progress as a fraction between 0.0 and 1.0."],
            )
        encoded_result = _UNSET if result is _UNSET else _dump_json(result, what="result")
        encoded_error = _UNSET if error is _UNSET else _dump_json(error, what="error")
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            if row is None:
                raise NotFoundError(f"job {job_id!r} does not exist")
            current = _row_to_record(row)
            if current.status in TERMINAL_STATUSES:
                raise JobError(
                    f"job {job_id!r} already finished with status {current.status.value!r}",
                    code="invalid_job_state",
                    suggestions=["Query the job to inspect its persisted outcome."],
                )
            if (
                status is not None
                and status != current.status
                and status not in _ALLOWED_TRANSITIONS[current.status]
            ):
                raise JobError(
                    f"cannot move job {job_id!r} from {current.status.value!r}"
                    f" to {status.value!r}",
                    code="invalid_job_state",
                )
            new_status = status or current.status
            new_progress = current.progress if progress is None else progress
            new_message = current.message if message is None else message
            new_executor_pid = current.executor_pid
            if status is JobStatus.RUNNING and new_executor_pid is None:
                new_executor_pid = os.getpid()
            stored_result = row["result"] if encoded_result is _UNSET else encoded_result
            stored_error = row["error"] if encoded_error is _UNSET else encoded_error
            now = utc_now()
            cursor = self._conn.execute(
                "UPDATE jobs SET status = ?, progress = ?, message = ?, updated_at = ?,"
                " result = ?, error = ?, executor_pid = ?"
                " WHERE job_id = ? AND status NOT IN (?, ?, ?)",
                (
                    new_status.value,
                    new_progress,
                    new_message,
                    now.isoformat(),
                    stored_result,
                    stored_error,
                    new_executor_pid,
                    job_id,
                    JobStatus.SUCCEEDED.value,
                    JobStatus.FAILED.value,
                    JobStatus.CANCELLED.value,
                ),
            )
            if cursor.rowcount == 0:
                # 另一进程在 SELECT 与 UPDATE 之间写入了终态，不能覆盖。
                raise JobError(
                    f"job {job_id!r} already finished with status"
                    f" {current.status.value!r}",
                    code="invalid_job_state",
                    suggestions=["Query the job to inspect its persisted outcome."],
                )
        return JobRecord(
            job_id=current.job_id,
            status=new_status,
            progress=new_progress,
            message=new_message,
            created_at=current.created_at,
            updated_at=now,
            parameters=current.parameters,
            result=current.result if result is _UNSET else result,
            error=current.error if error is _UNSET else error,
            executor_pid=new_executor_pid,
        )

    def cancel(self, job_id: str, *, message: str = "cancelled") -> JobRecord:
        """持久化取消；已处于终态的作业保持原状态，不降级已成功的结果。"""

        self._ensure_open()
        current = self.get(job_id)
        if current.status in TERMINAL_STATUSES:
            return current
        try:
            return self.update(job_id, status=JobStatus.CANCELLED, message=message)
        except JobError as exc:
            if exc.code != "invalid_job_state":
                raise
            return self.get(job_id)

    def recover_interrupted(self) -> builtins.list[JobRecord]:
        """回收 owner 已死的 running 作业；其他进程仍存活的作业保持不变。"""

        self._ensure_open()
        with self._lock:
            rows = self._conn.execute(
                "SELECT job_id, executor_pid FROM jobs WHERE status = ? ORDER BY seq ASC",
                (JobStatus.RUNNING.value,),
            ).fetchall()
        recovered: builtins.list[JobRecord] = []
        for row in rows:
            job_id = str(row["job_id"])
            pid = row["executor_pid"]
            if pid is not None and _pid_alive(int(pid)):
                continue
            try:
                record = self.update(
                    job_id,
                    status=JobStatus.FAILED,
                    message="interrupted",
                    error=_interrupted_error(),
                )
            except JobError as exc:
                if exc.code != "invalid_job_state":
                    raise
                continue
            recovered.append(record)
        return recovered


class JobRunner:
    """线程池作业执行器；取消是协作式的，终态以 JobStore 持久值为准。"""

    def __init__(self, store: JobStore, *, max_workers: int = 4) -> None:
        if max_workers < 1:
            raise JobError(
                f"max_workers must be >= 1, got {max_workers}",
                code="invalid_workers",
                recoverable=True,
            )
        self.store = store
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="geoboundary-job"
        )
        self._lock = threading.Lock()
        self._futures: dict[str, Future[Any]] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._closed = False

    def __enter__(self) -> JobRunner:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.shutdown()

    def submit(
        self,
        fn: JobFunction,
        parameters: dict[str, Any] | None = None,
        *,
        job_id: str | None = None,
    ) -> JobRecord:
        """排队执行 fn(parameters, progress, is_cancelled)，返回 queued 记录。"""

        with self._lock:
            if self._closed:
                raise JobError("job runner is shut down", code="runner_closed")
        record = self.store.create(parameters, job_id=job_id)
        cancel_event = threading.Event()
        with self._lock:
            future = self._executor.submit(
                self._execute, record.job_id, fn, record.parameters, cancel_event
            )
            self._futures[record.job_id] = future
            self._cancel_events[record.job_id] = cancel_event
        future.add_done_callback(lambda _: self._forget(record.job_id))
        return record

    def wait(self, job_id: str, timeout: float | None = None) -> JobResult:
        """等待作业结束（超时则返回当前快照），返回持久化结果。"""

        with self._lock:
            future = self._futures.get(job_id)
        if future is not None:
            wait_for_futures([future], timeout=timeout)
        return JobResult.from_record(self.store.get(job_id))

    def cancel(self, job_id: str) -> JobRecord:
        """请求取消：置协作标志、尝试撤销排队任务，并立即持久化 cancelled。"""

        with self._lock:
            event = self._cancel_events.get(job_id)
            future = self._futures.get(job_id)
        if event is not None:
            event.set()
        if future is not None:
            future.cancel()
        return self.store.cancel(job_id)

    def shutdown(self, *, wait: bool = True) -> None:
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=wait)

    def _forget(self, job_id: str) -> None:
        with self._lock:
            self._futures.pop(job_id, None)
            self._cancel_events.pop(job_id, None)

    def _progress_callback(
        self, job_id: str, cancel_event: threading.Event
    ) -> ProgressCallback:
        def progress(fraction: float, message: str = "") -> None:
            if cancel_event.is_set():
                return
            try:
                self.store.update(job_id, progress=fraction, message=message or None)
            except JobError as exc:
                if exc.code == "invalid_job_state":
                    return
                raise

        return progress

    def _mark_cancelled(self, job_id: str) -> None:
        try:
            self.store.cancel(job_id)
        except NotFoundError:
            return

    def _mark_failed(self, job_id: str, error: dict[str, Any]) -> None:
        message = str(error.get("message") or "failed")
        try:
            self.store.update(job_id, status=JobStatus.FAILED, message=message, error=error)
        except JobError as exc:
            if exc.code != "invalid_job_state":
                raise

    def _execute(
        self,
        job_id: str,
        fn: JobFunction,
        parameters: dict[str, Any],
        cancel_event: threading.Event,
    ) -> None:
        if cancel_event.is_set():
            self._mark_cancelled(job_id)
            return
        try:
            self.store.update(job_id, status=JobStatus.RUNNING, message="running")
        except JobError as exc:
            if exc.code != "invalid_job_state":
                raise
            return
        progress = self._progress_callback(job_id, cancel_event)
        try:
            result = fn(parameters, progress, cancel_event.is_set)
        except Exception as exc:  # 作业内任何异常都必须落盘为结构化错误
            if cancel_event.is_set():
                self._mark_cancelled(job_id)
                return
            self._mark_failed(job_id, _exception_to_error(exc))
            return
        if cancel_event.is_set():
            self._mark_cancelled(job_id)
            return
        try:
            self.store.update(
                job_id,
                status=JobStatus.SUCCEEDED,
                progress=1.0,
                message="succeeded",
                result=result,
            )
        except JobError as exc:
            if exc.code == "invalid_job_state":
                return
            self._mark_failed(job_id, exc.to_dict())


__all__ = [
    "TERMINAL_STATUSES",
    "CancelCheck",
    "JobError",
    "JobFunction",
    "JobRecord",
    "JobResult",
    "JobRunner",
    "JobStatus",
    "JobStore",
    "ProgressCallback",
    "default_jobs_path",
    "read_job",
]
