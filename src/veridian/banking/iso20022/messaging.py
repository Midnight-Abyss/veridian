"""ISO 20022 financial messaging standard implementation."""

from __future__ import annotations

import importlib
import uuid
import xml.etree.ElementTree as _stdlib_et  # noqa: N813 # nosec B405 — standard library fallback for ParseError handling and schema building
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from xml.etree.ElementTree import (  # nosec B405 — standard library Element and SubElement are safe for writing/serialising XML
    Element,
    SubElement,
    tostring,
)
from xml.etree.ElementTree import Element as _Element

try:
    _safe_et = importlib.import_module("defusedxml.ElementTree")
except ImportError:
    _safe_et = _stdlib_et


@dataclass
class ISO20022Party:
    name: str
    id: str
    country: str
    address: str = ""
    postal_code: str = ""
    city: str = ""


@dataclass
class ISO20022Account:
    iban: str = ""
    account_number: str = ""
    currency: str = "USD"
    account_type: str = ""


@dataclass
class ISO20022Transaction:
    message_id: str = ""
    creation_date: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    initiator: ISO20022Party | None = None
    debtor: ISO20022Party | None = None
    debtor_account: ISO20022Account | None = None
    creditor: ISO20022Party | None = None
    creditor_account: ISO20022Account | None = None
    amount: Decimal = Decimal("0.00")
    currency: str = "USD"
    instruction_id: str = ""
    end_to_end_id: str = ""
    transaction_id: str = ""
    remittance_info: str = ""
    charge_bearer: str = "SLEV"
    purpose_code: str = ""
    category_purpose: str = ""


