# retry_queue.py
"""In-memory state machine for failed replay uploads.

Pure: no tkinter, no timers, no network. The controller schedules retries on a
clock and re-runs the upload, feeding results back via record_result(). An
"attempt" is one upload_replay() call. The initial (failed) upload counts as
attempt 1; auto-retries run until attempt 3 fails (MAX_ATTEMPTS) or a permanent
error short-circuits to "failed". Manual reset() restarts the counter."""
from dataclasses import dataclass
from pathlib import Path

MAX_ATTEMPTS = 3


@dataclass
class QueueItem:
    id: int
    path: Path
    attempts: int
    last_error: str
    status: str  # "pending" (awaiting auto-retry) | "failed" (gave up)

    @property
    def name(self) -> str:
        return self.path.name


class RetryQueue:
    def __init__(self):
        self._items: list[QueueItem] = []
        self._next_id = 1

    def enqueue(self, path: Path, error: str, permanent: bool) -> QueueItem:
        """Add a freshly-failed upload. permanent -> straight to 'failed'."""
        item = QueueItem(
            id=self._next_id, path=path, attempts=1, last_error=error,
            status="failed" if permanent else "pending",
        )
        self._next_id += 1
        self._items.append(item)
        return item

    def record_result(self, item: QueueItem, *, ok: bool,
                      error: str = "", permanent: bool = False) -> None:
        """Apply the outcome of one retry attempt."""
        if ok:
            self._remove(item)
            return
        item.attempts += 1
        item.last_error = error
        if permanent or item.attempts >= MAX_ATTEMPTS:
            item.status = "failed"
        else:
            item.status = "pending"

    def reset(self, item: QueueItem) -> None:
        """Manual Retry: clear the counter and re-arm for auto-retry."""
        item.attempts = 0
        item.status = "pending"

    def dismiss(self, item: QueueItem) -> None:
        self._remove(item)

    def items(self) -> list[QueueItem]:
        return list(self._items)

    def pending(self) -> list[QueueItem]:
        return [i for i in self._items if i.status == "pending"]

    def get(self, item_id: int) -> QueueItem | None:
        return next((i for i in self._items if i.id == item_id), None)

    def _remove(self, item: QueueItem) -> None:
        self._items = [i for i in self._items if i.id != item.id]
