"""Turns the AI service's audit rows (labels and counts, no text) into usage figures."""

from collections import Counter
from datetime import datetime, timedelta, timezone
from statistics import median

IST = timezone(timedelta(hours=5, minutes=30))


def _tokens(row: dict) -> int:
    return row["input_tokens"] + row["output_tokens"]


def summarise(rows: list[dict], days: int, today=None) -> dict:
    today = today or datetime.now(IST).date()
    per_day = {(today - timedelta(days=i)).isoformat(): {"help": 0, "my_data": 0, "tokens": 0}
               for i in range(days - 1, -1, -1)}
    providers: dict[str, dict] = {}
    purposes: dict[str, dict] = {}
    for row in rows:
        day = per_day.get(datetime.fromisoformat(row["created_at"]).astimezone(IST).date().isoformat())
        if day is not None:
            day["my_data" if row["mode"] == "my_data" else "help"] += 1
            day["tokens"] += _tokens(row)
        for trip in row["trips"]:
            p = providers.setdefault(trip["provider"], {"calls": 0, "failed": 0, "tokens": 0})
            p["calls"] += 1
            p["failed"] += not trip.get("ok")
            used = (trip.get("in") or 0) + (trip.get("out") or 0)
            p["tokens"] += used
            if trip.get("ok"):
                q = purposes.setdefault(trip.get("purpose") or "other", {"calls": 0, "tokens": 0})
                q["calls"] += 1
                q["tokens"] += used
    questions = len(rows)
    return {
        "days": days,
        "questions": questions,
        "input_tokens": sum(r["input_tokens"] for r in rows),
        "output_tokens": sum(r["output_tokens"] for r in rows),
        "average_tokens": round(sum(map(_tokens, rows)) / questions) if questions else 0,
        "median_latency_ms": round(median(r["latency_ms"] for r in rows)) if questions else 0,
        "no_model_call": sum(_tokens(r) == 0 for r in rows),
        "per_day": [{"day": d, **v} for d, v in per_day.items()],
        "outcomes": [{"name": k, "count": n} for k, n in Counter(r["outcome"] for r in rows).most_common()],
        "providers": [{"name": k, **v} for k, v in sorted(providers.items())],
        "purposes": [{"name": k, **v} for k, v in sorted(purposes.items(), key=lambda i: -i[1]["tokens"])],
        "recent": [{k: r[k] for k in ("request_id", "created_at", "mode", "outcome", "provider", "top_similarity",
                                      "input_tokens", "output_tokens", "latency_ms", "tools")}
                   | {"model_calls": len(r["trips"])} for r in rows[:50]],
        "truncated": questions >= 1000,   # the AI service returns at most 1,000 rows
    }
