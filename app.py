from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from slack_bolt.adapter.socket_mode import SocketModeHandler

from dependencies import get_digest_handler, get_history_service, get_settings, get_slack_service
from handlers.times_command import create_bolt_app
from jobs.daily_digest_job import run_daily_digest, run_offday_digest
from jobs.weekly_digest_job import run_weekly_digest
from routes.events import router as events_router
from routes.health import router as health_router
from services.digest_schedule import cron_time
from settings import split_ids

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    if not settings.slack_signing_secret.strip():
        raise RuntimeError("SLACK_SIGNING_SECRET が空です。Slack からの要求か確かめられないため起動しません")
    app = FastAPI(title=settings.app_name, docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(health_router)
    app.include_router(events_router)

    scheduler = BackgroundScheduler(timezone="Asia/Tokyo")
    socket_handler: SocketModeHandler | None = None

    @app.on_event("startup")
    def startup() -> None:
        nonlocal socket_handler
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

        if settings.slack_app_token.strip():
            try:
                bolt = create_bolt_app(settings.slack_bot_token)
                socket_handler = SocketModeHandler(bolt, settings.slack_app_token)
                socket_handler.connect()
            except Exception as error:
                logger.error("/times に接続できませんでした（%s）。定時の投稿は続けます", type(error).__name__)
                if socket_handler:
                    socket_handler.close()
                    socket_handler = None

    @app.on_event("shutdown")
    def shutdown() -> None:
        if socket_handler:
            socket_handler.close()
        if scheduler.running:
            scheduler.shutdown(wait=False)

    return app


app = create_app()