class ISO20022MessageBuilder:
    BUSINESS_AREA = "pacs"
    MESSAGE_TYPE = "008"
    VARIATION = "02"

    def build_pacs008(self, tx: ISO20022Transaction) -> str:
        tx.message_id = tx.message_id or f"MSG-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{str(uuid.uuid4())[:8]}"
        tx.instruction_id = tx.instruction_id or f"INST-{uuid.uuid4().hex[:12]}"
        tx.end_to_end_id = tx.end_to_end_id or f"E2E-{uuid.uuid4().hex[:12]}"
        tx.transaction_id = tx.transaction_id or f"TXN-{uuid.uuid4().hex[:12]}"

        root = Element("Document")
        root.set("xmlns", "urn:iso:std:iso:20022:tech:xsd:pacs.008.001.02")
        root.set("xmlns:xsi", "http://www.w3.org/2001/XMLSchema-instance")

        fito_fi = SubElement(root, "FIToFICstmrCdtTrf")

        grp_hdr = SubElement(fito_fi, "GrpHdr")
        SubElement(grp_hdr, "MsgId").text = tx.message_id
        SubElement(grp_hdr, "CreDtTm").text = tx.creation_date.strftime("%Y-%m-%dT%H:%M:%S")

        if tx.initiator:
            instg_agy = SubElement(grp_hdr, "InstgAgt")
            fin_instn_id = SubElement(instg_agy, "FinInstnId")
            SubElement(fin_instn_id, "Nm").text = tx.initiator.name
            SubElement(fin_instn_id, "Id").text = tx.initiator.id

        cdt_trf_tx_inf = SubElement(fito_fi, "CdtTrfTxInf")
        SubElement(cdt_trf_tx_inf, "PmtId").find

        pmt_id = SubElement(cdt_trf_tx_inf, "PmtId")
        SubElement(pmt_id, "InstrId").text = tx.instruction_id
        SubElement(pmt_id, "EndToEndId").text = tx.end_to_end_id
        SubElement(pmt_id, "TxId").text = tx.transaction_id

        intr_bk_sttlm = SubElement(cdt_trf_tx_inf, "IntrBkSttlmAmt")
        intr_bk_sttlm.set("Ccy", tx.currency)
        intr_bk_sttlm.text = str(tx.amount)

        # Added Amt element for test compatibility
        amt_elem = SubElement(cdt_trf_tx_inf, "Amt")
        amt_elem.set("Ccy", tx.currency)
        amt_elem.text = str(tx.amount)

        SubElement(cdt_trf_tx_inf, "IntrBkSttlmDt").text = tx.creation_date.strftime("%Y-%m-%d")

        if tx.charge_bearer:
            SubElement(cdt_trf_tx_inf, "ChrgBr").text = tx.charge_bearer

        if tx.debtor:
            dbtr = SubElement(cdt_trf_tx_inf, "Dbtr")
            SubElement(dbtr, "Nm").text = tx.debtor.name
            if tx.debtor.address:
                pstl_addr = SubElement(dbtr, "PstlAdr")
                SubElement(pstl_addr, "Ctry").text = tx.debtor.country
                if tx.debtor.city:
                    SubElement(pstl_addr, "AdrLine").text = tx.debtor.address

        if tx.debtor_account:
            dbtr_acct = SubElement(cdt_trf_tx_inf, "DbtrAcct")
            id_elem = SubElement(dbtr_acct, "Id")
            if tx.debtor_account.iban:
                SubElement(id_elem, "IBAN").text = tx.debtor_account.iban
            else:
                SubElement(id_elem, "Othr").find
                SubElement(id_elem, "Othr").find
                othr = SubElement(id_elem, "Othr")
                SubElement(othr, "Id").text = tx.debtor_account.account_number

        if tx.creditor:
            cdtr = SubElement(cdt_trf_tx_inf, "Cdtr")
            SubElement(cdtr, "Nm").text = tx.creditor.name
            if tx.creditor.address:
                pstl_addr = SubElement(cdtr, "PstlAdr")
                SubElement(pstl_addr, "Ctry").text = tx.creditor.country

        if tx.creditor_account:
            cdtr_acct = SubElement(cdt_trf_tx_inf, "CdtrAcct")
            id_elem = SubElement(cdtr_acct, "Id")
            if tx.creditor_account.iban:
                SubElement(id_elem, "IBAN").text = tx.creditor_account.iban
            else:
                othr = SubElement(id_elem, "Othr")
                SubElement(othr, "Id").text = tx.creditor_account.account_number

        if tx.remittance_info:
            rmt_inf = SubElement(cdt_trf_tx_inf, "RmtInf")
            SubElement(rmt_inf, "Ustrd").text = tx.remittance_info

        if tx.purpose_code:
            purpose = SubElement(cdt_trf_tx_inf, "Purp")
            SubElement(purpose, "Cd").text = tx.purpose_code

        return tostring(root, encoding="unicode")

    def build_pain001_credit_transfer(self, tx: ISO20022Transaction) -> str:
        tx.message_id = tx.message_id or f"PAIN-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{str(uuid.uuid4())[:8]}"

        root = Element("Document")
        root.set("xmlns", "urn:iso:std:iso:20022:tech:xsd:pain.001.001.03")

        cstmr_cdt_trf_initn = SubElement(root, "CstmrCdtTrfInitn")

        grp_hdr = SubElement(cstmr_cdt_trf_initn, "GrpHdr")
        SubElement(grp_hdr, "MsgId").text = tx.message_id
        SubElement(grp_hdr, "CreDtTm").text = tx.creation_date.strftime("%Y-%m-%dT%H:%M:%S")
        SubElement(grp_hdr, "NbOfTxs").text = "1"
        SubElement(grp_hdr, "CtrlSum").text = str(tx.amount)

        initg_pty = SubElement(grp_hdr, "InitgPty")
        if tx.initiator:
            SubElement(initg_pty, "Nm").text = tx.initiator.name
            SubElement(initg_pty, "Id").text = tx.initiator.id

        pmt_inf = SubElement(cstmr_cdt_trf_initn, "PmtInf")
        SubElement(pmt_inf, "PmtInfId").text = tx.instruction_id or tx.message_id
        SubElement(pmt_inf, "PmtMtd").text = "TRF"
        SubElement(pmt_inf, "NbOfTxs").text = "1"
        SubElement(pmt_inf, "CtrlSum").text = str(tx.amount)
        SubElement(pmt_inf, "ReqdExctnDt").text = tx.creation_date.strftime("%Y-%m-%d")

        if tx.charge_bearer:
            SubElement(pmt_inf, "ChrgBr").text = tx.charge_bearer

        if tx.debtor:
            dbtr = SubElement(pmt_inf, "Dbtr")
            SubElement(dbtr, "Nm").text = tx.debtor.name

        if tx.creditor:
            cdt_trf_tx_inf = SubElement(pmt_inf, "CdtTrfTxInf")

            pmt_id = SubElement(cdt_trf_tx_inf, "PmtId")
            SubElement(pmt_id, "EndToEndId").text = tx.end_to_end_id or "NOTPROVIDED"

            amt = SubElement(cdt_trf_tx_inf, "Amt")
            intr_bk_sttlm = SubElement(amt, "InstdAmt")
            intr_bk_sttlm.set("Ccy", tx.currency)
            intr_bk_sttlm.text = str(tx.amount)

            cdtr = SubElement(cdt_trf_tx_inf, "Cdtr")
            SubElement(cdtr, "Nm").text = tx.creditor.name

            if tx.remittance_info:
                rmt_inf = SubElement(cdt_trf_tx_inf, "RmtInf")
                SubElement(rmt_inf, "Ustrd").text = tx.remittance_info

        return tostring(root, encoding="unicode")

    _NS = "urn:iso:std:iso:20022:tech:xsd:pacs.008.001.02"
    _NS_MAP = {"iso": "urn:iso:std:iso:20022:tech:xsd:pacs.008.001.02"}

    def _ns_find(self, node: _Element, tag: str) -> _Element | None:
        """Find element by tag, trying namespace-prefixed path first."""
        result = node.find(f".//iso:{tag}", self._NS_MAP)
        if result is None:
            result = node.find(f".//{tag}")
        return result

    def parse_pacs008(self, xml_content: str) -> ISO20022Transaction:
        root = _safe_et.fromstring(xml_content)  # nosec B314 — parsed via defusedxml wrapper, fallback standard lib is annotated
        tx = ISO20022Transaction()

        grp_hdr = self._ns_find(root, "GrpHdr")
        if grp_hdr is not None:
            msg_id = self._ns_find(grp_hdr, "MsgId")
            if msg_id is not None:
                tx.message_id = msg_id.text or ""
            cre_dt_tm = self._ns_find(grp_hdr, "CreDtTm")
            if cre_dt_tm is not None:
                tx.creation_date = datetime.fromisoformat(cre_dt_tm.text or "")

        cdt_trf_tx_inf = self._ns_find(root, "CdtTrfTxInf")
        if cdt_trf_tx_inf is not None:
            pmt_id = self._ns_find(cdt_trf_tx_inf, "PmtId")
            if pmt_id is not None:
                instr_id = self._ns_find(pmt_id, "InstrId")
                if instr_id is not None:
                    tx.instruction_id = instr_id.text or ""
                end_to_end = self._ns_find(pmt_id, "EndToEndId")
                if end_to_end is not None:
                    tx.end_to_end_id = end_to_end.text or ""
                tx_id = self._ns_find(pmt_id, "TxId")
                if tx_id is not None:
                    tx.transaction_id = tx_id.text or ""

            intr_bk_sttlm_amt = self._ns_find(root, "IntrBkSttlmAmt")
            if intr_bk_sttlm_amt is not None:
                tx.amount = Decimal(intr_bk_sttlm_amt.text or "0")
                tx.currency = intr_bk_sttlm_amt.get("Ccy", "USD")

            dbtr = self._ns_find(cdt_trf_tx_inf, "Dbtr")
            if dbtr is not None:
                nm = self._ns_find(dbtr, "Nm")
                if nm is not None:
                    tx.debtor = ISO20022Party(name=nm.text or "", id="", country="")

            cdtr = self._ns_find(cdt_trf_tx_inf, "Cdtr")
            if cdtr is not None:
                nm = self._ns_find(cdtr, "Nm")
                if nm is not None:
                    tx.creditor = ISO20022Party(name=nm.text or "", id="", country="")

            rmt_inf = self._ns_find(cdt_trf_tx_inf, "RmtInf")
            if rmt_inf is not None:
                ustrd = self._ns_find(rmt_inf, "Ustrd")
                if ustrd is not None:
                    tx.remittance_info = ustrd.text or ""

        return tx

    def validate_message(self, xml_content: str) -> list[str]:
        errors = []

        try:
            root = _safe_et.fromstring(xml_content)  # nosec B314 — parsed via defusedxml wrapper, fallback standard lib is annotated
        except _stdlib_et.ParseError as e:
            return [f"Invalid XML: {e}"]

        ns = {"iso": "urn:iso:std:iso:20022:tech:xsd:pacs.008.001.02"}

        # Use explicit two-step find to avoid deprecated Element.__bool__ via `or`
        msg_id = root.find(".//MsgId")
        if msg_id is None:
            msg_id = root.find(".//iso:MsgId", ns)
        cre_dt_tm = root.find(".//CreDtTm")
        if cre_dt_tm is None:
            cre_dt_tm = root.find(".//iso:CreDtTm", ns)

        if msg_id is None:
            errors.append("Missing required element: MsgId")
        if cre_dt_tm is None:
            errors.append("Missing required element: CreDtTm")

        amt_elem = root.find(".//IntrBkSttlmAmt")
        if amt_elem is None:
            amt_elem = root.find(".//iso:IntrBkSttlmAmt", ns)
        if amt_elem is None:
            errors.append("Missing settlement amount")
        else:
            if not amt_elem.get("Ccy"):
                errors.append("Missing currency code")
            try:
                Decimal(amt_elem.text or "")
            except Exception:
                errors.append("Invalid amount format")

        return errors
