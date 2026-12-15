import base64
import hashlib
import hmac
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from veridian.api import (
    PostgresDecisionRepository,
    RepositoryConflictError,
    RepositoryTransientError,
    ServiceConfig,
    SQLiteDecisionRepository,
    TenantRateLimiter,
    create_server,
    make_handler,
    parse_args,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import validate_repo as vr  # noqa: E402

EXAMPLE_PATH = ROOT / "examples" / "decision-envelope.example.json"
CONTRACT_PATH = ROOT / "contracts" / "decision-envelope.schema.json"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def build_jwt(
    secret: str, issuer: str, audience: str, scopes: list[str], tenants: list[str], sub: str = "tester", exp_s: int = 3600
) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": sub,
        "iss": issuer,
        "aud": audience,
        "exp": int(time.time()) + exp_s,
        "scope": " ".join(scopes),
        "tenants": tenants,
    }
    h = _b64url(json.dumps(header, separators=(",", ":")).encode())
    p = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
    s = _b64url(sig)
    return f"{h}.{p}.{s}"


def create_server_for_repo(repo, secret: str):
    config = ServiceConfig(
        host="127.0.0.1",
        port=0,
        db_path="unused.db",
        jwt_secret=secret,
        jwt_issuer="veridian",
        jwt_audience="veridian-api",
        rate_limit_per_minute=500,
    )
    return ThreadingHTTPServer((config.host, config.port), make_handler(repo, config))


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        db_path = str(Path(self.tempdir.name) / "decisions.db")
        self.jwt_secret = "test-secret-for-jwt-signing-that-is-32-bytes"
        self.jwt_issuer = "veridian"
        self.jwt_audience = "veridian-api"
        self.tenant = "bank-a"
        self.server = create_server(
            ServiceConfig(
                host="127.0.0.1",
                port=0,
                db_path=db_path,
                jwt_secret=self.jwt_secret,
                jwt_issuer=self.jwt_issuer,
                jwt_audience=self.jwt_audience,
                rate_limit_per_minute=500,
            )
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address  # type: ignore[misc]
        self.base_url = f"http://{host}:{port}"  # type: ignore[str-bytes-safe]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        if hasattr(self.server, "_repo"):
            try:
                self.server._repo.close()
            except Exception:
                pass
        try:
            self.tempdir.cleanup()
        except OSError:
            pass

    def _restart_server(self, **config_overrides: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        if hasattr(self.server, "_repo"):
            try:
                self.server._repo.close()
            except Exception:
                pass

        config_kwargs: dict[str, object] = {
            "host": "127.0.0.1",
            "port": 0,
            "db_path": str(Path(self.tempdir.name) / "decisions-restarted.db"),
            "jwt_secret": self.jwt_secret,
            "jwt_issuer": self.jwt_issuer,
            "jwt_audience": self.jwt_audience,
            "rate_limit_per_minute": 500,
        }
        config_kwargs.update(config_overrides)
        self.server = create_server(
            ServiceConfig(
                **config_kwargs,  # type: ignore[arg-type]
            )
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address  # type: ignore[misc]
        self.base_url = f"http://{host}:{port}"  # type: ignore[str-bytes-safe]

    def _token(self, scopes: list[str], tenants: list[str] | None = None):
        return build_jwt(
            secret=self.jwt_secret,
            issuer=self.jwt_issuer,
            audience=self.jwt_audience,
            scopes=scopes,
            tenants=tenants or [self.tenant],
        )

    def _post(self, payload: dict, headers: dict[str, str] | None = None, scopes: list[str] | None = None) -> dict:
        token = self._token(scopes or ["decisions:write", "decisions:read", "audit:read"])
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": "bank-a",
                **(headers or {}),
            },
            method="POST",
        )
        with urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8"))  # type: ignore[no-any-return]

    def _get(self, path: str, headers: dict[str, str] | None = None, scopes: list[str] | None = None) -> tuple[dict, dict]:
        token = self._token(scopes or ["decisions:read", "audit:read"])
        req = Request(
            self.base_url + path,
            headers={
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": "bank-a",
                **(headers or {}),
            },
            method="GET",
        )
        with urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8")), dict(resp.headers)

    def _live_openapi(self) -> dict:
        req = Request(self.base_url + "/openapi.json", method="GET")
        with urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8"))  # type: ignore[no-any-return]

    def test_health(self):
        with urlopen(self.base_url + "/health") as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(body["status"], "ok")

    def test_ready(self):
        with urlopen(self.base_url + "/ready") as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(body["status"], "ready")

    def test_decision_endpoint(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        out = self._post(payload)
        self.assertIn("finalDecision", out)
        self.assertFalse(out["idempotent"])

    def test_rate_limit_triggers_429(self) -> None:
        """E2E: server with limit=1 must return 429 on the second request to the same tenant."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            secret = "rate-limit-e2e-secret-that-is-32-bytes-ok"
            limited_server = create_server(
                ServiceConfig(
                    host="127.0.0.1",
                    port=0,
                    db_path=str(Path(td) / "rl.db"),
                    jwt_secret=secret,
                    jwt_issuer="veridian",
                    jwt_audience="veridian-api",
                    rate_limit_per_minute=1,
                )
            )
            t = threading.Thread(target=limited_server.serve_forever, daemon=True)
            t.start()
            host, port = limited_server.server_address  # type: ignore[misc]
            base = f"http://{host}:{port}"  # type: ignore[str-bytes-safe]
            token = build_jwt(secret, "veridian", "veridian-api", ["decisions:write"], ["bank-a"])
            payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": "bank-a",
            }
            try:
                # First request must succeed
                req1 = Request(base + "/v1/decisions", data=json.dumps(payload).encode(), headers=headers, method="POST")
                with urlopen(req1) as resp:
                    self.assertEqual(resp.status, 200)
                # Second request must be rate-limited
                payload2 = json.loads(json.dumps(payload))
                payload2["transactionId"] = payload["transactionId"] + "-b"
                req2 = Request(base + "/v1/decisions", data=json.dumps(payload2).encode(), headers=headers, method="POST")
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(req2)
                self.assertEqual(ctx.exception.code, 429)
                body = json.loads(ctx.exception.read().decode())
                self.assertEqual(body["error"]["code"], "rate_limited")
            finally:
                limited_server.shutdown()
                limited_server.server_close()
                t.join(timeout=2)

    def test_idempotent_replay(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        first = self._post(payload)
        second = self._post(payload)
        self.assertEqual(first["deterministicDecision"], second["deterministicDecision"])
        self.assertEqual(first["finalDecision"], second["finalDecision"])
        self.assertEqual(first["audit"], second["audit"])
        self.assertNotEqual(first["requestId"], second["requestId"])
        self.assertTrue(second["idempotent"])

    def test_duplicate_submission_replays_original_response_even_when_payload_changes(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        original = self._post(payload)

        mutated = json.loads(json.dumps(payload))
        mutated["deterministicScore"] = 0.99
        mutated["ai"]["riskScore"] = 0.01
        replayed = self._post(mutated)

        self.assertTrue(replayed["idempotent"])
        self.assertEqual(replayed["finalDecision"], original["finalDecision"])
        self.assertEqual(replayed["deterministicDecision"], original["deterministicDecision"])
        self.assertEqual(replayed["audit"], original["audit"])

        audit, _ = self._get("/v1/audit/recent?limit=10")
        saved_events = [item for item in audit["items"] if item["event_type"] == "decision.saved"]
        self.assertEqual(len(saved_events), 1)

    def test_idempotent_replay_does_not_recompute_under_different_ai_header(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        # Engine computes deterministicScore from ruleSignals server-side.
        # Empty signals -> score 0.0 -> allow. Same score on replay = idempotent.
        payload.pop("audit", None)
        payload["ruleSignals"] = []
        payload["ai"]["riskScore"] = 0.95

        first = self._post(payload)
        replayed = self._post(payload, headers={"X-AI-Enforcement": "true"})

        self.assertEqual(first["finalDecision"], "allow")
        self.assertEqual(replayed["finalDecision"], first["finalDecision"])
        self.assertEqual(replayed["deterministicDecision"], first["deterministicDecision"])
        self.assertEqual(replayed["audit"]["artifactHash"], first["audit"]["artifactHash"])
        self.assertTrue(replayed["idempotent"])

    def test_get_by_transaction(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        tx_id = payload["transactionId"]
        self._post(payload)
        got, _ = self._get(f"/v1/decisions?transactionId={tx_id}")
        self.assertTrue(got["idempotent"])
        self.assertIn("audit", got)

    def test_get_recent(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        self._post(payload)
        got, _ = self._get("/v1/decisions/recent?limit=10")
        self.assertIn("items", got)
        self.assertGreaterEqual(len(got["items"]), 1)

    def test_audit_recent(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        self._post(payload)
        got, _ = self._get("/v1/audit/recent?limit=10")
        self.assertIn("items", got)
        self.assertGreaterEqual(len(got["items"]), 1)
        self.assertEqual(got["items"][0]["event_type"], "decision.saved")

    def test_batch_decisions(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        payload2 = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        payload2["transactionId"] = "tx-2026-000002"
        token = self._token(["decisions:write"])
        req = Request(
            self.base_url + "/v1/decisions/batch",
            data=json.dumps({"items": [payload, payload2]}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        with urlopen(req) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(out["total"], 2)
        self.assertEqual(out["saved"], 2)
        self.assertEqual(out["failed"], 0)

    def test_batch_limit_configurable(self):
        self._restart_server(db_path=str(Path(self.tempdir.name) / "decisions-batch-limit.db"), max_batch_items=1)

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        payload2 = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        payload2["transactionId"] = "tx-2026-009999"
        token = self._token(["decisions:write"])
        req = Request(
            self.base_url + "/v1/decisions/batch",
            data=json.dumps({"items": [payload, payload2]}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 400)
        body = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertEqual(body["error"]["code"], "batch_too_large")

    def test_openapi_contract_alignment_is_authoritative(self):
        spec = vr.load_json(ROOT / "docs" / "api" / "openapi.json")
        contract = vr.load_json(CONTRACT_PATH)
        vr.validate_openapi_contract_alignment(contract, spec)
        vr.validate_auth_configuration_safety(spec)

    def test_openapi(self):
        spec = self._live_openapi()
        self.assertEqual(spec["openapi"], "3.0.3")
        self.assertIn("/v1/decisions", spec["paths"])
        self.assertIn("legacyApiKey", spec["components"]["securitySchemes"])
        decision_body = spec["paths"]["/v1/decisions"]["post"]["requestBody"]
        self.assertTrue(decision_body["required"])
        self.assertIn("application/json", decision_body["content"])
        decision_schema = decision_body["content"]["application/json"]["schema"]
        self.assertEqual(decision_schema["$ref"], "#/components/schemas/DecisionEnvelopeRequest")
        self.assertEqual(
            spec["components"]["schemas"]["DecisionEnvelopeRequest"]["$ref"],
            "../../contracts/decision-envelope.schema.json",
        )
        batch_items_schema = spec["paths"]["/v1/decisions/batch"]["post"]["requestBody"]["content"]["application/json"]["schema"][
            "properties"
        ]["items"]
        self.assertEqual(batch_items_schema["maxItems"], 100)
        self.assertEqual(batch_items_schema["items"]["$ref"], "#/components/schemas/DecisionEnvelopeRequest")

    def test_live_openapi_documents_runtime_error_contracts_for_read_endpoints(self):
        spec = self._live_openapi()

        cases = [
            ("/v1/decisions", "get", "/v1/decisions", 400),
            ("/v1/decisions/recent", "get", "/v1/decisions/recent?limit=oops", 400),
            ("/v1/audit/recent", "get", "/v1/audit/recent?limit=oops", 400),
        ]

        for path_key, method, request_path, expected_status in cases:
            with self.subTest(path=path_key, status=expected_status):
                req = Request(
                    self.base_url + request_path,
                    headers={
                        "Authorization": f"Bearer {build_jwt(self.jwt_secret, 'veridian', 'veridian-api', ['decisions:read', 'audit:read'], ['bank-a'])}",
                        "X-Tenant-Id": "bank-a",
                    },
                    method="GET",
                )
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(req)
                self.assertEqual(ctx.exception.code, expected_status)
                self.assertIn(str(expected_status), spec["paths"][path_key][method]["responses"])

    def test_live_openapi_documents_get_rate_limit_responses(self):
        self._restart_server(
            db_path=str(Path(self.tempdir.name) / "decisions-read-rate-limit.db"),
            rate_limit_per_minute=1,
        )
        spec = self._live_openapi()

        self._get("/v1/decisions/recent?limit=1")
        with self.assertRaises(HTTPError) as ctx:
            self._get("/v1/decisions/recent?limit=1")
        self.assertEqual(ctx.exception.code, 429)
        self.assertIn("429", spec["paths"]["/v1/decisions/recent"]["get"]["responses"])

    def test_api_accepts_payload_that_matches_contract(self):
        schema = vr.load_json(CONTRACT_PATH)
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        vr.validate_against_schema(schema, payload)

        out = self._post(payload)

        self.assertIn("finalDecision", out)

    def test_api_rejects_client_supplied_deterministic_decision(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        payload["deterministicDecision"] = "review"
        token = self._token(["decisions:write"])
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 400)
        body = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertEqual(body["error"]["code"], "validation_error")
        self.assertIn("deterministicDecision", body["error"]["message"])

    def test_api_rejects_payloads_that_violate_contract(self):
        schema = vr.load_json(CONTRACT_PATH)
        cases = [
            ("empty_typologies", lambda payload: payload.__setitem__("typologies", []), "typologies"),
            ("invalid_rule_weight", lambda payload: payload["ruleSignals"][0].__setitem__("weight", 1.5), "ruleSignals[0].weight"),
            ("empty_ai_reason", lambda payload: payload["ai"].__setitem__("reasons", [""]), "ai.reasons[0]"),
            ("invalid_timestamp", lambda payload: payload.__setitem__("timestamp", "not-a-timestamp"), "timestamp"),
            ("unexpected_typology_field", lambda payload: payload["typologies"][0].__setitem__("extra", True), "typologies[0]"),
            ("empty_optional_ai_reasons", lambda payload: payload["ai"].__setitem__("reasons", []), "ai.reasons"),
        ]

        for name, mutate, expected_fragment in cases:
            with self.subTest(case=name):
                payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
                mutate(payload)

                with self.assertRaises(vr.SchemaValidationError):
                    vr.validate_against_schema(schema, payload)

                token = self._token(["decisions:write"])
                req = Request(
                    self.base_url + "/v1/decisions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {token}",
                        "X-Tenant-Id": "bank-a",
                    },
                    method="POST",
                )
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(req)
                self.assertEqual(ctx.exception.code, 400)
                body = json.loads(ctx.exception.read().decode("utf-8"))
                self.assertEqual(body["error"]["code"], "validation_error")
                self.assertIn(expected_fragment, body["error"]["message"])

    def test_payload_too_large(self):
        self._restart_server(db_path=str(Path(self.tempdir.name) / "decisions-small-limit.db"), max_request_bytes=128)

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        token = self._token(["decisions:write"])
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 413)

    def test_expired_jwt_rejected(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        token = build_jwt(
            secret=self.jwt_secret,
            issuer=self.jwt_issuer,
            audience=self.jwt_audience,
            scopes=["decisions:write"],
            tenants=[self.tenant],
            exp_s=-10,
        )
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 401)

    def test_wrong_audience_jwt_rejected(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        token = build_jwt(
            secret=self.jwt_secret,
            issuer=self.jwt_issuer,
            audience="wrong-audience",
            scopes=["decisions:write"],
            tenants=[self.tenant],
        )
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 401)

    def test_jwt_without_tenants_or_scopes_rejected(self):
        header = {"alg": "HS256", "typ": "JWT"}
        payload = {
            "sub": "tester",
            "iss": self.jwt_issuer,
            "aud": self.jwt_audience,
            "exp": int(time.time()) + 3600,
        }
        h = _b64url(json.dumps(header, separators=(",", ":")).encode())
        p = _b64url(json.dumps(payload, separators=(",", ":")).encode())
        sig = hmac.new(self.jwt_secret.encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
        token = f"{h}.{p}.{_b64url(sig)}"

        req = Request(
            self.base_url + "/v1/decisions/recent?limit=10",
            headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": self.tenant},
            method="GET",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 401)

    def test_metrics(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        self._post(payload)
        req = Request(self.base_url + "/metrics", method="GET")
        with urlopen(req) as resp:
            text = resp.read().decode("utf-8")
            headers = dict(resp.headers)
        self.assertIn("veridian_http_requests_total", text)
        self.assertEqual(headers.get("Content-Type"), "text/plain; version=0.0.4")

    def test_unauthorized(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Tenant-Id": self.tenant},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 401)

    def test_unsupported_media_type(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        token = self._token(["decisions:write"])
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "text/plain",
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 415)

    def test_forbidden_scope(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        token = self._token(["decisions:read"])  # missing write
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}", "X-Tenant-Id": self.tenant},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_jwt_allowed_scope_and_tenant_constraints_apply(self):
        self._restart_server(
            allowed_tenants=(self.tenant,),
            allowed_scopes=("decisions:write", "decisions:read"),
            allow_audit_read=False,
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        out = self._post(payload, scopes=["decisions:write", "decisions:read", "audit:read"])
        self.assertIn("finalDecision", out)

    def test_jwt_denied_for_server_disallowed_scope(self):
        self._restart_server(
            allowed_tenants=(self.tenant,),
            allowed_scopes=("decisions:read",),
            allow_audit_read=False,
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {build_jwt(self.jwt_secret, 'veridian', 'veridian-api', ['decisions:write'], ['bank-a'])}",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_jwt_allows_only_intersection_of_token_and_server_tenants(self):
        self._restart_server(
            allowed_tenants=(self.tenant,),
            allowed_scopes=("decisions:write",),
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        allowed_req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {build_jwt(self.jwt_secret, 'veridian', 'veridian-api', ['decisions:write'], ['bank-a'])}",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        with urlopen(allowed_req) as resp:
            allowed_body = json.loads(resp.read().decode("utf-8"))
        self.assertIn("finalDecision", allowed_body)

        forbidden_req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {build_jwt(self.jwt_secret, 'veridian', 'veridian-api', ['decisions:write'], ['bank-a'])}",
                "X-Tenant-Id": "bank-z",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(forbidden_req)
        self.assertEqual(ctx.exception.code, 403)
        body = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertEqual(body["error"]["code"], "tenant_forbidden")

    def test_jwt_denied_for_server_disallowed_tenant(self):
        self._restart_server(
            allowed_tenants=("bank-b",),
            allowed_scopes=("decisions:write",),
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {build_jwt(self.jwt_secret, 'veridian', 'veridian-api', ['decisions:write'], ['bank-a'])}",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_jwt_audit_endpoint_requires_server_audit_permission(self):
        self._restart_server(
            allowed_tenants=(self.tenant,),
            allowed_scopes=("decisions:read", "audit:read"),
            allow_audit_read=False,
        )

        req = Request(
            self.base_url + "/v1/audit/recent?limit=10",
            headers={
                "Authorization": f"Bearer {build_jwt(self.jwt_secret, 'veridian', 'veridian-api', ['decisions:write'], ['bank-a'])}",
                "X-Tenant-Id": "bank-a",
            },
            method="GET",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_legacy_api_key_header_authorized_when_enabled(self):
        self._restart_server(
            db_path=str(Path(self.tempdir.name) / "decisions-legacy.db"),
            legacy_api_key_allowed_tenants=(self.tenant,),
            legacy_api_key_allowed_scopes=("decisions:write",),
            allow_audit_read=False,
            enable_legacy_api_key=True,
            api_key="legacy-secret",
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Tenant-Id": "bank-a", "X-API-Key": "legacy-secret"},
            method="POST",
        )
        with urlopen(req) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        self.assertIn("finalDecision", out)

    def test_legacy_api_key_in_bearer_token_not_accepted(self):
        self._restart_server(
            db_path=str(Path(self.tempdir.name) / "decisions-legacy-bearer.db"),
            legacy_api_key_allowed_tenants=(self.tenant,),
            legacy_api_key_allowed_scopes=("decisions:write",),
            allow_audit_read=False,
            enable_legacy_api_key=True,
            api_key="legacy-secret",
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer legacy-secret",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 401)

    def test_legacy_api_key_limited_to_one_tenant(self):
        self._restart_server(
            legacy_api_key_allowed_tenants=(self.tenant,),
            legacy_api_key_allowed_scopes=("decisions:write",),
            allow_audit_read=False,
            enable_legacy_api_key=True,
            api_key="legacy-secret",
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Tenant-Id": "bank-a", "X-API-Key": "legacy-secret"},
            method="POST",
        )
        with urlopen(req) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        self.assertIn("finalDecision", out)

    def test_legacy_api_key_denied_for_different_tenant(self):
        self._restart_server(
            legacy_api_key_allowed_tenants=(self.tenant,),
            legacy_api_key_allowed_scopes=("decisions:write",),
            allow_audit_read=False,
            enable_legacy_api_key=True,
            api_key="legacy-secret",
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Tenant-Id": "bank-z", "X-API-Key": "legacy-secret"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_legacy_api_key_denied_for_server_allowed_but_unconfigured_tenant(self):
        self._restart_server(
            allowed_tenants=(self.tenant, "bank-z"),
            allowed_scopes=("decisions:write",),
            legacy_api_key_allowed_tenants=(self.tenant,),
            legacy_api_key_allowed_scopes=("decisions:write",),
            allow_audit_read=False,
            enable_legacy_api_key=True,
            api_key="legacy-secret",
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Tenant-Id": "bank-z", "X-API-Key": "legacy-secret"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_legacy_api_key_denied_for_ungranted_scope(self):
        self._restart_server(
            legacy_api_key_allowed_tenants=(self.tenant,),
            legacy_api_key_allowed_scopes=("decisions:read",),
            allow_audit_read=False,
            enable_legacy_api_key=True,
            api_key="legacy-secret",
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Tenant-Id": "bank-a", "X-API-Key": "legacy-secret"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_legacy_api_key_denied_for_server_allowed_but_unconfigured_scope(self):
        self._restart_server(
            allowed_tenants=(self.tenant,),
            allowed_scopes=("decisions:read", "audit:read"),
            legacy_api_key_allowed_tenants=(self.tenant,),
            legacy_api_key_allowed_scopes=("decisions:read",),
            allow_audit_read=True,
            enable_legacy_api_key=True,
            api_key="legacy-secret",
        )

        req = Request(
            self.base_url + "/v1/audit/recent?limit=10",
            headers={"X-Tenant-Id": "bank-a", "X-API-Key": "legacy-secret"},
            method="GET",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_legacy_api_key_denied_for_endpoint_not_in_allowlist(self):
        self._restart_server(
            legacy_api_key_allowed_tenants=(self.tenant,),
            legacy_api_key_allowed_scopes=("decisions:read",),
            legacy_api_key_allowed_endpoints=("GET /v1/decisions/recent",),
            allow_audit_read=False,
            enable_legacy_api_key=True,
            api_key="legacy-secret",
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Tenant-Id": "bank-a", "X-API-Key": "legacy-secret"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_legacy_api_key_config_rejects_authorization_header_and_wildcards(self):
        with self.assertRaises(RuntimeError):
            create_server(
                ServiceConfig(
                    host="127.0.0.1",
                    port=0,
                    db_path="ignored.db",
                    enable_legacy_api_key=True,
                    api_key="legacy-secret",
                    legacy_api_key_header="Authorization",
                    legacy_api_key_allowed_tenants=(self.tenant,),
                    legacy_api_key_allowed_scopes=("decisions:write",),
                )
            )

        with self.assertRaises(RuntimeError):
            create_server(
                ServiceConfig(
                    host="127.0.0.1",
                    port=0,
                    db_path="ignored.db",
                    enable_legacy_api_key=True,
                    api_key="legacy-secret",
                    legacy_api_key_allowed_tenants=("*",),
                    legacy_api_key_allowed_scopes=("decisions:write",),
                )
            )

        with self.assertRaises(RuntimeError):
            create_server(
                ServiceConfig(
                    host="127.0.0.1",
                    port=0,
                    db_path="ignored.db",
                    enable_legacy_api_key=True,
                    api_key="legacy-secret",
                    legacy_api_key_allowed_tenants=(self.tenant,),
                    legacy_api_key_allowed_scopes=("*",),
                )
            )

    def test_legacy_api_key_audit_endpoint_requires_explicit_scope(self):
        self._restart_server(
            legacy_api_key_allowed_tenants=(self.tenant,),
            legacy_api_key_allowed_scopes=("decisions:read",),
            allow_audit_read=False,
            enable_legacy_api_key=True,
            api_key="legacy-secret",
        )

        req = Request(
            self.base_url + "/v1/audit/recent?limit=10",
            headers={"X-Tenant-Id": "bank-a", "X-API-Key": "legacy-secret"},
            method="GET",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)

    def test_legacy_api_key_audit_endpoint_allowed_when_scope_and_flag_granted(self):
        self._restart_server(
            legacy_api_key_allowed_tenants=(self.tenant,),
            legacy_api_key_allowed_scopes=("decisions:write", "decisions:read", "audit:read"),
            allow_audit_read=True,
            enable_legacy_api_key=True,
            api_key="legacy-secret",
        )

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        self._post(
            payload,
            headers={"Authorization": "", "X-API-Key": "legacy-secret"},
            scopes=["decisions:write", "decisions:read", "audit:read"],
        )
        req = Request(
            self.base_url + "/v1/audit/recent?limit=10",
            headers={"X-Tenant-Id": "bank-a", "X-API-Key": "legacy-secret"},
            method="GET",
        )
        with urlopen(req) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        self.assertGreaterEqual(len(out["items"]), 1)

    def test_tenant_forbidden(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        token = self._token(["decisions:write"], tenants=["bank-z"])
        req = Request(
            self.base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}", "X-Tenant-Id": self.tenant},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 403)


class RepositoryBehaviorTests(unittest.TestCase):
    def test_sqlite_save_decision_rolls_back_when_audit_write_fails(self):
        class AuditFailingSQLiteRepository(SQLiteDecisionRepository):
            def _insert_audit_event(self, conn, tenant_id, event_type, details, transaction_id=None, actor_sub=None) -> None:
                raise sqlite3.OperationalError("database is locked")

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            repo = AuditFailingSQLiteRepository(str(Path(td) / "decisions.db"))
            payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
            response = {
                "deterministicDecision": "approve",
                "finalDecision": "approve",
                "audit": {"artifactHash": "artifact-1"},
            }

            with self.assertRaises(RepositoryTransientError):
                repo.save_decision("bank-a", payload["transactionId"], payload, response)

            self.assertIsNone(repo.get_by_transaction_id("bank-a", payload["transactionId"]))
            self.assertEqual(repo.list_recent("bank-a"), [])
            self.assertEqual(repo.list_recent_audit("bank-a"), [])

    def test_sqlite_duplicate_conflict_returns_existing_response(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            repo = SQLiteDecisionRepository(str(Path(td) / "decisions.db"))
            payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
            response = {
                "deterministicDecision": "approve",
                "finalDecision": "approve",
                "audit": {"artifactHash": "artifact-1"},
            }

            repo.save_decision("bank-a", payload["transactionId"], payload, response)

            with self.assertRaises(RepositoryConflictError) as ctx:
                repo.save_decision("bank-a", payload["transactionId"], payload, response)

            self.assertEqual(ctx.exception.existing_response, repo.get_by_transaction_id("bank-a", payload["transactionId"]))
            self.assertEqual(len(repo.list_recent("bank-a")), 1)

    def test_sqlite_duplicate_write_race_returns_existing_response_once(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            repo = SQLiteDecisionRepository(str(Path(td) / "decisions.db"))
            payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
            response = {
                "deterministicDecision": "approve",
                "finalDecision": "approve",
                "audit": {"artifactHash": "artifact-1"},
            }
            ready = threading.Barrier(2)
            outcomes: list[tuple[str, dict | None]] = []
            outcome_lock = threading.Lock()

            def worker() -> None:
                ready.wait()
                try:
                    repo.save_decision("bank-a", payload["transactionId"], payload, response)
                    result: tuple[str, dict | None] = ("saved", None)
                except RepositoryConflictError as exc:
                    result = ("conflict", exc.existing_response)
                with outcome_lock:
                    outcomes.append(result)

            threads = [threading.Thread(target=worker) for _ in range(2)]
            for worker in threads:  # type: ignore[assignment]
                worker.start()  # type: ignore[attr-defined]
            for worker in threads:  # type: ignore[assignment]
                worker.join(timeout=5)  # type: ignore[attr-defined]

            self.assertEqual(len(outcomes), 2)
            self.assertEqual(sorted(item[0] for item in outcomes), ["conflict", "saved"])
            conflict_response = next(payload for status, payload in outcomes if status == "conflict")
            self.assertEqual(conflict_response, repo.get_by_transaction_id("bank-a", payload["transactionId"]))
            self.assertEqual(len(repo.list_recent("bank-a")), 1)

    def test_postgres_duplicate_conflict_returns_existing_response_without_duplicate_audit(self):
        class FakeRows:
            dict_row = object()

        class FakePostgresState:
            def __init__(self) -> None:
                self.decisions: dict[tuple[str, str], dict] = {}
                self.audit_events: list[dict] = []

        class FakeCursor:
            def __init__(self, conn, row_factory=None) -> None:
                self.conn = conn
                self.row_factory = row_factory
                self._rows: list = []

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb) -> None:
                return None

            def execute(self, query: str, params=None) -> None:
                normalized = " ".join(query.split())
                state = self.conn.state
                self._rows = []

                if normalized.startswith("SELECT version_num FROM alembic_version"):
                    self._rows = [("013_banking_transactional_outbox",)]
                    return
                if normalized.startswith("SELECT set_config('veridian.tenant_id'"):
                    return
                if (
                    normalized.startswith("INSERT INTO decisions")
                    and "ON CONFLICT (tenant_id, transaction_id) DO NOTHING RETURNING id" in normalized
                ):
                    assert params is not None
                    tenant_id, transaction_id, request_json, response_json, deterministic, final, artifact_hash = params
                    key = (tenant_id, transaction_id)
                    existing = self.conn._pending_decisions.get(key) or state.decisions.get(key)
                    if existing is not None:
                        self._rows = []
                        return
                    self.conn._pending_decisions[key] = {
                        "request_json": json.loads(request_json),
                        "response_json": json.loads(response_json),
                        "deterministic_decision": deterministic,
                        "final_decision": final,
                        "artifact_hash": artifact_hash,
                    }
                    self._rows = [(1,)]
                    return
                if normalized.startswith("SELECT response_json FROM decisions WHERE tenant_id = %s AND transaction_id = %s"):
                    assert params is not None
                    key = (params[0], params[1])
                    existing = self.conn._pending_decisions.get(key) or state.decisions.get(key)
                    self._rows = [] if existing is None else [(existing["response_json"],)]
                    return
                if normalized.startswith("INSERT INTO audit_events"):
                    assert params is not None
                    tenant_id, transaction_id, actor_sub, event_type, details_json = params
                    self.conn._pending_audit_events.append(
                        {
                            "tenant_id": tenant_id,
                            "transaction_id": transaction_id,
                            "actor_sub": actor_sub,
                            "event_type": event_type,
                            "details_json": json.loads(details_json),
                        }
                    )
                    return
                raise AssertionError(f"unexpected query: {normalized}")

            def fetchone(self):
                return None if not self._rows else self._rows.pop(0)

            def fetchall(self):
                rows, self._rows = self._rows, []
                return rows

        class FakeConnection:
            def __init__(self, state: FakePostgresState) -> None:
                self.state = state
                self._pending_decisions: dict[tuple[str, str], dict] = {}
                self._pending_audit_events: list[dict] = []

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb) -> None:
                return None

            def cursor(self, row_factory=None):
                return FakeCursor(self, row_factory=row_factory)

            def commit(self) -> None:
                self.state.decisions.update(self._pending_decisions)
                self.state.audit_events.extend(self._pending_audit_events)
                self._pending_decisions = {}
                self._pending_audit_events = []

            def rollback(self) -> None:
                self._pending_decisions = {}
                self._pending_audit_events = []

        class FakePsycopg:
            def __init__(self, state: FakePostgresState) -> None:
                self.state = state
                self.rows = FakeRows()

            def connect(self, db_url: str):
                return FakeConnection(self.state)

        state = FakePostgresState()
        fake_psycopg = FakePsycopg(state)

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        response = {
            "deterministicDecision": "approve",
            "finalDecision": "approve",
            "audit": {"artifactHash": "artifact-1"},
        }

        with patch.dict(sys.modules, {"psycopg": fake_psycopg}):
            repo = PostgresDecisionRepository("postgresql://fake")
            repo.save_decision("bank-a", payload["transactionId"], payload, response)

            with self.assertRaises(RepositoryConflictError) as ctx:
                repo.save_decision("bank-a", payload["transactionId"], payload, response)

        self.assertEqual(ctx.exception.existing_response, response)
        self.assertEqual(len(state.decisions), 1)
        self.assertEqual(len(state.audit_events), 1)

    def test_postgres_save_decision_rolls_back_when_audit_write_fails(self):
        class FakeLockNotAvailableError(Exception):
            sqlstate = "55P03"

        class FakeRows:
            dict_row = object()

        class FakePostgresState:
            def __init__(self) -> None:
                self.decisions: dict[tuple[str, str], dict] = {}
                self.audit_events: list[dict] = []

        class FakeCursor:
            def __init__(self, conn, row_factory=None) -> None:
                self.conn = conn
                self.row_factory = row_factory
                self._rows: list = []

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb) -> None:
                return None

            def execute(self, query: str, params=None) -> None:
                normalized = " ".join(query.split())
                state = self.conn.state
                self._rows = []

                if normalized.startswith("SELECT version_num FROM alembic_version"):
                    self._rows = [("013_banking_transactional_outbox",)]
                    return
                if normalized.startswith("SELECT set_config('veridian.tenant_id'"):
                    return
                if (
                    normalized.startswith("INSERT INTO decisions")
                    and "ON CONFLICT (tenant_id, transaction_id) DO NOTHING RETURNING id" in normalized
                ):
                    assert params is not None
                    tenant_id, transaction_id, request_json, response_json, deterministic, final, artifact_hash = params
                    self.conn._pending_decisions[(tenant_id, transaction_id)] = {
                        "request_json": json.loads(request_json),
                        "response_json": json.loads(response_json),
                        "deterministic_decision": deterministic,
                        "final_decision": final,
                        "artifact_hash": artifact_hash,
                    }
                    self._rows = [(1,)]
                    return
                if normalized.startswith("INSERT INTO audit_events"):
                    raise FakeLockNotAvailableError("audit insert failed")
                if normalized.startswith("SELECT response_json FROM decisions WHERE tenant_id = %s AND transaction_id = %s"):
                    assert params is not None
                    key = (params[0], params[1])
                    existing = self.conn._pending_decisions.get(key) or state.decisions.get(key)
                    self._rows = [] if existing is None else [(existing["response_json"],)]
                    return
                raise AssertionError(f"unexpected query: {normalized}")

            def fetchone(self):
                return None if not self._rows else self._rows.pop(0)

            def fetchall(self):
                rows, self._rows = self._rows, []
                return rows

        class FakeConnection:
            def __init__(self, state: FakePostgresState) -> None:
                self.state = state
                self._pending_decisions: dict[tuple[str, str], dict] = {}

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb) -> None:
                return None

            def cursor(self, row_factory=None):
                return FakeCursor(self, row_factory=row_factory)

            def commit(self) -> None:
                self.state.decisions.update(self._pending_decisions)
                self._pending_decisions = {}

            def rollback(self) -> None:
                self._pending_decisions = {}

        class FakePsycopg:
            def __init__(self, state: FakePostgresState) -> None:
                self.state = state
                self.rows = FakeRows()

            def connect(self, db_url: str):
                return FakeConnection(self.state)

        state = FakePostgresState()
        fake_psycopg = FakePsycopg(state)

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        response = {
            "deterministicDecision": "approve",
            "finalDecision": "approve",
            "audit": {"artifactHash": "artifact-1"},
        }

        with patch.dict(sys.modules, {"psycopg": fake_psycopg}):
            repo = PostgresDecisionRepository("postgresql://fake")
            with self.assertRaises(RepositoryTransientError):
                repo.save_decision("bank-a", payload["transactionId"], payload, response)
            self.assertIsNone(repo.get_by_transaction_id("bank-a", payload["transactionId"]))

    def test_post_returns_service_unavailable_on_transient_save_error(self):
        class SaveFailingRepo:
            def ping(self) -> bool:
                return True

            def get_by_transaction_id(self, tenant_id: str, transaction_id: str):
                return None

            def list_recent(self, tenant_id: str, limit: int = 20):
                return []

            def list_recent_audit(self, tenant_id: str, limit: int = 50):
                return []

            def add_audit_event(self, tenant_id: str, event_type: str, details: dict, transaction_id: str | None = None) -> None:
                return None

            def save_decision(
                self, tenant_id: str, transaction_id: str, request_payload: dict, response_payload: dict, actor_sub: str | None = None
            ) -> None:
                raise RepositoryTransientError("decision write temporarily unavailable")

        server = create_server_for_repo(SaveFailingRepo(), "repo-test-secret-that-is-at-least-32-bytes-long")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address
        base_url = f"http://{host}:{port}"
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        req = Request(
            base_url + "/v1/decisions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {build_jwt('repo-test-secret-that-is-at-least-32-bytes-long', 'veridian', 'veridian-api', ['decisions:write'], ['bank-a'])}",
                "X-Tenant-Id": "bank-a",
            },
            method="POST",
        )
        try:
            with self.assertRaises(HTTPError) as ctx:
                urlopen(req)
            self.assertEqual(ctx.exception.code, 503)
            body = json.loads(ctx.exception.read().decode("utf-8"))
            self.assertEqual(body["error"]["code"], "db_transient_error")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_duplicate_write_race_replays_idempotently(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            secret = "race-secret-that-is-at-least-32-bytes-long"
            server = create_server(
                ServiceConfig(host="127.0.0.1", port=0, db_path=str(Path(td) / "race.db"), jwt_secret=secret, rate_limit_per_minute=100)
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address  # type: ignore[misc]
            base = f"http://{host}:{port}"  # type: ignore[str-bytes-safe]

            payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
            token = build_jwt(secret, "veridian", "veridian-api", ["decisions:write", "audit:read"], ["bank-a"])
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}", "X-Tenant-Id": "bank-a"}
            start = threading.Barrier(2)
            results: list[dict] = []
            errors: list[tuple[int, dict]] = []
            lock = threading.Lock()

            def worker() -> None:
                req = Request(base + "/v1/decisions", data=json.dumps(payload).encode(), headers=headers, method="POST")
                start.wait()
                try:
                    with urlopen(req) as resp:
                        body = json.loads(resp.read().decode("utf-8"))
                    with lock:
                        results.append(body)
                except HTTPError as exc:
                    with lock:
                        errors.append((exc.code, json.loads(exc.read().decode("utf-8"))))

            threads = [threading.Thread(target=worker) for _ in range(2)]
            for worker_thread in threads:
                worker_thread.start()
            for worker_thread in threads:
                worker_thread.join(timeout=5)

            audit_req = Request(
                base + "/v1/audit/recent?limit=10",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": "bank-a"},
                method="GET",
            )
            try:
                self.assertEqual(errors, [])
                self.assertEqual(len(results), 2)
                self.assertEqual({item["audit"]["artifactHash"] for item in results}, {results[0]["audit"]["artifactHash"]})
                comparable = [{k: v for k, v in item.items() if k not in {"idempotent", "requestId"}} for item in results]
                self.assertEqual(comparable[0], comparable[1])
                self.assertEqual(sorted(bool(item.get("idempotent")) for item in results), [False, True])
                with urlopen(audit_req) as resp:
                    audit_body = json.loads(resp.read().decode("utf-8"))
                saved_events = [item for item in audit_body["items"] if item["event_type"] == "decision.saved"]
                self.assertEqual(len(saved_events), 1)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_repository_conflict_is_translated_to_normal_replay_shape(self):
        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        stored_response = {
            "deterministicDecision": "approve",
            "finalDecision": "approve",
            "audit": {"artifactHash": "artifact-1"},
        }

        class ConflictReplayRepo:
            def ping(self) -> bool:
                return True

            def get_by_transaction_id(self, tenant_id: str, transaction_id: str):
                return None

            def list_recent(self, tenant_id: str, limit: int = 20):
                return []

            def list_recent_audit(self, tenant_id: str, limit: int = 50):
                return []

            def add_audit_event(self, tenant_id: str, event_type: str, details: dict, transaction_id: str | None = None) -> None:
                return None

            def save_decision(
                self, tenant_id: str, transaction_id: str, request_payload: dict, response_payload: dict, actor_sub: str | None = None
            ) -> None:
                raise RepositoryConflictError("decision already exists", existing_response=stored_response)

        server = create_server_for_repo(ConflictReplayRepo(), "repo-conflict-secret-that-is-at-least-32-bytes-long")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address
        base_url = f"http://{host}:{port}"
        token = build_jwt(
            "repo-conflict-secret-that-is-at-least-32-bytes-long", "veridian", "veridian-api", ["decisions:write"], ["bank-a"]
        )

        try:
            req = Request(
                base_url + "/v1/decisions",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {token}",
                    "X-Tenant-Id": "bank-a",
                },
                method="POST",
            )
            with urlopen(req) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            comparable = {k: v for k, v in body.items() if k not in {"idempotent", "requestId"}}
            self.assertEqual(comparable, stored_response)
            self.assertTrue(body["idempotent"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_handler_does_not_mutate_repository_shared_payloads(self):
        class SharedPayloadRepository:
            def __init__(self) -> None:
                self._lock = threading.Lock()
                self.saved_response: dict | None = None
                self.saved_request: dict | None = None

            def ping(self) -> bool:
                return True

            def get_by_transaction_id(self, tenant_id: str, transaction_id: str) -> dict | None:
                with self._lock:
                    return self.saved_response

            def list_recent(self, tenant_id: str, limit: int = 20) -> list[dict]:
                return []

            def list_recent_audit(self, tenant_id: str, limit: int = 50) -> list[dict]:
                return []

            def add_audit_event(self, tenant_id: str, event_type: str, details: dict, transaction_id: str | None = None) -> None:
                return None

            def save_decision(
                self, tenant_id: str, transaction_id: str, request_payload: dict, response_payload: dict, actor_sub: str | None = None
            ) -> None:
                with self._lock:
                    self.saved_request = request_payload
                    self.saved_response = response_payload

        repo = SharedPayloadRepository()
        secret = "repo-shared-secret-that-is-at-least-32-bytes-long"
        server = create_server_for_repo(repo, secret)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address
        base = f"http://{host}:{port}"

        payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        token = build_jwt(secret, "veridian", "veridian-api", ["decisions:write"], ["bank-a"])
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}", "X-Tenant-Id": "bank-a"}
        first_req = Request(base + "/v1/decisions", data=json.dumps(payload).encode(), headers=headers, method="POST")
        second_req = Request(base + "/v1/decisions", data=json.dumps(payload).encode(), headers=headers, method="POST")

        try:
            with urlopen(first_req) as resp:
                first_body = json.loads(resp.read().decode("utf-8"))
            with urlopen(second_req) as resp:
                second_body = json.loads(resp.read().decode("utf-8"))

            self.assertFalse(first_body["idempotent"])
            self.assertTrue(second_body["idempotent"])
            self.assertNotIn("idempotent", repo.saved_response)  # type: ignore[arg-type]
            self.assertNotIn("requestId", repo.saved_response)  # type: ignore[arg-type]
            self.assertEqual(repo.saved_request, payload)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


class ApiRateLimitTests(unittest.TestCase):
    def test_rate_limit(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            secret = "s-for-jwt-signing-that-is-at-least-32-bytes"
            server = create_server(
                ServiceConfig(host="127.0.0.1", port=0, db_path=str(Path(td) / "d.db"), jwt_secret=secret, rate_limit_per_minute=1)
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address  # type: ignore[misc]
            base = f"http://{host}:{port}"  # type: ignore[str-bytes-safe]

            payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
            token = build_jwt(secret, "veridian", "veridian-api", ["decisions:write"], ["bank-a"])
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}", "X-Tenant-Id": "bank-a"}
            with urlopen(Request(base + "/v1/decisions", data=json.dumps(payload).encode(), headers=headers, method="POST")):
                pass
            with self.assertRaises(HTTPError) as ctx:
                urlopen(Request(base + "/v1/decisions", data=json.dumps(payload).encode(), headers=headers, method="POST"))
            self.assertEqual(ctx.exception.code, 429)

            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_tenant_rate_limiter_never_accepts_more_than_limit_under_contention(self):
        tenant_id = "bank-a"
        limit_per_minute = 5
        concurrent_requests = 20

        for _ in range(25):
            limiter = TenantRateLimiter(limit_per_minute=limit_per_minute)
            ready = threading.Barrier(concurrent_requests)
            results: list[bool] = []
            results_lock = threading.Lock()

            def worker() -> None:
                ready.wait()
                allowed = limiter.allow(tenant_id)
                with results_lock:
                    results.append(allowed)

            threads = [threading.Thread(target=worker) for _ in range(concurrent_requests)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=2)

            self.assertEqual(len(results), concurrent_requests)
            self.assertLessEqual(sum(results), limit_per_minute)

    def test_tenant_rate_limiter_accepts_exactly_limit_under_contention(self):
        tenant_id = "bank-a"
        limit_per_minute = 5
        concurrent_requests = 20

        for _ in range(25):
            limiter = TenantRateLimiter(limit_per_minute=limit_per_minute)
            ready = threading.Barrier(concurrent_requests)
            results: list[bool] = []
            results_lock = threading.Lock()

            def worker() -> None:
                ready.wait()
                allowed = limiter.allow(tenant_id)
                with results_lock:
                    results.append(allowed)

            threads = [threading.Thread(target=worker) for _ in range(concurrent_requests)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=2)

            self.assertEqual(len(results), concurrent_requests)
            self.assertEqual(sum(results), limit_per_minute)

    def test_tenant_rate_limiter_does_not_allow_a_same_tenant_race_to_bypass_limit(self):
        tenant_id = "bank-a"
        limit_per_minute = 1

        for _ in range(100):
            limiter = TenantRateLimiter(limit_per_minute=limit_per_minute)
            ready = threading.Barrier(2)
            results: list[bool] = []
            results_lock = threading.Lock()

            def worker() -> None:
                ready.wait()
                allowed = limiter.allow(tenant_id)
                with results_lock:
                    results.append(allowed)

            threads = [threading.Thread(target=worker) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=2)

            self.assertEqual(len(results), 2)
            self.assertEqual(sum(results), limit_per_minute)

    def test_tenant_rate_limiter_isolates_tenants_under_contention(self):
        limit_per_minute = 3
        concurrent_requests_per_tenant = 8
        limiter = TenantRateLimiter(limit_per_minute=limit_per_minute)
        tenant_ids = ("bank-a", "bank-b")
        ready = threading.Barrier(concurrent_requests_per_tenant * len(tenant_ids))
        results: dict[str, list[bool]] = {tenant_id: [] for tenant_id in tenant_ids}
        results_lock = threading.Lock()

        def worker(tenant_id: str) -> None:
            ready.wait()
            allowed = limiter.allow(tenant_id)
            with results_lock:
                results[tenant_id].append(allowed)

        threads = [
            threading.Thread(target=worker, args=(tenant_id,)) for tenant_id in tenant_ids for _ in range(concurrent_requests_per_tenant)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=2)

        for tenant_id in tenant_ids:
            self.assertEqual(len(results[tenant_id]), concurrent_requests_per_tenant)
            self.assertEqual(sum(results[tenant_id]), limit_per_minute)

    def test_rate_limit_shared_handler_stays_within_limit_under_concurrent_requests(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            secret = "s-for-jwt-signing-that-is-at-least-32-bytes"
            limit_per_minute = 5
            concurrent_requests = 20
            server = create_server(
                ServiceConfig(
                    host="127.0.0.1",
                    port=0,
                    db_path=str(Path(td) / "d.db"),
                    jwt_secret=secret,
                    rate_limit_per_minute=limit_per_minute,
                )
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address  # type: ignore[misc]
            base = f"http://{host}:{port}"  # type: ignore[str-bytes-safe]

            token = build_jwt(secret, "veridian", "veridian-api", ["decisions:write"], ["bank-a"])
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}", "X-Tenant-Id": "bank-a"}
            start = threading.Barrier(concurrent_requests)
            statuses: list[int] = []
            statuses_lock = threading.Lock()

            def worker(index: int) -> None:
                payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
                payload["transactionId"] = f"tx-concurrent-{index:03d}"
                req = Request(base + "/v1/decisions", data=json.dumps(payload).encode(), headers=headers, method="POST")
                start.wait()
                status = 200
                for _ in range(3):
                    try:
                        with urlopen(req):
                            break
                    except HTTPError as exc:
                        status = exc.code
                        break
                    except (ConnectionResetError, URLError):
                        status = 503
                with statuses_lock:
                    statuses.append(status)

            threads = [threading.Thread(target=worker, args=(index,)) for index in range(concurrent_requests)]
            for worker_thread in threads:
                worker_thread.start()
            for worker_thread in threads:
                worker_thread.join(timeout=5)

            accepted = sum(1 for status in statuses if status == 200)
            rejected = sum(1 for status in statuses if status == 429)
            transient = sum(1 for status in statuses if status == 503)
            self.assertEqual(len(statuses), concurrent_requests)
            self.assertLessEqual(accepted, limit_per_minute)
            self.assertEqual(accepted + rejected + transient, concurrent_requests)

            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_rate_limit_shared_handler_accepts_exactly_limit_near_simultaneously(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            secret = "s-for-jwt-signing-that-is-at-least-32-bytes"
            limit_per_minute = 4
            concurrent_requests = 12

            for round_index in range(8):
                server = create_server(
                    ServiceConfig(
                        host="127.0.0.1",
                        port=0,
                        db_path=str(Path(td) / f"d-{round_index}.db"),
                        jwt_secret=secret,
                        rate_limit_per_minute=limit_per_minute,
                    )
                )
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                host, port = server.server_address  # type: ignore[misc]
                base = f"http://{host}:{port}"  # type: ignore[str-bytes-safe]

                token = build_jwt(secret, "veridian", "veridian-api", ["decisions:write"], ["bank-a"])
                headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}", "X-Tenant-Id": "bank-a"}
                start = threading.Barrier(concurrent_requests)
                statuses: list[int] = []
                statuses_lock = threading.Lock()

                def worker(index: int) -> None:
                    payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
                    payload["transactionId"] = f"tx-same-tenant-{round_index:02d}-{index:03d}"
                    req = Request(base + "/v1/decisions", data=json.dumps(payload).encode(), headers=headers, method="POST")
                    start.wait()
                    status = 200
                    try:
                        with urlopen(req):
                            pass
                    except HTTPError as exc:
                        status = exc.code
                    with statuses_lock:
                        statuses.append(status)

                threads = [threading.Thread(target=worker, args=(index,)) for index in range(concurrent_requests)]
                for worker_thread in threads:
                    worker_thread.start()
                for worker_thread in threads:
                    worker_thread.join(timeout=5)

                accepted = sum(1 for status in statuses if status == 200)
                rejected = sum(1 for status in statuses if status == 429)
                self.assertEqual(len(statuses), concurrent_requests)
                self.assertEqual(accepted, limit_per_minute)
                self.assertEqual(rejected, concurrent_requests - limit_per_minute)

                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_rate_limit_same_tenant_never_exceeds_limit_across_repeated_bursts(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            secret = "burst-secret-that-is-at-least-32-bytes-long"
            limit_per_minute = 3
            concurrent_requests = 15

            for round_index in range(10):
                server = create_server(
                    ServiceConfig(
                        host="127.0.0.1",
                        port=0,
                        db_path=str(Path(td) / f"burst-{round_index}.db"),
                        jwt_secret=secret,
                        rate_limit_per_minute=limit_per_minute,
                    )
                )
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                host, port = server.server_address  # type: ignore[misc]
                base = f"http://{host}:{port}"  # type: ignore[str-bytes-safe]

                token = build_jwt(secret, "veridian", "veridian-api", ["decisions:write"], ["bank-a"])
                headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}", "X-Tenant-Id": "bank-a"}
                start = threading.Barrier(concurrent_requests)
                statuses: list[int] = []
                status_lock = threading.Lock()

                def worker(index: int) -> None:
                    payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
                    payload["transactionId"] = f"tx-burst-{round_index:02d}-{index:03d}"
                    req = Request(base + "/v1/decisions", data=json.dumps(payload).encode(), headers=headers, method="POST")
                    start.wait()
                    status = HTTPStatus.OK
                    try:
                        with urlopen(req):
                            pass
                    except HTTPError as exc:
                        status = exc.code  # type: ignore[assignment]
                    with status_lock:
                        statuses.append(int(status))

                threads = [threading.Thread(target=worker, args=(index,)) for index in range(concurrent_requests)]
                for worker_thread in threads:
                    worker_thread.start()
                for worker_thread in threads:
                    worker_thread.join(timeout=5)

                accepted = sum(1 for status in statuses if status == HTTPStatus.OK)
                rejected = sum(1 for status in statuses if status == HTTPStatus.TOO_MANY_REQUESTS)
                self.assertEqual(len(statuses), concurrent_requests)
                self.assertLessEqual(accepted, limit_per_minute)
                self.assertEqual(accepted + rejected, concurrent_requests)

                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_rate_limit_same_tenant_metrics_stay_consistent_under_concurrent_requests(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            secret = "metrics-secret-that-is-at-least-32-bytes-long"
            limit_per_minute = 4
            concurrent_requests = 12
            server = create_server(
                ServiceConfig(
                    host="127.0.0.1",
                    port=0,
                    db_path=str(Path(td) / "metrics.db"),
                    jwt_secret=secret,
                    rate_limit_per_minute=limit_per_minute,
                )
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address  # type: ignore[misc]
            base = f"http://{host}:{port}"  # type: ignore[str-bytes-safe]

            token = build_jwt(secret, "veridian", "veridian-api", ["decisions:write"], ["bank-a"])
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}", "X-Tenant-Id": "bank-a"}
            start = threading.Barrier(concurrent_requests)
            statuses: list[int] = []
            status_lock = threading.Lock()

            def worker(index: int) -> None:
                payload = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
                payload["transactionId"] = f"tx-metrics-{index:03d}"
                req = Request(base + "/v1/decisions", data=json.dumps(payload).encode(), headers=headers, method="POST")
                start.wait()
                status = HTTPStatus.OK
                try:
                    with urlopen(req):
                        pass
                except HTTPError as exc:
                    status = exc.code  # type: ignore[assignment]
                with status_lock:
                    statuses.append(int(status))

            threads = [threading.Thread(target=worker, args=(index,)) for index in range(concurrent_requests)]
            for worker_thread in threads:
                worker_thread.start()
            for worker_thread in threads:
                worker_thread.join(timeout=5)

            accepted = sum(1 for status in statuses if status == HTTPStatus.OK)
            rejected = sum(1 for status in statuses if status == HTTPStatus.TOO_MANY_REQUESTS)
            self.assertEqual(len(statuses), concurrent_requests)
            self.assertEqual(accepted, limit_per_minute)
            self.assertEqual(rejected, concurrent_requests - limit_per_minute)

            with urlopen(base + "/metrics") as resp:
                metrics_body = resp.read().decode("utf-8")

            self.assertIn(
                f'veridian_http_requests_total{{method="POST",path="/v1/decisions",status="200"}} {accepted}',
                metrics_body,
            )
            self.assertIn(
                f'veridian_http_requests_total{{method="POST",path="/v1/decisions",status="429"}} {rejected}',
                metrics_body,
            )
            self.assertIn(
                f'veridian_http_request_duration_seconds_count{{method="POST",path="/v1/decisions"}} {concurrent_requests}',
                metrics_body,
            )

            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()


class RepositoryConfigTests(unittest.TestCase):
    def test_postgres_backend_requires_db_url(self):
        from veridian.api import ServiceConfig, create_repository

        with self.assertRaises(RuntimeError):
            create_repository(ServiceConfig(db_backend="postgres", db_url=""))

    def test_legacy_api_key_requires_explicit_tenants_and_scopes(self):
        with self.assertRaises(RuntimeError):
            create_server(
                ServiceConfig(
                    host="127.0.0.1",
                    port=0,
                    db_path="ignored.db",
                    enable_legacy_api_key=True,
                    api_key="legacy-secret",
                )
            )

    def test_legacy_api_key_rejects_unknown_endpoint_restriction(self):
        with self.assertRaises(RuntimeError):
            create_server(
                ServiceConfig(
                    host="127.0.0.1",
                    port=0,
                    db_path="ignored.db",
                    enable_legacy_api_key=True,
                    api_key="legacy-secret",
                    legacy_api_key_allowed_tenants=("bank-a",),
                    legacy_api_key_allowed_scopes=("decisions:read",),
                    legacy_api_key_allowed_endpoints=("POST /v1/not-real",),
                )
            )

    def test_wildcard_constraints_rejected(self):
        with self.assertRaises(RuntimeError):
            create_server(
                ServiceConfig(
                    host="127.0.0.1",
                    port=0,
                    db_path="ignored.db",
                    allowed_tenants=("*",),
                )
            )

        with self.assertRaises(RuntimeError):
            create_server(
                ServiceConfig(
                    host="127.0.0.1",
                    port=0,
                    db_path="ignored.db",
                    allowed_scopes=("*",),
                )
            )


class ApiConfigParsingTests(unittest.TestCase):
    def test_parse_args_reads_auth_constraints_from_cli(self):
        argv = [
            "veridian-api",
            "--allowed-tenants",
            "bank-a,bank-b",
            "--allowed-scopes",
            "decisions:read,decisions:write,audit:read",
            "--legacy-api-key-allowed-tenants",
            "bank-a",
            "--legacy-api-key-allowed-scopes",
            "decisions:read",
            "--legacy-api-key-allowed-endpoints",
            "GET /v1/decisions/recent",
            "--no-allow-audit-read",
        ]
        with patch.object(sys, "argv", argv):
            config = parse_args()

        self.assertEqual(config.allowed_tenants, ("bank-a", "bank-b"))
        self.assertEqual(config.allowed_scopes, ("decisions:read", "decisions:write", "audit:read"))
        self.assertEqual(config.legacy_api_key_allowed_tenants, ("bank-a",))
        self.assertEqual(config.legacy_api_key_allowed_scopes, ("decisions:read",))
        self.assertEqual(config.legacy_api_key_allowed_endpoints, ("GET /v1/decisions/recent",))
        self.assertFalse(config.allow_audit_read)

    def test_parse_args_reads_auth_constraints_from_environment(self):
        env = {
            "VERIDIAN_ALLOWED_TENANTS": "bank-a,bank-b",
            "VERIDIAN_ALLOWED_SCOPES": "decisions:read,decisions:write",
            "VERIDIAN_ALLOW_AUDIT_READ": "false",
            "VERIDIAN_LEGACY_API_KEY_ALLOWED_TENANTS": "bank-a",
            "VERIDIAN_LEGACY_API_KEY_ALLOWED_SCOPES": "decisions:read",
            "VERIDIAN_LEGACY_API_KEY_ALLOWED_ENDPOINTS": "GET /v1/decisions/recent",
        }
        with patch.dict(os.environ, env, clear=False):
            with patch.object(sys, "argv", ["veridian-api"]):
                config = parse_args()

        self.assertEqual(config.allowed_tenants, ("bank-a", "bank-b"))
        self.assertEqual(config.allowed_scopes, ("decisions:read", "decisions:write"))
        self.assertEqual(config.legacy_api_key_allowed_tenants, ("bank-a",))
        self.assertEqual(config.legacy_api_key_allowed_scopes, ("decisions:read",))
        self.assertEqual(config.legacy_api_key_allowed_endpoints, ("GET /v1/decisions/recent",))
        self.assertFalse(config.allow_audit_read)
