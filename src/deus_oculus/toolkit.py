#!/usr/bin/env python3
"""Deus Oculus Terminal Toolkit — Cross-platform CLI for fraud intelligence.

Provides a rich interactive terminal interface for:
- Real-time transaction evaluation and batch processing
- Security posture monitoring and defense management
- PQC cryptographic operations
- Server health monitoring
- API client operations

Works on Windows, macOS, and Linux terminals.

Usage:
    # Interactive mode
    python -m deus_oculus.toolkit

    # Quick commands
    python -m deus_oculus.toolkit evaluate --score 0.78 --typology rapid-transfers:0.8
    python -m deus_oculus.toolkit posture
    python -m deus_oculus.toolkit health --url http://localhost:8080
    python -m deus_oculus.toolkit sign --data "audit payload"
    python -m deus_oculus.toolkit serve --port 8080
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
import uuid
from typing import Any

# ── Internal imports (graceful if not installed) ──
try:
    from deus_oculus.engine import evaluate_transaction, evaluate_with_rules  # noqa: F401
    from deus_oculus.rules import (  # noqa: F401
        AmountThresholdRule,
        GeographicAnomalyRule,
        IdentityMismatchRule,
        TimePatternRule,
        TypologyAggregator,
        VelocityRule,
    )

    HAS_ENGINE = True
except ImportError:
    HAS_ENGINE = False

try:
    from deus_oculus.pqc import CryptoOrchestrator, HashAlgorithm, HybridMode

    HAS_PQC = True
except ImportError:
    HAS_PQC = False

try:
    from deus_oculus.defense import DefenseOrchestrator, ThreatEvent, ThreatType

    HAS_DEFENSE = True
except ImportError:
    HAS_DEFENSE = False

try:
    from deus_oculus.health import HealthChecker  # noqa: F401

    HAS_HEALTH = True
except ImportError:
    HAS_HEALTH = False


# ── ANSI Colors ──
class C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    WHITE = "\033[97m"
    BG_RED = "\033[41m"
    BG_GREEN = "\033[42m"
    BG_BLUE = "\033[44m"


BANNER = f"""
{C.CYAN}{C.BOLD}
    ╔══════════════════════════════════════════════════════╗
    ║         ◈  D E U S   O C U L U S  ◈                ║
    ║       Fraud Intelligence Toolkit v0.3.0              ║
    ║                                                      ║
    ║   Post-Quantum • Adaptive Defense • Real-Time Rules  ║
    ╚══════════════════════════════════════════════════════╝
{C.RESET}"""

HELP_TEXT = f"""
{C.BOLD}Available Commands:{C.RESET}
  {C.GREEN}evaluate{C.RESET}    Evaluate a transaction against fraud rules
  {C.GREEN}batch{C.RESET}       Process a batch of transactions from JSON file
  {C.GREEN}posture{C.RESET}     Display current security posture
  {C.GREEN}sign{C.RESET}        Sign data with hybrid PQC + classical crypto
  {C.GREEN}verify{C.RESET}      Verify a PQC signature
  {C.GREEN}hash{C.RESET}        Quantum-resistant hash of data
  {C.GREEN}threat{C.RESET}      Simulate a threat event
  {C.GREEN}chaos{C.RESET}       Toggle application-level chaos injection
  {C.GREEN}federate{C.RESET}    Export top threats to federated signal protocol
  {C.GREEN}report{C.RESET}      Generate compliance reports (SOC2, PCI-DSS)
  {C.GREEN}backtest{C.RESET}    Replay historical JSONL payloads offline
  {C.GREEN}parsellm{C.RESET}    Semantic payload analysis using Lite-ParseLLM
  {C.GREEN}health{C.RESET}      Check server health
  {C.GREEN}serve{C.RESET}       Start the Deus Oculus API server
  {C.GREEN}status{C.RESET}      Show toolkit capabilities
  {C.GREEN}help{C.RESET}        Show this help
  {C.GREEN}exit{C.RESET}        Exit toolkit
