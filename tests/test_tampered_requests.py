"""Requests the app's own pages never send, but anyone can (Dec 28).

The browser's Inspect tool, or a script, can send any value. The server must refuse values
that are not real numbers, explain text that is too long, and decide on the latest balance
when two requests arrive together."""

import threading
import time

import pytest
from sqlalchemy import text

from app.models import Asset, Bank, BankTransaction, CreditCard, Saving, SavingTransaction, Transaction

JSON = {"Content-Type": "application/json"}


# ---- NaN and Infinity --------------------------------------------------------------------
# NaN gets past checks like "amount <= 0", because every comparison with NaN is false.

@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", '"nan"', "null"])
def test_banks_refuse_values_that_are_not_numbers(authenticated_client, test_bank, db_session, value):
    for kind in ("income", "expense"):
        response = authenticated_client.post(f"/banks/{test_bank.id}/transactions", headers=JSON,
                                             data=f'{{"amount": {value}, "type": "{kind}"}}')
        assert response.status_code == 400
        assert response.get_json()["error"] == "Amount must be a valid number"
    response = authenticated_client.post("/banks", headers=JSON, data=f'{{"name": "Not A Number", "balance": {value}}}')
    assert response.status_code == 400
    assert response.get_json()["error"] == "Balance must be a valid number"

    db_session.expire_all()
    assert db_session.get(Bank, test_bank.id).balance == 10000
    assert db_session.query(BankTransaction).filter_by(bank_id=test_bank.id).count() == 0
    assert db_session.query(Bank).filter_by(name="Not A Number").count() == 0


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", '"nan"', "null"])
def test_cards_refuse_values_that_are_not_numbers(authenticated_client, test_credit_card, db_session, value):
    url = f"/credit_cards/{test_credit_card.id}"
    replies = [
        authenticated_client.post(f"{url}/transactions", headers=JSON, data=f'{{"amount": {value}, "date": "2026-01-05"}}'),
        authenticated_client.put(url, headers=JSON, data=f'{{"limit": {value}}}'),
        authenticated_client.post("/credit_cards", headers=JSON, data=f'{{"name": "Not A Number", "limit": {value}}}'),
    ]
    assert [r.status_code for r in replies] == [400, 400, 400]
    assert all("must be a valid number" in r.get_json()["error"] for r in replies)

    db_session.expire_all()
    card = db_session.get(CreditCard, test_credit_card.id)
    assert (card.limit, card.used) == (10000, 0)
    assert db_session.query(CreditCard).filter_by(name="Not A Number").count() == 0


# ---- Text that does not fit ----------------------------------------------------------------

@pytest.fixture()
def add_transaction(authenticated_client, test_bank, test_saving, test_asset, test_credit_card):
    targets = {
        "bank": (f"/banks/{test_bank.id}/transactions", {"amount": 5, "type": "income"}),
        "saving": (f"/savings/{test_saving.id}/transactions", {"amount": 5, "type": "deposit"}),
        "asset": (f"/assets/{test_asset.id}/transactions", {"amount": 5, "type": "deposit"}),
        "card": (f"/credit_cards/{test_credit_card.id}/transactions", {"amount": -5, "date": "2026-01-05"}),
    }

    def send(account, **extra):
        url, body = targets[account]
        return authenticated_client.post(url, json={**body, **extra})
    return send


@pytest.mark.parametrize("account", ["bank", "saving", "asset", "card"])
def test_long_or_wrong_text_gets_a_clear_message(add_transaction, db_session, test_user, account):
    for extra, message in (
        ({"description": "x" * 201}, "Description must be at most 200 characters (it has 201)"),
        ({"category": "x" * 51}, "Category must be at most 50 characters (it has 51)"),
        ({"description": {"a": 1}}, "Description must be text"),
    ):
        response = add_transaction(account, **extra)
        assert (response.status_code, response.get_json()["error"]) == (400, message)
    assert db_session.query(Transaction).filter_by(user_id=test_user.id).count() == 0

    # Exactly at the limit, and left empty, still work.
    assert add_transaction(account, description="₹" * 200, category="c" * 50).status_code == 201
    # (A day later for the card: its transactions must be in date order.)
    later = {"date": "2026-01-07"} if account == "card" else {}
    assert add_transaction(account, description=None, category="", **later).status_code == 201


# ---- Two requests at the same moment ---------------------------------------------------------

@pytest.fixture()
def send_during_a_change(app, authenticated_client, db_session):
    """Send a request while another one is halfway through changing the same account.

    `change` runs and is held uncommitted, the request is sent, and the change is committed
    once the request is waiting for it. A request that decides on the old balance succeeds."""
    token = authenticated_client.environ_base["HTTP_AUTHORIZATION"]

    def send(method, url, body, change):
        change()
        db_session.flush()
        replies = []
        request = threading.Thread(target=lambda: replies.append(
            app.test_client().open(url, method=method, json=body, headers={"Authorization": token})))
        request.start()
        waiting = text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                       "AND wait_event_type = 'Lock'")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and request.is_alive() and not db_session.execute(waiting).scalar():
            time.sleep(0.02)
        db_session.commit()
        request.join(timeout=10)
        db_session.expire_all()
        return replies[0]
    return send


