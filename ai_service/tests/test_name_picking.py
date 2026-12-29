"""Vague questions (Dec 28): show the model the user's own names, let it pick, add up in code.
Scripted model and fake Flask: no network, no tokens."""

import json

import pytest

from app.assistant.tools import (MAX_NAMES, TOOLS, PickArgs, PickError, QueryArgs, add_up_picked, can_pick,
                                 ignored_kind)
from app.assistant.trace import Trace
from app.llm.base import LLMError
from tests.fake_flask import FakeFlask
from tests.test_data_agent import FakeModel, call, reply, run

TOKEN = "user-token"
NAMES = [("Brik oven", "Food/Drinks", 1, 1498.15), ("Zomato", "Food/Drinks", 11, 2700.0),
         ("Swiggy", "Food/Drinks", 3, 653.0), ("Golgappa", "Food/Drinks", 20, 600.0),
         ("Blinkit; groceries\n99=x", "House", 5, 500.0)]
TERM_ROWS = [("Golgappa", "Food/Drinks")] * 9 + [("Zomato order", "Food/Drinks")]


def flask(names_total=None, term_counts=None):
    def query(params):
        matched = sum(n[2] for n in NAMES)
        data = {"matched": matched, "totals": [{"type": "expense", "count": matched, "total": 5951.15}],
                "money_movement": {"mode": params["money_movement"], "excluded_count": 2, "excluded_total": 900.0},
                "rows": [{"id": i, "date": "2026-02-01", "type": "expense", "account": "A", "category": c,
                          "description": d, "amount": 10} for i, (d, c) in enumerate(TERM_ROWS, 1)]}
        if params.get("terms"):
            counts = term_counts or {"food": 40}
            data["term_matches"] = [{"term": t, "count": counts.get(t, 0)} for t in params["terms"]]
        if params.get("names"):
            data["names"] = {"names_total": names_total or len(NAMES), "rows": [
                {"name": n, "category": c, "type": "expense", "count": k, "total": t,
                 "first_date": "2026-01-01", "last_date": "2026-02-28"} for n, c, k, t in NAMES]}
        return data
    return FakeFlask({"/transactions/query": query})


async def listing(**kwargs):
    return await TOOLS["query_transactions"].run(flask(), TOKEN, QueryArgs(pick_kind="online food orders", **kwargs))


async def test_a_big_set_is_shown_as_names_without_figures():
    block = await listing(terms=["food", "zomato"])
    assert can_pick(block) and block.facts["all_names_listed"] and block.meta["words_set_aside"] == ["food", "zomato"]
    assert not any(k.endswith("_total") for k in block.facts)
    sent = json.loads(block.for_model())
    assert sent["names"]["Food/Drinks"] == "1=Brik oven; 2=Zomato; 3=Swiggy; 4=Golgappa"
    assert "\n" not in sent["names"]["House"] and "online food orders" in sent["how_to_pick"]
    assert "2700" not in block.for_model() and "1498" not in block.for_model()     # no amounts to misquote
    assert "all_names_listed" not in block.for_user()["facts"]


async def test_spending_only_and_transfers_left_out_unless_a_name_is_given():
    api = flask()
    await TOOLS["query_transactions"].run(api, TOKEN, QueryArgs(pick_kind="gifts"))
    assert (api.calls[0][2]["type"], api.calls[0][2]["money_movement"]) == ("expense", "exclude")
    assert api.calls[0][2]["names"] == MAX_NAMES and "terms" not in api.calls[0][2]
    api = flask()
    await TOOLS["query_transactions"].run(api, TOKEN, QueryArgs(pick_kind="gifts", must_match=["shree"]))
    assert "type" not in api.calls[0][2] and api.calls[0][2]["money_movement"] == "include"


async def test_too_many_names_falls_back_to_the_words_then_asks_to_narrow():
    api = flask(names_total=300)
    block = await TOOLS["query_transactions"].run(api, TOKEN, QueryArgs(pick_kind="x kind", terms=["food"]))
    assert ["terms" in c[2] for c in api.calls] == [False, True]
    assert not can_pick(block) and "Too many rows" in block.facts["pick"]


