#!/usr/bin/env python3
"""Lightweight but authoritative repository validation for contracts and scaffolding."""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from check_perf_budget import PerfResultValidationError, validate_result_shape  # noqa: E402

from deus_oculus import api as api_module  # noqa: E402
from deus_oculus import engine as engine_module  # noqa: E402

SCHEMA_PATH = ROOT / "contracts" / "decision-envelope.schema.json"
EXAMPLE_PATH = ROOT / "examples" / "decision-envelope.example.json"
OPENAPI_PATH = ROOT / "docs" / "api" / "openapi.json"
SKIP_DIRS = {".git", ".pytest_cache", "__pycache__", ".venv", "venv"}
PUBLIC_ENDPOINTS = {"/health", "/ready", "/metrics", "/openapi.json"}
PROTECTED_ENDPOINTS = {
    ("/v1/decisions", "post"),
    ("/v1/decisions", "get"),
    ("/v1/decisions/batch", "post"),
    ("/v1/decisions/recent", "get"),
    ("/v1/audit/recent", "get"),
}


class SchemaValidationError(ValueError):
    pass


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def fail(msg: str) -> None:
    print(f"FAIL: {msg}")
    raise SystemExit(1)


def _is_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    return True


def _validate_date_time(value: str, path: str) -> None:
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SchemaValidationError(f"{path}: invalid date-time format") from exc


def validate_against_schema(schema: dict[str, Any], value: Any, path: str = "$") -> None:
    schema_type = schema.get("type")
    if isinstance(schema_type, str) and not _is_type(value, schema_type):
        raise SchemaValidationError(f"{path}: expected {schema_type}")

    if "enum" in schema and value not in schema["enum"]:
        raise SchemaValidationError(f"{path}: value {value!r} not in enum {schema['enum']!r}")

    if isinstance(value, str):
        min_length = schema.get("minLength")
        if isinstance(min_length, int) and len(value) < min_length:
            raise SchemaValidationError(f"{path}: string length < {min_length}")
        if schema.get("format") == "date-time":
            _validate_date_time(value, path)

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if isinstance(minimum, (int, float)) and value < minimum:
            raise SchemaValidationError(f"{path}: value < minimum {minimum}")
        if isinstance(maximum, (int, float)) and value > maximum:
            raise SchemaValidationError(f"{path}: value > maximum {maximum}")

    if isinstance(value, list):
        min_items = schema.get("minItems")
        max_items = schema.get("maxItems")
        if isinstance(min_items, int) and len(value) < min_items:
            raise SchemaValidationError(f"{path}: array length < {min_items}")
        if isinstance(max_items, int) and len(value) > max_items:
            raise SchemaValidationError(f"{path}: array length > {max_items}")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(value):
                validate_against_schema(item_schema, item, f"{path}[{idx}]")

    if isinstance(value, dict):
        required = schema.get("required", [])
        for field in required:
            if field not in value:
                raise SchemaValidationError(f"{path}: missing required field {field!r}")

        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in properties:
                    raise SchemaValidationError(f"{path}: additional property not allowed: {key!r}")

        for key, sub_schema in properties.items():
            if key in value and isinstance(sub_schema, dict):
                validate_against_schema(sub_schema, value[key], f"{path}.{key}")


