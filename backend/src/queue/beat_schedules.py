"""Celery Beat periodic task schedule definitions.

health_check_scrapers: every 5 minutes
data_retention_purge: daily at 02:00

Schedules use Celery ``schedule`` / ``crontab`` objects so they can be stored by
``sqlalchemy-celery-beat`` (DatabaseScheduler) in PostgreSQL.
"""

from celery.schedules import crontab
from celery.schedules import schedule as interval_schedule

BEAT_SCHEDULE = {
    "health-check-scrapers": {
        "task": "src.queue.tasks.health_check_scrapers",
        "schedule": interval_schedule(run_every=300.0),
        "options": {"queue": "default"},
    },
    "data-retention-purge": {
        "task": "src.queue.tasks.data_retention_purge",
        "schedule": crontab(hour=2, minute=0),
        "options": {"queue": "default"},
    },
    # Sustained-queue-growth detector (#148). 60s cadence is responsive enough
    # to spot a real backup within ``SIEM_QUEUE_GROWTH_TICKS`` minutes.
    "monitor-queue-depth-growth": {
        "task": "src.queue.tasks.monitor_queue_depth_growth",
        "schedule": interval_schedule(run_every=60.0),
        "options": {"queue": "default"},
    },
    # TSA-cert expiry monitor (#68). Daily 03:00 UTC — late enough that
    # the data-retention purge (02:00) has settled, early enough that an
    # operator's morning is the first to see any near-expiry alert.
    "monitor-tsa-cert-expiry": {
        "task": "src.queue.restamp_tasks.monitor_tsa_cert_expiry",
        "schedule": crontab(hour=3, minute=0),
        "options": {"queue": "default"},
    },
    # Per-source telemetry sampling for the history dashboard (#189). 5-min
    # cadence matches ``health-check-scrapers`` so a viewer correlating the
    # two sees aligned grids; ~260k rows / 90d at 10 sources is comfortable.
    "sample-scraper-health": {
        "task": "src.queue.tasks.sample_scraper_health",
        "schedule": interval_schedule(run_every=300.0),
        "options": {"queue": "default"},
    },
    # Retention sweep for ``scraper_health_history`` (#189). 03:15 UTC —
    # off-peak slot that avoids 02:00 (data retention) and 03:00 (TSA cert
    # expiry monitor).
    "prune-scraper-health-history": {
        "task": "src.queue.tasks.prune_scraper_health_history",
        "schedule": crontab(hour=3, minute=15),
        "options": {"queue": "default"},
    },
    # Email-notification outbox drain (#215). 30s cadence — frequent
    # enough that a user submitting a search and switching tabs sees
    # the confirmation email within their attention span; not so
    # frequent that an empty outbox hammers the DB. The dispatcher
    # itself early-returns on an empty SELECT so the cost is one
    # cheap query when the outbox is idle.
    "dispatch-pending-emails": {
        "task": "src.queue.tasks.dispatch_pending_emails",
        "schedule": interval_schedule(run_every=30.0),
        "options": {"queue": "default"},
    },
    # Search lifecycle watchdog (#265). 60s cadence — responsive enough to
    # flip a stuck dispatched/running search within one minute of the
    # scraper_timeout_seconds (default 300s) expiring. Idempotent: already
    # partial/completed rows are skipped by handle_partial_completion.
    "scan-orchestration-timeouts": {
        "task": "src.orchestration.scan_timeouts",
        "schedule": interval_schedule(run_every=60.0),
        "options": {"queue": "default"},
    },
    # Parked-proxy recovery probe (#24). 5-min cadence — quick enough that
    # transient proxy outages don't park a proxy for hours; slow enough
    # that a genuinely-dead proxy isn't probed every minute. The probe
    # itself runs on the workers tier (it needs the ProxyPool + workers
    # network), so the task lives in workers.shared.scraper_task and
    # this entry just dispatches it.
    "recover-parked-proxies": {
        "task": "workers.shared.scraper_task.recover_parked_proxies",
        "schedule": interval_schedule(run_every=300.0),
        "options": {"queue": "scrapers"},
    },
}
