import json
import os
import tempfile

from deus_oculus.backtest import BacktestEngine
from deus_oculus.chaos import ChaosExperiment, ChaosMonkey
from deus_oculus.compliance import ComplianceReportGenerator
from deus_oculus.datalake import DataLakeExporter
from deus_oculus.defense import ThreatEvent, ThreatType
from deus_oculus.federation import FederationAdapter, SignalSeverity
from deus_oculus.webhooks import DecisionEvent, PayloadFormatter, WebhookFormat


def test_federation_adapter():
    adapter = FederationAdapter(institution_id="test-hq", salt="test-salt")
    event = ThreatEvent(event_type=ThreatType.PAYLOAD_INJECTION, source_ip="192.168.1.10", tenant_id="tenant-x")

    # Should not export LOW severity
    assert adapter.export_event(event, SignalSeverity.LOW) is None

    # Should export HIGH severity
    signal = adapter.export_event(event, SignalSeverity.HIGH)
    assert signal is not None
    assert signal.origin_institution == "test-hq"
    assert signal.threat_type == "payload_injection"
    assert len(signal.hashed_indicators) == 2

    # Check queue processing
    pending = adapter.get_pending_exports()
    assert len(pending) == 1
    assert len(adapter.get_pending_exports()) == 0

    # Check ingestion
    ingested = adapter.ingest_signals([signal.to_dict(), {"invalid": "data"}])
    assert ingested == 1


def test_chaos_monkey():
    monkey = ChaosMonkey(probability=0.0)
    assert not monkey._is_enabled

    # When probability is 0, no exception should be raised
    monkey.inject()

    # Enable with 100% probability
    monkey.enable(probability=1.0, experiment=ChaosExperiment.DB_DROP)

    import pytest

    with pytest.raises(ConnectionError, match="ChaosMonkey"):
        monkey.inject()


def test_compliance_generator():
    generator = ComplianceReportGenerator("test-hq")
    soc2 = generator.generate_soc2_summary()
    assert "SOC 2 Security & Availability" in soc2
    assert "test-hq" in soc2
    assert "Adaptive Defense Engine" in soc2

    pci = generator.generate_pci_dss_summary()
    assert "PCI-DSS Context Report" in pci
    assert "Req 1-2" in pci


def test_webhook_formatters():
    event = DecisionEvent(
        tenant_id="t1",
        transaction_id="txn1",
        deterministic_decision="block",
        final_decision="block",
        artifact_hash="hash123",
        composite_score=0.9,
    )

    # PagerDuty
    pd = PayloadFormatter.format(event, WebhookFormat.PAGERDUTY)
    assert pd["event_action"] == "trigger"
    assert pd["payload"]["severity"] == "critical"

    # OpsGenie
    og = PayloadFormatter.format(event, WebhookFormat.OPSGENIE)
    assert og["priority"] == "P1"
    assert "txn1" in og["alias"]


def test_datalake_exporter():
    with tempfile.TemporaryDirectory() as temp_dir:
        exporter = DataLakeExporter(output_dir=temp_dir)
        response = {
            "transactionId": "txn-lake-1",
            "deterministicDecision": "allow",
            "deterministicScore": 0.2,
            "ai": {"riskScore": 0.2},
            "audit": {"artifactHash": "hash"},
            "ruleAnalysis": {"ruleResults": [{"ruleId": "velocity", "triggered": True}]},
        }
        exporter.archive(response)

        # Manually flush since buffer size > 1
        exporter.flush()

        files = os.listdir(temp_dir)
        assert len(files) >= 1

        jsonl_file = next((f for f in files if f.endswith(".jsonl")), None)
        assert jsonl_file is not None

        with open(os.path.join(temp_dir, jsonl_file)) as f:
            data = json.loads(f.readline())
            assert data["transaction_id"] == "txn-lake-1"


def test_backtest_engine():
    # Write a dummy historical dataset
    with tempfile.NamedTemporaryFile(mode="w", delete=False) as temp_file:
        temp_file.write(
            json.dumps(
                {
                    "expected_decision": "allow",
                    "request": {
                        "transactionId": "txn-historic",
                        "timestamp": "2026-04-08T12:00:00Z",
                        "deterministicScore": 0.1,
                        "typologies": [{"name": "fast-transfer", "score": 0.1}],
                        "ruleSignals": [{"ruleId": "test-rule", "triggered": False, "weight": 0.1}],
                    },
                }
            )
            + "\n"
        )
        temp_file_name = temp_file.name

    try:
        engine = BacktestEngine(repo=None)

        results = engine.replay_file(temp_file_name)
        assert results["total"] == 1
        assert results["matched"] == 1
        assert results["true_negatives"] == 1
        assert results["latency_ms_avg"] > 0
    finally:
        os.remove(temp_file_name)
