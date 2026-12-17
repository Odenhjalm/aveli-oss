"""Catch up after 00:15 Stockholm time. The database checkpoint limits sweeps to one per day."""

from datetime import datetime, time

import psycopg

from retention import STOCKHOLM, run_daily

if datetime.now(STOCKHOLM).time() >= time(0, 15):
    with psycopg.connect("service=ku90_retention", autocommit=True) as db:
        outcome = run_daily(db)
        if outcome["outcome"] == "completed":
            print(outcome, flush=True)
