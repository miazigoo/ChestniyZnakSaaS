from typing import Any, Callable, TypeVar

from marking_platform.config import get_settings

TaskFunc = TypeVar("TaskFunc", bound=Callable[..., Any])


class LocalTask:
    def __init__(self, func: TaskFunc) -> None:
        self.func = func
        self.delay = func
        self.apply_async = func

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self.func(*args, **kwargs)


class LocalCelery:
    def task(self, *_: Any, **__: Any) -> Callable[[TaskFunc], LocalTask]:
        def decorator(func: TaskFunc) -> LocalTask:
            return LocalTask(func)

        return decorator


try:
    from celery import Celery
    from celery.schedules import crontab
except ImportError:
    celery_app: Any = LocalCelery()
    crontab = None
else:
    settings = get_settings()
    celery_app = Celery(
        "marking_platform",
        broker=settings.redis_url,
        backend=settings.redis_url,
    )
    celery_app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
    )
