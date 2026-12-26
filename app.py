from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI

from dependencies import get_digest_handler, get_history_service, get_settings, get_slack_service
from jobs.daily_digest_job import run_daily_digest, run_offday_digest
from jobs.weekly_digest_job import run_weekly_digest
from routes.commands import router as commands_router
from routes.events import router as events_router
from routes.health import router as health_router
from services.digest_schedule import cron_time
from settings import split_ids


def create_app() -> FastAPI:
    settings = get_settings()
    if not settings.slack_signing_secret.strip():
        raise RuntimeError("SLACK_SIGNING_SECRET が空です。Slack からの要求か確かめられないため起動しません")
    app = FastAPI(title=settings.app_name, docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(health_router)
    app.include_router(events_router)
    app.include_router(commands_router)

    scheduler = BackgroundScheduler(timezone="Asia/Tokyo")

    @app.on_event("startup")
    def startup() -> None:
        history_service = get_history_service()
        if settings.source_channel:
            history_service.sync_history(channel=settings.source_channel)

        common = {
            "digest_handler": get_digest_handler(),
            "history_service": history_service,
            "slack_service": get_slack_service(),
            "source_channel": settings.source_channel,
            "post_channels": split_ids(settings.post_target_channel),
        }
        for job_id, job, cron, extra in (
            ("offday-digest", run_offday_digest, settings.offday_digest_cron, {}),
            ("daily-digest", run_daily_digest, settings.daily_digest_cron, {}),
            ("weekly-digest", run_weekly_digest, settings.weekly_digest_cron, {"canvas_id": settings.weekly_summary_canvas_id}),
        ):
            clock = cron_time(cron)
            scheduler.add_job(
                job,
                "cron",
                day_of_week="mon-fri",
                hour=clock.hour,
                minute=clock.minute,
                kwargs=common | extra,
                id=job_id,
                replace_existing=True,
            )
        if not scheduler.running:
            scheduler.start()

    @app.on_event("shutdown")
    def shutdown() -> None:
        if scheduler.running:
            scheduler.shutdown(wait=False)

    return app


app = create_app()
