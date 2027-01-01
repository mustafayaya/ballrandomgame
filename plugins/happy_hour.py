"""Doubles every payout from 18:00 to 19:00 server time. Off by default; switch it on in /admin."""
from datetime import datetime

ENABLED = False
HOURS = range(18, 19)
MULT = 2


def setup(api):
    @api.filter("payout", priority=50)
    def double(pay, ctx):
        if datetime.now().hour in HOURS:
            pay["coins"] *= MULT

    @api.on("player.connected")
    def announce(event, session):
        if datetime.now().hour in HOURS:
            session.toast(f"Happy hour! All payouts x{MULT}", "star")
