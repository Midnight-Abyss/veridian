"""Unit tests for Deus Oculus Desktop Control Center."""

from __future__ import annotations

import tkinter as tk
import unittest
from unittest.mock import MagicMock, patch

from deus_oculus.desktop import DeusOculusDesktopApp


class TestDeusOculusDesktop(unittest.TestCase):
    """Test suite for the native desktop GUI control center."""

    def test_app_initialization(self) -> None:
        """Test that the desktop GUI application initialises elements cleanly."""
        mock_root = MagicMock()
        app = DeusOculusDesktopApp(mock_root)

        self.assertIsNotNone(app)
        self.assertFalse(app.server_running)
        mock_root.title.assert_called_once_with("◈ DEUS OCULUS ◈ Desktop Control Center")

    def test_sandbox_evaluation_success(self) -> None:
        """Test sandbox rules engine evaluation inside the desktop GUI."""
        mock_root = MagicMock()
        app = DeusOculusDesktopApp(mock_root)

        # Set input field mock values
        app.amt_ent = MagicMock()
        app.amt_ent.get.return_value = "120000.00"
        app.snd_ent = MagicMock()
        app.snd_ent.get.return_value = "ACC_DEBTOR"
        app.rcv_ent = MagicMock()
        app.rcv_ent.get.return_value = "ACC_DEBTOR"

        app.score_lbl = MagicMock()
        app.dec_lbl = MagicMock()

        app.run_sandbox_evaluation()

        app.score_lbl.configure.assert_called()
        app.dec_lbl.configure.assert_called()


if __name__ == "__main__":
    unittest.main()
