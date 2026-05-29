"""Deus Oculus — Bank Officer Desktop Application.

Premium dark-mode Tkinter GUI for bank compliance officers.
Four-panel interface:
  ① Transaction Review Queue   — Approve / Reject pending transactions
  ② Security Posture Dashboard — Real-time defense grade + threat metrics
  ③ Attack Surface Monitor     — Live threat event feed with severity
  ④ Ledger Audit               — Hash-chain integrity + recent entries

Keyboard shortcuts:
  Enter/Return  — Approve selected transaction
  Delete        — Reject selected transaction
  F5            — Force refresh

Connects to the Deus Oculus Bank Server via REST polling (no external deps).
Auto-refreshes every 3 seconds.

Configuration:
  DEUS_BANK_SERVER_URL=http://host:port  (default: http://localhost:8080)
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
from tkinter import messagebox, scrolledtext, simpledialog, ttk
from typing import Any

# ─── Color Palette ────────────────────────────────────────────────────────────
BG_BASE = "#08090E"
BG_PANEL = "#0F1117"
BG_CARD = "#151822"
BG_ROW_ALT = "#1A1D29"
BG_SELECTED = "#1E2A3A"
FG_WHITE = "#F0F4FF"
FG_LIGHT = "#C8D0E7"
FG_DIM = "#6B7280"
FG_MUTED = "#374151"
ACCENT_CYAN = "#00D9FF"
ACCENT_TEAL = "#06B6D4"
ACCENT_GREEN = "#00FF87"
ACCENT_GREEN_DIM = "#10B981"
ACCENT_YELLOW = "#FFCA28"
ACCENT_ORANGE = "#FF8C00"
ACCENT_RED = "#FF4444"
ACCENT_PURPLE = "#A855F7"
ACCENT_BLUE = "#3B82F6"
BORDER = "#1E2235"
BORDER_BRIGHT = "#2A3148"

FONT_WIN = "Segoe UI"
FONT_MAC = "SF Pro Display"
FONT_NIX = "DejaVu Sans"

# Grade color map
GRADE_COLORS = {
    "A+": ACCENT_GREEN, "A": ACCENT_GREEN, "A-": ACCENT_GREEN_DIM,
    "B+": ACCENT_TEAL, "B": ACCENT_TEAL, "B-": ACCENT_TEAL,
    "C": ACCENT_YELLOW, "D": ACCENT_ORANGE, "F": ACCENT_RED,
}

SEVERITY_COLORS = {
    "LOW": FG_DIM, "MEDIUM": ACCENT_YELLOW, "HIGH": ACCENT_ORANGE, "CRITICAL": ACCENT_RED,
}

STATUS_COLORS = {
    "completed": ACCENT_GREEN, "approved": ACCENT_GREEN,
    "pending": ACCENT_YELLOW, "requires_review": ACCENT_YELLOW,
    "blocked": ACCENT_RED, "flagged_fraud": ACCENT_RED,
    "failed": ACCENT_RED, "rejected": ACCENT_RED,
    "reversed": ACCENT_PURPLE, "cancelled": FG_DIM,
}


def _ff() -> str:
    if sys.platform == "win32":
        return FONT_WIN
    if sys.platform == "darwin":
        return FONT_MAC
    return FONT_NIX


def _font(size: int = 10, bold: bool = False, italic: bool = False) -> tuple:
    styles = []
    if bold:
        styles.append("bold")
    if italic:
        styles.append("italic")
    return (_ff(), size, " ".join(styles)) if styles else (_ff(), size)


# ─── Server Client (urllib, no deps) ─────────────────────────────────────────


class BankServerClient:
    """Simple REST client using stdlib urllib."""

    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = (base_url or os.environ.get("DEUS_BANK_SERVER_URL", "http://localhost:8080")).rstrip("/")
        self.timeout = 5

    def _get(self, path: str) -> dict[str, Any] | None:
        try:
            req = urllib.request.Request(
                f"{self.base_url}{path}",
                headers={"Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode())  # type: ignore[no-any-return]
        except urllib.error.HTTPError as e:
            try:
                return {"_http_error": True, "_status": e.code, **json.loads(e.read().decode())}
            except Exception:
                return {"_http_error": True, "_status": e.code, "error": str(e)}
        except Exception:
            return None

    def _post(self, path: str, body: dict) -> dict[str, Any] | None:
        try:
            data = json.dumps(body).encode()
            req = urllib.request.Request(
                f"{self.base_url}{path}",
                data=data,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode())  # type: ignore[no-any-return]
        except urllib.error.HTTPError as e:
            try:
                return {"_http_error": True, "_status": e.code, **json.loads(e.read().decode())}
            except Exception:
                return {"_http_error": True, "_status": e.code, "error": str(e)}
        except Exception:
            return None

    def is_alive(self) -> bool:
        result = self._get("/api/v1/health")
        return result is not None and not result.get("_http_error")

    def get_review_queue(self) -> list[dict]:
        data = self._get("/api/v1/officer/queue")
        if data and not data.get("_http_error"):
            return list(data.get("queue", []))
        return []

    def get_defense_posture(self) -> dict | None:
        data = self._get("/api/v1/defense/posture")
        if data and not data.get("_http_error"):
            return data
        return None

    def get_threats(self) -> list[dict]:
        data = self._get("/api/v1/defense/threats")
        if data and not data.get("_http_error"):
            return list(data.get("patterns", []))
        return []

    def get_ledger_integrity(self) -> dict | None:
        data = self._get("/api/v1/ledger/integrity")
        if data and not data.get("_http_error"):
            return data
        return None

    def get_ledger_entries(self, limit: int = 15) -> list[dict]:
        data = self._get(f"/api/v1/ledger/entries?limit={limit}")
        if data and not data.get("_http_error"):
            return list(data.get("entries", []))
        return []

    def get_stats(self) -> dict | None:
        data = self._get("/api/v1/system/stats")
        if data and not data.get("_http_error"):
            return data
        return None

    def approve_transaction(self, tx_id: str, officer_id: str, reason: str) -> dict | None:
        return self._post(f"/api/v1/officer/approve/{tx_id}", {
            "officer_id": officer_id, "reason": reason,
        })

    def reject_transaction(self, tx_id: str, officer_id: str, reason: str) -> dict | None:
        return self._post(f"/api/v1/officer/reject/{tx_id}", {
            "officer_id": officer_id, "reason": reason,
        })


# ─── Connection Screen ───────────────────────────────────────────────────────


class ConnectionScreen:
    """Initial screen that waits for server connection before showing the main app."""

    def __init__(self, root: tk.Tk, on_connected: Any) -> None:
        self.root = root
        self.on_connected = on_connected
        self.client = BankServerClient()
        self._build()
        self._try_connect()

    def _build(self) -> None:
        self.root.title("◈ DEUS OCULUS  ◈  Bank Officer Console")
        self.root.geometry("500x300")
        self.root.configure(bg=BG_BASE)
        self.root.resizable(False, False)

        self._frame = tk.Frame(self.root, bg=BG_BASE)
        self._frame.pack(expand=True, fill=tk.BOTH, padx=40, pady=40)

        tk.Label(self._frame, text="◈", font=(_ff(), 36, "bold"), bg=BG_BASE, fg=ACCENT_CYAN).pack(pady=(0, 5))
        tk.Label(self._frame, text="OFFICER CONSOLE", font=(_ff(), 16, "bold"), bg=BG_BASE, fg=FG_WHITE).pack()

        self._status_lbl = tk.Label(self._frame, text=f"Connecting to {self.client.base_url}…", font=_font(10, italic=True), bg=BG_BASE, fg=ACCENT_YELLOW)
        self._status_lbl.pack(pady=(15, 10))

        self._progress = ttk.Progressbar(self._frame, mode="indeterminate", length=300)
        self._progress.pack(pady=5)
        self._progress.start(15)

        btn_frame = tk.Frame(self._frame, bg=BG_BASE)
        btn_frame.pack(pady=(15, 0))

        self._retry_btn = tk.Button(
            btn_frame, text="🔄  Retry", command=self._try_connect,
            bg=BG_CARD, fg=ACCENT_TEAL, font=_font(9), relief=tk.FLAT, padx=15, pady=5, cursor="hand2",
        )

        self._cfg_btn = tk.Button(
            btn_frame, text="⚙  Server URL", command=self._config_url,
            bg=BG_CARD, fg=FG_DIM, font=_font(9), relief=tk.FLAT, padx=15, pady=5, cursor="hand2",
        )
        self._cfg_btn.pack(side=tk.LEFT, padx=5)

    def _try_connect(self) -> None:
        self._status_lbl.config(text=f"Connecting to {self.client.base_url}…", fg=ACCENT_YELLOW)
        self._progress.start(15)
        self._retry_btn.pack_forget()

        def _check() -> None:
            for _attempt in range(5):
                if self.client.is_alive():
                    self.root.after(0, self._on_success)
                    return
                time.sleep(1)
            self.root.after(0, self._on_fail)

        threading.Thread(target=_check, daemon=True).start()

    def _on_success(self) -> None:
        self._progress.stop()
        self._status_lbl.config(text="✓ Connected", fg=ACCENT_GREEN)
        self.root.after(300, lambda: self.on_connected(self.client))

    def _on_fail(self) -> None:
        self._progress.stop()
        self._status_lbl.config(text=f"✗ Server offline: {self.client.base_url}", fg=ACCENT_RED)
        self._retry_btn.pack(side=tk.LEFT, padx=5)

    def _config_url(self) -> None:
        url = simpledialog.askstring("Server URL", "Enter bank server URL:", initialvalue=self.client.base_url, parent=self.root)
        if url and url.strip():
            self.client = BankServerClient(url.strip())
            self._try_connect()


# ─── Main Application ─────────────────────────────────────────────────────────


class OfficerApp:
    REFRESH_INTERVAL_MS = 3000
    OFFICER_ID = "OFFICER-001"

    def __init__(self, root: tk.Tk, client: BankServerClient) -> None:
        self.root = root
        self.client = client
        self.msg_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._selected_tx_id: str | None = None
        self._selected_tx_data: dict | None = None

        # Data state
        self._review_queue: list[dict] = []
        self._threats: list[dict] = []
        self._ledger_entries: list[dict] = []
        self._posture: dict = {}
        self._stats: dict = {}
        self._connected = False

        self._configure_window()
        self._build_ui()
        self._bind_keys()
        self._start_refresh_loop()

    def _configure_window(self) -> None:
        self.root.title("◈ DEUS OCULUS  ◈  Bank Officer Console")
        self.root.geometry("1400x900")
        self.root.minsize(1200, 780)
        self.root.configure(bg=BG_BASE)

        # Logo
        try:
            from pathlib import Path
            logo = Path(__file__).resolve().parent / "static" / "deus_oculus_logo.png"
            if logo.exists():
                img = tk.PhotoImage(file=str(logo))
                self.root.iconphoto(False, img)
                self._logo_ref = img
        except Exception:
            pass

    def _bind_keys(self) -> None:
        """Bind keyboard shortcuts."""
        self.root.bind("<Return>", lambda e: self._approve_selected())
        self.root.bind("<Delete>", lambda e: self._reject_selected())
        self.root.bind("<F5>", lambda e: self._force_refresh())

    def _force_refresh(self) -> None:
        """Trigger an immediate data refresh."""
        threading.Thread(target=self._fetch_data, daemon=True).start()

    # ─── UI Construction ──────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        # Top bar
        self._build_topbar()

        # Main content — 2×2 grid
        body = tk.Frame(self.root, bg=BG_BASE)
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=3)
        body.rowconfigure(1, weight=2)

        # Panel ① — Transaction Queue (top-left, big)
        self._build_queue_panel(body)

        # Panel ② — Defense Posture (top-right)
        self._build_posture_panel(body)

        # Panel ③ — Attack Surface (bottom-left)
        self._build_threat_panel(body)

        # Panel ④ — Ledger Audit (bottom-right)
        self._build_ledger_panel(body)

    def _build_topbar(self) -> None:
        bar = tk.Frame(self.root, bg=BG_PANEL, height=56)
        bar.pack(fill=tk.X)
        bar.pack_propagate(False)

        left = tk.Frame(bar, bg=BG_PANEL)
        left.pack(side=tk.LEFT, padx=20)

        tk.Label(
            left, text="◈  DEUS OCULUS  OFFICER CONSOLE",
            font=_font(13, bold=True), bg=BG_PANEL, fg=ACCENT_CYAN,
        ).pack(side=tk.LEFT, pady=16)

        tk.Label(
            left, text="  •  Compliance & Risk Management Platform v1.1",
            font=_font(9, italic=True), bg=BG_PANEL, fg=FG_DIM,
        ).pack(side=tk.LEFT, pady=16)

        right = tk.Frame(bar, bg=BG_PANEL)
        right.pack(side=tk.RIGHT, padx=20)

        # Shortcut hints
        tk.Label(
            right, text="Enter=Approve  Del=Reject  F5=Refresh",
            font=_font(8), bg=BG_PANEL, fg=FG_MUTED, padx=10,
        ).pack(side=tk.LEFT)

        # Connection dot
        self._conn_dot = tk.Label(right, text="●", font=_font(14), bg=BG_PANEL, fg=ACCENT_GREEN)
        self._conn_dot.pack(side=tk.LEFT)
        self._conn_lbl = tk.Label(right, text=" LIVE", font=_font(9, bold=True), bg=BG_PANEL, fg=ACCENT_GREEN)
        self._conn_lbl.pack(side=tk.LEFT)

        # Clock
        self._clock_lbl = tk.Label(right, text="", font=_font(9), bg=BG_PANEL, fg=FG_DIM, padx=20)
        self._clock_lbl.pack(side=tk.LEFT)
        self._tick_clock()

        # Officer ID badge
        tk.Label(
            right, text=f"  [{self.OFFICER_ID}]",
            font=_font(9, bold=True), bg=BG_PANEL, fg=ACCENT_PURPLE, padx=10,
        ).pack(side=tk.LEFT)

    def _tick_clock(self) -> None:
        self._clock_lbl.config(text=time.strftime("  %Y-%m-%d  %H:%M:%S"))
        self.root.after(1000, self._tick_clock)

    def _card(self, parent: tk.Widget, title: str, **grid_kw: Any) -> tk.Frame:
        """Create a styled panel card."""
        outer = tk.Frame(parent, bg=BORDER, bd=0)
        outer.grid(**grid_kw, padx=6, pady=6, sticky="nsew")

        header = tk.Frame(outer, bg=BG_CARD, pady=0)
        header.pack(fill=tk.X)

        tk.Frame(header, bg=ACCENT_CYAN, width=3).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(
            header, text=f"  {title}",
            font=_font(10, bold=True), bg=BG_CARD, fg=FG_WHITE, pady=10,
        ).pack(side=tk.LEFT)

        body = tk.Frame(outer, bg=BG_PANEL)
        body.pack(fill=tk.BOTH, expand=True)
        return body

    # ─── Panel ①: Transaction Queue ──────────────────────────────────────────

    def _build_queue_panel(self, parent: tk.Frame) -> None:
        panel = self._card(parent, "①  TRANSACTION REVIEW QUEUE", row=0, column=0)

        # Action buttons bar
        btn_bar = tk.Frame(panel, bg=BG_PANEL)
        btn_bar.pack(fill=tk.X, padx=10, pady=8)

        self._queue_count_lbl = tk.Label(
            btn_bar, text="0 pending", font=_font(9, bold=True),
            bg=BG_PANEL, fg=ACCENT_YELLOW,
        )
        self._queue_count_lbl.pack(side=tk.LEFT, padx=5)

        self._approve_btn = tk.Button(
            btn_bar, text="✔  APPROVE  [Enter]",
            command=self._approve_selected,
            bg=ACCENT_GREEN_DIM, fg=BG_BASE,
            font=_font(9, bold=True),
            relief=tk.FLAT, padx=16, pady=5, cursor="hand2",
            state=tk.DISABLED,
        )
        self._approve_btn.pack(side=tk.RIGHT, padx=4)

        self._reject_btn = tk.Button(
            btn_bar, text="✘  REJECT  [Del]",
            command=self._reject_selected,
            bg=ACCENT_RED, fg=FG_WHITE,
            font=_font(9, bold=True),
            relief=tk.FLAT, padx=16, pady=5, cursor="hand2",
            state=tk.DISABLED,
        )
        self._reject_btn.pack(side=tk.RIGHT, padx=4)

        # Table header
        hdr = tk.Frame(panel, bg=BG_CARD)
        hdr.pack(fill=tk.X, padx=10)
        for col, w in [("TXN ID", 18), ("TYPE", 10), ("AMOUNT", 11), ("SENDER → RECEIVER", 28), ("SCORE", 8), ("RISK", 9)]:
            tk.Label(hdr, text=col, font=_font(8, bold=True), bg=BG_CARD, fg=FG_DIM,
                     width=w, anchor=tk.W).pack(side=tk.LEFT, pady=4, padx=2)

        # Scrollable rows frame
        scroll_frame = tk.Frame(panel, bg=BG_PANEL)
        scroll_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(2, 2))

        canvas = tk.Canvas(scroll_frame, bg=BG_PANEL, highlightthickness=0)
        scrollbar = ttk.Scrollbar(scroll_frame, orient="vertical", command=canvas.yview)
        self._queue_inner = tk.Frame(canvas, bg=BG_PANEL)
        self._queue_inner.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.create_window((0, 0), window=self._queue_inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._queue_canvas = canvas

        # Transaction detail panel (shown when a row is selected)
        self._detail_frame = tk.Frame(panel, bg=BG_CARD)
        self._detail_frame.pack(fill=tk.X, padx=10, pady=(2, 10))
        self._detail_lbl = tk.Label(
            self._detail_frame, text="Select a transaction to view details",
            font=_font(9, italic=True), bg=BG_CARD, fg=FG_DIM,
            wraplength=600, justify=tk.LEFT, padx=12, pady=8,
        )
        self._detail_lbl.pack(fill=tk.X)

    def _render_queue(self, queue_items: list[dict]) -> None:
        # Clear existing rows
        for widget in self._queue_inner.winfo_children():
            widget.destroy()

        count = len(queue_items)
        self._queue_count_lbl.config(text=f"{count} pending")

        if count == 0:
            tk.Label(
                self._queue_inner, text="No transactions pending review",
                font=_font(10, italic=True), bg=BG_PANEL, fg=FG_DIM, pady=20,
            ).pack()
            return

        for i, tx in enumerate(queue_items):
            tx_id = tx.get("id", "")[:12] + "…"
            full_id = tx.get("id", "")
            amount = tx.get("amount", "0.00")
            currency = tx.get("currency", "USD")
            tx_type = tx.get("type", "").replace("_", " ").upper()
            sender = (tx.get("source_account_id") or "EXTERNAL")[:12]
            receiver = (tx.get("dest_account_id") or "EXTERNAL")[:12]
            score = tx.get("fraud_score")
            score_str = f"{score:.3f}" if score is not None else "—"
            score_val = float(score) if score is not None else 0.0

            # Risk badge
            if score_val >= 0.6:
                risk, risk_color = "HIGH", ACCENT_ORANGE
            elif score_val >= 0.4:
                risk, risk_color = "MEDIUM", ACCENT_YELLOW
            else:
                risk, risk_color = "LOW", ACCENT_GREEN_DIM

            is_selected = full_id == self._selected_tx_id
            row_bg = BG_SELECTED if is_selected else (BG_CARD if i % 2 == 0 else BG_ROW_ALT)

            row = tk.Frame(self._queue_inner, bg=row_bg, cursor="hand2")
            row.pack(fill=tk.X, pady=1)
            row.bind("<Button-1>", lambda e, fid=full_id, txd=tx: self._select_tx(fid, txd))  # type: ignore[misc]

            _row_full_id = full_id
            _row_tx = tx

            def _lbl(text: str, width: int, color: str = FG_LIGHT, row_widget: tk.Frame = row, rbg: str = row_bg, _fid: str = _row_full_id, _txd: dict = _row_tx) -> None:
                lbl = tk.Label(row_widget, text=text, font=_font(9), bg=rbg, fg=color,
                         width=width, anchor=tk.W)
                lbl.pack(side=tk.LEFT, padx=2, pady=6)
                lbl.bind("<Button-1>", lambda e, fid=_fid, txd=_txd: self._select_tx(fid, txd))  # type: ignore[misc]

            _lbl(tx_id, 18)
            _lbl(tx_type, 10, ACCENT_TEAL)
            _lbl(f"{amount} {currency}", 11, FG_WHITE)
            _lbl(f"{sender} → {receiver}", 28, FG_LIGHT)
            _lbl(score_str, 8, ACCENT_ORANGE if score_val >= 0.5 else FG_LIGHT)
            _lbl(risk, 9, risk_color)

            # Highlight selected row
            if is_selected:
                row.config(highlightbackground=ACCENT_CYAN, highlightthickness=1, relief=tk.RIDGE)

    def _select_tx(self, tx_id: str, tx_data: dict) -> None:
        self._selected_tx_id = tx_id
        self._selected_tx_data = tx_data
        self._approve_btn.config(state=tk.NORMAL)
        self._reject_btn.config(state=tk.NORMAL)
        self._render_queue(self._review_queue)
        self._render_detail(tx_data)

    def _render_detail(self, tx: dict) -> None:
        """Show details for the selected transaction."""
        tx_id = tx.get("id", "—")
        amount = tx.get("amount", "0.00")
        currency = tx.get("currency", "USD")
        tx_type = tx.get("type", "").replace("_", " ").title()
        desc = tx.get("description", "—") or "—"
        score = tx.get("fraud_score")
        reason = tx.get("fraud_reason", "") or "—"
        sender = tx.get("source_account_id", "EXTERNAL") or "EXTERNAL"
        receiver = tx.get("dest_account_id", "EXTERNAL") or "EXTERNAL"
        created = (tx.get("created_at") or "—")[:19]
        meta = tx.get("metadata", {})
        cust = meta.get("customer_id", "—") if meta else "—"

        detail_text = (
            f"TX ID: {tx_id}\n"
            f"Type: {tx_type}   |   Amount: ${float(str(amount or '0')):,.2f} {currency}\n"
            f"From: {sender}   →   To: {receiver}\n"
            f"Customer: {cust}   |   Created: {created}\n"
            f"Description: {desc}\n"
            f"Fraud Score: {score:.3f}   |   Fraud Reasons: {reason}"
        )
        self._detail_lbl.config(text=detail_text, fg=FG_LIGHT)

    def _approve_selected(self) -> None:
        if not self._selected_tx_id:
            return
        reason = simpledialog.askstring(
            "Approve Transaction",
            "Approval note (optional):",
            parent=self.root,
        ) or "Approved by officer"

        tx_id = self._selected_tx_id

        def _do() -> None:
            result = self.client.approve_transaction(tx_id, self.OFFICER_ID, reason)
            if result and not result.get("_http_error"):
                self.msg_queue.put(("toast", f"✔ Transaction approved: {tx_id[:12]}…"))
            else:
                err = result.get("error", "Unknown error") if result else "Server unreachable"
                self.msg_queue.put(("error", f"Failed to approve: {err}"))

        self._selected_tx_id = None
        self._selected_tx_data = None
        self._approve_btn.config(state=tk.DISABLED)
        self._reject_btn.config(state=tk.DISABLED)
        threading.Thread(target=_do, daemon=True).start()

    def _reject_selected(self) -> None:
        if not self._selected_tx_id:
            return
        reason = simpledialog.askstring(
            "Reject Transaction",
            "Rejection reason (required):",
            parent=self.root,
        )
        if not reason:
            return

        tx_id = self._selected_tx_id

        def _do() -> None:
            result = self.client.reject_transaction(tx_id, self.OFFICER_ID, reason)
            if result and not result.get("_http_error"):
                self.msg_queue.put(("toast", f"✘ Transaction rejected: {tx_id[:12]}…"))
            else:
                err = result.get("error", "Unknown error") if result else "Server unreachable"
                self.msg_queue.put(("error", f"Failed to reject: {err}"))

        self._selected_tx_id = None
        self._selected_tx_data = None
        self._approve_btn.config(state=tk.DISABLED)
        self._reject_btn.config(state=tk.DISABLED)
        threading.Thread(target=_do, daemon=True).start()

    # ─── Panel ②: Defense Posture ─────────────────────────────────────────────

    def _build_posture_panel(self, parent: tk.Frame) -> None:
        panel = self._card(parent, "②  SECURITY POSTURE DASHBOARD", row=0, column=1)

        # Big grade display
        grade_frame = tk.Frame(panel, bg=BG_PANEL)
        grade_frame.pack(fill=tk.X, padx=20, pady=(15, 5))

        self._grade_lbl = tk.Label(
            grade_frame, text="—",
            font=(_ff(), 52, "bold"), bg=BG_PANEL, fg=FG_DIM,
        )
        self._grade_lbl.pack(side=tk.LEFT)

        right_metrics = tk.Frame(grade_frame, bg=BG_PANEL)
        right_metrics.pack(side=tk.LEFT, padx=20, fill=tk.Y)

        self._score_lbl = tk.Label(right_metrics, text="Score: —", font=_font(11, bold=True), bg=BG_PANEL, fg=FG_WHITE)
        self._score_lbl.pack(anchor=tk.W)
        self._posture_sub = tk.Label(right_metrics, text="Connecting to server…", font=_font(9, italic=True), bg=BG_PANEL, fg=FG_DIM)
        self._posture_sub.pack(anchor=tk.W, pady=3)

        # Posture bar
        bar_frame = tk.Frame(panel, bg=BG_PANEL)
        bar_frame.pack(fill=tk.X, padx=20, pady=5)
        tk.Label(bar_frame, text="Security Score", font=_font(8), bg=BG_PANEL, fg=FG_DIM).pack(anchor=tk.W)

        style = ttk.Style()
        style.theme_use("default")
        style.configure("Posture.Horizontal.TProgressbar", troughcolor=BG_BASE, background=ACCENT_GREEN, thickness=12, borderwidth=0)
        self._posture_bar = ttk.Progressbar(bar_frame, length=300, mode="determinate", style="Posture.Horizontal.TProgressbar")
        self._posture_bar.pack(fill=tk.X, pady=3)

        # Metric grid
        metrics_grid = tk.Frame(panel, bg=BG_PANEL)
        metrics_grid.pack(fill=tk.X, padx=20, pady=10)

        self._metric_widgets: dict[str, tk.Label] = {}
        metrics = [
            ("active_threats", "Active Threats", ACCENT_RED),
            ("active_patterns", "Attack Patterns", ACCENT_ORANGE),
            ("active_mutations", "Defense Mutations", ACCENT_TEAL),
            ("blocked_sources", "Blocked Sources", ACCENT_PURPLE),
        ]
        for i, (key, label, color) in enumerate(metrics):
            row, col = divmod(i, 2)
            cell = tk.Frame(metrics_grid, bg=BG_CARD, bd=0)
            cell.grid(row=row, column=col, padx=4, pady=4, sticky="ew")
            metrics_grid.columnconfigure(col, weight=1)
            tk.Label(cell, text=label, font=_font(8), bg=BG_CARD, fg=FG_DIM, pady=4, padx=10).pack(anchor=tk.W)
            val_lbl = tk.Label(cell, text="—", font=_font(16, bold=True), bg=BG_CARD, fg=color, pady=4, padx=10)
            val_lbl.pack(anchor=tk.W)
            self._metric_widgets[key] = val_lbl

        # Recommendations
        tk.Label(panel, text="RECOMMENDATIONS", font=_font(8, bold=True), bg=BG_PANEL, fg=FG_DIM).pack(anchor=tk.W, padx=20, pady=(5, 2))
        self._recs_txt = scrolledtext.ScrolledText(
            panel, bg=BG_BASE, fg=ACCENT_TEAL, font=_font(8, italic=True),
            height=5, bd=0, wrap=tk.WORD,
        )
        self._recs_txt.pack(fill=tk.X, padx=20, pady=(0, 10))

    def _render_posture(self, posture: dict) -> None:
        grade = posture.get("grade", "F")
        score = float(posture.get("score", 0))
        color = GRADE_COLORS.get(grade, ACCENT_RED)

        self._grade_lbl.config(text=grade, fg=color)
        self._score_lbl.config(text=f"Score: {score:.1%}", fg=color)
        self._posture_sub.config(text=f"Active Threats: {posture.get('activeThreats', 0)}  |  Patterns: {posture.get('activePatterns', 0)}")
        self._posture_bar.config(value=score * 100)

        # Update bar color dynamically
        bar_color = ACCENT_GREEN if score >= 0.8 else ACCENT_YELLOW if score >= 0.6 else ACCENT_RED
        style = ttk.Style()
        style.configure("Posture.Horizontal.TProgressbar", background=bar_color)

        for key, widget in self._metric_widgets.items():
            camel = "".join(w.capitalize() for w in key.split("_"))
            camel = camel[0].lower() + camel[1:]
            val = posture.get(camel, posture.get(key, "—"))
            widget.config(text=str(val))

        recs = posture.get("recommendations", [])
        self._recs_txt.config(state=tk.NORMAL)
        self._recs_txt.delete("1.0", tk.END)
        for rec in recs:
            self._recs_txt.insert(tk.END, f"• {rec}\n")
        self._recs_txt.config(state=tk.DISABLED)

    # ─── Panel ③: Attack Surface Monitor ─────────────────────────────────────

    def _build_threat_panel(self, parent: tk.Frame) -> None:
        panel = self._card(parent, "③  ATTACK SURFACE MONITOR", row=1, column=0)

        hdr = tk.Frame(panel, bg=BG_CARD)
        hdr.pack(fill=tk.X, padx=10, pady=(5, 0))
        for col, w in [("PATTERN ID", 20), ("TYPE", 18), ("FREQ", 6), ("VELOCITY/min", 12), ("SCORE", 8), ("SEV", 8)]:
            tk.Label(hdr, text=col, font=_font(8, bold=True), bg=BG_CARD, fg=FG_DIM,
                     width=w, anchor=tk.W).pack(side=tk.LEFT, pady=3, padx=2)

        self._threat_inner = tk.Frame(panel, bg=BG_PANEL)
        self._threat_inner.pack(fill=tk.BOTH, expand=True, padx=10, pady=(2, 10))

        self._threat_placeholder = tk.Label(
            self._threat_inner, text="No active threats detected  ✓",
            font=_font(10, italic=True), bg=BG_PANEL, fg=ACCENT_GREEN_DIM, pady=15,
        )
        self._threat_placeholder.pack()

    def _render_threats(self, patterns: list[dict]) -> None:
        for w in self._threat_inner.winfo_children():
            w.destroy()

        if not patterns:
            tk.Label(
                self._threat_inner, text="No active threats detected  ✓",
                font=_font(10, italic=True), bg=BG_PANEL, fg=ACCENT_GREEN_DIM, pady=15,
            ).pack()
            return

        for i, p in enumerate(patterns[:12]):
            row_bg = BG_CARD if i % 2 == 0 else BG_ROW_ALT
            sev = p.get("severity", "LOW")
            sev_color = SEVERITY_COLORS.get(sev, FG_DIM)
            score = float(p.get("threat_score", 0))

            row = tk.Frame(self._threat_inner, bg=row_bg)
            row.pack(fill=tk.X, pady=1)

            def _lbl(text: str, width: int, color: str = FG_LIGHT, rw: tk.Frame = row, rbg: str = row_bg) -> None:
                tk.Label(rw, text=text, font=_font(9), bg=rbg, fg=color,
                         width=width, anchor=tk.W).pack(side=tk.LEFT, padx=2, pady=5)

            pat_id = p.get("pattern_id", "")[:20]
            threat_type = p.get("threat_type", "").replace("_", " ").upper()
            freq = str(p.get("frequency", 0))
            velocity = f"{p.get('velocity', 0):.1f}"

            _lbl(pat_id, 20)
            _lbl(threat_type, 18, ACCENT_ORANGE)
            _lbl(freq, 6, ACCENT_RED if int(freq) > 10 else FG_LIGHT)
            _lbl(velocity, 12)
            _lbl(f"{score:.3f}", 8, ACCENT_RED if score > 0.7 else ACCENT_ORANGE if score > 0.4 else FG_LIGHT)
            _lbl(sev, 8, sev_color)

    # ─── Panel ④: Ledger Audit ────────────────────────────────────────────────

    def _build_ledger_panel(self, parent: tk.Frame) -> None:
        panel = self._card(parent, "④  LEDGER AUDIT  ·  SHA-256 HASH-CHAIN", row=1, column=1)

        # Integrity status row
        status_row = tk.Frame(panel, bg=BG_PANEL)
        status_row.pack(fill=tk.X, padx=15, pady=(10, 5))

        self._integrity_dot = tk.Label(status_row, text="●", font=_font(16), bg=BG_PANEL, fg=FG_DIM)
        self._integrity_dot.pack(side=tk.LEFT)
        self._integrity_lbl = tk.Label(status_row, text="  CHECKING…", font=_font(10, bold=True), bg=BG_PANEL, fg=FG_DIM)
        self._integrity_lbl.pack(side=tk.LEFT)

        self._total_entries_lbl = tk.Label(status_row, text="", font=_font(9), bg=BG_PANEL, fg=FG_DIM)
        self._total_entries_lbl.pack(side=tk.RIGHT, padx=10)

        # Head hash
        self._head_hash_lbl = tk.Label(
            panel, text="HEAD: —",
            font=("Consolas" if sys.platform == "win32" else "Courier", 9),
            bg=BG_PANEL, fg=FG_DIM, anchor=tk.W,
        )
        self._head_hash_lbl.pack(fill=tk.X, padx=15, pady=(0, 5))

        # Recent entries
        tk.Label(panel, text="RECENT ENTRIES", font=_font(8, bold=True), bg=BG_PANEL, fg=FG_DIM).pack(anchor=tk.W, padx=15)

        self._ledger_txt = scrolledtext.ScrolledText(
            panel, bg=BG_BASE, fg=ACCENT_TEAL,
            font=("Consolas" if sys.platform == "win32" else "Courier", 8),
            height=10, bd=0, wrap=tk.WORD,
        )
        self._ledger_txt.pack(fill=tk.BOTH, expand=True, padx=15, pady=(2, 10))

    def _render_ledger(self, integrity: dict | None, entries: list[dict]) -> None:
        if integrity:
            verified = integrity.get("integrity_verified", False)
            total = integrity.get("total_entries", 0)
            head = integrity.get("head_hash", "—")
            color = ACCENT_GREEN if verified else ACCENT_RED
            label = "CHAIN INTACT  ✓" if verified else "⚠  CHAIN COMPROMISED!"
            self._integrity_dot.config(fg=color)
            self._integrity_lbl.config(text=f"  {label}", fg=color)
            self._total_entries_lbl.config(text=f"{total:,} entries")
            self._head_hash_lbl.config(text=f"HEAD: {head}", fg=ACCENT_TEAL)

        self._ledger_txt.config(state=tk.NORMAL)
        self._ledger_txt.delete("1.0", tk.END)
        for entry in entries:
            tx_id = (entry.get("transaction_id") or "")[:8]
            acc = (entry.get("account_id") or "")[:12]
            etype = entry.get("entry_type", "").upper()
            amount = entry.get("amount", "0")
            currency = entry.get("currency", "USD")
            ts = (entry.get("timestamp") or "")[:19]
            h = (entry.get("hash") or "")[:12]
            line = f"[{ts}]  {etype:6}  {amount:>14} {currency}  acc:{acc}  tx:{tx_id}  #{h}…\n"
            self._ledger_txt.insert(tk.END, line)
        self._ledger_txt.config(state=tk.DISABLED)

    # ─── Connection Status ────────────────────────────────────────────────────

    def _update_connection(self, connected: bool) -> None:
        if connected:
            self._conn_dot.config(fg=ACCENT_GREEN)
            self._conn_lbl.config(text=" LIVE", fg=ACCENT_GREEN)
        else:
            self._conn_dot.config(fg=ACCENT_RED)
            self._conn_lbl.config(text=" DISCONNECTED", fg=ACCENT_RED)

    # ─── Refresh Loop ─────────────────────────────────────────────────────────

    def _fetch_data(self) -> None:
        """Fetch all data from server (called from worker thread)."""
        try:
            alive = self.client.is_alive()
            queue_items = self.client.get_review_queue() if alive else []
            posture = self.client.get_defense_posture() if alive else None
            threats = self.client.get_threats() if alive else []
            integrity = self.client.get_ledger_integrity() if alive else None
            entries = self.client.get_ledger_entries() if alive else []

            self.msg_queue.put(("data", {
                "alive": alive,
                "queue": queue_items,
                "posture": posture,
                "threats": threats,
                "integrity": integrity,
                "entries": entries,
            }))
        except Exception:
            self.msg_queue.put(("data", {"alive": False, "queue": [], "posture": None, "threats": [], "integrity": None, "entries": []}))

    def _start_refresh_loop(self) -> None:
        def _worker() -> None:
            while True:
                self._fetch_data()
                time.sleep(self.REFRESH_INTERVAL_MS / 1000)

        threading.Thread(target=_worker, daemon=True).start()
        self._drain_queue()

    def _drain_queue(self) -> None:
        try:
            while True:
                kind, payload = self.msg_queue.get_nowait()
                if kind == "data":
                    alive = payload.get("alive", False)
                    self._update_connection(alive)

                    q = payload.get("queue", [])
                    self._review_queue = q
                    self._render_queue(q)

                    posture = payload.get("posture")
                    if posture:
                        self._render_posture(posture)

                    threats = payload.get("threats", [])
                    self._render_threats(threats)

                    integrity = payload.get("integrity")
                    entries = payload.get("entries", [])
                    self._render_ledger(integrity, entries)

                elif kind == "toast":
                    messagebox.showinfo("Officer Console", payload, parent=self.root)
                elif kind == "error":
                    messagebox.showerror("Error", payload, parent=self.root)
        except queue.Empty:
            pass

        self.root.after(500, self._drain_queue)


# ─── Entry Point ──────────────────────────────────────────────────────────────


def main() -> None:
    root = tk.Tk()

    def _on_connected(client: BankServerClient) -> None:
        for w in root.winfo_children():
            w.destroy()
        root.resizable(True, True)
        OfficerApp(root, client)

    ConnectionScreen(root, on_connected=_on_connected)

    def _on_close() -> None:
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", _on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
