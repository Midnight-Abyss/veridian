"""Atomicity and concurrency tests for the in-memory ledger service."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from veridian.banking.enums import EntryType
from veridian.banking.services.ledger_service import LedgerService


def test_create_entry_rolls_back_account_chain_if_global_append_fails(monkeypatch):
    ledger = LedgerService()

    def fail_append(_entry):
        raise RuntimeError("injected global append failure")

    monkeypatch.setattr(ledger.global_chain, "append", fail_append)

    with pytest.raises(RuntimeError, match="global append failure"):
        ledger.create_entry(
            transaction_id="tx-atomic-single",
            account_id="account-a",
            entry_type=EntryType.CREDIT,
            amount=Decimal("10.00"),
            currency="USD",
            balance_before=Decimal("0.00"),
            balance_after=Decimal("10.00"),
        )

    assert ledger.get_chain("account-a").entries == []
    assert ledger.global_chain.entries == []


def test_create_double_entry_rolls_back_first_leg_if_second_leg_fails(monkeypatch):
    ledger = LedgerService()
    original_create_entry = ledger.create_entry
    calls = 0

    def fail_second_leg(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("injected second-leg failure")
        return original_create_entry(*args, **kwargs)

    monkeypatch.setattr(ledger, "create_entry", fail_second_leg)

    with pytest.raises(RuntimeError, match="second-leg failure"):
        ledger.create_double_entry(
            transaction_id="tx-atomic-double",
            debit_account_id="account-a",
            credit_account_id="account-b",
            amount=Decimal("10.00"),
            currency="USD",
            debit_balance_before=Decimal("20.00"),
            debit_balance_after=Decimal("10.00"),
            credit_balance_before=Decimal("0.00"),
            credit_balance_after=Decimal("10.00"),
        )

    assert ledger.get_chain("account-a").entries == []
    assert ledger.get_chain("account-b").entries == []
    assert ledger.global_chain.entries == []



def test_concurrent_entries_preserve_global_and_account_chain_integrity():
    ledger = LedgerService()

    def append(index):
        account_id = f"account-{index % 8}"
        ledger.create_entry(
            transaction_id=f"tx-concurrent-{index}",
            account_id=account_id,
            entry_type=EntryType.CREDIT,
            amount=Decimal("1.00"),
            currency="USD",
            balance_before=Decimal(index),
            balance_after=Decimal(index + 1),
        )

    with ThreadPoolExecutor(max_workers=16) as executor:
        list(executor.map(append, range(256)))

    assert len(ledger.global_chain.entries) == 256
    assert ledger.global_chain.verify_integrity()
    assert all(chain.verify_integrity() for chain in ledger._chains.values())
    assert sum(len(chain.entries) for chain in ledger._chains.values()) == 256


def test_consistent_snapshot_is_detached_and_contains_matching_chain_views():
    ledger = LedgerService()
    ledger.create_double_entry(
        transaction_id="tx-snapshot",
        debit_account_id="account-a",
        credit_account_id="account-b",
        amount=Decimal("7.00"),
        currency="USD",
        debit_balance_before=Decimal("7.00"),
        debit_balance_after=Decimal("0.00"),
        credit_balance_before=Decimal("0.00"),
        credit_balance_after=Decimal("7.00"),
    )

    snapshot = ledger.get_consistent_snapshot()
    assert len(snapshot["global_entries"]) == 2
    assert len(snapshot["account_entries"]["account-a"]) == 1
    assert len(snapshot["account_entries"]["account-b"]) == 1
    assert snapshot["global_integrity"] is True
    assert snapshot["account_integrity"] == {"account-a": True, "account-b": True}
    snapshot["global_entries"][0].metadata["snapshot_only"] = True
    assert "snapshot_only" not in ledger.global_chain.entries[0].metadata

    ledger.create_entry(
        transaction_id="tx-after-snapshot",
        account_id="account-a",
        entry_type=EntryType.CREDIT,
        amount=Decimal("1.00"),
        currency="USD",
        balance_before=Decimal("0.00"),
        balance_after=Decimal("1.00"),
    )
    assert len(snapshot["global_entries"]) == 2
    assert len(snapshot["account_entries"]["account-a"]) == 1
    assert len(ledger.get_consistent_snapshot()["global_entries"]) == 3
