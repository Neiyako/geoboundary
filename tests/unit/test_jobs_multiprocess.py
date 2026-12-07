"""多进程作业库：SQLite WAL 下并发写入与重启恢复。"""

from __future__ import annotations

import multiprocessing
from pathlib import Path

from geoboundary.jobs import JobStatus, JobStore


def _create_jobs(path: str, prefix: str, count: int) -> None:
    store = JobStore(path)
    try:
        for index in range(count):
            store.create({"prefix": prefix, "index": index})
    finally:
        store.close()


def test_two_processes_create_jobs_concurrently(tmp_path):
    path = tmp_path / "jobs.sqlite3"
    context = multiprocessing.get_context("spawn")
    processes = [
        context.Process(target=_create_jobs, args=(str(path), prefix, 20))
        for prefix in ("a", "b")
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=30)
    assert [process.exitcode for process in processes] == [0, 0]

    store = JobStore(path)
    try:
        records = store.list()
        assert len(records) == 40
        prefixes = {record.parameters["prefix"] for record in records}
        assert prefixes == {"a", "b"}
        assert all(record.status is JobStatus.QUEUED for record in records)
    finally:
        store.close()


def test_reopen_recovers_running_job(tmp_path, monkeypatch):
    path = tmp_path / "jobs.sqlite3"
    first = JobStore(path)
    record = first.create({"task": "interrupted"})
    first.update(record.job_id, status=JobStatus.RUNNING, progress=0.4)
    first.close()

    monkeypatch.setattr("geoboundary.jobs._pid_alive", lambda pid: False)
    second = JobStore(path)
    try:
        recovered = second.recover_interrupted()
        assert [item.job_id for item in recovered] == [record.job_id]
        stored = second.get(record.job_id)
        assert stored.status is JobStatus.FAILED
        assert stored.error and stored.error["code"] == "interrupted"
    finally:
        second.close()


def test_jobs_path_is_absolute_under_tmp(tmp_path):
    path = tmp_path / "nested" / "jobs.sqlite3"
    store = JobStore(path)
    try:
        record = store.create()
        assert store.get(record.job_id).job_id == record.job_id
    finally:
        store.close()
    assert Path(path).is_file()
