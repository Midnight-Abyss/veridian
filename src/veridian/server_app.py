"""Veridian Bank Server — Standalone multi-client banking server.

Uses stdlib http.server.ThreadingHTTPServer (same as existing api.py pattern).
No FastAPI / external HTTP dependency required.

Launch modes:
  python -m veridian.server_app           → GUI dashboard (default)
  python -m veridian.server_app --headless → Terminal mode (no GUI)
  DEUS_BANK_PORT=9090 python -m ...          → Custom port

Endpoints:
  POST /api/v1/auth/customer          — Customer login
  GET  /api/v1/accounts/{id}          — Account details
  GET  /api/v1/accounts/{id}/txns     — Transaction history
  POST /api/v1/transactions           — Submit transaction (fraud pipeline)
  GET  /api/v1/transactions/{id}      — Transaction status
  GET  /api/v1/officer/queue          — Pending review queue
  POST /api/v1/officer/approve/{id}   — Approve transaction
  POST /api/v1/officer/reject/{id}    — Reject transaction
  GET  /api/v1/defense/posture        — Security posture
  GET  /api/v1/defense/threats        — Active threat patterns
  GET  /api/v1/ledger/integrity       — Hash-chain integrity check
  GET  /api/v1/ledger/entries         — Recent ledger entries
  GET  /api/v1/system/stats           — System statistics
  GET  /api/v1/system/customers       — Customer list
  GET  /api/v1/system/demo-accounts   — Demo credentials for client auto-populate
  GET  /api/v1/health                 — Health probe
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from veridian.banking import (
    Account,
    AccountService,
    AccountStatus,
    AccountType,
    ComplianceService,
    Customer,
    CustomerService,
    FraudIntegrationService,
    KYCStatus,
    LedgerService,
    PaymentService,
    RiskRating,
    Transaction,
    TransactionService,
    TransactionStatus,
    TransactionType,
)
from veridian.defense import DefenseOrchestrator, ThreatEvent, ThreatType
from veridian.pqc import CryptoOrchestrator
from veridian.rules import RuleEngine

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("veridian.server")


# ─── Server Log Ring Buffer ──────────────────────────────────────────────────


class ServerLog:
    """Thread-safe ring buffer for server log messages."""

    def __init__(self, maxlen: int = 200) -> None:
        self._buf: deque[str] = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def append(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        with self._lock:
            self._buf.append(f"[{ts}] {msg}")

    def lines(self, n: int = 50) -> list[str]:
        with self._lock:
            return list(self._buf)[-n:]


server_log = ServerLog()


# ─── Bank State ───────────────────────────────────────────────────────────────


@dataclass
class BankState:
    """Central in-memory bank state — all services share this singleton."""

    account_service: AccountService = field(default_factory=AccountService)
    ledger_service: LedgerService = field(default_factory=LedgerService)
    customer_service: CustomerService = field(default_factory=CustomerService)
    defense: DefenseOrchestrator = field(default_factory=DefenseOrchestrator)
    crypto: CryptoOrchestrator = field(default_factory=CryptoOrchestrator)
    rule_engine: RuleEngine = field(default_factory=RuleEngine)

    # Review queue: transaction_id → Transaction
    review_queue: dict[str, Transaction] = field(default_factory=dict)
    review_lock: threading.Lock = field(default_factory=threading.Lock)

    # PIN store: customer_id → pin
    _pins: dict[str, str] = field(default_factory=dict)

    # Demo credentials for client auto-populate
    _demo_accounts: list[dict[str, str]] = field(default_factory=list)

    # Stats counters
    request_count: int = 0
    start_time: float = field(default_factory=time.time)

    # Built in __post_init__
    transaction_service: TransactionService = field(init=False)
    payment_service: PaymentService = field(init=False)
    fraud_service: FraudIntegrationService = field(init=False)
    compliance_service: ComplianceService = field(init=False)

    def __post_init__(self) -> None:
        self.transaction_service = TransactionService(self.account_service, self.ledger_service)
        self.payment_service = PaymentService(
            self.account_service, self.transaction_service, self.ledger_service
        )
        self.fraud_service = FraudIntegrationService()
        self.compliance_service = ComplianceService()


# ─── Demo Seed Data ────────────────────────────────────────────────────────────


# Stable, human-readable demo IDs — never change across restarts
DEMO_CUSTOMERS = [
    {"id": "alice-001", "first_name": "Alice", "last_name": "Nakamoto", "email": "alice@demo.bank", "phone": "+14155551001", "pin": "1234"},
    {"id": "bob-002",   "first_name": "Bob",   "last_name": "Satoshi",  "email": "bob@demo.bank",   "phone": "+14155551002", "pin": "5678"},
    {"id": "carol-003", "first_name": "Carol", "last_name": "Finney",   "email": "carol@demo.bank", "phone": "+14155551003", "pin": "9012"},
]


def seed_demo_data(state: BankState) -> dict[str, Any]:
    """Seed 3 customers and 6 accounts with pre-funded balances."""
    import datetime

    seed_info: dict[str, Any] = {"customers": [], "accounts": []}
    created: list[Customer] = []

    for cd in DEMO_CUSTOMERS:
        # Create Customer directly with stable ID (bypass uuid generation)
        cust = Customer(
            id=cd["id"],
            first_name=cd["first_name"],
            last_name=cd["last_name"],
            email=cd["email"],
            phone=cd["phone"],
        )
        cust.kyc_status = KYCStatus.VERIFIED
        cust.risk_rating = RiskRating.LOW
        cust.sanctions_screened = True
        cust.kyc_verified_at = datetime.datetime.now(datetime.timezone.utc)

        # Register in customer service internal stores
        state.customer_service._customers[cust.id] = cust
        state.customer_service._emails[cust.email] = cust.id

        state._pins[cust.id] = cd["pin"]
        created.append(cust)

        demo_entry = {"customer_id": cust.id, "name": f"{cust.first_name} {cust.last_name}", "pin": cd["pin"]}
        seed_info["customers"].append(demo_entry)
        state._demo_accounts.append(demo_entry)

    account_configs = [
        (0, AccountType.CHECKING,          "10000.00"),
        (0, AccountType.SAVINGS,           "50000.00"),
        (1, AccountType.CHECKING,          "25000.00"),
        (1, AccountType.SAVINGS,          "100000.00"),
        (2, AccountType.BUSINESS_CHECKING, "500000.00"),
        (2, AccountType.CHECKING,          "15000.00"),
    ]

    for idx, acc_type, balance in account_configs:
        cust = created[idx]
        acc_id = str(uuid.uuid4())
        acc = Account(
            id=acc_id,
            customer_id=cust.id,
            account_number=Account.generate_account_number(),
            type=acc_type,
            status=AccountStatus.ACTIVE,
            balance=Decimal(balance),
            available_balance=Decimal(balance),
            currency="USD",
            daily_withdrawal_limit=Decimal("50000.00"),
        )
        state.account_service._accounts[acc_id] = acc
        state.account_service._account_numbers[acc.account_number] = acc_id
        seed_info["accounts"].append({
            "id": acc_id, "account_number": acc.account_number,
            "customer_id": cust.id, "type": acc_type.value, "balance": balance,
        })

    log.info("Seeded %d customers, %d accounts", len(created), len(seed_info["accounts"]))
    server_log.append(f"Seeded {len(created)} customers, {len(seed_info['accounts'])} accounts")
    return seed_info


# ─── Fraud Verification Pipeline ─────────────────────────────────────────────


def run_fraud_pipeline(state: BankState, transaction: Transaction, source_ip: str = "127.0.0.1") -> dict[str, Any]:
    amount = float(transaction.amount)

    envelope = {
        "deterministicScore": min(1.0, amount / 200000.0),
        "ruleSignals": [
            {"ruleId": "velocity-24h", "triggered": amount >= 100000.0, "weight": 1.0},
        ],
        "typologies": [
            {"name": "velocity",       "score": min(1.0, amount / 100000.0)},
            {"name": "amount-anomaly", "score": min(1.0, amount / 150000.0)},
        ],
    }

    rule_result = state.rule_engine.evaluate(envelope)
    fraud_result = state.fraud_service.evaluate_transaction(transaction)

    composite = 0.6 * rule_result.composite_score + 0.4 * fraud_result["fraud_score"]

    if state.defense.is_source_blocked(source_ip):
        composite = max(composite, 0.85)

    if composite >= 0.5:
        threat = ThreatEvent(
            event_type=ThreatType.SUSPICIOUS_VELOCITY,
            source_ip=source_ip,
            tenant_id=transaction.source_account_id or "",
        )
        state.defense.record_event(threat)

    return {
        "fraud_score": round(composite, 4),
        "rule_signals": [s.rule_id for s in rule_result.signals if s.triggered],
        "reasons": rule_result.reasons,
        "composite_score": composite,
    }


# ─── HTTP Handler ─────────────────────────────────────────────────────────────


def _json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict) -> None:
    body = json.dumps(payload, default=str).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.end_headers()
    handler.wfile.write(body)


MAX_REQUEST_BODY_BYTES = 64 * 1024


def _read_json_body(handler: BaseHTTPRequestHandler) -> dict | None:
    raw_length = handler.headers.get("Content-Length", "0")
    if not isinstance(raw_length, str) or re.fullmatch(r"(?:0|[1-9][0-9]{0,5})", raw_length) is None:
        handler.close_connection = True
        return None
    length = int(raw_length)
    if length <= 0:
        return None
    if length > MAX_REQUEST_BODY_BYTES:
        handler.close_connection = True
        return None
    try:
        raw_body = handler.rfile.read(length)
        if len(raw_body) != length:
            handler.close_connection = True
            return None
        data = json.loads(raw_body.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except (UnicodeDecodeError, json.JSONDecodeError, OSError):
        return None


def make_bank_handler(state: BankState):  # noqa: C901
    """Create the bank HTTP request handler class bound to state."""

    # URL patterns → method name
    ROUTES_GET: list[tuple[re.Pattern, str]] = [
        (re.compile(r"^/api/v1/health$"), "get_health"),
        (re.compile(r"^/api/v1/system/stats$"), "get_stats"),
        (re.compile(r"^/api/v1/system/customers$"), "get_customers"),
        (re.compile(r"^/api/v1/system/demo-accounts$"), "get_demo_accounts"),
        (re.compile(r"^/api/v1/accounts/([^/]+)/txns$"), "get_account_txns"),
        (re.compile(r"^/api/v1/accounts/([^/]+)/transactions$"), "get_account_txns"),
        (re.compile(r"^/api/v1/accounts/([^/]+)$"), "get_account"),
        (re.compile(r"^/api/v1/transactions/([^/]+)$"), "get_transaction"),
        (re.compile(r"^/api/v1/officer/queue$"), "get_officer_queue"),
        (re.compile(r"^/api/v1/defense/posture$"), "get_posture"),
        (re.compile(r"^/api/v1/defense/threats$"), "get_threats"),
        (re.compile(r"^/api/v1/ledger/integrity$"), "get_ledger_integrity"),
        (re.compile(r"^/api/v1/ledger/entries$"), "get_ledger_entries"),
    ]
    ROUTES_POST: list[tuple[re.Pattern, str]] = [
        (re.compile(r"^/api/v1/auth/customer$"), "post_auth_customer"),
        (re.compile(r"^/api/v1/transactions$"), "post_transaction"),
        (re.compile(r"^/api/v1/officer/approve/([^/]+)$"), "post_approve"),
        (re.compile(r"^/api/v1/officer/reject/([^/]+)$"), "post_reject"),
    ]

    class BankHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            log.debug(fmt % args)

        def _ok(self, payload: dict, status: int = 200) -> None:
            _json_response(self, status, payload)

        def _err(self, status: int, message: str, code: str = "error") -> None:
            _json_response(self, status, {"error": message, "code": code})

        def _dispatch(self, routes: list[tuple[re.Pattern, str]]) -> None:
            state.request_count += 1
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            self._qs = parse_qs(parsed.query)
            for pattern, method_name in routes:
                m = pattern.match(path)
                if m:
                    getattr(self, method_name)(*m.groups())
                    return
            self._err(404, f"Not found: {path}", "not_found")

        def do_GET(self) -> None:
            self._dispatch(ROUTES_GET)

        def do_POST(self) -> None:
            self._dispatch(ROUTES_POST)

        def do_OPTIONS(self) -> None:
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        # ── GET handlers ──────────────────────────────────────────────────────

        def get_health(self) -> None:
            self._ok({"status": "ok", "service": "veridian-bank", "version": "1.1.0"})

        def get_stats(self) -> None:
            posture = state.defense.security_posture()
            chain = state.ledger_service.global_chain
            self._ok({
                "server": "online",
                "uptime_seconds": round(time.time() - state.start_time, 1),
                "total_requests": state.request_count,
                "total_transactions": state.transaction_service.total_transactions,
                "review_queue_size": len(state.review_queue),
                "ledger_entries": chain.total_entries,
                "ledger_integrity": chain.verify_integrity(),
                "security_posture_score": posture.score,
                "security_grade": posture.grade,
                "fraud_stats": state.fraud_service.stats,
                "pqc_backend": state.crypto.pqc_backend_name,
                "timestamp": time.time(),
            })

        def get_customers(self) -> None:
            customers = state.customer_service.list_customers()
            result = []
            for c in customers:
                accounts = state.account_service.list_accounts(c.id)
                result.append({
                    "id": c.id,
                    "name": f"{c.first_name} {c.last_name}",
                    "email": c.email,
                    "kyc_status": c.kyc_status.value,
                    "risk_rating": c.risk_rating.value,
                    "accounts": [a.to_dict() for a in accounts],
                })
            self._ok({"customers": result})

        def get_demo_accounts(self) -> None:
            """Return demo credentials so clients can auto-populate login."""
            self._ok({"demo_accounts": state._demo_accounts})

        def get_account(self, account_id: str) -> None:
            try:
                acc = state.account_service.get_account(account_id)
                self._ok(acc.to_dict())
            except Exception as e:
                self._err(404, str(e), "account_not_found")

        def get_account_txns(self, account_id: str) -> None:
            try:
                limit = int(self._qs.get("limit", ["30"])[0])
            except ValueError:
                limit = 30
            txs = state.transaction_service.list_transactions(account_id, limit)
            self._ok({"transactions": [tx.to_dict() for tx in txs]})

        def get_transaction(self, tx_id: str) -> None:
            try:
                tx = state.transaction_service.get_transaction(tx_id)
                self._ok(tx.to_dict())
            except Exception as e:
                self._err(404, str(e), "transaction_not_found")

        def get_officer_queue(self) -> None:
            with state.review_lock:
                queue = [tx.to_dict() for tx in state.review_queue.values()]
            self._ok({"queue": queue, "count": len(queue)})

        def get_posture(self) -> None:
            posture = state.defense.security_posture()
            self._ok(posture.to_dict())

        def get_threats(self) -> None:
            patterns = state.defense.tracker.active_patterns
            self._ok({
                "patterns": [
                    {
                        "pattern_id": p.pattern_id,
                        "threat_type": p.threat_type.value,
                        "frequency": p.frequency,
                        "velocity": round(p.velocity, 2),
                        "threat_score": round(p.threat_score, 3),
                        "severity": p.severity.name,
                        "is_active": p.is_active,
                    }
                    for p in patterns
                ],
                "count": len(patterns),
            })

        def get_ledger_integrity(self) -> None:
            chain = state.ledger_service.global_chain
            verified = state.ledger_service.verify_integrity()
            head = chain.head_hash or ""
            self._ok({
                "integrity_verified": verified,
                "total_entries": chain.total_entries,
                "head_hash": (head[:16] + "…") if head else "—",
                "full_head_hash": head,
            })

        def get_ledger_entries(self) -> None:
            try:
                limit = int(self._qs.get("limit", ["20"])[0])
            except ValueError:
                limit = 20
            chain = state.ledger_service.global_chain
            entries = chain.entries[-limit:]
            self._ok({
                "entries": [e.to_dict() for e in reversed(entries)],
                "total": chain.total_entries,
            })

        # ── POST handlers ─────────────────────────────────────────────────────

        def post_auth_customer(self) -> None:
            body = _read_json_body(self)
            if not body:
                self._err(400, "Request body required", "missing_body")
                return
            cid = body.get("customer_id", "").strip()
            pin = body.get("pin", "").strip()
            if not cid or not pin:
                self._err(400, "customer_id and pin are required", "missing_fields")
                return

            # Check if customer exists
            try:
                cust = state.customer_service.get_customer(cid)
            except Exception:
                self._err(404, f"Customer '{cid}' not found", "customer_not_found")
                server_log.append(f"AUTH FAIL: customer '{cid}' not found")
                return

            # Check PIN
            if state._pins.get(cid) != pin:
                self._err(401, "Invalid PIN", "invalid_pin")
                server_log.append(f"AUTH FAIL: wrong PIN for '{cid}'")
                return

            accounts = [a.to_dict() for a in state.account_service.list_accounts(cid)]
            server_log.append(f"AUTH OK: {cust.first_name} {cust.last_name} ({cid})")
            self._ok({
                "customer_id": cid,
                "name": f"{cust.first_name} {cust.last_name}",
                "accounts": accounts,
                "token": secrets.token_hex(16),
            })

        def post_transaction(self) -> None:
            body = _read_json_body(self)
            if not body:
                self._err(400, "Request body required", "missing_body")
                return

            customer_id = body.get("customer_id", "")
            tx_type_str = body.get("transaction_type", "")
            amount_str = body.get("amount", "0")
            dest_acc = body.get("dest_account_id") or None
            src_acc = body.get("source_account_id") or None
            desc = body.get("description", "")
            idem_key = body.get("idempotency_key") or str(uuid.uuid4())

            try:
                amount = Decimal(str(amount_str))
            except Exception:
                self._err(400, f"Invalid amount: {amount_str}", "invalid_amount")
                return

            if amount <= Decimal("0"):
                self._err(400, "Amount must be positive", "invalid_amount")
                return

            tx_type_map = {
                "transfer": TransactionType.TRANSFER,
                "deposit": TransactionType.DEPOSIT,
                "withdrawal": TransactionType.WITHDRAWAL,
                "wire_out": TransactionType.WIRE_OUT,
                "wire_in": TransactionType.WIRE_IN,
                "internal_transfer": TransactionType.INTERNAL_TRANSFER,
            }
            tx_type = tx_type_map.get(tx_type_str)
            if not tx_type:
                self._err(400, f"Unknown transaction type: {tx_type_str}", "invalid_type")
                return

            try:
                transaction = state.transaction_service.create_transaction(
                    tx_type=tx_type,
                    amount=amount,
                    idempotency_key=idem_key,
                    source_account_id=src_acc,
                    dest_account_id=dest_acc,
                    description=desc,
                    metadata={"customer_id": customer_id},
                )
            except Exception as e:
                self._err(422, str(e), "transaction_creation_failed")
                return

            # Fraud pipeline
            source_ip = self.client_address[0] if self.client_address else "127.0.0.1"
            fraud = run_fraud_pipeline(state, transaction, source_ip)
            transaction.fraud_score = fraud["fraud_score"]
            transaction.fraud_reason = ", ".join(fraud["reasons"])
            score = fraud["composite_score"]

            if score >= 0.70:
                transaction.flag_fraud(score=score, decision="block", reason=f"Auto-blocked: score {score:.3f}")
                verdict = "blocked"
            elif score >= 0.40:
                transaction.mark_for_review()
                with state.review_lock:
                    state.review_queue[transaction.id] = transaction
                verdict = "review"
            else:
                try:
                    state.transaction_service.process_transaction(transaction)
                    verdict = "approved"
                except Exception as e:
                    verdict = "failed"
                    transaction.metadata["execution_error"] = str(e)

            server_log.append(f"TX {verdict.upper()}: ${amount} {tx_type_str} score={fraud['fraud_score']:.3f}")

            self._ok({
                "transaction_id": transaction.id,
                "status": transaction.status.value,
                "verdict": verdict,
                "fraud_score": fraud["fraud_score"],
                "message": f"Transaction {verdict}. Fraud score: {fraud['fraud_score']:.3f}",
            })

        def post_approve(self, tx_id: str) -> None:
            body = _read_json_body(self) or {}
            officer_id = body.get("officer_id", "OFFICER")
            reason = body.get("reason", "")

            with state.review_lock:
                tx = state.review_queue.get(tx_id)
            if not tx:
                self._err(404, "Transaction not in review queue", "not_in_queue")
                return

            try:
                tx.status = TransactionStatus.PENDING
                state.transaction_service.process_transaction(tx)
                tx.metadata["approved_by"] = officer_id
                tx.metadata["approval_reason"] = reason
                data = json.dumps(tx.to_dict(), default=str).encode()
                state.crypto.sign(data, key_id="officer-approval-key")
            except Exception as e:
                self._err(422, f"Execution failed: {e}", "execution_failed")
                return

            with state.review_lock:
                state.review_queue.pop(tx_id, None)

            server_log.append(f"APPROVED: TX {tx_id[:12]}… by {officer_id}")
            self._ok({"status": "approved", "transaction": tx.to_dict()})

        def post_reject(self, tx_id: str) -> None:
            body = _read_json_body(self) or {}
            officer_id = body.get("officer_id", "OFFICER")
            reason = body.get("reason", "Rejected")

            with state.review_lock:
                tx = state.review_queue.get(tx_id)
            if not tx:
                self._err(404, "Transaction not in review queue", "not_in_queue")
                return

            tx.fail(reason=f"Rejected by {officer_id}: {reason}")
            with state.review_lock:
                state.review_queue.pop(tx_id, None)

            server_log.append(f"REJECTED: TX {tx_id[:12]}… by {officer_id}: {reason}")
            self._ok({"status": "rejected", "transaction": tx.to_dict()})

    return BankHandler



# ─── Build & Main ─────────────────────────────────────────────────────────────


def build_server(host: str = "127.0.0.1", port: int = 8080) -> tuple[ThreadingHTTPServer, BankState, dict]:
    """Build the demo server on loopback only; it has no remote auth boundary."""
    try:
        bind_address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ValueError("Demo bank server must bind to a loopback IP address") from exc
    if not bind_address.is_loopback:
        raise ValueError("Demo bank server must bind to a loopback IP address")
    state = BankState()
    seed_info = seed_demo_data(state)

    handler_cls = make_bank_handler(state)

    class _Server(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 64

    server = _Server((host, port), handler_cls)
    log.info("Bank server ready at http://%s:%d", host, port)
    return server, state, seed_info


# ─── Server GUI Dashboard ────────────────────────────────────────────────────


def _run_gui_dashboard(server: ThreadingHTTPServer, state: BankState, seed_info: dict, port: int) -> None:
    """Tkinter-based server control dashboard."""
    import tkinter as tk
    from tkinter import scrolledtext

    BG = "#0A0C12"
    BG_CARD = "#12151F"
    FG = "#E8ECF4"
    FG_DIM = "#5A6070"
    CYAN = "#00D9FF"
    GREEN = "#00FF87"
    YELLOW = "#FFCA28"
    RED = "#FF4444"
    TEAL = "#06B6D4"
    PURPLE = "#A855F7"

    def _ff() -> str:
        return "Segoe UI" if sys.platform == "win32" else "SF Pro Display" if sys.platform == "darwin" else "DejaVu Sans"

    def _font(sz: int = 10, bold: bool = False) -> tuple:
        return (_ff(), sz, "bold") if bold else (_ff(), sz)

    root = tk.Tk()
    root.title("◈ VERIDIAN — Bank Server Dashboard")
    root.geometry("900x680")
    root.minsize(780, 580)
    root.configure(bg=BG)

    # ── Top bar
    topbar = tk.Frame(root, bg="#0D1018", height=50)
    topbar.pack(fill=tk.X)
    topbar.pack_propagate(False)
    tk.Label(topbar, text="◈  VERIDIAN BANK SERVER", font=_font(14, True), bg="#0D1018", fg=CYAN).pack(side=tk.LEFT, padx=20, pady=12)

    status_lbl = tk.Label(topbar, text="● RUNNING", font=_font(10, True), bg="#0D1018", fg=GREEN)
    status_lbl.pack(side=tk.LEFT, padx=10)

    port_lbl = tk.Label(topbar, text=f"Port: {port}", font=_font(9), bg="#0D1018", fg=FG_DIM)
    port_lbl.pack(side=tk.LEFT, padx=10)

    clock_lbl = tk.Label(topbar, text="", font=_font(9), bg="#0D1018", fg=FG_DIM)
    clock_lbl.pack(side=tk.RIGHT, padx=20)

    def _tick():
        clock_lbl.config(text=time.strftime("%Y-%m-%d  %H:%M:%S"))
        root.after(1000, _tick)
    _tick()

    # ── Metrics row
    metrics = tk.Frame(root, bg=BG)
    metrics.pack(fill=tk.X, padx=16, pady=(10, 4))

    metric_labels: dict[str, tk.Label] = {}

    def _metric(parent: tk.Frame, title: str, key: str, color: str = FG) -> None:
        card = tk.Frame(parent, bg=BG_CARD, width=140)
        card.pack(side=tk.LEFT, padx=4, fill=tk.X, expand=True)
        tk.Label(card, text=title, font=_font(8), bg=BG_CARD, fg=FG_DIM, pady=6, padx=10).pack(anchor=tk.W)
        lbl = tk.Label(card, text="0", font=(_ff(), 22, "bold"), bg=BG_CARD, fg=color, padx=10, pady=2)
        lbl.pack(anchor=tk.W)
        metric_labels[key] = lbl

    _metric(metrics, "REQUESTS", "requests", TEAL)
    _metric(metrics, "TRANSACTIONS", "txns", CYAN)
    _metric(metrics, "REVIEW QUEUE", "queue", YELLOW)
    _metric(metrics, "LEDGER ENTRIES", "ledger", PURPLE)
    _metric(metrics, "SECURITY", "grade", GREEN)

    # ── Second row: uptime + integrity
    row2 = tk.Frame(root, bg=BG)
    row2.pack(fill=tk.X, padx=16, pady=4)

    _metric(row2, "UPTIME", "uptime", FG_DIM)
    _metric(row2, "LEDGER INTEGRITY", "integrity", GREEN)
    _metric(row2, "BLOCKED IPs", "blocked", RED)
    _metric(row2, "ACTIVE THREATS", "threats", RED)
    _metric(row2, "PQC BACKEND", "pqc", TEAL)

    # ── Demo credentials
    demo_frame = tk.Frame(root, bg=BG_CARD)
    demo_frame.pack(fill=tk.X, padx=16, pady=(8, 4))
    tk.Label(demo_frame, text="  DEMO CREDENTIALS", font=_font(9, True), bg=BG_CARD, fg=FG_DIM, pady=6).pack(anchor=tk.W)
    for c in seed_info["customers"]:
        name = c.get("name", "")
        cid = c.get("customer_id") or c.get("id", "")
        pin = c.get("pin", "")
        tk.Label(
            demo_frame,
            text=f"    {name}   •   ID: {cid}   •   PIN: {pin}",
            font=("Consolas" if sys.platform == "win32" else "Courier", 9),
            bg=BG_CARD, fg=CYAN, pady=2,
        ).pack(anchor=tk.W)
    tk.Frame(demo_frame, height=6, bg=BG_CARD).pack()

    # ── Log tail
    tk.Label(root, text="  SERVER LOG", font=_font(9, True), bg=BG, fg=FG_DIM).pack(anchor=tk.W, padx=16, pady=(8, 2))
    log_text = scrolledtext.ScrolledText(
        root, bg="#080A10", fg=TEAL,
        font=("Consolas" if sys.platform == "win32" else "Courier", 9),
        height=12, bd=0, wrap=tk.WORD, state=tk.DISABLED,
    )
    log_text.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0, 8))

    # ── Bottom bar with shutdown button
    bottom = tk.Frame(root, bg=BG, height=44)
    bottom.pack(fill=tk.X, padx=16, pady=(0, 10))

    def _shutdown() -> None:
        status_lbl.config(text="● STOPPING…", fg=YELLOW)
        root.update()
        server_log.append("Server shutdown requested")
        threading.Thread(target=server.shutdown, daemon=True).start()
        root.after(500, root.destroy)

    tk.Button(
        bottom, text="⏻  SHUTDOWN SERVER", command=_shutdown,
        bg=RED, fg=FG, font=_font(10, True),
        relief=tk.FLAT, padx=20, pady=8, cursor="hand2",
    ).pack(side=tk.RIGHT)

    # ── Refresh loop
    def _refresh() -> None:
        try:
            uptime = time.time() - state.start_time
            h, rem = divmod(int(uptime), 3600)
            m, s = divmod(rem, 60)
            metric_labels["uptime"].config(text=f"{h:02d}:{m:02d}:{s:02d}")
            metric_labels["requests"].config(text=str(state.request_count))
            metric_labels["txns"].config(text=str(state.transaction_service.total_transactions))
            metric_labels["queue"].config(text=str(len(state.review_queue)))

            chain = state.ledger_service.global_chain
            metric_labels["ledger"].config(text=str(chain.total_entries))

            integrity = state.ledger_service.verify_integrity()
            metric_labels["integrity"].config(
                text="✓ INTACT" if integrity else "✗ BROKEN",
                fg=GREEN if integrity else RED,
            )

            posture = state.defense.security_posture()
            metric_labels["grade"].config(text=posture.grade)
            metric_labels["threats"].config(text=str(posture.active_threats))
            metric_labels["blocked"].config(text=str(posture.blocked_sources))
            metric_labels["pqc"].config(text=state.crypto.pqc_backend_name[:12])

            # Update log
            lines = server_log.lines(50)
            log_text.config(state=tk.NORMAL)
            log_text.delete("1.0", tk.END)
            log_text.insert(tk.END, "\n".join(lines))
            log_text.see(tk.END)
            log_text.config(state=tk.DISABLED)
        except Exception:
            pass
        root.after(2000, _refresh)

    _refresh()

    root.protocol("WM_DELETE_WINDOW", _shutdown)
    root.mainloop()


# ─── Headless Terminal Mode ───────────────────────────────────────────────────


def _run_headless(server: ThreadingHTTPServer, state: BankState, seed_info: dict, port: int) -> None:
    """Terminal-only mode with periodic status prints."""
    print("\n" + "═" * 62)
    print("  ◈  VERIDIAN BANK SERVER  ◈  v1.1.0")
    print("═" * 62)
    print(f"  REST API:  http://localhost:{port}/api/v1")
    print("\n  Demo Credentials (use in Customer Client):")
    for c in seed_info["customers"]:
        name = c.get("name", "")
        cid = c.get("customer_id") or c.get("id", "")
        pin = c.get("pin", "")
        print(f"    {cid}  PIN: {pin}  ({name})")
    print("\n  Officer Console: python -m veridian.officer_app")
    print("  Customer Client: python -m veridian.customer_app")
    print("═" * 62 + "\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Server shutting down")
        server.shutdown()


# ─── Entry Point ──────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="Veridian Bank Server")
    parser.add_argument("--headless", action="store_true", help="Run without GUI (terminal only)")
    parser.add_argument("--port", type=int, default=None, help="Server port (default: 8080 or DEUS_BANK_PORT)")
    args = parser.parse_args()

    port = args.port or int(os.environ.get("DEUS_BANK_PORT", "8080"))
    server, state, seed_info = build_server(port=port)

    # Start HTTP server in background thread
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    server_log.append(f"Server started on port {port}")

    if args.headless:
        _run_headless(server, state, seed_info, port)
    else:
        try:
            _run_gui_dashboard(server, state, seed_info, port)
        except Exception:
            # No display available, fall back to headless
            log.info("No display available, falling back to headless mode")
            _run_headless(server, state, seed_info, port)


if __name__ == "__main__":
    main()
