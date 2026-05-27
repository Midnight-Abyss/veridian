"""Unit tests for Lite-ParseLLM integration."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from deus_oculus.ml.lite_parse_llm import LiteParseLLM


class TestLiteParseLLM(unittest.TestCase):
    """Test suite covering the Lite-ParseLLM capabilities and fallback workflows."""

    def setUp(self) -> None:
        self.xml_sample = """<Document xmlns="urn:iso:std:iso:20022:tech:xsd:pacs.008.001.02">
            <FIToFICstmrCdtTrf>
                <GrpHdr>
                    <MsgId>MSG-LEGACY-001</MsgId>
                </GrpHdr>
                <CdtTrfTxInf>
                    <IntrBkSttlmAmt Ccy="USD">150000.00</IntrBkSttlmAmt>
                    <Dbtr>
                        <Nm>ALICE_CORP</Nm>
                    </Dbtr>
                    <Cdtr>
                        <Nm>ALICE_CORP</Nm>
                    </Cdtr>
                </CdtTrfTxInf>
            </FIToFICstmrCdtTrf>
        </Document>"""

    def test_initialisation_and_config(self) -> None:
        """Test that config dictionary and env variables are read correctly."""
        llm = LiteParseLLM({"debug": True, "dry_run": True})
        self.assertTrue(llm.debug)
        self.assertTrue(llm.dry_run)

    @patch.dict("sys.modules", {"kagglehub": MagicMock()})
    def test_download_model_dry_run(self) -> None:
        """Test download model handles dry-run correctly without Kaggle calls."""
        import sys
        from typing import Any
        mock_kagglehub: Any = sys.modules["kagglehub"]
        mock_kagglehub.model_download = MagicMock()

        llm = LiteParseLLM({"dry_run": True})
        path = llm.download_model()
        self.assertEqual(path, "/mock/kaggle/model/path")
        mock_kagglehub.model_download.assert_not_called()

    @patch.dict("sys.modules", {"kagglehub": MagicMock()})
    @patch.dict("os.environ", {"KAGGLE_USERNAME": "test_user", "KAGGLE_KEY": "test_key"})
    def test_download_model_success(self) -> None:
        """Test successful download path with Kaggle Hub library."""
        import sys
        from typing import Any
        mock_kagglehub: Any = sys.modules["kagglehub"]
        mock_kagglehub.model_download = MagicMock(return_value="/local/cache/llama-8b")

        llm = LiteParseLLM()
        path = llm.download_model()
        self.assertEqual(path, "/local/cache/llama-8b")
        mock_kagglehub.model_download.assert_called_once_with("metaresearch/llama-3/transformers/8b-instruct")

    def test_semantic_fallback_parser(self) -> None:
        """Test the semantic parsing fallback handles values and fraud triggers correctly."""
        llm = LiteParseLLM({"dry_run": True})
        result = llm.parse_payload(self.xml_sample)

        self.assertEqual(result["sender"], "ALICE_CORP")
        self.assertEqual(result["receiver"], "ALICE_CORP")
        self.assertEqual(result["amount"], 150000.00)
        self.assertEqual(result["currency"], "USD")
        self.assertGreaterEqual(result["risk_score"], 0.6)
        self.assertIn("Self-directed transfer abnormality", result["explanation"])
        self.assertIn("High value transaction", result["explanation"])

    def test_semantic_fallback_malformed_xml(self) -> None:
        """Test that fallback handles malformed/raw payloads gracefully using regex/substrings."""
        llm = LiteParseLLM({"dry_run": True})
        malformed_payload = "<Dbtr><Nm>BOB_CORP</Nm></Dbtr><Cdtr><Nm>CHARLIE_INC</Nm></Cdtr><IntrBkSttlmAmt Ccy=\"USD\">500</IntrBkSttlmAmt>"
        result = llm.parse_payload(malformed_payload)

        self.assertEqual(result["sender"], "BOB_CORP")
        self.assertEqual(result["receiver"], "CHARLIE_INC")
        self.assertEqual(result["amount"], 500.0)


if __name__ == "__main__":
    unittest.main()