def test_bank_spend_uses_the_latest_balance(send_during_a_change, db_session, test_bank):
    response = send_during_a_change("POST", f"/banks/{test_bank.id}/transactions", {"amount": 10000, "type": "expense"},
                                    lambda: setattr(test_bank, "balance", 1))
    assert (response.status_code, response.get_json()["error"]) == (400, "Insufficient balance")
    assert db_session.get(Bank, test_bank.id).balance == 1


def test_savings_withdrawal_uses_the_latest_balance(send_during_a_change, db_session, test_saving):
    response = send_during_a_change("POST", f"/savings/{test_saving.id}/transactions",
                                    {"amount": 5000, "type": "withdrawal"}, lambda: setattr(test_saving, "balance", 1))
    assert (response.status_code, response.get_json()["error"]) == (400, "Insufficient balance")
    assert db_session.get(Saving, test_saving.id).balance == 1


def test_savings_deposit_uses_the_latest_bank_balance(send_during_a_change, db_session, test_saving, test_bank):
    response = send_during_a_change("POST", f"/savings/{test_saving.id}/transactions",
                                    {"amount": 10000, "type": "deposit"}, lambda: setattr(test_bank, "balance", 1))
    assert (response.status_code, response.get_json()["error"]) == (400, "Insufficient bank balance")
    assert db_session.get(Bank, test_bank.id).balance == 1


def test_asset_withdrawal_uses_the_latest_balance(send_during_a_change, db_session, test_asset):
    response = send_during_a_change("POST", f"/assets/{test_asset.id}/transactions",
                                    {"amount": 10000, "type": "withdraw"}, lambda: setattr(test_asset, "balance", 1))
    assert (response.status_code, response.get_json()["error"]) == (400, "Insufficient balance")
    assert db_session.get(Asset, test_asset.id).balance == 1


def test_moving_savings_to_another_bank_uses_the_latest_balances(send_during_a_change, db_session, test_user,
                                                                 test_saving, test_bank):
    other = Bank(name="Second Bank", balance=9000, user_id=test_user.id)
    db_session.add(other)
    db_session.commit()
    try:
        response = send_during_a_change("PUT", f"/savings/{test_saving.id}", {"bank_id": other.id},
                                        lambda: setattr(other, "balance", 1))
        assert response.status_code == 400 and "insufficient funds" in response.get_json()["error"]
        assert (test_bank.balance, other.balance, test_saving.bank_id) == (10000, 1, test_bank.id)
    finally:
        test_saving.bank_id = test_bank.id
        db_session.commit()
        db_session.delete(other)
        db_session.commit()


@pytest.mark.parametrize("account", ["bank", "saving", "asset"])
def test_an_account_that_just_received_money_is_not_deleted(send_during_a_change, db_session, test_user, test_bank,
                                                            test_saving, test_asset, account):
    if account == "bank":
        target = Bank(name="Empty Bank", balance=0, user_id=test_user.id)      # no savings linked to it
        db_session.add(target)
        db_session.commit()
    else:
        target = {"saving": test_saving, "asset": test_asset}[account]
        target.balance = 0
        db_session.commit()
    model, target_id = type(target), target.id
    response = send_during_a_change("DELETE", f"/{account}s/{target_id}", None, lambda: setattr(target, "balance", 50))
    assert response.status_code == 400
    kept = db_session.get(model, target_id)
    assert kept is not None and kept.balance == 50
    if account == "bank":
        db_session.delete(kept)
        db_session.commit()


def test_eight_withdrawals_at_once_are_one_withdrawal(app, authenticated_client, db_session, test_saving, test_bank):
    """The real failure: five of eight were accepted, so the history showed 25,000 withdrawn from 5,000."""
    token, url = authenticated_client.environ_base["HTTP_AUTHORIZATION"], f"/savings/{test_saving.id}/transactions"
    db_session.commit()
    codes, gate = [], threading.Barrier(8)

    def withdraw():
        client = app.test_client()
        gate.wait()
        codes.append(client.post(url, json={"amount": 5000, "type": "withdrawal"},
                                 headers={"Authorization": token}).status_code)

    threads = [threading.Thread(target=withdraw) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    db_session.expire_all()
    assert sorted(codes) == [201] + [400] * 7
    assert (test_saving.balance, test_bank.balance) == (0, 15000)
    assert db_session.query(SavingTransaction).filter_by(saving_id=test_saving.id).count() == 1
