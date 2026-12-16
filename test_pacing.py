"""python3 test_pacing.py -- per-run caps catch up when GitHub drops scheduled runs."""
import datetime as dt

from publish import allowed_now, slots_passed

U = dt.timezone.utc
# Pacific day of 2026-12-16 (PST) runs 08:00 UTC Dec 16 -> 08:00 UTC Dec 17; its slots are 09:15, 13:15, 17:15, 05:15(+1).
assert slots_passed(dt.datetime(2026, 12, 16, 8, 30, tzinfo=U)) == 1   # before any slot: manual run may still post
assert slots_passed(dt.datetime(2026, 12, 16, 9, 20, tzinfo=U)) == 1
assert slots_passed(dt.datetime(2026, 12, 16, 17, 20, tzinfo=U)) == 3
assert slots_passed(dt.datetime(2026, 12, 17, 5, 20, tzinfo=U)) == 4
# Normal day: 2 per run.
assert allowed_now(0, dt.datetime(2026, 12, 16, 9, 20, tzinfo=U)) == 2
assert allowed_now(2, dt.datetime(2026, 12, 16, 13, 20, tzinfo=U)) == 2
# Only the evening run fires: it catches up to the 6/day cap, never past it.
assert allowed_now(0, dt.datetime(2026, 12, 16, 17, 20, tzinfo=U)) == 6
assert allowed_now(6, dt.datetime(2026, 12, 17, 5, 20, tzinfo=U)) == 0
print("pacing OK")
