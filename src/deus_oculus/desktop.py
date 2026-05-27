"""Deus Oculus Desktop Control Center.

A premium, native dark-mode desktop application built using Python's standard
library (Tkinter) for zero-dependency, ultra-lightweight, cross-platform
compatibility on Windows, macOS, and Linux.

Integrates the FastAPI ASGI server control, rule decisioning engine, PQC posture,
and the Lite-ParseLLM semantic parser into a single unified desktop panel.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, scrolledtext
from typing import Any

# ── Import Deus Oculus Engine Components ──
try:
    from deus_oculus.api import create_server
    from deus_oculus.config import ServiceConfig
    from deus_oculus.ml.lite_parse_llm import LiteParseLLM
    from deus_oculus.rules import RuleEngine
    from deus_oculus.toolkit import COMMANDS, cmd_evaluate
    HAS_DEUS_OCULUS = True
except ImportError:
    HAS_DEUS_OCULUS = False

# ── Color Palette (Harmonious Premium Dark Mode) ──
BG_DARK = "#0D0E12"
BG_PANEL = "#161821"
FG_LIGHT = "#E2E8F0"
FG_DIM = "#94A3B8"
ACCENT_CYAN = "#06B6D4"
ACCENT_GREEN = "#10B981"
ACCENT_YELLOW = "#F59E0B"
ACCENT_RED = "#EF4444"
BORDER_COLOR = "#2D3142"


def _decision_color(decision: str) -> str:
    return {
        "allow": ACCENT_GREEN,
        "review": ACCENT_YELLOW,
        "block": ACCENT_RED,
    }.get(decision, FG_LIGHT)


class DeusOculusDesktopApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("◈ DEUS OCULUS ◈ Desktop Control Center")
        self.root.geometry("1100x750")
        self.root.configure(bg=BG_DARK)

        # Set Window Iconphoto dynamically
        self.icon_img: tk.PhotoImage | None = None
        try:
            from pathlib import Path
            logo_path = Path(__file__).resolve().parent / "static" / "deus_oculus_logo.png"
            if logo_path.exists():
                self.icon_img = tk.PhotoImage(file=str(logo_path))
                self.root.iconphoto(False, self.icon_img)
        except Exception:
            pass

        # Zero Global State
        self.server_thread: threading.Thread | None = None
        self.server_instance: Any = None
        self.server_running = False
        self.port = 8080

        # Initialise LLM
        self.llm = LiteParseLLM({"dry_run": True})

        # Apply Styling & Layout
        self._setup_styles()
        self._build_ui()
        self._update_server_status_ui()

    def _setup_styles(self) -> None:
        # Check platform to adjust fonts
        self.font_family = "Segoe UI" if sys.platform == "win32" else "Helvetica"
        self.root.option_add("*Font", (self.font_family, 10))

    def _build_ui(self) -> None:
        # ── 1. Top Header Banner ──
        header_frame = tk.Frame(self.root, bg=BG_DARK, pady=15)
        header_frame.pack(fill=tk.X, padx=25)

        title_lbl = tk.Label(
            header_frame,
            text="◈  D E U S   O C U L U S  ◈",
            font=(self.font_family, 18, "bold"),
            bg=BG_DARK,
            fg=ACCENT_CYAN,
        )
        title_lbl.pack(anchor=tk.W)

        subtitle_lbl = tk.Label(
            header_frame,
            text="Fraud Intelligence & Decisioning Desktop Dashboard • v0.6.0",
            font=(self.font_family, 9, "italic"),
            bg=BG_DARK,
            fg=FG_DIM,
        )
        subtitle_lbl.pack(anchor=tk.W)

        # ── Main Grid Container ──
        main_container = tk.Frame(self.root, bg=BG_DARK)
        main_container.pack(fill=tk.BOTH, expand=True, padx=25, pady=5)

        # Left Column (Server Control + Decisioning)
        left_col = tk.Frame(main_container, bg=BG_DARK, width=520)
        left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 15))

        # Right Column (Lite-ParseLLM Sandbox)
        right_col = tk.Frame(main_container, bg=BG_DARK, width=520)
        right_col.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(15, 0))

        # ── Left Column: Panel A (Server Control) ──
        server_panel = tk.LabelFrame(
            left_col,
            text=" System Server Control ",
            bg=BG_PANEL,
            fg=FG_LIGHT,
            bd=1,
            relief=tk.SOLID,
            highlightbackground=BORDER_COLOR,
            font=(self.font_family, 10, "bold"),
        )
        server_panel.pack(fill=tk.X, pady=(0, 15), ipady=10)

        self.status_lbl = tk.Label(
            server_panel,
            text="SERVER STATUS: OFFLINE",
            font=(self.font_family, 11, "bold"),
            bg=BG_PANEL,
            fg=ACCENT_RED,
        )
        self.status_lbl.pack(pady=5)

        btn_frame = tk.Frame(server_panel, bg=BG_PANEL)
        btn_frame.pack(pady=5)

        self.start_btn = tk.Button(
            btn_frame,
            text="Start Server",
            command=self.start_server,
            bg=ACCENT_GREEN,
            fg=BG_DARK,
            font=(self.font_family, 9, "bold"),
            activebackground="#059669",
            bd=0,
            padx=15,
            pady=6,
            cursor="hand2",
        )
        self.start_btn.pack(side=tk.LEFT, padx=10)

        self.stop_btn = tk.Button(
            btn_frame,
            text="Stop Server",
            command=self.stop_server,
            bg=ACCENT_RED,
            fg=FG_LIGHT,
            font=(self.font_family, 9, "bold"),
            activebackground="#DC2626",
            bd=0,
            padx=15,
            pady=6,
            cursor="hand2",
            state=tk.DISABLED,
        )
        self.stop_btn.pack(side=tk.LEFT, padx=10)

        dash_btn = tk.Button(
            btn_frame,
            text="Open Web Dashboard",
            command=self.open_dashboard,
            bg="#3B82F6",
            fg=FG_LIGHT,
            font=(self.font_family, 9, "bold"),
            activebackground="#2563EB",
            bd=0,
            padx=15,
            pady=6,
            cursor="hand2",
        )
        dash_btn.pack(side=tk.LEFT, padx=10)

        # ── Left Column: Panel B (Real-time Evaluation Sandbox) ──
        eval_panel = tk.LabelFrame(
            left_col,
            text=" Rules Decisioning Sandbox ",
            bg=BG_PANEL,
            fg=FG_LIGHT,
            bd=1,
            relief=tk.SOLID,
            highlightbackground=BORDER_COLOR,
            font=(self.font_family, 10, "bold"),
        )
        eval_panel.pack(fill=tk.BOTH, expand=True, pady=10, ipady=10)

        # Inputs grid
        grid_frame = tk.Frame(eval_panel, bg=BG_PANEL)
        grid_frame.pack(fill=tk.X, padx=20, pady=10)

        tk.Label(grid_frame, text="Amount:", bg=BG_PANEL, fg=FG_LIGHT).grid(row=0, column=0, sticky=tk.W, pady=5)
        self.amt_ent = tk.Entry(grid_frame, bg=BG_DARK, fg=FG_LIGHT, bd=1, insertbackground=FG_LIGHT)
        self.amt_ent.insert(0, "150000.00")
        self.amt_ent.grid(row=0, column=1, sticky=tk.EW, padx=(10, 0), pady=5)

        tk.Label(grid_frame, text="Sender:", bg=BG_PANEL, fg=FG_LIGHT).grid(row=1, column=0, sticky=tk.W, pady=5)
        self.snd_ent = tk.Entry(grid_frame, bg=BG_DARK, fg=FG_LIGHT, bd=1, insertbackground=FG_LIGHT)
        self.snd_ent.insert(0, "BANK_A_ACC_01")
        self.snd_ent.grid(row=1, column=1, sticky=tk.EW, padx=(10, 0), pady=5)

        tk.Label(grid_frame, text="Receiver:", bg=BG_PANEL, fg=FG_LIGHT).grid(row=2, column=0, sticky=tk.W, pady=5)
        self.rcv_ent = tk.Entry(grid_frame, bg=BG_DARK, fg=FG_LIGHT, bd=1, insertbackground=FG_LIGHT)
        self.rcv_ent.insert(0, "BANK_A_ACC_01")
        self.rcv_ent.grid(row=2, column=1, sticky=tk.EW, padx=(10, 0), pady=5)

        grid_frame.columnconfigure(1, weight=1)

        eval_btn = tk.Button(
            eval_panel,
            text="Evaluate Decision",
            command=self.run_sandbox_evaluation,
            bg=ACCENT_CYAN,
            fg=BG_DARK,
            font=(self.font_family, 10, "bold"),
            activebackground="#0891B2",
            bd=0,
            pady=8,
            cursor="hand2",
        )
        eval_btn.pack(fill=tk.X, padx=20, pady=10)

        # Outputs display
        out_frame = tk.Frame(eval_panel, bg=BG_DARK, bd=1, relief=tk.SOLID)
        out_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=5)

        self.score_lbl = tk.Label(
            out_frame, text="Risk Score: --", font=(self.font_family, 12, "bold"), bg=BG_DARK, fg=FG_LIGHT
        )
        self.score_lbl.pack(pady=10)

        self.dec_lbl = tk.Label(
            out_frame, text="DECISION: --", font=(self.font_family, 14, "bold"), bg=BG_DARK, fg=FG_LIGHT
        )
        self.dec_lbl.pack(pady=5)

        # ── Right Column: Panel C (Lite-ParseLLM Semantic Sandbox) ──
        llm_panel = tk.LabelFrame(
            right_col,
            text=" Lite-ParseLLM Semantic Parsing Sandbox ",
            bg=BG_PANEL,
            fg=FG_LIGHT,
            bd=1,
            relief=tk.SOLID,
            highlightbackground=BORDER_COLOR,
            font=(self.font_family, 10, "bold"),
        )
        llm_panel.pack(fill=tk.BOTH, expand=True, ipady=10)

        tk.Label(
            llm_panel,
            text="ISO 20022 messaging payload (XML text input):",
            bg=BG_PANEL,
            fg=FG_DIM,
            font=(self.font_family, 9),
        ).pack(anchor=tk.W, padx=20, pady=(10, 5))

        self.payload_txt = scrolledtext.ScrolledText(
            llm_panel, bg=BG_DARK, fg=FG_LIGHT, bd=1, height=12, insertbackground=FG_LIGHT
        )
        default_xml = """<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pacs.008.001.02">
    <FIToFICstmrCdtTrf>
        <CdtTrfTxInf>
            <IntrBkSttlmAmt Ccy="USD">150000.00</IntrBkSttlmAmt>
            <Dbtr><Nm>LEGACY-CORP</Nm></Dbtr>
            <Cdtr><Nm>LEGACY-CORP</Nm></Cdtr>
        </CdtTrfTxInf>
    </FIToFICstmrCdtTrf>