async def test_picked_names_are_added_up_from_the_databases_totals():
    block = add_up_picked([await listing()], PickArgs(ids=[3, 2, 2], label="online food orders"))
    f = block.facts
    assert (f["picked_total"], f["picked_count"], f["picked_names"]) == (3353.0, 14, 2)
    assert (f["not_counted_count"], f["not_counted_names"], f["rows_considered_count"]) == (26, 3, 40)
    with pytest.raises(PickError, match="not in the listed names"):
        add_up_picked([await listing()], PickArgs(ids=[0, 6], label="food"))


QUESTION = "how much did i spend on online ordering food from jan 2026 to feb 2026?"
LOOSE = {"terms": ["online", "food", "order", "delivery"], "type": "expense", "limit": 30}
PICK = {"ids": [2, 3], "label": "online food orders"}


async def test_a_loose_search_is_switched_to_picking_by_code():
    """The real failure of Dec 28, from the model's own plan."""
    groq = FakeModel(reply(calls=[call("query_transactions", LOOSE)]),
                     reply(calls=[call("add_up_transactions", PICK, "c2")]))
    result, record = await run(groq, QUESTION, flask())
    assert [t["purpose"] for t in record.trips] == ["plan", "pick"]
    assert groq.requests[1]["tools"] == ["add_up_transactions"]
    assert result.answer == (
        "You spent ₹3,353 on online food orders: 14 of the 40 transactions (all time). "
        "Counted: Zomato ×11, Swiggy ×3. Not counted: 26 other transactions, listed below by name. "
        "Also left out: 2 transactions that move money between your own accounts, pay card bills or invest (₹900).")


async def test_none_fit_still_says_what_was_left_out():
    groq = FakeModel(reply(calls=[call("query_transactions", {"pick_kind": "pet care"})]),
                     reply(calls=[call("add_up_transactions", {"ids": [], "label": "pet care"}, "c2")]))
    result, _ = await run(groq, "spending on my pet", flask())
    assert result.answer.startswith("None of the 40 transactions (all time) looked like pet care. Also left out: 2")


async def test_failed_pick_shows_the_names_and_says_so():
    down = LLMError("busy", provider="groq", retryable=True, status=503)
    result, _ = await run(FakeModel(reply(calls=[call("query_transactions", LOOSE)]), down), QUESTION, flask())
    assert result.outcome == "figures_only" and "couldn't pick the online ordering food ones" in result.answer


@pytest.mark.parametrize("question,args,counts,expected", [
    (QUESTION, LOOSE, {"food": 40, "order": 1}, "online ordering food"),
    ("how much on food?", {"terms": ["food", "dinner", "lunch"]}, {"food": 40}, None),      # synonyms, not the user's words
    ("food or gym in feb", {"terms": ["food", "gym"]}, {"food": 40}, None),                 # alternatives
    ("food, gym in feb", {"terms": ["food", "gym"]}, {"food": 40}, None),
    ("cabs, bike taxis and golgappa", {"terms": ["cab", "taxi", "golgappa"]}, {"golgappa": 9},
     "cabs bike taxis and golgappa"),                                                        # no category backs it
    ("medical costs", {"terms": ["medical", "golgappa"]}, {"golgappa": 9}, "medical"),     # only a synonym matched a name
    ("medical costs", {"terms": ["medical", "food"]}, {"food": 40}, None),                  # a synonym is the category
    ("golgappa orders", {"terms": ["golgappa", "orders"]}, {"golgappa": 9}, None),          # a name the user writes
    ("latest online food", {"terms": ["online", "food"], "limit": 1}, {"food": 40}, None),  # wants one row
    ("online food in goa", {"terms": ["online", "food"], "must_match": ["goa"]}, {"food": 40}, None),
])
async def test_ignored_kind(question, args, counts, expected):
    args = QueryArgs(**args)
    if args.must_match:
        assert ignored_kind(question, args, await listing()) is expected
        return
    block = await TOOLS["query_transactions"].run(flask(term_counts=counts), TOKEN, args)
    assert ignored_kind(question, args, block) == expected


async def test_the_trace_explains_the_switch():
    block = await listing(terms=["online", "food"])
    block.meta["switched"] = "online ordering food"
    trace = Trace(True)
    trace.tool("query_transactions", json.dumps(LOOSE), block.for_model(), block, QUESTION, "", 5)
    entry = trace.data["tools"][0]
    assert any("Switched to picking" in c for c in entry["changes"])
    assert entry["limits"] == ["40 transactions were sent as 5 different names (no dates or amounts), to save tokens."]
