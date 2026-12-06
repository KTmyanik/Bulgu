import sys
import time

import pytest

from bulgu.extract import base
from bulgu.extract.base import Limits
from bulgu.workers import Task, WorkerPool

import _slow_workers

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="işlemci süresi Windows'ta ölçülür")


def _run(pool, seconds, deadline=20):
    pool.submit(Task(1, str(seconds), None))
    end = time.monotonic() + deadline
    while time.monotonic() < end:
        res = pool.poll(0.1)
        if res:
            return res[0]
    raise AssertionError("sonuç gelmedi")


def test_waiting_without_cpu_is_not_a_timeout():
    pool = WorkerPool(1, Limits(), timeout_s=1, hang_s=10, target=_slow_workers.sleeper)
    try:
        res = _run(pool, 2.5)
        assert res.reason is None and res.text == "tamam"
    finally:
        pool.close()


def test_cpu_time_limit_kills_busy_worker():
    pool = WorkerPool(1, Limits(), timeout_s=1, hang_s=10, target=_slow_workers.spinner)
    try:
        res = _run(pool, 8)
        assert res.reason == base.TIMEOUT and res.detail == "işlemci süresi"
    finally:
        pool.close()


def test_hang_limit_kills_worker_that_never_answers():
    pool = WorkerPool(1, Limits(), timeout_s=1, hang_s=2, target=_slow_workers.sleeper)
    try:
        res = _run(pool, 30)
        assert res.reason == base.TIMEOUT and res.detail == "yanıt vermedi"
    finally:
        pool.close()
