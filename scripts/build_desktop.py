#!/usr/bin/env python3
"""Build Script for packaging Deus Oculus Desktop App into standalone executable.

Uses PyInstaller to bundle the Python files, static PWA web-assets, and libraries
into a single-file executable for Windows (.exe), Linux, and macOS.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP_PY = ROOT / "src" / "deus_oculus" / "desktop.py"
STATIC_DIR = ROOT / "src" / "deus_oculus" / "static"


def main() -> int:
    print("◈ Packaging Deus Oculus Desktop App ◈")
    print(f"Target OS: {sys.platform}")

    if not DESKTOP_PY.exists():
        print(f"Error: Could not locate desktop source at {DESKTOP_PY}")
        return 1

    # PyInstaller command: Single executable, Windowed/No-Console, Named 'DeusOculus'
    cmd = [
        "pyinstaller",
        "--clean",
        "--onefile",
        "--windowed",
        "--name=DeusOculus",
        # Include our beautiful glassmorphic PWA assets inside the bundle
        f"--add-data={STATIC_DIR}{os.pathsep}deus_oculus/static",
        str(DESKTOP_PY),
    ]

    print(f"Running command: {' '.join(cmd)}")
    try:
        subprocess.run(cmd, check=True, cwd=str(ROOT))
        print("\n✅ Packaging complete!")
        dist_dir = ROOT / "dist"
        suffix = ".exe" if sys.platform == "win32" else ""
        exe_path = dist_dir / f"DeusOculus{suffix}"
        print(f"Executable output path: {exe_path}")
        print(f"Size: {exe_path.stat().st_size / 1024 / 1024:.2f} MB")
        return 0
    except subprocess.CalledProcessError as e:
        print(f"\n❌ PyInstaller compilation failed: {e}")
        return 1
    except FileNotFoundError:
        print("\n❌ PyInstaller is not installed on PATH. Run: pip install pyinstaller")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
