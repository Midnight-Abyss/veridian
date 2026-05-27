# ◈ Deus Oculus — Terminal Toolkit CLI Guide

Deus Oculus includes a powerful, cross-platform Command Line Interface (CLI) and interactive REPL designed to run on Windows, macOS, and Linux.

## How to Launch the Toolkit

The CLI can be launched in two modes:

### 1. Interactive REPL Mode
Running the command with no arguments opens the interactive shell with custom banner and color styling:
```powershell
python -m deus_oculus.toolkit
```

### 2. Direct CLI Command Mode
Execute single commands directly from your terminal:
```powershell
python -m deus_oculus.toolkit <command> [options]
```

---

## ◈ Command Reference by Task Group

### Group 1: Transaction Decisioning & Rules Evaluation

#### 1. `evaluate` — Run real-time single transaction analysis
Evaluates a single transaction against the active rules (`Velocity`, `AmountThreshold`, `GeographicAnomaly`, `TimePattern`, `IdentityMismatch`) and outputs risk score and decisions.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit evaluate --amount 15000.00 --currency USD --sender DEBTOR_AC_01 --receiver CREDITOR_AC_02
  ```
- **Arguments:**
  - `--amount <float>` (Transaction amount)
  - `--currency <str>` (Default: `USD`)
  - `--sender <str>` (Debtor IBAN/Account)
  - `--receiver <str>` (Creditor IBAN/Account)

#### 2. `batch` — Process transaction list
Processes a batch of multiple transaction payloads from a JSON file.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit batch --file path/to/transactions.json --out output_decisions.json
  ```
- **Arguments:**
  - `--file <path>` (Path to input transactions JSON file)
  - `--out <path>` (Optional: Path to output JSON decisions file)

#### 3. `backtest` — Offline historical simulation
Replays historical transaction payloads stored in JSONL formats to simulate fraud decisions under current rules configurations.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit backtest --file path/to/historical.jsonl
  ```

#### 4. `parsellm` — Semantic payload analysis using Lite-ParseLLM
Parses complex ISO 20022 XML messaging payloads and explains transaction fraud risk signals in natural language using the 8B LLM.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit parsellm --file path/to/payload.xml
  ```
- **Arguments:**
  - `--file <path>` (Path to XML payload file)
  - `--data <str>` (Raw XML payload string)
  - `--download` (Explicitly trigger 8B model download from Kaggle Hub)

---

### Group 2: Security & Threat Defense

#### 4. `posture` — Security posture monitor
Displays current system security posture score (from A+ through F), threat events count, active defense posture level, and key status.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit posture
  ```

#### 5. `threat` — Simulate security threat
Manually injects/simulates a security threat event to trigger real-time Adaptive Defense Orchestrator parameter mutations and quarantine mitigations.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit threat --type AUTH_BRUTE_FORCE --source 192.168.1.50
  ```
- **Arguments:**
  - `--type <str>` (e.g. `AUTH_BRUTE_FORCE`, `TENANT_ESCALATION`, `PAYLOAD_INJECTION`, `REPLAY_ATTACK`)
  - `--source <str>` (IP or Tenant identifier)

#### 6. `chaos` — Local fault injection simulator
Toggles active application-level chaos simulations (e.g. memory leaks, slow database pools, network drop simulation) to test resilience.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit chaos --toggle
  ```

---

### Group 3: Post-Quantum Cryptography (PQC)

#### 7. `sign` — Post-Quantum signing
Signs data payloads with a high-integrity hybrid signature consisting of classical cryptographic algorithms combined with pure Python `XMSS-lite` (Merkle tree + Winternitz OTS).
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit sign --data "transaction audit data"
  ```
- **Arguments:**
  - `--data <str>` (The text content to cryptographically sign)

#### 8. `verify` — Verify hybrid PQC signature
Verifies whether a signed cryptographic envelope is valid, authentic, and matches the correct public key and algorithms structure.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit verify --sig "<signature_hex>" --data "transaction audit data"
  ```
- **Arguments:**
  - `--sig <str>` (The hex string signature)
  - `--data <str>` (The original data string)

#### 9. `hash` — Quantum-resistant hashing
Generates a SHA3-256 / SHAKE-256 quantum-resistant digest hash.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit hash --data "payload"
  ```

---

### Group 4: Server Operations & Governance

#### 10. `serve` — Launch production decision API server
Launches the Deus Oculus ASGI/WSGI HTTP decision engine endpoint.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit serve --port 8080 --host 0.0.0.0
  ```
- **Arguments:**
  - `--host <str>` (Default: `127.0.0.1` / containerized defaults `0.0.0.0`)
  - `--port <int>` (Default: `8080`)

#### 11. `health` — Check server health probes
Probes running servers' deep component-level health status (rule engine, db pool, rate limiter).
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit health --url http://localhost:8080
  ```

#### 12. `report` — Automated compliance report compiler
Generates an automated, auditable compliance checklist scorecard for SOC 2 / PCI-DSS and outputs a markdown validation file.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit report --format markdown
  ```

#### 13. `federate` — Threat intelligence sync
Exports active threat profiles, quarantine actions, and blocked bad actors list to feed the cross-node federated signals system.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit federate
  ```

#### 14. `status` — Show toolkit status
Lists toolkit module availability (`Engine`, `PQC`, `Defense`, `Health`) based on environment setup.
- **Usage:**
  ```powershell
  python -m deus_oculus.toolkit status
  ```
