"""What happened inside one question, for the AI Insights page (insights_service/).

A Trace is a plain record of decisions the pipeline already made: search results, the
relevance gate, what was sent or dropped, every model call with estimated and reported
tokens. It never changes an answer:

- Off unless INSIGHTS_URL and INSIGHTS_SERVICE_KEY are both set. When off, every method
  returns at once and nothing is collected.
- Every method swallows its own errors (`_recorded`), so a bug here cannot fail a question.
- It is sent after the answer is ready, in the background, so waiting for a sleeping insights
  service never delays an answer.

Privacy: a trace holds the question, the answer and, in My data mode, rows of the user's own
data. So it is never logged and never written to a database: it goes only to the insights
service, which keeps it in memory and shows it only to the same user. Keys, the login token
and request headers are never part of it.
"""

import asyncio
import functools
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from ..rag.chunking import estimate_tokens

log = logging.getLogger("ppa_ai.trace")

KEYWORD_AND_VECTOR_SHOWN = 5
RANKING_SHOWN = 10
WAKE_SECONDS = 90.0   # a sleeping Render free service takes about a minute to start


def _recorded(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        if not self.enabled:
            return None
        try:
            return method(self, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - tracing must never fail a question
            log.warning("Could not record a trace step", extra={"error_type": type(exc).__name__})
            return None
    return wrapper


def _part(kind: str, text: str) -> dict:
    return {"part": kind, "text": text, "chars": len(text), "tokens": estimate_tokens(text) if text else 0}


# User text is HTML-escaped before it goes into a prompt, so these tags can only be ours.
_SECTIONS = re.compile(r"(?P<sources><sources>.*?</sources>\s*)|(?P<history><earlier_turns>.*?</earlier_turns>\s*)", re.S)


def prompt_parts(messages: list, tools: list[dict] | None = None) -> list[dict]:
    """Split one request into readable parts, each with its estimated tokens."""
    parts = []
    for m in messages:
        role = m["role"] if isinstance(m, dict) else m.role
        text = (m.get("content") if isinstance(m, dict) else m.content) or ""
        if role == "system":
            parts.append(_part("rules", text))
        elif role == "tool":
            parts.append(_part("tool_result", text))
        elif role == "assistant":
            calls = [c["function"] for c in m.get("tool_calls", [])] if isinstance(m, dict) else []
            parts.append(_part("earlier_call", "\n".join([text] * bool(text) + [
                f"{c['name']}({c['arguments']})" for c in calls])))
        else:
            for match in _SECTIONS.finditer(text):
                parts.append(_part(match.lastgroup, match.group(0).strip()))
            parts.append(_part("question", _SECTIONS.sub("", text).strip()))
    if tools:
        parts.append(_part("tool_menu", json.dumps(tools, ensure_ascii=False)))
    return parts


class Trace:
    def __init__(self, enabled: bool = False):
        self.enabled = enabled
        self.data: dict[str, Any] = {"stages": [], "trips": [], "tools": []}

    @_recorded
    def set(self, **values) -> None:
        self.data.update(values)

    @_recorded
    def stage(self, name: str, status: str, detail: str = "") -> None:
        """status: passed | stopped | failed."""
        self.data["stages"].append({"name": name, "status": status, "detail": detail})

    # ---- Help mode ---------------------------------------------------------------------

    @_recorded
    def retrieval(self, details: dict, top_k: int) -> None:
        """`details` is filled by rag.retrieval.retrieve()."""
        def brief(row, **extra):
            return {"chunk_id": row["id"], "source_path": row["source_path"], "heading": row["heading"], **extra}

        vector, keyword = details["vector"], details["keyword"]
        similarity = {r["id"]: float(r["similarity"]) for r in vector}
        position = {r["id"]: i for i, r in enumerate(keyword, 1)}
        self.data["retrieval"] = {
            "vector": [brief(r, rank=i, similarity=similarity[r["id"]])
                       for i, r in enumerate(vector[:KEYWORD_AND_VECTOR_SHOWN], 1)],
            "keyword": [brief(r, rank=i, score=float(r["rank"]))
                        for i, r in enumerate(keyword[:KEYWORD_AND_VECTOR_SHOWN], 1)],
            "ranking": [brief(r, rank=i, score=score, content=r["content"], similarity=similarity.get(r["id"]),
                              keyword_rank=position.get(r["id"]), tokens=context_cost(r["heading"], r["content"]),
                              sent=False, dropped_by=None if i <= top_k else "RAG_TOP_K")
                        for i, (r, score) in enumerate(details["ranking"][:RANKING_SHOWN], 1)],
        }

    @_recorded
    def gate(self, best: float, threshold: float, passed: bool) -> None:
        self.data["gate"] = {"best": best, "threshold": threshold, "passed": passed}
        self.stage("Relevance gate", "passed" if passed else "stopped",
                   f"best similarity {best:.3f}, needs {threshold:g}")
        if not passed:
            self._drop_rest("RAG_MIN_RELEVANCE")

    @_recorded
    def context(self, sent: list, limit: int) -> None:
        ids = [c.chunk_id for c in sent]
        for row in self.data.get("retrieval", {}).get("ranking", []):
            row["sent"] = row["chunk_id"] in ids
            if row["sent"]:
                row["source_id"] = f"S{ids.index(row['chunk_id']) + 1}"
        self._drop_rest("CONTEXT_MAX_TOKENS")
        used = sum(context_cost(c.heading, c.content) for c in sent)
        self.data["context"] = {"used": used, "limit": limit}
        self.stage("Fit context", "passed", f"{len(sent)} chunks, about {used} of {limit} tokens")

    def _drop_rest(self, reason: str) -> None:
        for row in self.data.get("retrieval", {}).get("ranking", []):
            if not row["sent"] and row["dropped_by"] is None:
                row["dropped_by"] = reason

    # ---- My data mode --------------------------------------------------------------------

    @_recorded
    def history(self, turns: list[tuple[str, str]], max_answer_chars: int) -> None:
        self.data["history"] = [{"question": q, "answer": a[:max_answer_chars], "answer_chars": len(a),
                                 "cut": len(a) > max_answer_chars} for q, a in turns]

    @_recorded
    def tool(self, name: str, arguments: str, content: str | dict, block, question: str,
             earlier_search: str, ms: int) -> None:
        """One tool call: what the model asked for, what the code changed, what came back."""
        from .tools import (DESCRIPTION_CHARS, MATCHING, MAX_MUST_MATCH, MAX_TERMS, QueryArgs, ToolInputError,
                            drop_unasked_account_kind, merge_or_alternatives, parse_call)

        entry: dict[str, Any] = {"trip": self.data["trips"][-1]["trip"] if self.data["trips"] else 1, "name": name,
                                 "asked": arguments, "used": None, "changes": [], "limits": [], "ms": ms,
                                 "error": content.get("error") if isinstance(content, dict) else None,
                                 "result": block.for_user() if block else None}
        self.data["tools"].append(entry)
        try:
            _, args = parse_call(name, arguments)
        except ToolInputError:
            return
        raw = json.loads(arguments or "{}")
        if isinstance(args, QueryArgs):
            for key, cap in (("terms", MAX_TERMS), ("must_match", MAX_MUST_MATCH)):
                extra = (raw.get(key) or [])[cap:]
                if extra:
                    entry["changes"].append(f"{key}: kept the first {cap}, dropped {', '.join(map(str, extra))}")
            merged = merge_or_alternatives(question, args)
            if merged.must_match != args.must_match:
                entry["changes"].append(f"\"or\" in the question: must_match became {', '.join(merged.must_match)}")
            args = drop_unasked_account_kind(question, earlier_search, merged)
            if args.account_kind != merged.account_kind:
                entry["changes"].append(f"account_kind {merged.account_kind} removed: the question does not name an "
                                        "account, so all accounts were searched")
        entry["used"] = args.model_dump(mode="json", exclude_defaults=True)
        if block is None or block.meta.get("kind") != "query":
            return

        facts, meta = block.facts, block.meta
        if facts.get("note") and facts.get("matched"):
            entry["changes"].append(facts["note"])
        if meta.get("switched"):
            entry["changes"].append(f"One of the question's own words matched nothing, so the search would have "
                                    f"ignored it. Switched to picking \"{meta['switched']}\" from the names you wrote.")
        elif meta.get("pick_kind") and not args.pick_kind:
            entry["changes"].append("Small named set: every row was listed so rows can be picked by meaning.")
        if meta.get("words_set_aside"):
            entry["changes"].append(f"Search words set aside ({', '.join(meta['words_set_aside'])}): everything in "
                                    "the period fitted, so all of it was shown for picking.")
        if facts.get("all_names_listed"):
            entry["limits"].append(f"{facts['matched']} transactions were sent as {facts['names_listed']} different "
                                   "names (no dates or amounts), to save tokens.")
            return
        rows = next((t for t in block.tables if t.title.startswith(MATCHING)), None)
        listed, matched = len(rows.rows) if rows else 0, int(facts.get("matched") or 0)
        if listed < matched:
            entry["limits"].append(f"{listed} of {matched} matching rows listed "
                                   f"({'30-row cap for picking' if meta.get('pick_kind') else 'limit asked for: ' + str(meta.get('limit'))}). "
                                   "Totals still cover every matching row.")
        if rows and "description" in rows.columns:
            at = rows.columns.index("description")
            cut = sum(len(r[at]) >= DESCRIPTION_CHARS for r in rows.rows)
            if cut:
                entry["limits"].append(f"{cut} descriptions reached the {DESCRIPTION_CHARS}-character limit and may be cut.")
        if rows and meta.get("pick_kind"):
            gone = [c for c in ("type", "account") if c not in rows.columns]
            entry["limits"].append(f"Columns removed to save tokens: {', '.join(gone)}.")
        for key, words in (("left_out_money_movement", "transfers, card bills and investments"),
                           ("savings_transfers_left_out", "savings transfers"),
                           ("savings_deposits_left_out", "savings deposits")):
            if facts.get(f"{key}_count"):
                entry["limits"].append(f"Left out of the totals: {facts[f'{key}_count']} {words}, "
                                       f"₹{facts.get(f'{key}_total', 0):,.2f}.")

    # ---- Model calls -----------------------------------------------------------------------

    @_recorded
    def trip(self, record: dict, messages: list, tools: list[dict] | None = None, reply=None) -> None:
        """One model call. `record` is the audit's trip entry (purpose, provider, tokens)."""
        parts = prompt_parts(messages, tools)
        self.data["trips"].append({
            **record, "parts": parts, "estimated_in": sum(p["tokens"] for p in parts),
            "model": getattr(reply, "model", None), "finish_reason": getattr(reply, "finish_reason", None),
            "reply": getattr(reply, "text", None),
            "calls": [{"name": c.name, "arguments": c.arguments} for c in getattr(reply, "tool_calls", None) or []],
            "provider_limits": getattr(reply, "limits", None),
        })

    # ---- End -------------------------------------------------------------------------------

    @_recorded
    def finish(self, audit, result) -> None:
        trips = self.data["trips"]
        for tool in self.data["tools"]:
            # Rows reach the model only if another trip followed; otherwise code used them alone.
            tool["sent_to_model"] = any(t["trip"] > tool["trip"] for t in trips)
        if self.data["tools"]:
            count = len(self.data["tools"])
            self.stage("Data lookups", "passed", f"{count} {'request' if count == 1 else 'requests'}")
            if result:
                self.stage("Write answer", "passed", "by code, from the results")
        self.data.update(
            question=audit.question, mode=audit.mode, outcome=audit.outcome, latency_ms=audit.latency_ms,
            provider=audit.provider, model=audit.model, prompt_version=audit.prompt_version,
            input_tokens=audit.input_tokens, output_tokens=audit.output_tokens,
            answer=result.answer if result else None, notice=result.notice if result else None,
        )


def context_cost(heading: str, content: str) -> int:
    """Estimated tokens one chunk takes in the prompt (fit_to_budget uses the same number)."""
    return estimate_tokens(heading + content) + 20  # + tag overhead


def controls(settings) -> list[dict]:
    """The settings and code limits behind every cut, so the page can say what to tune."""
    env = [("RAG_TOP_K", settings.retrieval_top_k, "help", "Chunks kept after ranking"),
           ("RAG_KEYWORD_WEIGHT", settings.keyword_weight, "help", "Keyword search weight (vector search is 1.0)"),
           ("RAG_MIN_RELEVANCE", settings.min_relevance, "help", "Relevance gate: lowest best similarity allowed"),
           ("CONTEXT_MAX_TOKENS", settings.context_max_tokens, "help", "Token budget for the chunks sent"),
           ("ANSWER_MAX_TOKENS", settings.answer_max_tokens, "both", "Output limit per model call"),
           ("QUESTION_MAX_CHARS", settings.question_max_chars, "both", "Longest question accepted")]
    from . import data_agent as d
    from . import tools as t
    code = [("MAX_TRIPS", d.MAX_TRIPS, "Model calls per question", "data_agent.py"),
            ("MAX_TOOL_CALLS", d.MAX_TOOL_CALLS, "Tool calls per question", "data_agent.py"),
            ("MAX_HISTORY_TURNS", d.MAX_HISTORY_TURNS, "Earlier turns sent", "data_agent.py"),
            ("HISTORY_ANSWER_CHARS", d.HISTORY_ANSWER_CHARS, "Characters kept of each earlier answer (the browser already cuts them to 450)", "data_agent.py"),
            ("MAX_TERMS", t.MAX_TERMS, "Search words", "tools.py"),
            ("MAX_MUST_MATCH", t.MAX_MUST_MATCH, "Must-match entries", "tools.py"),
            ("QueryArgs.limit", 30, "Most rows listed, and the largest set picked row by row", "tools.py"),
            ("MAX_NAMES", t.MAX_NAMES, "Most different names that can be picked from (bigger sets)", "tools.py"),
            ("DESCRIPTION_CHARS", t.DESCRIPTION_CHARS, "Characters kept of each description", "tools.py")]
    return ([{"name": n, "value": v, "mode": m, "governs": g, "where": "ai_service/.env"} for n, v, m, g in env]
            + [{"name": n, "value": v, "mode": "my_data", "governs": g, "where": f"app/assistant/{w}"}
               for n, v, g, w in code])


class TraceSender:
    """Posts finished traces to the insights service. Fire and forget."""

    def __init__(self, url: str, key: str, client: httpx.AsyncClient, *, timeout: float = WAKE_SECONDS):
        self._url = url.rstrip("/") + "/internal/traces"
        self._headers = {"X-Service-Key": key}
        self._client = client
        self._timeout = timeout
        self._tasks: set[asyncio.Task] = set()   # the event loop keeps only weak references

    def send(self, trace: Trace, audit, usage, settings) -> None:
        task = asyncio.create_task(self._send(trace, audit, usage, settings))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send(self, trace: Trace, audit, usage, settings) -> None:
        try:
            trace.set(usage_after=await usage.today(audit.user_id), controls=controls(settings))
            body = json.dumps({"user_id": audit.user_id, "request_id": audit.request_id,
                               "created_at": datetime.now(timezone.utc).isoformat(), "trace": trace.data},
                              default=str)
            response = await self._client.post(self._url, content=body, timeout=self._timeout,
                                               headers={**self._headers, "Content-Type": "application/json"})
            if response.status_code != 202:
                log.warning("The insights service refused a trace", extra={"status_code": response.status_code})
        except Exception as exc:  # noqa: BLE001 - the answer was already returned
            log.warning("Could not send a trace", extra={"error_type": type(exc).__name__})
