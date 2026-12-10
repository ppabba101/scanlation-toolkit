"""Month-to-date spend of the Modal account named by MODAL_PROFILE, in US dollars, printed as one JSON line.

  MODAL_PROFILE=<your-profile> <modal-venv python> modal_spend.py            # this month (UTC), as Modal bills it
  MODAL_PROFILE=<your-profile> <modal-venv python> modal_spend.py --days     # also the cost of each day

Why it exists: Modal gives a workspace a monthly free credit and charges the card past it, and a restore backend
that page agents call freely should not be able to run up a bill unnoticed. With MT_MODAL_CAP_USD set, mtlib/lama.py
reads this figure (cached for ten minutes) before it sends a restore to the account, and stops using the account
when the month is at or near the cap.

Modal reports full intervals only: whole days for the days before today, whole hours for today. So the figure lags
the real spend by up to an hour plus Modal's own reporting delay; lama.py keeps a margin under the cap for that.
"""
import datetime as dt
import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
import modal  # noqa: E402


def report(ws, start, end, res):
    if end <= start:
        return []
    return ws.billing.report(start=start, end=end, resolution=res)


def main():
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    month0 = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    today0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    ws = modal.Workspace.from_context()
    days = {}
    for item in report(ws, month0, today0, "d") + report(ws, today0, now, "h"):
        k = str(item["interval_start"])[:10]
        days[k] = days.get(k, 0.0) + float(item["cost"])
    hours = {}                                  # the last few whole hours: the rate of what is not billed yet
    for item in report(ws, now - dt.timedelta(hours=3), now, "h"):
        k = str(item["interval_start"])
        hours[k] = hours.get(k, 0.0) + float(item["cost"])
    out = {"profile": os.environ.get("MODAL_PROFILE", ""), "month": now.strftime("%Y-%m"),
           "usd": round(sum(days.values()), 4), "last_hour_usd": round(max(hours.values(), default=0.0), 4),
           "read_at": now.isoformat() + "Z"}
    if "--days" in sys.argv:
        out["days"] = {k: round(v, 4) for k, v in sorted(days.items())}
    print(json.dumps(out))


if __name__ == "__main__":
    main()