</Document>"""
        self.payload_txt.insert(tk.END, default_xml)
        self.payload_txt.pack(fill=tk.BOTH, expand=True, padx=20, pady=5)

        parse_btn = tk.Button(
            llm_panel,
            text="Run Lite-ParseLLM Semantic Analysis",
            command=self.run_llm_parsing,
            bg=ACCENT_CYAN,
            fg=BG_DARK,
            font=(self.font_family, 10, "bold"),
            activebackground="#0891B2",
            bd=0,
            pady=8,
            cursor="hand2",
        )
        parse_btn.pack(fill=tk.X, padx=20, pady=10)

        # LLM Outputs
        llm_out_frame = tk.Frame(llm_panel, bg=BG_DARK, bd=1, relief=tk.SOLID)
        llm_out_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=5)

        self.llm_sender_lbl = tk.Label(llm_out_frame, text="Sender: --", bg=BG_DARK, fg=FG_LIGHT, font=(self.font_family, 9, "bold"))
        self.llm_sender_lbl.pack(anchor=tk.W, padx=15, pady=(8, 2))

        self.llm_receiver_lbl = tk.Label(llm_out_frame, text="Receiver: --", bg=BG_DARK, fg=FG_LIGHT, font=(self.font_family, 9, "bold"))
        self.llm_receiver_lbl.pack(anchor=tk.W, padx=15, pady=2)

        self.llm_value_lbl = tk.Label(llm_out_frame, text="Transaction Value: --", bg=BG_DARK, fg=FG_LIGHT, font=(self.font_family, 9, "bold"))
        self.llm_value_lbl.pack(anchor=tk.W, padx=15, pady=2)

        self.llm_explanation_txt = scrolledtext.ScrolledText(
            llm_out_frame, bg=BG_DARK, fg=FG_DIM, bd=0, height=5, font=(self.font_family, 9, "italic")
        )
        self.llm_explanation_txt.pack(fill=tk.BOTH, expand=True, padx=15, pady=(5, 10))

    def _update_server_status_ui(self) -> None:
        if self.server_running:
            self.status_lbl.configure(text=f"SERVER STATUS: ONLINE (Port {self.port})", fg=ACCENT_GREEN)
            self.start_btn.configure(state=tk.DISABLED, bg=FG_DIM)
            self.stop_btn.configure(state=tk.NORMAL, bg=ACCENT_RED)
        else:
            self.status_lbl.configure(text="SERVER STATUS: OFFLINE", fg=ACCENT_RED)
            self.start_btn.configure(state=tk.NORMAL, bg=ACCENT_GREEN)
            self.stop_btn.configure(state=tk.DISABLED, bg=FG_DIM)

    def start_server(self) -> None:
        if self.server_running:
            return

        def _serve() -> None:
            try:
                # Custom dynamic secure port logic
                cfg = ServiceConfig(
                    host="127.0.0.1",
                    port=self.port,
                    jwt_secret="desktop-secure-secret-minimum-32-bytes-length",
                )
                self.server_instance = create_server(cfg)
                self.server_running = True
                self.root.after(0, self._update_server_status_ui)
                self.server_instance.serve_forever()
            except Exception as e:
                self.server_running = False
                err_msg = str(e)
                self.root.after(0, lambda: messagebox.showerror("Server Error", f"Failed to start server: {err_msg}"))
                self.root.after(0, self._update_server_status_ui)

        self.server_thread = threading.Thread(target=_serve, daemon=True)
        self.server_thread.start()

        # Brief sleep to allow port binding
        time.sleep(0.5)

    def stop_server(self) -> None:
        if not self.server_running or not self.server_instance:
            return
        try:
            self.server_instance.shutdown()
            self.server_running = False
            self._update_server_status_ui()
            messagebox.showinfo("System", "Deus Oculus API server stopped successfully.")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to stop server cleanly: {e}")

    def open_dashboard(self) -> None:
        webbrowser.open(f"http://localhost:{self.port}/dashboard")

    def run_sandbox_evaluation(self) -> None:
        if not HAS_DEUS_OCULUS:
            messagebox.showerror("Error", "Deus Oculus Core Engine missing!")
            return
        try:
            amount = float(self.amt_ent.get())
            sender = self.snd_ent.get()
            receiver = self.rcv_ent.get()

            # Dynamic rule engine evaluation logic
            engine = RuleEngine()

            # Construct standard evaluation envelope
            envelope = {
                "deterministicScore": 0.75 if amount >= 50000.0 else 0.25,
                "ruleSignals": [
                    {"ruleId": "velocity-24h", "triggered": amount >= 100000.0, "weight": 1.0},
                    {"ruleId": "identity-mismatch", "triggered": sender == receiver, "weight": 0.9}
                ],
                "typologies": [
                    {"name": "velocity", "score": 0.8 if amount >= 100000.0 else 0.1},
                    {"name": "identity", "score": 1.0 if sender == receiver else 0.0}
                ]
            }

            result = engine.evaluate(envelope)
            risk_score = result.composite_score
            decision = "allow"
            if risk_score >= 0.7:
                decision = "block"
            elif risk_score >= 0.4:
                decision = "review"

            # Output updates
            self.score_lbl.configure(text=f"Risk Score: {risk_score:.3f}", fg=FG_LIGHT)
            self.dec_lbl.configure(text=f"DECISION: {decision.upper()}", fg=_decision_color(decision))
        except ValueError:
            messagebox.showerror("Validation Error", "Please provide a valid numeric transaction amount.")

    def run_llm_parsing(self) -> None:
        xml_input = self.payload_txt.get("1.0", tk.END).strip()
        if not xml_input:
            messagebox.showwarning("Warning", "Please provide ISO 20022 XML payload content.")
            return

        self.root.config(cursor="watch")
        self.root.update()

        try:
            result = self.llm.parse_payload(xml_input)

            self.llm_sender_lbl.configure(text=f"Sender: {result.get('sender')}")
            self.llm_receiver_lbl.configure(text=f"Receiver: {result.get('receiver')}")
            self.llm_value_lbl.configure(text=f"Transaction Value: {result.get('amount')} {result.get('currency')}", fg=ACCENT_GREEN)

            self.llm_explanation_txt.delete("1.0", tk.END)
            self.llm_explanation_txt.insert(tk.END, result.get("explanation", "No explanation compiled."))
        except Exception as e:
            messagebox.showerror("LLM Error", f"Semantic analysis failed: {e}")
        finally:
            self.root.config(cursor="")


def main() -> None:
    root = tk.Tk()
    app = DeusOculusDesktopApp(root)

    def on_close() -> None:
        app.stop_server()
        root.destroy()

    # Handle clean socket close on exit
    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
