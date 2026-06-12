from datetime import datetime, timezone
from decimal import Decimal

import pytest

from veridian.banking.iso20022.messaging import ISO20022Account, ISO20022MessageBuilder, ISO20022Party, ISO20022Transaction


@pytest.fixture
def sample_transaction():
    tx = ISO20022Transaction(
        message_id="",
        initiator=ISO20022Party(name="Init Co", id="INIT123", country="US"),
        debtor=ISO20022Party(name="Debtor Co", id="DEB456", country="US"),
        creditor=ISO20022Party(name="Creditor Co", id="CRD789", country="US"),
        debtor_account=ISO20022Account(iban="DE89370400440532013000"),
        creditor_account=ISO20022Account(iban="GB33BUKB20201555555555"),
        amount=Decimal("1234.56"),
        currency="EUR",
        remittance_info="Invoice 12345",
    )
    return tx

def test_build_pacs008(sample_transaction):
    builder = ISO20022MessageBuilder()
    xml_str = builder.build_pacs008(sample_transaction)
    assert "<Document" in xml_str
    assert "<Amt Ccy=\"EUR\">1234.56</Amt>" in xml_str
    assert "<Nm>Debtor Co</Nm>" in xml_str
    assert "<Nm>Creditor Co</Nm>" in xml_str

def test_parse_and_validate(sample_transaction):
    builder = ISO20022MessageBuilder()
    xml = builder.build_pacs008(sample_transaction)
    parsed_tx = builder.parse_pacs008(xml)
    # Validate some fields round‑trip
    assert parsed_tx.amount == sample_transaction.amount
    assert parsed_tx.currency == sample_transaction.currency
    # Validation should return empty list for a well‑formed message
    errors = builder.validate_message(xml)
    assert errors == []

def test_validate_missing_elements():
    # Create minimal XML missing required MsgId and CreDtTm
    from xml.etree.ElementTree import Element, SubElement, tostring
    root = Element("Document")
    _grp_hdr = SubElement(root, "GrpHdr")
    # Intentionally omit MsgId and CreDtTm
    xml = tostring(root, encoding="unicode")
    builder = ISO20022MessageBuilder()
    errors = builder.validate_message(xml)
    assert "Missing required element: MsgId" in errors
    assert "Missing required element: CreDtTm" in errors