"""


def _print_header(title: str) -> None:
    width = 56
    print(f"\n{C.CYAN}{'─' * width}{C.RESET}")
    print(f"{C.BOLD}{C.WHITE}  {title}{C.RESET}")
    print(f"{C.CYAN}{'─' * width}{C.RESET}")


def _print_kv(key: str, value: Any, color: str = C.WHITE) -> None:
    print(f"  {C.DIM}{key:.<30}{C.RESET} {color}{value}{C.RESET}")


def _decision_color(decision: str) -> str:
    return {
        "allow": C.GREEN,
        "review": C.YELLOW,
        "block": C.RED,
    }.get(decision, C.WHITE)


# ── Commands ──


def cmd_evaluate(args: list[str]) -> None:
    """Evaluate a transaction against fraud rules."""
    if not HAS_ENGINE:
        print(f"{C.RED}Engine not available. Install: pip install -e .[dev]{C.RESET}")
        return

    parser = argparse.ArgumentParser(prog="evaluate")
    parser.add_argument("--score", type=float, default=0.65, help="Deterministic score (0-1)")
    parser.add_argument("--typology", action="append", default=[], help="name:score pairs")
    parser.add_argument("--tx-id", default="", help="Transaction ID")
    opts = parser.parse_args(args)

    tx_id = opts.tx_id or f"tx-{uuid.uuid4().hex[:8]}"
    typologies = []
    for t in opts.typology:
        parts = t.split(":")
        typologies.append({"name": parts[0], "score": float(parts[1]) if len(parts) > 1 else 0.5})

    if not typologies:
        typologies = [{"name": "rapid-transfers", "score": 0.7}, {"name": "new-beneficiary", "score": 0.5}]

    envelope = {
        "transactionId": tx_id,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "deterministicScore": opts.score,
        "typologies": typologies,
        "ruleSignals": [
            {"ruleId": "velocity-24h", "triggered": opts.score > 0.6, "weight": opts.score},
            {"ruleId": "identity-mismatch", "triggered": opts.score >= 0.85, "weight": 0.9},
            {"ruleId": "geo-distance", "triggered": False, "weight": 0.2},
        ],
    }

    result = evaluate_with_rules(envelope)
    det_decision = result.get("deterministicDecision", "unknown")
    det_color = _decision_color(det_decision)

    _print_header("Transaction Evaluation Result")
    _print_kv("Transaction ID", tx_id, C.CYAN)
    _print_kv("Input Score", f"{opts.score:.2f}")
    _print_kv("Deterministic Decision", det_decision, det_color)
    _print_kv("Artifact Hash", result.get("audit", {}).get("artifactHash", "")[:32] + "...")

    rules = result.get("ruleAnalysis", {})
    if rules:
        print(f"\n  {C.BOLD}Rule Analysis:{C.RESET}")
        for rule in rules.get("ruleResults", []):
            fired = "🔴 FIRED" if rule.get("triggered") else "🟢 clear"
            print(f"    {rule.get('ruleId', '?'):.<25} {fired}  (score: {rule.get('score', 0):.2f})")

    print()


def cmd_batch(args: list[str]) -> None:
    """Process batch transactions from a JSON file."""
    if not HAS_ENGINE:
        print(f"{C.RED}Engine not available.{C.RESET}")
        return

    parser = argparse.ArgumentParser(prog="batch")
    parser.add_argument("file", help="JSON file with transaction array")
    opts = parser.parse_args(args)

    try:
        with open(opts.file) as f:
            items = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError) as e:
        print(f"{C.RED}Error: {e}{C.RESET}")
        return

    if not isinstance(items, list):
        items = [items]

    _print_header(f"Batch Processing: {len(items)} transactions")
    for i, envelope in enumerate(items, 1):
        result = evaluate_with_rules(envelope)
        dec = result.get("deterministicDecision", "?")
        color = _decision_color(dec)
        tx_id = envelope.get("transactionId", f"item-{i}")
        print(f"  [{i:03d}] {tx_id:.<35} {color}{dec}{C.RESET}")

    print(f"\n  {C.GREEN}✓ Processed {len(items)} transactions{C.RESET}\n")


def cmd_posture(_args: list[str]) -> None:
    """Show security posture."""
    if not HAS_DEFENSE:
        print(f"{C.RED}Defense module not available.{C.RESET}")
        return

    defense = DefenseOrchestrator()
    posture = defense.security_posture()

    grade_colors = {"A+": C.GREEN, "A": C.GREEN, "A-": C.GREEN, "B+": C.YELLOW, "B": C.YELLOW}
    grade_color = grade_colors.get(posture.grade, C.RED)

    _print_header("Security Posture")
    _print_kv("Score", f"{posture.score:.3f}", C.CYAN)
    _print_kv("Grade", posture.grade, grade_color)
    _print_kv("Active Threats", posture.active_threats)
    _print_kv("Active Patterns", posture.active_patterns)
    _print_kv("Active Mutations", posture.active_mutations)
    _print_kv("Blocked Sources", posture.blocked_sources)

    print(f"\n  {C.BOLD}Recommendations:{C.RESET}")
    for rec in posture.recommendations:
        print(f"    • {rec}")
    print()


def cmd_sign(args: list[str]) -> None:
    """Sign data with PQC."""
    if not HAS_PQC:
        print(f"{C.RED}PQC module not available.{C.RESET}")
        return

    parser = argparse.ArgumentParser(prog="sign")
    parser.add_argument("--data", required=True, help="Data to sign")
    parser.add_argument("--mode", choices=["hybrid", "classical", "pq"], default="hybrid")
    parser.add_argument("--key-id", default="toolkit-key")
    opts = parser.parse_args(args)

    mode_map = {"hybrid": HybridMode.HYBRID, "classical": HybridMode.CLASSICAL, "pq": HybridMode.POST_QUANTUM}
    crypto = CryptoOrchestrator(mode=mode_map[opts.mode])
    sig = crypto.sign(opts.data.encode(), key_id=opts.key_id)

    _print_header("PQC Signature")
    _print_kv("Mode", sig.mode, C.MAGENTA)
    _print_kv("Algorithm", sig.algorithm, C.CYAN)
    _print_kv("Hash Algorithm", sig.hash_algorithm)
    _print_kv("Artifact Hash", sig.artifact_hash[:32] + "...")
    _print_kv("Classical Sig", (sig.classical_sig[:32] + "...") if sig.classical_sig else "N/A")
    _print_kv("PQ Sig", (sig.pq_sig[:32] + "...") if sig.pq_sig else "N/A")
    _print_kv("Key ID", sig.key_id)

    # Verify
    ok = crypto.verify(opts.data.encode(), sig)
    status = f"{C.GREEN}✓ VERIFIED{C.RESET}" if ok else f"{C.RED}✗ FAILED{C.RESET}"
    print(f"\n  Verification: {status}\n")


def cmd_hash(args: list[str]) -> None:
    """Quantum-resistant hash."""
    if not HAS_PQC:
        print(f"{C.RED}PQC module not available.{C.RESET}")
        return

    parser = argparse.ArgumentParser(prog="hash")
    parser.add_argument("--data", required=True)
    parser.add_argument("--algo", choices=["SHA3-256", "SHA3-512", "SHAKE-256", "SHA-256"], default="SHA3-256")
    opts = parser.parse_args(args)

    algo_map = {
        "SHA3-256": HashAlgorithm.SHA3_256,
        "SHA3-512": HashAlgorithm.SHA3_512,
        "SHAKE-256": HashAlgorithm.SHAKE256,
        "SHA-256": HashAlgorithm.SHA256,
    }
    from deus_oculus.pqc import QuantumResistantHasher

    h = QuantumResistantHasher.hash(opts.data.encode(), algo_map[opts.algo])

    _print_header("Quantum-Resistant Hash")
    _print_kv("Algorithm", opts.algo, C.CYAN)
    _print_kv("Input", opts.data[:40])
    _print_kv("Hash", h, C.GREEN)
    print()


def cmd_threat(args: list[str]) -> None:
    """Simulate a threat event."""
    if not HAS_DEFENSE:
        print(f"{C.RED}Defense module not available.{C.RESET}")
        return

    parser = argparse.ArgumentParser(prog="threat")
    parser.add_argument("--type", choices=[t.value for t in ThreatType], default="auth_failure")
    parser.add_argument("--ip", default="10.0.0.1")
    parser.add_argument("--tenant", default="test-tenant")
    parser.add_argument("--count", type=int, default=5)
    opts = parser.parse_args(args)

    threat_type = ThreatType(opts.type)
    defense = DefenseOrchestrator()

    _print_header(f"Simulating {opts.count}x {opts.type}")
    mutations_generated = []
    for _i in range(opts.count):
        mutations = defense.record_event(
            ThreatEvent(
                event_type=threat_type,
                source_ip=opts.ip,
                tenant_id=opts.tenant,
            )
        )
        if mutations:
            mutations_generated.extend(mutations)
            for m in mutations:
                print(f"  {C.YELLOW}⚡ {m.action.value}{C.RESET}: {m.reason}")

    posture = defense.security_posture()
    print(f"\n  Mutations applied: {C.CYAN}{len(mutations_generated)}{C.RESET}")
    print(f"  Posture after:    {C.BOLD}{posture.grade}{C.RESET} ({posture.score:.3f})\n")


def cmd_health(args: list[str]) -> None:
    """Check server health."""
    parser = argparse.ArgumentParser(prog="health")
    parser.add_argument("--url", default="http://localhost:8080")
    opts = parser.parse_args(args)

    from urllib.error import URLError
    from urllib.request import Request, urlopen

    _print_header(f"Health Check: {opts.url}")
    for path in ["/health", "/ready"]:
        try:
            req = Request(f"{opts.url}{path}")
            with urlopen(req, timeout=5) as resp:  # nosec B310 — URL is operator-configured (--url CLI arg) health check endpoint
                body = json.loads(resp.read())
                status_color = C.GREEN if resp.status == 200 else C.RED
                print(f"  {path:.<20} {status_color}{resp.status}{C.RESET}  {json.dumps(body)}")
        except URLError as e:
            print(f"  {path:.<20} {C.RED}UNREACHABLE{C.RESET}  ({e.reason})")
        except Exception as e:
            print(f"  {path:.<20} {C.RED}ERROR{C.RESET}  ({e})")
    print()


def cmd_serve(args: list[str]) -> None:
    """Start the API server."""
    parser = argparse.ArgumentParser(prog="serve")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--jwt-secret", default="dev-jwt-secret")
    opts = parser.parse_args(args)

    print(f"{C.GREEN}Starting Deus Oculus server on {opts.host}:{opts.port}...{C.RESET}")
    os.execvp(
        sys.executable,
        [
            sys.executable,
            "-m",
            "deus_oculus.api",
            "--host",
            opts.host,
            "--port",
            str(opts.port),
            "--jwt-secret",
            opts.jwt_secret,
        ],
    )


def cmd_status(_args: list[str]) -> None:
    """Show toolkit capabilities."""
    _print_header("Toolkit Status")
    checks = [
        ("Decision Engine", HAS_ENGINE),
        ("Post-Quantum Crypto", HAS_PQC),
        ("Adaptive Defense", HAS_DEFENSE),
        ("Health Checker", HAS_HEALTH),
    ]
    for name, available in checks:
        icon = f"{C.GREEN}✓{C.RESET}" if available else f"{C.RED}✗{C.RESET}"
        print(f"  {icon} {name}")

    print(f"\n  {C.DIM}Python {sys.version.split()[0]} on {sys.platform}{C.RESET}")
    print(f"  {C.DIM}Toolkit v0.3.0{C.RESET}\n")


def cmd_chaos(args: list[str]) -> None:
    """Toggle chaos injection."""
    parser = argparse.ArgumentParser(prog="chaos")
    parser.add_argument("--probability", type=float, default=1.0)
    parser.add_argument("--type", choices=["latency_spike", "db_drop", "redis_timeout"], default="latency_spike")
    parser.add_argument("--disable", action="store_true")
    opts = parser.parse_args(args)

    from deus_oculus.chaos import ChaosExperiment, ChaosMonkey

    monkey = ChaosMonkey()
    if opts.disable:
        monkey.disable()
        _print_header("Chaos Disabled")
    else:
        exp_map = {
            "latency_spike": ChaosExperiment.LATENCY_SPIKE,
            "db_drop": ChaosExperiment.DB_DROP,
            "redis_timeout": ChaosExperiment.REDIS_TIMEOUT,
        }
        monkey.enable(probability=opts.probability, experiment=exp_map[opts.type])
        _print_header("Chaos Injection Enabled")
        _print_kv("Experiment", opts.type, C.RED)
        _print_kv("Probability", f"{opts.probability * 100}%", C.YELLOW)

        print(f"\n  {C.BOLD}Simulating injection now...{C.RESET}")
        try:
            monkey.inject()
            print(f"  {C.GREEN}Application survived injection.{C.RESET}\n")
        except Exception as e:
            print(f"  {C.RED}Application threw exception: {e}{C.RESET}\n")


def cmd_federate(args: list[str]) -> None:
    """Export to federated signal protocol."""
    from deus_oculus.defense import ThreatEvent, ThreatType
    from deus_oculus.federation import FederationAdapter, SignalSeverity

    parser = argparse.ArgumentParser(prog="federate")
    parser.add_argument("--ip", default="192.168.1.50")
    parser.add_argument("--tenant", default="malicious-tenant-xyz")
    opts = parser.parse_args(args)

    adapter = FederationAdapter(institution_id="node-alpha", salt="global-salt")
    event = ThreatEvent(event_type=ThreatType.PAYLOAD_INJECTION, source_ip=opts.ip, tenant_id=opts.tenant)
    signal = adapter.export_event(event, SignalSeverity.CRITICAL)

    _print_header("Federated Signal Export (Anonymized)")
    if signal:
        _print_kv("Signal ID", signal.signal_id, C.CYAN)
        _print_kv("Severity", signal.severity.value, C.RED)
        _print_kv("Hashed Indicators", len(signal.hashed_indicators), C.YELLOW)
        for h in signal.hashed_indicators:
            print(f"    - {h[:32]}...")
    print()


def cmd_report(args: list[str]) -> None:
    """Generate compliance reports."""
    from deus_oculus.compliance import ComplianceReportGenerator

    parser = argparse.ArgumentParser(prog="report")
    parser.add_argument("--type", choices=["soc2", "pci"], default="soc2")
    opts = parser.parse_args(args)

    generator = ComplianceReportGenerator(institution_id="hq-eu-west")

    report = generator.generate_soc2_summary() if opts.type == "soc2" else generator.generate_pci_dss_summary()

    _print_header(f"{opts.type.upper()} Document Generation")
    print(report)
    print()


def cmd_backtest(args: list[str]) -> None:
    """Replay historical JSONL payloads offline."""
    parser = argparse.ArgumentParser(prog="backtest")
    parser.add_argument("file", help="JSONL file with historical payloads")
    opts = parser.parse_args(args)

    from deus_oculus.backtest import BacktestEngine
    from deus_oculus.repositories import create_repository

    repo = create_repository({})
    engine = BacktestEngine(repo)

    _print_header(f"Offline Historical Replay: {opts.file}")
    print(f"  {C.YELLOW}Running simulation...{C.RESET}")
    start = time.time()
    results = engine.replay_file(opts.file)
    dur = time.time() - start

    if results["total"] == 0:
        print(f"  {C.RED}No records processed.{C.RESET}\n")
        return

    acc = results["matched"] / results["total"] * 100

    _print_kv("Total Records Examined", results["total"])
    _print_kv("Accuracy vs Expected", f"{acc:.2f}%", C.GREEN if acc > 80 else C.RED)
    _print_kv("True Positives (Blocked)", results["true_positives"])
    _print_kv("False Positives (Ghost)", results["false_positives"], C.YELLOW)
    _print_kv("False Negatives (Missed)", results["false_negatives"], C.RED)
    _print_kv("Average Latency/Req", f"{results['latency_ms_avg']}ms", C.CYAN)
    print(f"\n  {C.DIM}Completed in {dur:.2f}s{C.RESET}\n")


def cmd_parsellm(args: list[str]) -> None:
    """Parse a transaction payload using Lite-ParseLLM."""
    parser = argparse.ArgumentParser(prog="parsellm")
    parser.add_argument("--file", help="Path to ISO 20022 XML payload file")
    parser.add_argument("--data", help="Raw inline XML payload string")
    parser.add_argument("--download", action="store_true", help="Download model from Kaggle Hub")
    opts = parser.parse_args(args)

    from deus_oculus.ml.lite_parse_llm import LiteParseLLM

    _print_header("Lite-ParseLLM Semantic Parsing")

    llm = LiteParseLLM()

    if opts.download:
        print(f"  {C.YELLOW}Triggering model download from Kaggle Hub...{C.RESET}")
        path = llm.download_model()
        if path:
            print(f"  {C.GREEN}Model ready at: {path}{C.RESET}\n")
        else:
            print(f"  {C.RED}Model download failed. Using local fallback.{C.RESET}\n")

    payload = ""
    if opts.file:
        try:
            with open(opts.file, encoding="utf-8") as f:
                payload = f.read()
        except Exception as e:
            print(f"  {C.RED}Failed to read file: {e}{C.RESET}\n")
            return
    elif opts.data:
        payload = opts.data
    else:
        payload = """<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pacs.008.001.02">
            <FIToFICstmrCdtTrf>
                <CdtTrfTxInf>
                    <IntrBkSttlmAmt Ccy="USD">150000.00</IntrBkSttlmAmt>
                    <Dbtr><Nm>LEGACY-CORP</Nm></Dbtr>
                    <Cdtr><Nm>LEGACY-CORP</Nm></Cdtr>
                </CdtTrfTxInf>
            </FIToFICstmrCdtTrf>
        </Document>"""
        print(f"  {C.DIM}No payload provided. Using standard evaluation demo envelope...{C.RESET}")

    print(f"  {C.CYAN}Invoking semantic analysis...{C.RESET}")
    start = time.time()
    result = llm.parse_payload(payload)
    dur = time.time() - start

    print()
    _print_kv("Sender Identity", result.get("sender"))
    _print_kv("Receiver Identity", result.get("receiver"))
    _print_kv("Transaction Value", f"{result.get('amount')} {result.get('currency')}", C.GREEN)
    _print_kv("Assessed Risk Score", f"{result.get('risk_score')}", _decision_color("block" if result.get("risk_score", 0) > 0.5 else "allow"))
    print(f"\n  {C.BOLD}Semantic Explanation:{C.RESET}")
    print(f"  {C.WHITE}{result.get('explanation')}{C.RESET}")
    print(f"\n  {C.DIM}Inference completed in {dur:.2f}s{C.RESET}\n")


COMMANDS = {
    "evaluate": cmd_evaluate,
    "batch": cmd_batch,
    "posture": cmd_posture,
    "sign": cmd_sign,
    "hash": cmd_hash,
    "threat": cmd_threat,
    "chaos": cmd_chaos,
    "federate": cmd_federate,
    "report": cmd_report,
    "backtest": cmd_backtest,
    "parsellm": cmd_parsellm,
    "health": cmd_health,
    "serve": cmd_serve,
    "status": cmd_status,
    "help": lambda _: print(HELP_TEXT),
}


def interactive_mode() -> None:
    """Run interactive REPL."""
    print(BANNER)
    cmd_status([])
    print(HELP_TEXT)

    while True:
        try:
            raw = input(f"{C.CYAN}deus-oculus>{C.RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{C.DIM}Goodbye.{C.RESET}")
            break

        if not raw:
            continue
        if raw in ("exit", "quit", "q"):
            print(f"{C.DIM}Goodbye.{C.RESET}")
            break

        parts = raw.split()
        cmd_name = parts[0].lower()
        cmd_args = parts[1:]

        handler = COMMANDS.get(cmd_name)
        if handler:
            try:
                handler(cmd_args)
            except SystemExit:
                pass  # argparse calls sys.exit on --help
            except Exception as e:
                print(f"{C.RED}Error: {e}{C.RESET}")
        else:
            print(f"{C.YELLOW}Unknown command: {cmd_name}. Type 'help' for commands.{C.RESET}")


def main() -> int:
    """Entry point — CLI or interactive mode."""
    if len(sys.argv) > 1:
        cmd_name = sys.argv[1].lower()
        handler = COMMANDS.get(cmd_name)
        if handler:
            with contextlib.suppress(SystemExit):
                handler(sys.argv[2:])
            return 0
        else:
            print(f"Unknown command: {cmd_name}")
            print(HELP_TEXT)
            return 1
    else:
        interactive_mode()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
