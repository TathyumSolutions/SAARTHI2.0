"""
Flask CLI commands.

    flask --app run.py run-due-jobs           # run what's due, then exit (cron, every minute)
    flask --app run.py run-due-jobs --loop    # stay running, wake at the top of every minute

Runs every alert and subscription whose next run time has passed, outside
the gunicorn web workers so a job can't fire once per worker. Overlapping
invocations are safe: each job is claimed before it runs. See
docs/ALERTS_AND_SUBSCRIPTIONS.md for setting it up.
"""
import time
from datetime import datetime

import click
from flask.cli import with_appcontext


def _run_once(limit):
    from app import db
    from app.services.scheduled_job_runner import run_due_jobs

    try:
        runs = run_due_jobs(limit=limit)
        lines = [f"job {run.job_id}: {run.status}" + (f" - {run.error}" if run.error else "") for run in runs]
    except Exception as e:
        # A database blip must not kill the --loop worker; the next minute retries.
        db.session.rollback()
        lines = []
        click.echo(f"{datetime.utcnow():%Y-%m-%d %H:%M:%S} UTC: run-due-jobs failed: {e}", err=True)
    finally:
        db.session.remove()
    for line in lines:
        click.echo(f"{datetime.utcnow():%Y-%m-%d %H:%M:%S} UTC: {line}")


@click.command('run-due-jobs')
@click.option('--limit', default=100, show_default=True, help='Most jobs to run per minute.')
@click.option('--loop', is_flag=True, help='Keep running and check at the start of every minute.')
@with_appcontext
def run_due_jobs_command(limit, loop):
    """Run alerts and subscriptions that are due."""
    if not loop:
        _run_once(limit)
        return
    click.echo("Alerts & Subscriptions scheduler started; checking at the start of every minute.")
    while True:
        _run_once(limit)
        # Sleep to just past the next minute boundary, so a job set for
        # 09:00 runs at 09:00:01 rather than drifting through the minute.
        time.sleep(60 - (time.time() % 60) + 1)


@click.command('run-due-evaluations')
@with_appcontext
def run_due_evaluations_command():
    """Run scheduled evaluation runs that are due (nightly / weekly), then
    delete run results older than each company's retention (180 days by
    default). Schedule it hourly, e.g. `0 * * * * flask --app run.py run-due-evaluations`."""
    from app import db
    from app.models.evaluation import EvalRun
    from app.services.evaluation import runner

    try:
        for run_id in runner.run_due_schedules():
            run = db.session.get(EvalRun, run_id)
            click.echo(f"{datetime.utcnow():%Y-%m-%d %H:%M:%S} UTC: evaluation run {run_id}: {run.status}"
                       f" (passed={run.passed})")
        scopes = {k for (k,) in db.session.query(EvalRun.scope_key).distinct()}
        for key in scopes:
            removed = runner.purge_old(key)
            if removed:
                click.echo(f"{datetime.utcnow():%Y-%m-%d %H:%M:%S} UTC: removed {removed} old runs for {key}")
    except Exception as e:
        db.session.rollback()
        click.echo(f"run-due-evaluations failed: {e}", err=True)
    finally:
        db.session.remove()
