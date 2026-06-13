# tests/test_retry_queue.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from retry_queue import RetryQueue, MAX_ATTEMPTS


def test_enqueue_transient_is_pending_attempt_1():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "boom", permanent=False)
    assert item.attempts == 1
    assert item.status == "pending"
    assert item.last_error == "boom"
    assert item.name == "a.replay"
    assert q.pending() == [item]


def test_enqueue_permanent_is_failed_immediately():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "corrupt", permanent=True)
    assert item.status == "failed"
    assert q.pending() == []


def test_record_success_removes_item():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "boom", permanent=False)
    q.record_result(item, ok=True)
    assert q.items() == []


def test_record_transient_failure_increments_until_cap():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "boom", permanent=False)  # attempt 1
    q.record_result(item, ok=False, error="boom2", permanent=False)  # attempt 2
    assert item.attempts == 2 and item.status == "pending"
    q.record_result(item, ok=False, error="boom3", permanent=False)  # attempt 3
    assert item.attempts == MAX_ATTEMPTS and item.status == "failed"
    assert item.last_error == "boom3"
    assert q.pending() == []


def test_record_permanent_failure_short_circuits():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "boom", permanent=False)
    q.record_result(item, ok=False, error="unauthorized", permanent=True)
    assert item.status == "failed"
    assert q.pending() == []


def test_reset_restarts_a_failed_item():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "corrupt", permanent=True)
    assert item.status == "failed"
    q.reset(item)
    assert item.attempts == 0
    assert item.status == "pending"
    assert q.pending() == [item]


def test_dismiss_removes_item():
    q = RetryQueue()
    item = q.enqueue(Path("/x/a.replay"), "boom", permanent=False)
    q.dismiss(item)
    assert q.items() == []


def test_items_have_stable_ids():
    q = RetryQueue()
    a = q.enqueue(Path("/x/a.replay"), "e", permanent=False)
    b = q.enqueue(Path("/x/b.replay"), "e", permanent=False)
    assert a.id != b.id
    assert q.get(a.id) is a
