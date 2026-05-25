#!/usr/bin/env python3
"""Generate Python and TypeScript client SDKs from the OpenAPI spec.

Usage:
    python scripts/generate_sdk.py                    # generates both
    python scripts/generate_sdk.py --lang python      # Python only
    python scripts/generate_sdk.py --lang typescript   # TypeScript only

Requires:
    pip install openapi-python-client   (for Python SDK)
    npx @openapitools/openapi-generator-cli (for TypeScript SDK)
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

SPEC_PATH = Path(__file__).resolve().parents[1] / "docs" / "api" / "openapi.json"
SDK_OUTPUT_DIR = Path(__file__).resolve().parents[1] / "sdk"


def generate_python_sdk() -> bool:
    """Generate Python client SDK using openapi-python-client."""
    print("🐍 Generating Python SDK...")
    out_dir = SDK_OUTPUT_DIR / "python"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Check if openapi-python-client is available
    if shutil.which("openapi-python-client") is None:
        print("  ⚠ openapi-python-client not found. Install with:")
        print("    pip install openapi-python-client")
        print("  Generating minimal dataclass client instead...")
        return _generate_minimal_python_client(out_dir)

    try:
        subprocess.run(
            ["openapi-python-client", "generate", "--path", str(SPEC_PATH), "--output-path", str(out_dir), "--config", "{}"],
            check=True,
            capture_output=True,
        )
        print(f"  ✅ Python SDK generated at {out_dir}")
        return True
    except subprocess.CalledProcessError as exc:
        print(f"  ❌ Failed: {exc.stderr.decode()}")
        return _generate_minimal_python_client(out_dir)


def _generate_minimal_python_client(out_dir: Path) -> bool:
    """Generate a minimal typed Python client from the OpenAPI spec."""
    with open(SPEC_PATH) as f:
        spec = json.load(f)

    info = spec.get("info", {})
    paths = spec.get("paths", {})

    lines = [
        '"""Auto-generated Deus Oculus API client.',
        "",
        f"Generated from OpenAPI {info.get('version', 'unknown')}.",
        f"Title: {info.get('title', '')}",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "import json",
        "from dataclasses import dataclass",
        "from typing import Any",
        "from urllib.request import Request, urlopen",
        "",
        "",
        "@dataclass",
        "class DeusOculusClient:",
        '    """Minimal typed client for the Deus Oculus Decision API."""',
        "",
        "    base_url: str",
        '    jwt_token: str = ""',
        '    api_key: str = ""',
        "    timeout: int = 30",
        "",
        "    def _headers(self, tenant_id: str) -> dict[str, str]:",
        "        headers = {",
        '            "Content-Type": "application/json",',
        '            "X-Tenant-Id": tenant_id,',
        "        }",
        "        if self.jwt_token:",
        '            headers["Authorization"] = f"Bearer {self.jwt_token}"',
        "        if self.api_key:",
        '            headers["X-API-Key"] = self.api_key',
        "        return headers",
        "",
        "    def _request(self, method: str, path: str, headers: dict[str, str], body: dict | None = None) -> dict[str, Any]:",
        "        data = json.dumps(body).encode() if body else None",
        '        req = Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)',
        "        with urlopen(req, timeout=self.timeout) as resp:",
        "            return json.loads(resp.read())",
        "",
    ]

    # Generate methods for each path
    for path, methods in paths.items():
        for method, details in methods.items():
            if method in ("parameters", "servers"):
                continue
            func_name = details.get("summary", path).lower().replace(" ", "_").replace("/", "_").replace("-", "_")
            func_name = "".join(c for c in func_name if c.isalnum() or c == "_").strip("_")

            if method.upper() in ("POST",):
                lines.extend(
                    [
                        f"    def {func_name}(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:",
                        f'        """POST {path} — {details.get("summary", "")}"""',
                        f'        return self._request("POST", "{path}", self._headers(tenant_id), payload)',
                        "",
                    ]
                )
            elif method.upper() in ("GET",):
                lines.extend(
                    [
                        f'    def {func_name}(self, tenant_id: str = "", **params: Any) -> dict[str, Any]:',
                        f'        """GET {path} — {details.get("summary", "")}"""',
                        '        qs = "&".join(f"{k}={v}" for k, v in params.items()) if params else ""',
                        f'        url = "{path}" + (f"?{{qs}}" if qs else "")',
                        '        return self._request("GET", url, self._headers(tenant_id))',
                        "",
                    ]
                )

    lines.append("")

    client_path = out_dir / "client.py"
    client_path.write_text("\n".join(lines))
    init_path = out_dir / "__init__.py"
    init_path.write_text('from .client import DeusOculusClient\n\n__all__ = ["DeusOculusClient"]\n')
    print(f"  ✅ Minimal Python client generated at {client_path}")
    return True


