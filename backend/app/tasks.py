"""Queue work for the Celery worker.

Routers never call outside services themselves (spec, architecture): they queue a task
by name. Tests replace `get_queue` with one that runs tasks inline.
"""

from typing import Protocol


class Queue(Protocol):
    def enqueue(self, task: str, *args: str) -> None: ...


class CeleryQueue:
    def enqueue(self, task: str, *args: str) -> None:
        from app.worker import celery_app

        celery_app.send_task(task, args=list(args))


def get_queue() -> Queue:
    return CeleryQueue()