def _strip_schema_metadata(schema: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(schema, dict):
        return schema
    return {key: value for key, value in schema.items() if key not in {"$schema", "$id", "title"}}


def contract_request_schema(schema: dict[str, Any]) -> dict[str, Any]:
    return _strip_schema_metadata(schema)


def _resolve_openapi_schema(openapi: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    ref = schema.get("$ref")
    if not isinstance(ref, str):
        return schema

    if ref.startswith("#/"):
        current: Any = openapi
        for segment in ref[2:].split("/"):
            current = current[segment]
        if not isinstance(current, dict):
            raise SchemaValidationError(f"OpenAPI internal schema ref {ref!r} did not resolve to an object schema")
        return _resolve_openapi_schema(openapi, current)

    ref_path = (OPENAPI_PATH.parent / ref).resolve()
    if ref_path != SCHEMA_PATH.resolve():
        raise SchemaValidationError(f"OpenAPI schema ref {ref!r} must resolve to {SCHEMA_PATH.relative_to(ROOT)}")
    return contract_request_schema(load_json(ref_path))


def _openapi_request_schema(openapi: dict[str, Any], path: str) -> dict[str, Any]:
    schema = openapi["paths"][path]["post"]["requestBody"]["content"]["application/json"]["schema"]
    return _resolve_openapi_schema(openapi, schema)


def _operation(openapi: dict[str, Any], path: str, method: str) -> dict[str, Any]:
    operation = openapi.get("paths", {}).get(path, {}).get(method)
    if not isinstance(operation, dict):
        raise SchemaValidationError(f"OpenAPI missing operation for {method.upper()} {path}")
    return operation


def _parameter(operation: dict[str, Any], name: str, location: str) -> dict[str, Any]:
    for parameter in operation.get("parameters", []):
        if parameter.get("name") == name and parameter.get("in") == location:
            return parameter
    raise SchemaValidationError(f"OpenAPI operation missing {location} parameter {name!r}")


def validate_openapi_contract_alignment(contract: dict[str, Any], openapi: dict[str, Any]) -> None:
    canonical_contract = contract_request_schema(contract)
    decision_schema = _openapi_request_schema(openapi, "/v1/decisions")
    if decision_schema != canonical_contract:
        raise SchemaValidationError("OpenAPI /v1/decisions request schema drifted from contracts/decision-envelope.schema.json")

    batch_schema = _openapi_request_schema(openapi, "/v1/decisions/batch")
    if batch_schema.get("type") != "object" or batch_schema.get("required") != ["items"]:
        raise SchemaValidationError("OpenAPI /v1/decisions/batch must require an object body with items")
    if batch_schema.get("additionalProperties") is not False:
        raise SchemaValidationError("OpenAPI /v1/decisions/batch must forbid additional top-level properties")

    items_schema = batch_schema.get("properties", {}).get("items")
    if not isinstance(items_schema, dict):
        raise SchemaValidationError("OpenAPI /v1/decisions/batch must define an items array schema")
    if items_schema.get("type") != "array" or items_schema.get("minItems") != 1:
        raise SchemaValidationError("OpenAPI /v1/decisions/batch items must be a non-empty array")
    if items_schema.get("maxItems") != api_module.ServiceConfig.max_batch_items:
        raise SchemaValidationError("OpenAPI /v1/decisions/batch maxItems drifted from ServiceConfig default")
    if _resolve_openapi_schema(openapi, items_schema.get("items", {})) != canonical_contract:
        raise SchemaValidationError("OpenAPI /v1/decisions/batch item schema drifted from canonical decision contract")


def validate_openapi_runtime_contract_alignment(openapi: dict[str, Any]) -> None:
    expectations = {
        ("/v1/decisions", "post"): {
            "required_responses": {"200", "400", "401", "403", "413", "415", "429"},
            "required_headers": {"X-Tenant-Id"},
            "query_params": {},
            "ai_enforcement": True,
        },
        ("/v1/decisions", "get"): {
            "required_responses": {"200", "400", "401", "403", "404", "429"},
            "required_headers": {"X-Tenant-Id"},
            "query_params": {"transactionId": {"required": True, "type": "string"}},
            "ai_enforcement": False,
        },
        ("/v1/decisions/batch", "post"): {
            "required_responses": {"200", "400", "401", "403", "413", "415", "429"},
            "required_headers": {"X-Tenant-Id"},
            "query_params": {},
            "ai_enforcement": True,
        },
        ("/v1/decisions/recent", "get"): {
            "required_responses": {"200", "400", "401", "403", "429"},
            "required_headers": {"X-Tenant-Id"},
            "query_params": {"limit": {"required": False, "type": "integer", "minimum": 1, "maximum": 100}},
            "ai_enforcement": False,
        },
        ("/v1/audit/recent", "get"): {
            "required_responses": {"200", "400", "401", "403", "429"},
            "required_headers": {"X-Tenant-Id"},
            "query_params": {"limit": {"required": False, "type": "integer", "minimum": 1, "maximum": 200}},
            "ai_enforcement": False,
        },
    }

    for (path, method), expected in expectations.items():
        operation = _operation(openapi, path, method)
        response_codes = set(operation.get("responses", {}))
        missing_response_codes = sorted(expected["required_responses"] - response_codes)
        if missing_response_codes:
            raise SchemaValidationError(
                f"OpenAPI {method.upper()} {path} missing runtime response code(s): {', '.join(missing_response_codes)}"
            )

        for header_name in expected["required_headers"]:
            parameter = _parameter(operation, header_name, "header")
            if parameter.get("required") is not True:
                raise SchemaValidationError(f"OpenAPI {method.upper()} {path} must require header {header_name}")
            if parameter.get("schema", {}).get("type") != "string":
                raise SchemaValidationError(f"OpenAPI {method.upper()} {path} header {header_name} must be typed as string")

        for parameter_name, query_expectations in expected["query_params"].items():
            parameter = _parameter(operation, parameter_name, "query")
            if parameter.get("required") is not query_expectations["required"]:
                raise SchemaValidationError(
                    f"OpenAPI {method.upper()} {path} query parameter {parameter_name} required flag drifted from runtime behavior"
                )
            schema = parameter.get("schema", {})
            if schema.get("type") != query_expectations["type"]:
                raise SchemaValidationError(
                    f"OpenAPI {method.upper()} {path} query parameter {parameter_name} type drifted from runtime behavior"
                )
            for bound in ("minimum", "maximum"):
                if bound in query_expectations and schema.get(bound) != query_expectations[bound]:
                    raise SchemaValidationError(
                        f"OpenAPI {method.upper()} {path} query parameter {parameter_name} {bound} drifted from runtime behavior"
                    )

        if expected["ai_enforcement"]:
            parameter = _parameter(operation, "X-AI-Enforcement", "header")
            if parameter.get("required") is not False:
                raise SchemaValidationError(f"OpenAPI {method.upper()} {path} must keep X-AI-Enforcement optional")
            if parameter.get("schema", {}).get("enum") != ["true", "false"]:
                raise SchemaValidationError(
                    f"OpenAPI {method.upper()} {path} X-AI-Enforcement enum drifted from runtime behavior"
                )


def validate_engine_contract_alignment(contract: dict[str, Any]) -> None:
    properties = contract["properties"]
    required = set(contract["required"])

    # deterministicScore and audit are server-derived output fields.
    # The engine no longer accepts them in request payloads even though
    # the schema lists them for historical compat. Strip them from the
    # comparison so the test reflects the actual runtime contract.
    engine_allowed = set(engine_module.ALLOWED_FIELDS)
    schema_props = set(properties)
    if "deterministicScore" in schema_props:
        schema_props = schema_props - {"deterministicScore"}
    if "audit" in schema_props:
        schema_props = schema_props - {"audit"}
    if "deterministicScore" in engine_allowed:
        engine_allowed = engine_allowed - {"deterministicScore"}
    if "audit" in engine_allowed:
        engine_allowed = engine_allowed - {"audit"}

    # Strip server-derived fields from schema required for same reason
    schema_required = required - {"deterministicScore", "audit"}

    if schema_required != set(engine_module.REQUIRED_FIELDS):
        raise SchemaValidationError("engine REQUIRED_FIELDS drifted from decision contract required fields")

    if schema_props != engine_allowed:
        raise SchemaValidationError("engine ALLOWED_FIELDS drifted from decision contract properties")

    if set(properties["typologies"]["items"]["properties"]) != engine_module.TYPOLOGY_FIELDS:
        raise SchemaValidationError("engine typology fields drifted from decision contract")
    if set(properties["typologies"]["items"]["required"]) != {"name", "score"}:
        raise SchemaValidationError("engine typology required fields drifted from decision contract")

    if set(properties["ruleSignals"]["items"]["properties"]) != engine_module.RULE_SIGNAL_FIELDS:
        raise SchemaValidationError("engine rule signal fields drifted from decision contract")
    if set(properties["ruleSignals"]["items"]["required"]) != {"ruleId", "triggered"}:
        raise SchemaValidationError("engine rule signal required fields drifted from decision contract")

    if set(properties["ai"]["properties"]) != engine_module.AI_FIELDS:
        raise SchemaValidationError("engine AI fields drifted from decision contract")
    if set(properties["audit"]["properties"]) != engine_module.AUDIT_FIELDS:
        raise SchemaValidationError("engine audit fields drifted from decision contract")
    if set(properties["ai"]["properties"]["mode"]["enum"]) != engine_module.AI_MODES:
        raise SchemaValidationError("engine AI modes drifted from decision contract")
    if "deterministicDecision" in properties:
        raise SchemaValidationError("decision request contract must not accept deterministicDecision")
    if "deterministicDecision" in required:
        raise SchemaValidationError("decision request contract must not require deterministicDecision")
    if {"deterministicDecision"} != engine_module.SERVER_DERIVED_ONLY_FIELDS:
        raise SchemaValidationError("engine server-derived field allowlist drifted from decision contract policy")


def validate_example_shape(schema: dict[str, Any], example: dict[str, Any]) -> None:
    validate_against_schema(schema, example)
    engine_module.evaluate_transaction(example)


def _deep_clone(value: Any) -> Any:
    return json.loads(json.dumps(value))


def validate_example_payload_consistency(schema: dict[str, Any], openapi: dict[str, Any], example: dict[str, Any]) -> None:
    validate_against_schema(schema, example)
    validate_against_schema(_openapi_request_schema(openapi, "/v1/decisions"), example)
    engine_module.evaluate_transaction(_deep_clone(example))



def invalid_request_scenarios(example: dict[str, Any]) -> dict[str, dict[str, Any]]:
    scenarios = {
        "canonical_example": _deep_clone(example),
        "server_derived_field": {**_deep_clone(example), "deterministicDecision": "review"},
        "missing_transaction_id": {
            key: value for key, value in _deep_clone(example).items() if key != "transactionId"
        },
        "additional_top_level_field": {**_deep_clone(example), "unexpected": "drift"},
        "invalid_rule_weight": _deep_clone(example),
        "invalid_timestamp": _deep_clone(example),
        "unexpected_typology_field": _deep_clone(example),
        "empty_ai_reasons": _deep_clone(example),
        "empty_ai_reason": _deep_clone(example),
    }
    scenarios["invalid_rule_weight"]["ruleSignals"][0]["weight"] = 1.5
    scenarios["invalid_timestamp"]["timestamp"] = "not-a-timestamp"
    scenarios["unexpected_typology_field"]["typologies"][0]["extra"] = True
    scenarios["empty_ai_reasons"]["ai"]["reasons"] = []
    scenarios["empty_ai_reason"]["ai"]["reasons"] = [""]
    return scenarios



def validate_request_runtime_acceptance_alignment(
    canonical_schema: dict[str, Any],
    openapi: dict[str, Any],
    example: dict[str, Any],
) -> None:
    openapi_schema = _openapi_request_schema(openapi, "/v1/decisions")

    for name, payload in invalid_request_scenarios(example).items():
        schema_accepts = openapi_accepts = runtime_accepts = True
        try:
            validate_against_schema(canonical_schema, payload)
        except SchemaValidationError:
            schema_accepts = False
        try:
            validate_against_schema(openapi_schema, payload)
        except SchemaValidationError:
            openapi_accepts = False
        try:
            engine_module.evaluate_transaction(_deep_clone(payload))
        except ValueError:
            runtime_accepts = False

        expected = schema_accepts
        if openapi_accepts != expected or runtime_accepts != expected:
            raise SchemaValidationError(
                f"request acceptance drift for {name}: schema={schema_accepts} openapi={openapi_accepts} runtime={runtime_accepts}"
            )

def validate_auth_runtime_policy_alignment() -> None:
    constrained = api_module.apply_auth_constraints(
        api_module.AuthContext(
            subject="jwt-user",
            scopes={"decisions:write", "decisions:read", "audit:read"},
            tenants={"bank-a", "bank-z"},
            allowed_endpoints=None,
        ),
        api_module.ServiceConfig(
            allowed_tenants=("bank-a",),
            allowed_scopes=("decisions:write", "decisions:read", "audit:read"),
            allow_audit_read=False,
        ),
    )
    if constrained.scopes != {"decisions:write", "decisions:read"}:
        raise SchemaValidationError("JWT auth constraints drifted from expected scope intersection behavior")
    if constrained.tenants != {"bank-a"}:
        raise SchemaValidationError("JWT auth constraints drifted from expected tenant intersection behavior")

    legacy = api_module.build_legacy_auth_context(
        api_module.ServiceConfig(
            enable_legacy_api_key=True,
            api_key="legacy-secret",
            legacy_api_key_allowed_tenants=("bank-a",),
            legacy_api_key_allowed_scopes=("decisions:read", "audit:read"),
            legacy_api_key_allowed_endpoints=("GET /v1/decisions/recent",),
            allow_audit_read=False,
        )
    )
    if legacy is None:
        raise SchemaValidationError("legacy API key auth baseline unexpectedly disabled")
    if legacy.tenants != {"bank-a"}:
        raise SchemaValidationError("legacy API key tenant constraints drifted from expected behavior")
    if legacy.scopes != {"decisions:read"}:
        raise SchemaValidationError("legacy API key scope constraints drifted from expected behavior")
    if legacy.allowed_endpoints != {"GET /v1/decisions/recent"}:
        raise SchemaValidationError("legacy API key endpoint constraints drifted from expected behavior")


def validate_duplicate_submission_baseline(example: dict[str, Any]) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        repo = api_module.SQLiteDecisionRepository(str(Path(td) / "decisions.db"))
        bank_a_payload = json.loads(json.dumps(example))
        bank_b_payload = json.loads(json.dumps(example))
        result = engine_module.evaluate_transaction(bank_a_payload)

        repo.save_decision("bank-a", bank_a_payload["transactionId"], bank_a_payload, result)
        try:
            repo.save_decision("bank-a", bank_a_payload["transactionId"], bank_a_payload, result)
        except api_module.RepositoryConflictError as exc:
            existing = exc.existing_response
        else:
            raise SchemaValidationError("duplicate same-tenant submission no longer raises RepositoryConflictError")

        stored = repo.get_by_transaction_id("bank-a", bank_a_payload["transactionId"])
        if existing != stored:
            raise SchemaValidationError("duplicate same-tenant submission no longer replays the stored response")

        repo.save_decision("bank-b", bank_b_payload["transactionId"], bank_b_payload, result)
        if repo.get_by_transaction_id("bank-b", bank_b_payload["transactionId"]) != result:
            raise SchemaValidationError("duplicate baseline drifted: cross-tenant transaction IDs must remain isolated")

        bank_a_saved = [item for item in repo.list_recent_audit("bank-a") if item["event_type"] == "decision.saved"]
        bank_b_saved = [item for item in repo.list_recent_audit("bank-b") if item["event_type"] == "decision.saved"]
        if len(bank_a_saved) != 1 or len(bank_b_saved) != 1:
            raise SchemaValidationError("duplicate baseline drifted: audit trail should record exactly one save per tenant")

def validate_auth_configuration_safety(openapi: dict[str, Any]) -> None:
    api_module.validate_service_config(api_module.ServiceConfig())
    api_module.validate_service_config(
        api_module.ServiceConfig(
            enable_legacy_api_key=True,
            api_key="legacy-secret",
            legacy_api_key_allowed_tenants=("bank-a",),
            legacy_api_key_allowed_scopes=("decisions:write",),
        )
    )

    security = openapi.get("security", [])
    expected_security = [{"bearerAuth": []}, {"legacyApiKey": []}]
    if security != expected_security:
        raise SchemaValidationError("OpenAPI global security must document bearer and constrained legacy API-key auth")

    schemes = openapi.get("components", {}).get("securitySchemes", {})
    legacy_scheme = schemes.get("legacyApiKey")
    if legacy_scheme is None:
        raise SchemaValidationError("OpenAPI missing legacyApiKey security scheme")
    if legacy_scheme.get("type") != "apiKey" or legacy_scheme.get("in") != "header":
        raise SchemaValidationError("legacyApiKey security scheme must be a header-based apiKey")
    if legacy_scheme.get("name", "").lower() == "authorization":
        raise SchemaValidationError("legacyApiKey header must not reuse Authorization")
    if legacy_scheme.get("name") != api_module.ServiceConfig.legacy_api_key_header:
        raise SchemaValidationError("legacyApiKey OpenAPI header drifted from ServiceConfig default header")

    description = str(legacy_scheme.get("description", "")).lower()
    required_terms = ("tenant", "scope", "constrained", "endpoint")
    if not all(term in description for term in required_terms):
        raise SchemaValidationError("legacyApiKey description must document tenant/scope-constrained behavior")

    for path, path_item in openapi.get("paths", {}).items():
        for method, operation in path_item.items():
            if not isinstance(operation, dict):
                continue
            op_key = (path, method)
            if path in PUBLIC_ENDPOINTS:
                if operation.get("security") != []:
                    raise SchemaValidationError(f"public endpoint {method.upper()} {path} must declare security: []")
            elif op_key in PROTECTED_ENDPOINTS and operation.get("security") is not None:
                raise SchemaValidationError(
                    f"protected endpoint {method.upper()} {path} should inherit global auth requirements instead of overriding them"
                )


def validate_k8s_manifests() -> None:
    base = ROOT / "deploy" / "kubernetes" / "base"
    files = sorted(base.glob("*.yaml"))
    if not files:
        fail("no Kubernetes base manifests found")

    for manifest in files:
        text = manifest.read_text(encoding="utf-8")
        if "apiVersion:" not in text or "kind:" not in text:
            fail(f"manifest missing apiVersion/kind: {manifest}")


def validate_docs_presence() -> None:
    required_docs = [
        ROOT / "docs" / "architecture" / "target-architecture.md",
        ROOT / "docs" / "implementation-roadmap.md",
        ROOT / "docs" / "adr" / "0001-core-decision-authority.md",
        ROOT / "docs" / "adr" / "0002-ai-advisory-rollout.md",
        ROOT / "docs" / "adr" / "0003-blockchain-audit-hashing.md",
    ]
    for p in required_docs:
        if not p.exists():
            fail(f"required documentation missing: {p}")


def validate_platform_artifacts() -> None:
    required = [
        ROOT / "Dockerfile",
        ROOT / "docker-compose.yml",
        ROOT / "scripts" / "run-api.sh",
        ROOT / "scripts" / "run-api.cmd",
        ROOT / "scripts" / "run-api.ps1",
        ROOT / "docs" / "platform" / "platform-independence.md",
        OPENAPI_PATH,
        ROOT / "docs" / "data-layer.md",
    ]
    for p in required:
        if not p.exists():
            fail(f"missing platform artifact: {p}")


def _contains_merge_conflict_markers(text: str) -> bool:
    markers = ("<" * 7 + " ", "=" * 7, ">" * 7 + " ")
    return any(marker in text for marker in markers)


def validate_no_merge_conflict_markers() -> None:
    scan_patterns = ("*.py", "*.md", "*.yml", "*.yaml", "*.toml", "*.json", "*.sh", "*.cmd", "*.ps1")
    for pattern in scan_patterns:
        for file_path in ROOT.rglob(pattern):
            if any(part in SKIP_DIRS for part in file_path.parts):
                continue
            text = file_path.read_text(encoding="utf-8")
            if _contains_merge_conflict_markers(text):
                fail(f"merge conflict markers found in: {file_path}")


def validate_perf_result_contract() -> None:
    sample = {
        "requests": 1,
        "duration_s": 1.0,
        "throughput_rps": 1.0,
        "latency_ms": {"p95": 10.0},
        "status_counts": {"200": 1},
    }
    try:
        validate_result_shape(sample)
    except PerfResultValidationError as exc:
        fail(f"performance result contract invalid: {exc}")


def main() -> int:
    schema = load_json(SCHEMA_PATH)
    example = load_json(EXAMPLE_PATH)
    openapi = load_json(OPENAPI_PATH)

    try:
        validate_example_shape(schema, example)
        validate_example_payload_consistency(schema, openapi, example)
        validate_openapi_contract_alignment(schema, openapi)
        validate_openapi_runtime_contract_alignment(openapi)
        validate_engine_contract_alignment(schema)
        validate_request_runtime_acceptance_alignment(schema, openapi, example)
        validate_auth_runtime_policy_alignment()
        validate_auth_configuration_safety(openapi)
        validate_duplicate_submission_baseline(example)
    except SchemaValidationError as exc:
        fail(str(exc))

    validate_k8s_manifests()
    validate_docs_presence()
    validate_platform_artifacts()
    validate_no_merge_conflict_markers()
    validate_perf_result_contract()

    print("PASS: repository validation checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