def generate_typescript_sdk() -> bool:
    """Generate TypeScript client SDK using openapi-generator."""
    print("📘 Generating TypeScript SDK...")
    out_dir = SDK_OUTPUT_DIR / "typescript"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Check if npx is available
    if shutil.which("npx") is None:
        print("  ⚠ npx not found. Install Node.js to generate TypeScript SDKs.")
        return _generate_minimal_typescript_client(out_dir)

    try:
        subprocess.run(
            [
                "npx",
                "-y",
                "@openapitools/openapi-generator-cli",
                "generate",
                "-i",
                str(SPEC_PATH),
                "-g",
                "typescript-fetch",
                "-o",
                str(out_dir),
                "--skip-validate-spec",
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
        print(f"  ✅ TypeScript SDK generated at {out_dir}")
        return True
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        print("  ⚠ openapi-generator failed, generating minimal client...")
        return _generate_minimal_typescript_client(out_dir)


def _generate_minimal_typescript_client(out_dir: Path) -> bool:
    """Generate a minimal TypeScript client."""
    with open(SPEC_PATH) as f:
        spec = json.load(f)

    ts = [
        "// Auto-generated Deus Oculus API client",
        f"// OpenAPI version: {spec.get('info', {}).get('version', 'unknown')}",
        "",
        "export interface DecisionResult {",
        '  deterministicDecision: "allow" | "review" | "block";',
        '  finalDecision: "allow" | "review" | "block";',
        "  audit: { hashAlgo: string; artifactHash: string };",
        "  idempotent?: boolean;",
        "}",
        "",
        "export class DeusOculusClient {",
        "  constructor(",
        "    private baseUrl: string,",
        '    private token: string = "",',
        '    private apiKey: string = ""',
        "  ) {}",
        "",
        "  private headers(tenantId: string): Record<string, string> {",
        "    const h: Record<string, string> = {",
        '      "Content-Type": "application/json",',
        '      "X-Tenant-Id": tenantId,',
        "    };",
        '    if (this.token) h["Authorization"] = `Bearer ${this.token}`;',
        '    if (this.apiKey) h["X-API-Key"] = this.apiKey;',
        "    return h;",
        "  }",
        "",
        "  async evaluate(tenantId: string, payload: Record<string, unknown>): Promise<DecisionResult> {",
        "    const resp = await fetch(`${this.baseUrl}/v1/decisions`, {",
        '      method: "POST",',
        "      headers: this.headers(tenantId),",
        "      body: JSON.stringify(payload),",
        "    });",
        "    return resp.json();",
        "  }",
        "",
        "  async getDecision(tenantId: string, transactionId: string): Promise<DecisionResult> {",
        "    const resp = await fetch(`${this.baseUrl}/v1/decisions?transactionId=${transactionId}`, {",
        "      headers: this.headers(tenantId),",
        "    });",
        "    return resp.json();",
        "  }",
        "",
        "  async health(): Promise<{ status: string }> {",
        "    const resp = await fetch(`${this.baseUrl}/health`);",
        "    return resp.json();",
        "  }",
        "}",
        "",
    ]

    (out_dir / "index.ts").write_text("\n".join(ts))
    print(f"  ✅ Minimal TypeScript client generated at {out_dir / 'index.ts'}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate API client SDKs")
    parser.add_argument("--lang", choices=["python", "typescript", "both"], default="both")
    args = parser.parse_args()

    if not SPEC_PATH.exists():
        print(f"❌ OpenAPI spec not found at {SPEC_PATH}")
        return 1

    ok = True
    if args.lang in ("python", "both"):
        ok &= generate_python_sdk()
    if args.lang in ("typescript", "both"):
        ok &= generate_typescript_sdk()

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
