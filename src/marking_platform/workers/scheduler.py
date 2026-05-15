from marking_platform.workers.celery_app import celery_app, crontab
from marking_platform.workers.tasks import billing, cleanup, notifications  # noqa: F401

if crontab is not None:
    celery_app.conf.beat_schedule = {
        "process-expired-subscriptions": {
            "task": "marking_platform.workers.tasks.billing.process_expired_subscriptions",
            "schedule": crontab(minute="0"),
        },
        "send-expiry-warnings": {
            "task": "marking_platform.workers.tasks.billing.send_expiry_warnings",
            "schedule": crontab(hour="9", minute="0"),
        },
        "send-pending-email-notifications": {
            "task": "marking_platform.workers.tasks.notifications.send_pending_email_notifications",
            "schedule": crontab(minute="*/5"),
        },
        "cleanup-expired-refresh-tokens": {
            "task": "marking_platform.workers.tasks.cleanup.cleanup_expired_refresh_tokens",
            "schedule": crontab(hour="3", minute="0"),
        },
        "cleanup-expired-idempotency-keys": {
            "task": "marking_platform.workers.tasks.cleanup.cleanup_expired_idempotency_keys",
            "schedule": crontab(hour="4", minute="0"),
        },
        "cleanup-expired-activation-codes": {
            "task": "marking_platform.workers.tasks.cleanup.cleanup_expired_activation_codes",
            "schedule": crontab(hour="4", minute="30"),
        },
    }
