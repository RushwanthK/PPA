"""My-data evaluation: does a question get the right total?

    python -m app.assistant.evaluate_data                      free: no AI calls at all
    python -m app.assistant.evaluate_data --live --only medical    the real Groq model

Questions, a made-up ledger and the known answers are in eval/my_data_set.json. The ledger
is loaded into a test-only user through the LOCAL Flask API, and every question runs through
the real DataAgent, Flask endpoint and PostgreSQL.

Free mode uses scripted model replies: the plan written in the file (one of them is the
real wrong plan of Dec 28), then a pick of the expected names. So it checks everything
except the model: routing, name grouping, the switch to picking, the arithmetic, the number
of calls. Live mode checks the model's own choices. It never uses Gemini, and stops at
--max-calls (default 4), because Groq's free tier allows only 100 requests a day.

When a real question gets a wrong answer, add it to the file: every mistake becomes a test.
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from urllib.parse import urlsplit

import httpx

from ..config import SERVICE_DIR, get_settings
from ..llm.base import LLMError
from ..llm.groq import GroqChatModel, ToolCall, ToolChatResult
from .answer_writer import inr
from .data_agent import DataAgent
from .flask_data import FlaskDataClient
from .trace import Trace
from .usage import AuditRecord

EVAL_FILE = SERVICE_DIR / "eval" / "my_data_set.json"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
# Test-only values for a fixture that exists only in a local database.
EVAL_PASSWORD = os.environ.get("EVAL_USER_PASSWORD", "Eval-Local-Test-Only-7")


class CallLimit(Exception):
    """--max-calls was reached."""


def expected(case: dict, ledger: list) -> tuple[float, set[str]]:
    """The right total and names, worked out from the ledger, not typed by hand."""
    if "expect_top" in case:
        return case["expect_top"][1], set()
    wanted = {n.strip().lower() for n in case.get("expect", [])}
    rows = [r for r in ledger if (r[2] == case["expect_category"] if "expect_category" in case
                                  else r[3].strip().lower() in wanted)
            and r[0] <= case.get("until", "9999")]
    return round(sum(r[1] for r in rows), 2), {r[3].strip().lower() for r in rows}


class ScriptedModel:
    """Stands in for Groq: the plan from the file, then a pick of the expected names."""
    provider, model = "groq", "scripted"

    def __init__(self, case: dict, names: set[str]):
        self.case, self.names, self.calls = case, names, 0

    async def chat(self, messages, *, max_tokens, temperature=0.2, tools=None, tool_choice=None):
        self.calls += 1
        if self.calls == 1:
            name, args = "query_transactions", self.case["plan"]
        else:
            name, args = "add_up_transactions", {"ids": self._ids(json.loads(messages[-1]["content"])),
                                                 "label": self.case["plan"].get("pick_kind", self.case["id"])}
        return ToolChatResult("", [ToolCall("c1", name, json.dumps(args))], "groq", self.model)

    def _ids(self, listing: dict) -> list[int]:
        found = [item.split("=", 1) for group in listing.get("names", {}).values() for item in group.split("; ")]
        return [int(number) for number, name in found if name.strip().lower() in self.names]


class CappedModel:
    """The real model, refusing to go past the call limit."""

    def __init__(self, model: GroqChatModel, limit: int):
        self._model, self.limit, self.calls = model, limit, 0
        self.provider, self.model = model.provider, model.model

    async def chat(self, *args, **kwargs):
        if self.calls >= self.limit:
            raise CallLimit()
        self.calls += 1
        return await self._model.chat(*args, **kwargs)


async def login(client: httpx.AsyncClient, base: str, ledger: list) -> str:
    """The test user's token. Creates the user and its ledger the first time. The name holds a
    fingerprint of the ledger, so editing the file gives a new user instead of stale data."""
    name = "eval_assistant_" + hashlib.sha256(json.dumps(ledger).encode()).hexdigest()[:8]
    who = {"name": name, "password": EVAL_PASSWORD}
    reply = await client.post(f"{base}/login", json=who)
    if reply.status_code != 200:
        made = await client.post(f"{base}/register", json={**who, "dob": "1995-06-15", "place": "Bengaluru"})
        if made.status_code not in (200, 201):
            sys.exit(f"Could not log in or create the test user (HTTP {reply.status_code} / {made.status_code}).")
        reply = await client.post(f"{base}/login", json=who)
        reply.raise_for_status()
    token = reply.json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    cards = (await client.get(f"{base}/credit_cards", headers=auth)).json()
    if not cards:
        made = await client.post(f"{base}/credit_cards", headers=auth, json={
            "name": "Eval Card", "limit": 1000000, "billing_cycle_start": 1})
        made.raise_for_status()
        cards = [made.json()["card"]]
    have = (await client.get(f"{base}/transactions/query", headers=auth, params={"limit": 0})).json()["matched"]
    for day, amount, category, description in ledger[have:]:      # oldest first, so a half-finished load continues
        made = await client.post(f"{base}/credit_cards/{cards[0]['id']}/transactions", headers=auth, json={
            "amount": -amount, "date": day, "category": category, "description": description})
        if made.status_code not in (200, 201):
            sys.exit(f"Could not add '{description}' ({day}): {made.json().get('error')}")
    total = (await client.get(f"{base}/transactions/query", headers=auth, params={"limit": 0})).json()["totals"]
    if [round(sum(r[1] for r in ledger), 2)] != [t["total"] for t in total]:
        sys.exit(f"The data of the local test user '{name}' does not match eval/my_data_set.json.")
    return token


def check(case: dict, ledger: list, result, record: AuditRecord) -> tuple[bool, str]:
    total, names = expected(case, ledger)
    facts = result.data[-1].facts if result.data else {}
    problems = []
    if "expect_top" in case:
        got = None
        if inr(total) not in result.answer:
            problems.append(f"the answer does not say {inr(total)}")
    else:
        got = facts.get("picked_total", facts.get("expense_total", 0.0))
        if abs(got - total) > 0.005:
            problems.append(f"total {inr(got)}, should be {inr(total)}")
        if "picked_names" in facts:
            table = result.data[-1].tables[0]
            picked = {r[table.columns.index("name")].strip().lower() for r in table.rows}
            for label, diff in (("missed", names - picked), ("wrongly counted", picked - names)):
                if diff:
                    problems.append(f"{label}: {', '.join(sorted(diff))}")
    calls = sum(t["ok"] for t in record.trips)
    if calls > case["calls"]:
        problems.append(f"{calls} model calls, should be {case['calls']}")
    return not problems, "; ".join(problems) or f"{inr(total)} in {calls} call{'s' if calls > 1 else ''}"


async def evaluate(cases: list[dict], ledger: list, flask, token: str, live: CappedModel | None = None) -> list[tuple]:
    results = []
    for case in cases:
        model = live or ScriptedModel(case, expected(case, ledger)[1])
        record = AuditRecord(user_id=0, outcome="error", question=case["question"], latency_ms=0,
                             trace=Trace(True))
        try:
            result = await DataAgent(model, flask).answer(case["question"], token, record)
        except CallLimit:
            results.append((case["id"], None, "not run or not finished: --max-calls reached", record, ""))
            break
        ok, detail = check(case, ledger, result, record)
        results.append((case["id"], ok, detail, record, result.answer))
    return results


async def _main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--live", action="store_true", help="use the real Groq model (needs --only)")
    parser.add_argument("--only", default="", help="question ids, separated by commas")
    parser.add_argument("--max-calls", type=int, default=4, help="most Groq calls in this run (default 4)")
    args = parser.parse_args()

    data = json.loads(EVAL_FILE.read_text(encoding="utf-8"))
    only = [i.strip() for i in args.only.split(",") if i.strip()]
    unknown = set(only) - {c["id"] for c in data["cases"]}
    if unknown:
        sys.exit(f"Unknown question ids: {', '.join(sorted(unknown))}")
    if args.live and not only:
        sys.exit("--live needs --only, so a full run cannot use up the free tier by accident.")
    cases = [c for c in data["cases"] if not only or c["id"] in only]

    settings = get_settings()
    base = settings.flask_api_url.rstrip("/")
    if urlsplit(base).hostname not in LOCAL_HOSTS:
        sys.exit("FLASK_API_URL is not local. This creates a test user, so it only runs against a local Flask.")
    async with httpx.AsyncClient(timeout=20) as client:
        token = await login(client, base, data["ledger"])
        live = CappedModel(GroqChatModel(settings.groq_api_key.get_secret_value().strip(), settings.groq_model,
                                         client), args.max_calls) if args.live else None
        try:
            results = await evaluate(cases, data["ledger"], FlaskDataClient(base, client), token, live)
        except LLMError as exc:
            sys.exit(f"Groq failed: {exc}")

    for case_id, ok, detail, record, answer in results:
        # The model's own plans: copy a wrong one into the file, and it is tested free from then on.
        plans = [f"{c['name']}({c['arguments']})" for t in record.trace.data["trips"] for c in t["calls"]]
        print(f"{'PASS' if ok else 'SKIP' if ok is None else 'FAIL'}  {case_id:20} {detail}")
        if live or ok is False:
            print(f"      {answer}")
        if live:
            print("      model asked: " + "\n                   ".join(plans))
            print("      tokens per call: " + ", ".join(f"{t['purpose']} {t.get('in')} in / {t.get('out')} out"
                                                         for t in record.trips))
    passed = sum(ok is True for _, ok, *_ in results)
    print(f"\n{passed} of {len(cases)} right. Groq calls used: {live.calls if live else 0}.")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
