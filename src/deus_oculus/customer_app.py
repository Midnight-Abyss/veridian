"""Deus Oculus — Bank Customer Client Application.

Professional dark-mode Tkinter GUI for bank customers.
Three-panel interface:
  ① Account Dashboard    — Balances, account selector, customer profile
  ② New Transaction      — Submit transfers, deposits, withdrawals, wires
  ③ Transaction History  — Live status-tracked transaction feed

Connects to the Deus Oculus Bank Server via REST polling (stdlib only).
Auto-refreshes account balance and transaction history every 5 seconds.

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
import uuid
from tkinter import messagebox, ttk
from typing import Any

# ─── Color Palette ────────────────────────────────────────────────────────────
BG_BASE = "#07080D"
BG_PANEL = "#0C0F19"
BG_CARD = "#111420"
BG_ROW_ALT = "#161926"
FG_WHITE = "#ECEEFF"
FG_LIGHT = "#B8BDD6"
FG_DIM = "#5A6070"
ACCENT_CYAN = "#00D9FF"
ACCENT_TEAL = "#06B6D4"
ACCENT_GREEN = "#00FF87"
ACCENT_GREEN_DIM = "#10B981"
ACCENT_YELLOW = "#FFCA28"
ACCENT_ORANGE = "#FF8C00"
ACCENT_RED = "#FF4444"
ACCENT_PURPLE = "#A855F7"
ACCENT_BLUE = "#3B82F6"
BORDER = "#1A1D2E"
ENTRY_BG = "#0A0D17"
ENTRY_FG = "#ECEEFF"


def _ff() -> str:
    if sys.platform == "win32":
        return "Segoe UI"
    if sys.platform == "darwin":
        return "SF Pro Display"
    return "DejaVu Sans"


def _font(size: int = 10, bold: bool = False, italic: bool = False) -> tuple:
    styles: list[str] = []
    if bold:
        styles.append("bold")
    if italic:
        styles.append("italic")
    return (_ff(), size, " ".join(styles)) if styles else (_ff(), size)


STATUS_ICONS = {
    "completed": ("✅", ACCENT_GREEN),
    "approved": ("✅", ACCENT_GREEN),
    "pending": ("⏳", ACCENT_YELLOW),
    "processing": ("⏳", ACCENT_TEAL),
    "requires_review": ("🔍", ACCENT_YELLOW),
    "blocked": ("🚫", ACCENT_RED),
    "flagged_fraud": ("🚫", ACCENT_RED),
    "failed": ("❌", ACCENT_RED),
    "rejected": ("❌", ACCENT_RED),
    "reversed": ("↩", ACCENT_PURPLE),
    "cancelled": ("🚫", FG_DIM),
}


# ─── Server Client ─────────────────────────────────────────────────────────────


class BankServerClient:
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
            # Parse error body for structured error messages
            try:
                body = json.loads(e.read().decode())
                return {"_http_error": True, "_status": e.code, **body}
            except Exception:
                return {"_http_error": True, "_status": e.code, "error": str(e)}
        except urllib.error.URLError:
            return None  # Server unreachable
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
                body_data = json.loads(e.read().decode())
                return {"_http_error": True, "_status": e.code, **body_data}
            except Exception:
                return {"_http_error": True, "_status": e.code, "error": str(e)}
        except urllib.error.URLError:
            return None
        except Exception:
            return None

    def authenticate(self, customer_id: str, pin: str) -> dict | None:
        return self._post("/api/v1/auth/customer", {"customer_id": customer_id, "pin": pin})

    def get_account(self, account_id: str) -> dict | None:
        return self._get(f"/api/v1/accounts/{account_id}")

    def get_transactions(self, account_id: str, limit: int = 30) -> list[dict]:
        data = self._get(f"/api/v1/accounts/{account_id}/transactions?limit={limit}")
        if data and not data.get("_http_error"):
            return list(data.get("transactions", []))
        return []

    def submit_transaction(self, payload: dict) -> dict | None:
        return self._post("/api/v1/transactions", payload)

    def get_transaction(self, tx_id: str) -> dict | None:
        return self._get(f"/api/v1/transactions/{tx_id}")

    def get_demo_accounts(self) -> list[dict]:
        data = self._get("/api/v1/system/demo-accounts")
        if data and not data.get("_http_error"):
            return list(data.get("demo_accounts", []))
        return []

    def is_alive(self) -> bool:
        result = self._get("/api/v1/health")
        return result is not None and not result.get("_http_error")


# ─── Login Screen ──────────────────────────────────────────────────────────────


class LoginScreen:
    def __init__(self, root: tk.Tk, on_login: Any) -> None:
        self.root = root
        self.on_login = on_login
        self.client = BankServerClient()
        self._demo_accounts: list[dict] = []
        self._demo_buttons: list[tk.Button] = []
        self._build()
        # Fetch demo accounts from server in background
        threading.Thread(target=self._fetch_demo_accounts, daemon=True).start()

    def _build(self) -> None:
        self.root.title("Deus Oculus — Secure Banking Login")
        self.root.geometry("520x680")
        self.root.configure(bg=BG_BASE)
        self.root.resizable(False, False)

        # Logo / title
        frame = tk.Frame(self.root, bg=BG_BASE)
        frame.pack(expand=True, fill=tk.BOTH, padx=40, pady=30)

        tk.Label(frame, text="◈", font=(_ff(), 42, "bold"), bg=BG_BASE, fg=ACCENT_CYAN).pack(pady=(0, 5))
        tk.Label(frame, text="DEUS OCULUS BANK", font=(_ff(), 18, "bold"), bg=BG_BASE, fg=FG_WHITE).pack()
        tk.Label(frame, text="Secure Digital Banking Platform", font=_font(10, italic=True), bg=BG_BASE, fg=FG_DIM).pack(pady=(4, 10))

        # Server connection status
        self._server_frame = tk.Frame(frame, bg=BG_BASE)
        self._server_frame.pack(fill=tk.X, pady=(0, 10))
        self._server_dot = tk.Label(self._server_frame, text="●", font=_font(10), bg=BG_BASE, fg=ACCENT_YELLOW)
        self._server_dot.pack(side=tk.LEFT)
        self._server_lbl = tk.Label(self._server_frame, text=f" Connecting to {self.client.base_url}…", font=_font(8), bg=BG_BASE, fg=ACCENT_YELLOW)
        self._server_lbl.pack(side=tk.LEFT)

        # Server URL config button
        cfg_btn = tk.Button(
            self._server_frame, text="⚙", command=self._config_server_url,
            bg=BG_BASE, fg=FG_DIM, font=_font(10), relief=tk.FLAT, cursor="hand2",
            activebackground=BG_BASE,
        )
        cfg_btn.pack(side=tk.RIGHT)

        # Login panel
        card = tk.Frame(frame, bg=BG_CARD, bd=1, relief=tk.FLAT)
        card.pack(fill=tk.X, pady=5)

        inner = tk.Frame(card, bg=BG_CARD)
        inner.pack(fill=tk.X, padx=30, pady=25)

        tk.Label(inner, text="Customer ID", font=_font(9, bold=True), bg=BG_CARD, fg=FG_LIGHT).pack(anchor=tk.W)
        self._cust_var = tk.StringVar()
        cust_entry = tk.Entry(inner, textvariable=self._cust_var, bg=ENTRY_BG, fg=ENTRY_FG, font=_font(10),
                              insertbackground=ACCENT_CYAN, relief=tk.FLAT, bd=1)
        cust_entry.pack(fill=tk.X, pady=(3, 12), ipady=8)

        tk.Label(inner, text="PIN", font=_font(9, bold=True), bg=BG_CARD, fg=FG_LIGHT).pack(anchor=tk.W)
        self._pin_var = tk.StringVar()
        pin_entry = tk.Entry(inner, textvariable=self._pin_var, show="●", bg=ENTRY_BG, fg=ENTRY_FG, font=_font(10),
                             insertbackground=ACCENT_CYAN, relief=tk.FLAT, bd=1)
        pin_entry.pack(fill=tk.X, pady=(3, 5), ipady=8)
        pin_entry.bind("<Return>", lambda _: self._try_login())

        self._err_lbl = tk.Label(inner, text="", font=_font(9), bg=BG_CARD, fg=ACCENT_RED)
        self._err_lbl.pack(pady=2)

        self._login_btn = tk.Button(
            inner, text="SIGN IN  →",
            command=self._try_login,
            bg=ACCENT_TEAL, fg=BG_BASE, font=_font(11, bold=True),
            relief=tk.FLAT, pady=10, cursor="hand2", activebackground=ACCENT_CYAN,
        )
        self._login_btn.pack(fill=tk.X, pady=(10, 0))

        # Demo accounts section (populated dynamically from server)
        self._demo_section = tk.Frame(frame, bg=BG_BASE)
        self._demo_section.pack(fill=tk.X)

        self._demo_loading = tk.Label(
            self._demo_section, text="Loading demo accounts from server…",
            font=_font(8, italic=True), bg=BG_BASE, fg=FG_DIM,
        )
        self._demo_loading.pack(pady=(15, 5))

    def _fetch_demo_accounts(self) -> None:
        """Fetch demo accounts from server and update UI."""
        for _attempt in range(3):
            accounts = self.client.get_demo_accounts()
            alive = self.client.is_alive()
            if alive:
                self.root.after(0, lambda a=alive, accs=accounts: self._update_server_status(a, accs))  # type: ignore[misc]
                return
            time.sleep(1)
        # Server offline after retries
        self.root.after(0, lambda: self._update_server_status(False, []))

    def _update_server_status(self, alive: bool, accounts: list[dict]) -> None:
        if alive:
            self._server_dot.config(fg=ACCENT_GREEN)
            self._server_lbl.config(text=f" Connected to {self.client.base_url}", fg=ACCENT_GREEN)
        else:
            self._server_dot.config(fg=ACCENT_RED)
            self._server_lbl.config(text=f" Server offline: {self.client.base_url}", fg=ACCENT_RED)

        # Clear demo loading message
        self._demo_loading.destroy()

        if accounts:
            self._demo_accounts = accounts
            tk.Label(self._demo_section, text="── DEMO ACCOUNTS ──", font=_font(8), bg=BG_BASE, fg=FG_DIM).pack(pady=(10, 5))
            for acc in accounts:
                name = acc.get("name", "")
                cid = acc.get("customer_id", "")
                pin = acc.get("pin", "")
                btn = tk.Button(
                    self._demo_section, text=f"{name}  ({cid}  •  PIN: {pin})",
                    command=lambda c=cid, p=pin: self._fill_demo(c, p),  # type: ignore[misc]
                    bg=BG_CARD, fg=ACCENT_TEAL, font=_font(9),
                    relief=tk.FLAT, pady=6, cursor="hand2",
                    activebackground=BG_ROW_ALT,
                )
                btn.pack(fill=tk.X, pady=2)
                self._demo_buttons.append(btn)
        elif not alive:
            retry_btn = tk.Button(
                self._demo_section, text="🔄  Retry Connection",
                command=lambda: threading.Thread(target=self._fetch_demo_accounts, daemon=True).start(),
                bg=BG_CARD, fg=ACCENT_YELLOW, font=_font(9),
                relief=tk.FLAT, pady=8, cursor="hand2",
            )
            retry_btn.pack(fill=tk.X, pady=(15, 0))

    def _config_server_url(self) -> None:
        from tkinter import simpledialog
        url = simpledialog.askstring(
            "Server URL", "Enter bank server URL:",
            initialvalue=self.client.base_url, parent=self.root,
        )
        if url and url.strip():
            self.client = BankServerClient(url.strip())
            self._server_lbl.config(text=f" Connecting to {self.client.base_url}…", fg=ACCENT_YELLOW)
            self._server_dot.config(fg=ACCENT_YELLOW)
            # Re-fetch demo accounts
            for w in self._demo_section.winfo_children():
                w.destroy()
            self._demo_loading = tk.Label(
                self._demo_section, text="Connecting…",
                font=_font(8, italic=True), bg=BG_BASE, fg=FG_DIM,
            )
            self._demo_loading.pack(pady=(15, 5))
            threading.Thread(target=self._fetch_demo_accounts, daemon=True).start()

    def _fill_demo(self, cust_id: str, pin: str) -> None:
        self._cust_var.set(cust_id)
        self._pin_var.set(pin)

    def _try_login(self) -> None:
        cid = self._cust_var.get().strip()
        pin = self._pin_var.get().strip()
        if not cid or not pin:
            self._err_lbl.config(text="Customer ID and PIN required", fg=ACCENT_RED)
            return

        self._err_lbl.config(text="Authenticating…", fg=ACCENT_TEAL)
        self._login_btn.config(state=tk.DISABLED, text="Authenticating…", bg=FG_DIM)
        self.root.update()

        def _do_login() -> None:
            result = self.client.authenticate(cid, pin)
            self.root.after(0, lambda: self._handle_login_result(result))

        threading.Thread(target=_do_login, daemon=True).start()

    def _handle_login_result(self, result: dict | None) -> None:
        self._login_btn.config(state=tk.NORMAL, text="SIGN IN  →", bg=ACCENT_TEAL)

        if result is None:
            self._err_lbl.config(text=f"Server unreachable at {self.client.base_url}", fg=ACCENT_RED)
            return

        if result.get("_http_error"):
            code = result.get("code", "")
            if code == "customer_not_found":
                self._err_lbl.config(text="Customer ID not found", fg=ACCENT_RED)
            elif code == "invalid_pin":
                self._err_lbl.config(text="Incorrect PIN", fg=ACCENT_RED)
            elif code == "missing_fields":
                self._err_lbl.config(text="Customer ID and PIN are required", fg=ACCENT_RED)
            else:
                self._err_lbl.config(text=result.get("error", "Authentication failed"), fg=ACCENT_RED)
            return

        # Success
        self._err_lbl.config(text="")
        self.on_login(result, self.client)


# ─── Main Banking App ─────────────────────────────────────────────────────────


class CustomerApp:
    REFRESH_INTERVAL_MS = 5000

    def __init__(self, root: tk.Tk, auth_data: dict, client: BankServerClient) -> None:
        self.root = root
        self.client = client
        self.auth = auth_data
        self.customer_id = auth_data["customer_id"]
        self.customer_name = auth_data["name"]
        self.accounts: list[dict] = auth_data.get("accounts", [])
        self._selected_account: dict | None = self.accounts[0] if self.accounts else None
        self._transactions: list[dict] = []
        self._pending_tx_ids: set[str] = set()
        self.msg_queue: queue.Queue[tuple[str, Any]] = queue.Queue()

        self._configure_window()
        self._build_ui()
        self._start_refresh_loop()

    def _configure_window(self) -> None:
        self.root.title(f"Deus Oculus Bank  —  {self.customer_name}")
        self.root.geometry("1100x780")
        self.root.minsize(900, 700)
        self.root.configure(bg=BG_BASE)

        try:
            from pathlib import Path
            logo = Path(__file__).resolve().parent / "static" / "deus_oculus_logo.png"
            if logo.exists():
                img = tk.PhotoImage(file=str(logo))
                self.root.iconphoto(False, img)
                self._logo_ref = img
        except Exception:
            pass

    # ─── UI ───────────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        self._build_topbar()

        body = tk.Frame(self.root, bg=BG_BASE)
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        body.columnconfigure(0, weight=2)
        body.columnconfigure(1, weight=3)
        body.rowconfigure(0, weight=1)

        # Left: account + new transaction
        left = tk.Frame(body, bg=BG_BASE)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        self._build_account_panel(left)
        self._build_transaction_form(left)

        # Right: transaction history
        right = tk.Frame(body, bg=BG_BASE)
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        self._build_history_panel(right)

    def _build_topbar(self) -> None:
        bar = tk.Frame(self.root, bg=BG_PANEL, height=52)
        bar.pack(fill=tk.X)
        bar.pack_propagate(False)

        left = tk.Frame(bar, bg=BG_PANEL)
        left.pack(side=tk.LEFT, padx=20)

        tk.Label(left, text="◈  DEUS OCULUS BANK", font=_font(12, bold=True), bg=BG_PANEL, fg=ACCENT_CYAN).pack(side=tk.LEFT, pady=14)
        tk.Label(left, text="  Personal Banking", font=_font(9, italic=True), bg=BG_PANEL, fg=FG_DIM).pack(side=tk.LEFT, pady=14)

        right = tk.Frame(bar, bg=BG_PANEL)
        right.pack(side=tk.RIGHT, padx=20)

        # Logout button
        tk.Button(
            right, text="⏻ Logout", command=self._logout,
            bg=BG_PANEL, fg=ACCENT_RED, font=_font(9), relief=tk.FLAT,
            cursor="hand2", activebackground=BG_PANEL, padx=10,
        ).pack(side=tk.RIGHT, padx=5)

        self._conn_dot = tk.Label(right, text="●", font=_font(12), bg=BG_PANEL, fg=ACCENT_RED)
        self._conn_dot.pack(side=tk.LEFT)
        self._conn_lbl = tk.Label(right, text="", font=_font(9), bg=BG_PANEL, fg=FG_DIM)
        self._conn_lbl.pack(side=tk.LEFT, padx=4)

        tk.Label(right, text=f"  Welcome, {self.customer_name}", font=_font(10, bold=True), bg=BG_PANEL, fg=ACCENT_TEAL, padx=15).pack(side=tk.LEFT)
        tk.Label(right, text=f"[{self.customer_id}]", font=_font(8), bg=BG_PANEL, fg=FG_DIM).pack(side=tk.LEFT)

        self._clock_lbl = tk.Label(right, text="", font=_font(9), bg=BG_PANEL, fg=FG_DIM, padx=10)
        self._clock_lbl.pack(side=tk.LEFT)
        self._tick_clock()

    def _tick_clock(self) -> None:
        self._clock_lbl.config(text=time.strftime("  %H:%M:%S"))
        self.root.after(1000, self._tick_clock)

    def _logout(self) -> None:
        if messagebox.askyesno("Logout", "Sign out of your account?", parent=self.root):
            for w in self.root.winfo_children():
                w.destroy()
            # Restart login screen
            LoginScreen(self.root, on_login=_on_login_factory(self.root))

    def _section(self, parent: tk.Widget, title: str) -> tk.Frame:
        outer = tk.Frame(parent, bg=BORDER)
        outer.pack(fill=tk.X, pady=5)

        hdr = tk.Frame(outer, bg=BG_CARD)
        hdr.pack(fill=tk.X)
        tk.Frame(hdr, bg=ACCENT_TEAL, width=3).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(hdr, text=f"  {title}", font=_font(10, bold=True), bg=BG_CARD, fg=FG_WHITE, pady=9).pack(side=tk.LEFT)

        body = tk.Frame(outer, bg=BG_PANEL)
        body.pack(fill=tk.BOTH)
        return body

    # ─── Panel ①: Account Dashboard ──────────────────────────────────────────

    def _build_account_panel(self, parent: tk.Frame) -> None:
        panel = self._section(parent, "①  MY ACCOUNTS")

        inner = tk.Frame(panel, bg=BG_PANEL)
        inner.pack(fill=tk.X, padx=15, pady=15)

        # Account selector
        if self.accounts:
            tk.Label(inner, text="Select Account", font=_font(8, bold=True), bg=BG_PANEL, fg=FG_DIM).pack(anchor=tk.W)
            self._acc_var = tk.StringVar()
            acc_options = [f"{a.get('account_number', a.get('id', '?')[:8])} — {a.get('type', '').replace('_', ' ').title()}" for a in self.accounts]
            self._acc_selector = ttk.Combobox(inner, textvariable=self._acc_var, values=acc_options,
                                               state="readonly", font=_font(9))
            self._acc_selector.pack(fill=tk.X, pady=(3, 10))
            self._acc_selector.current(0)
            self._acc_selector.bind("<<ComboboxSelected>>", self._on_account_change)

        # Balance display
        bal_card = tk.Frame(inner, bg=BG_CARD)
        bal_card.pack(fill=tk.X, pady=5)

        bal_inner = tk.Frame(bal_card, bg=BG_CARD)
        bal_inner.pack(padx=15, pady=12)

        tk.Label(bal_inner, text="AVAILABLE BALANCE", font=_font(8, bold=True), bg=BG_CARD, fg=FG_DIM).pack(anchor=tk.W)
        self._balance_lbl = tk.Label(bal_inner, text="$—", font=(_ff(), 28, "bold"), bg=BG_CARD, fg=ACCENT_GREEN)
        self._balance_lbl.pack(anchor=tk.W, pady=3)

        self._acc_type_lbl = tk.Label(bal_inner, text="Account Type: —", font=_font(9), bg=BG_CARD, fg=FG_LIGHT)
        self._acc_type_lbl.pack(anchor=tk.W)
        self._acc_status_lbl = tk.Label(bal_inner, text="Status: —", font=_font(9), bg=BG_CARD, fg=ACCENT_GREEN)
        self._acc_status_lbl.pack(anchor=tk.W, pady=2)
        self._acc_num_lbl = tk.Label(bal_inner, text="Account #: —", font=_font(8, italic=True), bg=BG_CARD, fg=FG_DIM)
        self._acc_num_lbl.pack(anchor=tk.W)

        # Load initial data
        if self._selected_account:
            self._refresh_account_display(self._selected_account)

    def _on_account_change(self, _event: Any = None) -> None:
        idx = self._acc_selector.current()
        if 0 <= idx < len(self.accounts):
            self._selected_account = self.accounts[idx]
            self._transactions = []
            self._render_history([])

    def _refresh_account_display(self, acc: dict) -> None:
        balance = acc.get("balance", "0.00")
        available = acc.get("available_balance", balance)
        self._balance_lbl.config(text=f"${float(str(available or '0.00')):,.2f}")
        self._acc_type_lbl.config(text=f"Account Type: {acc.get('type', '').replace('_', ' ').title()}")
        status = acc.get("status", "active")
        status_color = ACCENT_GREEN if status == "active" else ACCENT_RED
        self._acc_status_lbl.config(text=f"Status: {status.upper()}", fg=status_color)
        self._acc_num_lbl.config(text=f"Account #: {acc.get('account_number', acc.get('id', '?')[:12])}")

    # ─── Panel ②: New Transaction Form ───────────────────────────────────────

    def _build_transaction_form(self, parent: tk.Frame) -> None:
        panel = self._section(parent, "②  NEW TRANSACTION")

        inner = tk.Frame(panel, bg=BG_PANEL)
        inner.pack(fill=tk.X, padx=15, pady=15)

        # Transaction type
        tk.Label(inner, text="Transaction Type", font=_font(8, bold=True), bg=BG_PANEL, fg=FG_DIM).pack(anchor=tk.W)
        self._tx_type_var = tk.StringVar(value="transfer")
        type_frame = tk.Frame(inner, bg=BG_PANEL)
        type_frame.pack(fill=tk.X, pady=(3, 10))

        tx_types = [
            ("↔ Transfer", "transfer"),
            ("↓ Deposit", "deposit"),
            ("↑ Withdraw", "withdrawal"),
            ("⚡ Wire", "wire_out"),
        ]
        for label, val in tx_types:
            rb = tk.Radiobutton(
                type_frame, text=label, variable=self._tx_type_var, value=val,
                bg=BG_PANEL, fg=FG_LIGHT, selectcolor=BG_CARD, activebackground=BG_PANEL,
                font=_font(9), command=self._on_type_change,
            )
            rb.pack(side=tk.LEFT, padx=4)

        # Amount
        tk.Label(inner, text="Amount (USD)", font=_font(8, bold=True), bg=BG_PANEL, fg=FG_DIM).pack(anchor=tk.W)
        self._amount_var = tk.StringVar()
        amount_entry = tk.Entry(inner, textvariable=self._amount_var, bg=ENTRY_BG, fg=ENTRY_FG,
                                font=(_ff(), 14, "bold"), insertbackground=ACCENT_CYAN, relief=tk.FLAT, bd=1)
        amount_entry.pack(fill=tk.X, pady=(3, 10), ipady=8)

        # Destination account
        self._dest_frame = tk.Frame(inner, bg=BG_PANEL)
        self._dest_frame.pack(fill=tk.X)
        tk.Label(self._dest_frame, text="Destination Account ID", font=_font(8, bold=True), bg=BG_PANEL, fg=FG_DIM).pack(anchor=tk.W)
        self._dest_var = tk.StringVar()
        tk.Entry(self._dest_frame, textvariable=self._dest_var, bg=ENTRY_BG, fg=ENTRY_FG,
                 font=_font(10), insertbackground=ACCENT_CYAN, relief=tk.FLAT, bd=1).pack(fill=tk.X, pady=(3, 10), ipady=6)

        # Description
        tk.Label(inner, text="Description (optional)", font=_font(8, bold=True), bg=BG_PANEL, fg=FG_DIM).pack(anchor=tk.W)
        self._desc_var = tk.StringVar()
        tk.Entry(inner, textvariable=self._desc_var, bg=ENTRY_BG, fg=ENTRY_FG,
                 font=_font(9), insertbackground=ACCENT_CYAN, relief=tk.FLAT, bd=1).pack(fill=tk.X, pady=(3, 10), ipady=6)

        # Fraud score preview label
        self._risk_hint = tk.Label(inner, text="", font=_font(8, italic=True), bg=BG_PANEL, fg=FG_DIM)
        self._risk_hint.pack(anchor=tk.W)

        # Submit button
        self._submit_btn = tk.Button(
            inner, text="SUBMIT TRANSACTION  →",
            command=self._submit_transaction,
            bg=ACCENT_TEAL, fg=BG_BASE, font=_font(11, bold=True),
            relief=tk.FLAT, pady=10, cursor="hand2", activebackground=ACCENT_CYAN,
        )
        self._submit_btn.pack(fill=tk.X, pady=(8, 0))

        # Auto-update risk hint when amount changes
        self._amount_var.trace_add("write", self._update_risk_hint)

    def _on_type_change(self) -> None:
        tx_type = self._tx_type_var.get()
        if tx_type in ("deposit",):
            self._dest_frame.pack_forget()
        else:
            self._dest_frame.pack(fill=tk.X)

    def _update_risk_hint(self, *_: Any) -> None:
        try:
            amount = float(self._amount_var.get())
        except ValueError:
            self._risk_hint.config(text="")
            return

        # Check highest thresholds first (fixes inverted logic)
        if amount >= 200000:
            self._risk_hint.config(text="🚫 Very high value — may be auto-blocked", fg=ACCENT_RED)
        elif amount >= 100000:
            self._risk_hint.config(text="⚠ High value — will require officer review", fg=ACCENT_ORANGE)
        elif amount >= 50000:
            self._risk_hint.config(text="ℹ Elevated amount — may be reviewed", fg=ACCENT_YELLOW)
        else:
            self._risk_hint.config(text="✓ Normal range — auto-approved", fg=ACCENT_GREEN_DIM)

    def _submit_transaction(self) -> None:
        amount_str = self._amount_var.get().strip()
        tx_type = self._tx_type_var.get()
        dest = self._dest_var.get().strip() or None
        desc = self._desc_var.get().strip()

        if not amount_str:
            messagebox.showwarning("Missing Amount", "Please enter an amount.", parent=self.root)
            return

        try:
            amount_val = float(amount_str)
            if amount_val <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid Amount", "Amount must be a positive number.", parent=self.root)
            return

        if tx_type in ("transfer", "wire_out") and not dest:
            messagebox.showwarning("Missing Destination", "Destination account ID is required.", parent=self.root)
            return

        source_id = self._selected_account.get("id") if self._selected_account else None

        payload = {
            "customer_id": self.customer_id,
            "transaction_type": tx_type,
            "amount": str(amount_val),
            "source_account_id": source_id,
            "dest_account_id": dest,
            "description": desc,
            "idempotency_key": str(uuid.uuid4()),
        }

        self._submit_btn.config(state=tk.DISABLED, text="Processing…", bg=FG_DIM)
        self.root.update()

        def _do() -> None:
            result = self.client.submit_transaction(payload)
            self.msg_queue.put(("tx_result", result))

        threading.Thread(target=_do, daemon=True).start()

    def _handle_tx_result(self, result: dict | None) -> None:
        self._submit_btn.config(state=tk.NORMAL, text="SUBMIT TRANSACTION  →", bg=ACCENT_TEAL)

        if not result:
            messagebox.showerror("Server Error", "Could not submit transaction. Is the server running?", parent=self.root)
            return

        if result.get("_http_error"):
            msg = result.get("error", "Transaction failed")
            messagebox.showerror("Transaction Error", msg, parent=self.root)
            return

        verdict = result.get("verdict", "unknown")
        tx_id = result.get("transaction_id", "")
        score = result.get("fraud_score", 0)
        msg = result.get("message", "")

        if verdict == "approved":
            title = "Transaction Approved"
        elif verdict == "review":
            title = "Pending Officer Review"
        elif verdict == "blocked":
            title = "Transaction Blocked"
        else:
            title = "Transaction Failed"

        messagebox.showinfo(
            title,
            f"{msg}\n\nTransaction ID: {tx_id[:16]}…\nFraud Score: {score:.3f}",
            parent=self.root,
        )

        # Track pending TX for status polling
        if verdict in ("review", "pending"):
            self._pending_tx_ids.add(tx_id)

        # Clear form
        self._amount_var.set("")
        self._dest_var.set("")
        self._desc_var.set("")

    # ─── Panel ③: Transaction History ────────────────────────────────────────

    def _build_history_panel(self, parent: tk.Frame) -> None:
        outer = tk.Frame(parent, bg=BORDER)
        outer.pack(fill=tk.BOTH, expand=True, pady=5)

        hdr = tk.Frame(outer, bg=BG_CARD)
        hdr.pack(fill=tk.X)
        tk.Frame(hdr, bg=ACCENT_CYAN, width=3).pack(side=tk.LEFT, fill=tk.Y)
        tk.Label(hdr, text="  ③  TRANSACTION HISTORY", font=_font(10, bold=True), bg=BG_CARD, fg=FG_WHITE, pady=9).pack(side=tk.LEFT)
        self._tx_count_lbl = tk.Label(hdr, text="", font=_font(9), bg=BG_CARD, fg=FG_DIM)
        self._tx_count_lbl.pack(side=tk.RIGHT, padx=15)

        panel = tk.Frame(outer, bg=BG_PANEL)
        panel.pack(fill=tk.BOTH, expand=True)

        # Header row
        col_hdr = tk.Frame(panel, bg=BG_CARD)
        col_hdr.pack(fill=tk.X, padx=10, pady=(5, 0))
        for col, w in [("STATUS", 4), ("DATE", 12), ("TYPE", 14), ("AMOUNT", 14), ("DESTINATION", 16), ("TX REF", 16)]:
            tk.Label(col_hdr, text=col, font=_font(8, bold=True), bg=BG_CARD, fg=FG_DIM,
                     width=w, anchor=tk.W).pack(side=tk.LEFT, pady=3, padx=3)

        # Scrollable list
        scroll_wrap = tk.Frame(panel, bg=BG_PANEL)
        scroll_wrap.pack(fill=tk.BOTH, expand=True, padx=10, pady=(2, 10))

        canvas = tk.Canvas(scroll_wrap, bg=BG_PANEL, highlightthickness=0)
        scrollbar = ttk.Scrollbar(scroll_wrap, orient="vertical", command=canvas.yview)
        self._history_inner = tk.Frame(canvas, bg=BG_PANEL)
        self._history_inner.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.create_window((0, 0), window=self._history_inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._placeholder = tk.Label(
            self._history_inner, text="No transactions yet",
            font=_font(10, italic=True), bg=BG_PANEL, fg=FG_DIM, pady=20,
        )
        self._placeholder.pack()

    def _render_history(self, transactions: list[dict]) -> None:
        for w in self._history_inner.winfo_children():
            w.destroy()

        self._tx_count_lbl.config(text=f"{len(transactions)} transactions")

        if not transactions:
            tk.Label(
                self._history_inner, text="No transactions yet",
                font=_font(10, italic=True), bg=BG_PANEL, fg=FG_DIM, pady=20,
            ).pack()
            return

        for i, tx in enumerate(transactions):
            status = tx.get("status", "pending")
            icon, color = STATUS_ICONS.get(status, ("○", FG_DIM))
            date = (tx.get("created_at") or "")[:10]
            tx_type = tx.get("type", "").replace("_", " ").title()
            amount = tx.get("amount", "0.00")
            currency = tx.get("currency", "USD")
            dest = (tx.get("dest_account_id") or "—")[:16]
            ref = (tx.get("reference_number") or tx.get("id", "")[:14]) + "…"

            row_bg = BG_CARD if i % 2 == 0 else BG_ROW_ALT
            row = tk.Frame(self._history_inner, bg=row_bg)
            row.pack(fill=tk.X, pady=1)

            def _lbl(text: str, width: int, fg: str = FG_LIGHT, rw: tk.Frame = row, rbg: str = row_bg) -> None:
                tk.Label(rw, text=text, font=_font(9), bg=rbg, fg=fg,
                         width=width, anchor=tk.W).pack(side=tk.LEFT, padx=3, pady=6)

            _lbl(icon, 4, color)
            _lbl(date, 12, FG_DIM)
            _lbl(tx_type, 14, ACCENT_TEAL)
            _lbl(f"${float(str(amount or '0')):,.2f} {currency}", 14, FG_WHITE)
            _lbl(dest, 16)
            _lbl(ref, 16, FG_DIM)

    # ─── Refresh Loop ─────────────────────────────────────────────────────────

    def _start_refresh_loop(self) -> None:
        def _worker() -> None:
            while True:
                try:
                    alive = self.client.is_alive()
                    acc_data = None
                    txs: list[dict] = []
                    if alive and self._selected_account:
                        acc_id = self._selected_account.get("id", "")
                        acc_data = self.client.get_account(acc_id)
                        txs = self.client.get_transactions(acc_id)

                    # Poll pending transaction statuses
                    updated_pending: set[str] = set()
                    for tx_id in list(self._pending_tx_ids):
                        updated_tx = self.client.get_transaction(tx_id)
                        if updated_tx and not updated_tx.get("_http_error") and updated_tx.get("status") not in ("pending", "requires_review", "processing"):
                            self.msg_queue.put(("tx_status_update", updated_tx))
                        else:
                            updated_pending.add(tx_id)
                    self._pending_tx_ids = updated_pending

                    self.msg_queue.put(("refresh", {
                        "alive": alive,
                        "account": acc_data,
                        "transactions": txs,
                    }))
                except Exception:
                    self.msg_queue.put(("refresh", {"alive": False, "account": None, "transactions": []}))

                time.sleep(self.REFRESH_INTERVAL_MS / 1000)

        threading.Thread(target=_worker, daemon=True).start()
        self._drain_queue()

    def _drain_queue(self) -> None:
        try:
            while True:
                kind, payload = self.msg_queue.get_nowait()

                if kind == "refresh":
                    alive = payload.get("alive", False)
                    if alive:
                        self._conn_dot.config(fg=ACCENT_GREEN)
                        self._conn_lbl.config(text="LIVE", fg=ACCENT_GREEN)
                    else:
                        self._conn_dot.config(fg=ACCENT_RED)
                        self._conn_lbl.config(text="OFFLINE", fg=ACCENT_RED)

                    acc = payload.get("account")
                    if acc and not acc.get("_http_error") and self._selected_account:
                        # Update cached account data
                        for key in ("balance", "available_balance", "status"):
                            if key in acc:
                                self._selected_account[key] = acc[key]
                        self._refresh_account_display(self._selected_account)

                    txs = payload.get("transactions", [])
                    if txs != self._transactions:
                        self._transactions = txs
                        self._render_history(txs)

                elif kind == "tx_result":
                    self._handle_tx_result(payload)

                elif kind == "tx_status_update":
                    tx = payload
                    status = tx.get("status", "")
                    tx_id = tx.get("id", "")[:12]
                    icon, _ = STATUS_ICONS.get(status, ("○", FG_DIM))
                    messagebox.showinfo(
                        "Transaction Update",
                        f"{icon}  Transaction {tx_id}… is now: {status.upper()}\n"
                        f"Reference: {tx.get('reference_number', '—')}",
                        parent=self.root,
                    )

        except queue.Empty:
            pass

        self.root.after(400, self._drain_queue)


# ─── App Bootstrapper ─────────────────────────────────────────────────────────


def _on_login_factory(root: tk.Tk):
    """Create login callback that transitions to banking app."""
    def _on_login(auth_data: dict, client: BankServerClient) -> None:
        for w in root.winfo_children():
            w.destroy()
        CustomerApp(root, auth_data, client)
        root.geometry("1100x780")
        root.resizable(True, True)
    return _on_login


class AppBootstrap:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self._login_screen: LoginScreen | None = None
        self._bank_app: CustomerApp | None = None
        self._start_login()

    def _start_login(self) -> None:
        self._login_screen = LoginScreen(self.root, on_login=_on_login_factory(self.root))

    def run(self) -> None:
        self.root.mainloop()


# ─── Entry Point ──────────────────────────────────────────────────────────────


def main() -> None:
    app = AppBootstrap()
    app.run()


if __name__ == "__main__":
    main()
