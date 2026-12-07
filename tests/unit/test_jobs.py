from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

import pytest

from geoboundary.errors import NotFoundError, SourceError
from geoboundary.jobs import (
    JobError,
    JobResult,
    JobRunner,
    JobStatus,
    JobStore,
)


def test_store_default_path_honours_geoboundary_home(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOBOUNDARY_HOME", str(tmp_path))
    store = JobStore()
    try:
        assert store.path == tmp_path / "jobs.sqlite3"
        assert store.path.exists()
    finally:
        store.close()


def test_store_persists_records_across_reopen(tmp_path: Path):
    path = tmp_path / "jobs.sqlite3"
    store = JobStore(path)
    record = store.create({"region": "Alpha", "level": 1}, job_id="job-1")
    assert record.status is JobStatus.QUEUED
    assert record.progress == 0.0
    running = store.update(
        "job-1", status=JobStatus.RUNNING, progress=0.4, message="working"
    )
    assert running.status is JobStatus.RUNNING
    assert running.progress == pytest.approx(0.4)
    assert running.message == "working"
    store.close()

    reopened = JobStore(path)
    try:
        loaded = reopened.get("job-1")
        assert loaded == running
        assert loaded.parameters == {"region": "Alpha", "level": 1}
        assert loaded.created_at == record.created_at
        assert loaded.result is None
        assert loaded.error is None
    finally:
        reopened.close()

    conn = sqlite3.connect(path)
    try:
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        conn.close()
    assert journal_mode == "wal"


def test_store_list_orders_newest_first_and_filters(tmp_path: Path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    try:
        first = store.create({"n": 1})
        second = store.create({"n": 2})
        third = store.create({"n": 3})
        assert [job.job_id for job in store.list()] == [
            third.job_id,
            second.job_id,
            first.job_id,
        ]
        store.update(first.job_id, status=JobStatus.RUNNING)
        assert [job.job_id for job in store.list(status=JobStatus.RUNNING)] == [first.job_id]
        assert [job.job_id for job in store.list(limit=2)] == [third.job_id, second.job_id]
        with pytest.raises(JobError) as excinfo:
            store.list(limit=0)
        assert excinfo.value.code == "invalid_limit"
    finally:
        store.close()


def test_store_cancel_is_terminal_and_immutable(tmp_path: Path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    try:
        store.create(job_id="job-1")
        cancelled = store.cancel("job-1", message="stop requested")
        assert cancelled.status is JobStatus.CANCELLED
        assert cancelled.message == "stop requested"
        assert store.cancel("job-1").status is JobStatus.CANCELLED
        with pytest.raises(JobError) as excinfo:
            store.update("job-1", progress=0.5)
        assert excinfo.value.code == "invalid_job_state"
        with pytest.raises(NotFoundError):
            store.get("missing")
    finally:
        store.close()


def test_store_is_thread_safe_for_concurrent_creates(tmp_path: Path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    barrier = threading.Barrier(8)
    ids: list[str] = []
    ids_lock = threading.Lock()

    def create(index: int) -> None:
        barrier.wait()
        job = store.create({"index": index})
        with ids_lock:
            ids.append(job.job_id)

    threads = [threading.Thread(target=create, args=(index,)) for index in range(8)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert len(store.list()) == 8
        assert len(set(ids)) == 8
    finally:
        store.close()


def test_runner_success_persists_json_result(tmp_path: Path):
    path = tmp_path / "jobs.sqlite3"
    store = JobStore(path)
    runner = JobRunner(store, max_workers=1)
    observed: list[tuple[float, str]] = []

    def work(parameters, progress, is_cancelled):
        assert is_cancelled() is False
        progress(0.5, "halfway")
        observed.append((0.5, "halfway"))
        return {"doubled": parameters["value"] * 2}

    try:
        record = runner.submit(work, {"value": 21})
        outcome = runner.wait(record.job_id, timeout=5)
        assert isinstance(outcome, JobResult)
        assert outcome.status is JobStatus.SUCCEEDED
        assert outcome.progress == 1.0
        assert outcome.message == "succeeded"
        assert outcome.result == {"doubled": 42}
        assert outcome.error is None
        assert observed == [(0.5, "halfway")]
    finally:
        runner.shutdown()
        store.close()

    reopened = JobStore(path)
    try:
        persisted = reopened.get(record.job_id)
        assert persisted.status is JobStatus.SUCCEEDED
        assert persisted.result == {"doubled": 42}
        assert persisted.parameters == {"value": 21}
        assert persisted.error is None
    finally:
        reopened.close()


def test_runner_failure_records_structured_error(tmp_path: Path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    runner = JobRunner(store, max_workers=1)

    def work(parameters, progress, is_cancelled):
        raise SourceError(
            "source exploded",
            code="source_error",
            recoverable=True,
            suggestions=["retry later"],
        )

    try:
        outcome = runner.wait(runner.submit(work).job_id, timeout=5)
        assert outcome.status is JobStatus.FAILED
        assert outcome.progress == 0.0
        assert outcome.result is None
        assert outcome.error is not None
        assert outcome.error["code"] == "source_error"
        assert outcome.error["message"] == "source exploded"
        assert outcome.error["recoverable"] is True
        assert outcome.error["suggestions"] == ["retry later"]
    finally:
        runner.shutdown()
        store.close()


def test_runner_wraps_unexpected_exception(tmp_path: Path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    runner = JobRunner(store, max_workers=1)

    def work(parameters, progress, is_cancelled):
        raise RuntimeError("boom")

    try:
        outcome = runner.wait(runner.submit(work).job_id, timeout=5)
        assert outcome.status is JobStatus.FAILED
        assert outcome.result is None
        assert outcome.error is not None
        assert outcome.error["code"] == "job_failed"
        assert "boom" in outcome.error["message"]
        assert outcome.error["exception_type"] == "RuntimeError"
    finally:
        runner.shutdown()
        store.close()


def test_runner_rejects_invalid_progress_without_claiming_success(tmp_path: Path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    runner = JobRunner(store, max_workers=1)

    def work(parameters, progress, is_cancelled):
        progress(1.5, "too far")
        return {"never": True}

    try:
        outcome = runner.wait(runner.submit(work).job_id, timeout=5)
        assert outcome.status is JobStatus.FAILED
        assert outcome.result is None
        assert outcome.error is not None
        assert outcome.error["code"] == "invalid_progress"
    finally:
        runner.shutdown()
        store.close()


def test_runner_rejects_non_serializable_result(tmp_path: Path):
    store = JobStore(tmp_path / "jobs.sqlite3")
    runner = JobRunner(store, max_workers=1)

    def work(parameters, progress, is_cancelled):
        return {"bad": object()}

    try:
        outcome = runner.wait(runner.submit(work).job_id, timeout=5)
        assert outcome.status is JobStatus.FAILED
        assert outcome.result is None
        assert outcome.error is not None
        assert outcome.error["code"] == "invalid_result"
    finally:
        runner.shutdown()
        store.close()


def test_runner_cancellation_is_cooperative_and_not_success(tmp_path: Path):
    path = tmp_path / "jobs.sqlite3"
    store = JobStore(path)
    runner = JobRunner(store, max_workers=1)
    started = threading.Event()

    def work(parameters, progress, is_cancelled):
        started.set()
        while not is_cancelled():
            time.sleep(0.01)
        return {"finished_after_cancel": True}

    try:
        record = runner.submit(work)
        assert started.wait(5), "worker did not start"
        runner.cancel(record.job_id)
        outcome = runner.wait(record.job_id, timeout=5)
        assert outcome.status is JobStatus.CANCELLED
        assert outcome.result is None
        assert outcome.error is None
    finally:
        runner.shutdown()
        store.close()

    reopened = JobStore(path)
    try:
        persisted = reopened.get(record.job_id)
        assert persisted.status is JobStatus.CANCELLED
        assert persisted.result is None
    finally:
        reopened.close()


def test_recover_interrupted_marks_running_jobs_failed(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("geoboundary.jobs._pid_alive", lambda pid: False)
    path = tmp_path / "jobs.sqlite3"
    store = JobStore(path)
    store.create(job_id="running")
    store.update("running", status=JobStatus.RUNNING, progress=0.5)
    store.create(job_id="queued")
    store.close()

    reopened = JobStore(path)
    try:
        recovered = reopened.recover_interrupted()
        assert [record.job_id for record in recovered] == ["running"]
        record = reopened.get("running")
        assert record.status is JobStatus.FAILED
        assert record.progress == pytest.approx(0.5)
        assert record.message == "interrupted"
        assert record.error is not None
        assert record.error["code"] == "interrupted"
        assert record.error["recoverable"] is True
        assert record.error["suggestions"]
        assert reopened.get("queued").status is JobStatus.QUEUED
        assert reopened.recover_interrupted() == []
    finally:
        reopened.close()


def test_recover_interrupted_skips_jobs_with_live_owner(tmp_path: Path, monkeypatch):
    path = tmp_path / "jobs.sqlite3"
    store = JobStore(path)
    store.create(job_id="live")
    store.update("live", status=JobStatus.RUNNING, progress=0.2)
    store.close()

    monkeypatch.setattr("geoboundary.jobs._pid_alive", lambda pid: True)
    reopened = JobStore(path)
    try:
        assert reopened.recover_interrupted() == []
        assert reopened.get("live").status is JobStatus.RUNNING
    finally:
        reopened.close()


def test_update_cannot_overwrite_terminal_row(tmp_path: Path, monkeypatch):
    import geoboundary.jobs as jobs_module

    path = tmp_path / "jobs.sqlite3"
    store = JobStore(path)
    try:
        store.create(job_id="done")
        store.update("done", status=JobStatus.CANCELLED)
        original = jobs_module._row_to_record

        def stale(row):
            return original(row).model_copy(update={"status": JobStatus.RUNNING})

        monkeypatch.setattr(jobs_module, "_row_to_record", stale)
        with pytest.raises(JobError) as excinfo:
            store.update("done", progress=0.5)
        assert excinfo.value.code == "invalid_job_state"
    finally:
        monkeypatch.undo()
        store.close()

    reopened = JobStore(path)
    try:
        assert reopened.get("done").status is JobStatus.CANCELLED
    finally:
        reopened.close()
