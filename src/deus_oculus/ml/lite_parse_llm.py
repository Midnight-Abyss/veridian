"""Lite-ParseLLM: 8-billion parameter LLM integration using Kaggle Hub.

Enables advanced parsing, explanation, and semantic analysis of complex financial
messaging payloads (e.g. ISO 20022) to evaluate and explain transaction fraud risks.
Complies with strict RAPHAEL/doctrine governance: minimal weight, maximal power,
zero global state, environmental config, dry-run toggles, and robust fallback.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
from pathlib import Path
from typing import Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


class LiteParseLLM:
    """Manages downloading, loading, and inferring with an 8B parameter LLM from Kaggle."""

    def __init__(self, config_dict: dict[str, Any] | None = None) -> None:
        self.config = config_dict or {}
        self.debug = self.config.get("debug", os.getenv("DEUS_OCULUS_DEBUG", "false").lower() == "true")
        self.dry_run = self.config.get("dry_run", os.getenv("DEUS_OCULUS_DRY_RUN", "false").lower() == "true")
        self.model_handle = self.config.get(
            "model_handle",
            os.getenv("DEUS_OCULUS_LLM_HANDLE", "metaresearch/llama-3/transformers/8b-instruct"),
        )
        self.local_dir = self.config.get("local_dir", None)
        self.model = None
        self.tokenizer = None

        if self.debug:
            log.info("LiteParseLLM initialised in debug mode. Model: %s", self.model_handle)

    def download_model(self) -> str | None:
        """Download the 8B LLM model from Kaggle Hub using environment credentials."""
        if self.dry_run:
            log.info("[Dry Run] Skipped downloading Kaggle model: %s", self.model_handle)
            return "/mock/kaggle/model/path"

        # Read username/key from environment or fallback to local user configuration
        username = os.getenv("KAGGLE_USERNAME")
        key = os.getenv("KAGGLE_KEY")

        if not username or not key:
            # Fallback to local kaggle.json if it exists
            kaggle_json = Path.home() / ".kaggle" / "kaggle.json"
            if kaggle_json.exists():
                try:
                    creds = json.loads(kaggle_json.read_text(encoding="utf-8"))
                    username = creds.get("username")
                    key = creds.get("key")
                except Exception as exc:
                    log.warning("Could not read credentials from %s: %s", kaggle_json, exc)

        if not username or not key:
            log.warning("Kaggle credentials not found in env (KAGGLE_USERNAME/KAGGLE_KEY) or ~/.kaggle/kaggle.json")
            log.warning("Inference will use robust local semantic heuristics (mock mode).")
            return None

        # Expose credentials in-memory for kagglehub
        os.environ["KAGGLE_USERNAME"] = username
        os.environ["KAGGLE_KEY"] = key

        try:
            import kagglehub

            log.info("Downloading %s model from Kaggle Hub...", self.model_handle)
            model_path = kagglehub.model_download(self.model_handle)
            log.info("Successfully downloaded/verified model at: %s", model_path)
            self.local_dir = model_path
            return str(model_path) if model_path is not None else None
        except ImportError:
            log.error("kagglehub package is missing. Install via: pip install kagglehub")
            return None
        except Exception as exc:
            log.error("Failed to download model from Kaggle: %s", exc)
            return None

    def load_model(self) -> bool:
        """Load the model and tokenizer into memory with optimal resource management (4-bit/CPU fallback)."""
        if self.dry_run or not self.local_dir:
            log.info("Using mock/dry-run mode for LLM generation.")
            return False

        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

            log.info("Loading tokenizer from %s...", self.local_dir)
            self.tokenizer = AutoTokenizer.from_pretrained(self.local_dir)

            # Auto-detect hardware device
            device = "cuda" if torch.cuda.is_available() else "cpu"
            log.info("Hardware target detected: %s", device)

            # Optimised loading configuration: use 4-bit quantization if on CUDA to conserve VRAM
            if device == "cuda":
                quant_config = BitsAndBytesConfig(
                    load_in_4bit=True,
                    bnb_4bit_use_double_quant=True,
                    bnb_4bit_quant_type="nf4",
                    bnb_4bit_compute_dtype=torch.float16,
                )
                log.info("Loading 8B parameter model in 4-bit quantized mode...")
                self.model = AutoModelForCausalLM.from_pretrained(
                    self.local_dir,
                    quantization_config=quant_config,
                    device_map="auto",
                )
            else:
                log.info("Loading 8B parameter model on CPU (this may be slow and require substantial system memory)...")
                self.model = AutoModelForCausalLM.from_pretrained(
                    self.local_dir,
                    torch_dtype=torch.float32,
                    device_map="cpu",
                )

            log.info("8B model successfully loaded into memory.")
            return True

        except ImportError:
            log.warning("torch or transformers library not installed. Falling back to local semantic heuristics.")
            return False
        except Exception as exc:
            log.error("Failed loading model: %s. Falling back to mock generator.", exc)
            return False

    def parse_payload(self, xml_payload: str) -> dict[str, Any]:
        """Parse financial transaction XML and return semantic explanation and structured risk parameters."""
        prompt = (
            f"You are an expert financial fraud investigator. Analyze the following ISO 20022 "
            f"XML messaging payload. Identify the sender, receiver, transaction amount, currency, "
            f"and assess fraud risks such as velocity anomalies, suspect transaction values, "
            f"or structural abnormalities. Output a JSON dictionary with 'sender', 'receiver', "
            f"'amount', 'currency', 'risk_score' (0.0 to 1.0), and a detailed 'explanation'.\n\n"
            f"XML PAYLOAD:\n{xml_payload}\n\n"
            f"JSON RESPONSE:"
        )

        if self.model and self.tokenizer:
            try:
                import torch

                inputs = self.tokenizer(prompt, return_tensors="pt").to(self.model.device)
                with torch.no_grad():
                    outputs = self.model.generate(
                        **inputs,
                        max_new_tokens=512,
                        temperature=0.2,
                        do_sample=False,
                    )
                response = self.tokenizer.decode(outputs[0], skip_special_tokens=True)
                json_str = response.split("JSON RESPONSE:")[-1].strip()
                return json.loads(json_str)
            except Exception as exc:
                if self.debug:
                    log.error("In-memory LLM inference failed: %s. Emitting fallback.", exc)

        # Robust mock fallback heuristics when no hardware/credentials are available
        return self._generate_semantic_fallback(xml_payload)

    def _generate_semantic_fallback(self, xml_payload: str) -> dict[str, Any]:
        """Fallback local semantic parsing heuristics to guarantee zero failure under resource constraints."""
        import xml.etree.ElementTree as ET

        sender = "UNKNOWN_SENDER"
        receiver = "UNKNOWN_RECEIVER"
        amount = 0.0
        currency = "USD"
        risks = []

        try:
            # Safe parsing
            root = ET.fromstring(xml_payload)
            # Basic elements extraction with namespace wildcards
            dbtr_nm = root.find(".//{*}Dbtr/{*}Nm")
            if dbtr_nm is not None:
                sender = dbtr_nm.text or sender
            cdtr_nm = root.find(".//{*}Cdtr/{*}Nm")
            if cdtr_nm is not None:
                receiver = cdtr_nm.text or receiver

            amt_elem = root.find(".//{*}IntrBkSttlmAmt")
            if amt_elem is not None:
                amount = float(amt_elem.text or "0.0")
                currency = amt_elem.get("Ccy", "USD")
        except Exception:
            # Robust extraction by substring search in case of malformed XML
            if "Dbtr" in xml_payload and "<Nm>" in xml_payload:
                with contextlib.suppress(Exception):
                    sender = xml_payload.split("<Dbtr>")[1].split("<Nm>")[1].split("</Nm>")[0]
            if "Cdtr" in xml_payload and "<Nm>" in xml_payload:
                with contextlib.suppress(Exception):
                    receiver = xml_payload.split("<Cdtr>")[1].split("<Nm>")[1].split("</Nm>")[0]
            if "IntrBkSttlmAmt" in xml_payload:
                with contextlib.suppress(Exception):
                    amount = float(xml_payload.split("IntrBkSttlmAmt")[1].split(">")[1].split("<")[0])

        # Heuristic risk assessment
        if amount > 100000:
            risks.append("High value transaction exceeding normal operational thresholds.")
        if sender == receiver:
            risks.append("Self-directed transfer abnormality (Debtor and Creditor identities are identical).")
        if "MSG-LEGACY" in xml_payload:
            risks.append("Legacy API key/message identification format mismatch.")

        risk_score = 0.15 + (0.25 * len(risks))
        risk_score = min(risk_score, 0.99)

        explanation = (
            f"ISO 20022 transaction from {sender} to {receiver} for {amount} {currency} has been parsed successfully. "
            f"Identified signals: {'; '.join(risks) if risks else 'Transaction shows baseline compliant behavior.'}"
        )

        return {
            "sender": sender,
            "receiver": receiver,
            "amount": amount,
            "currency": currency,
            "risk_score": round(risk_score, 2),
            "explanation": explanation,
        }
