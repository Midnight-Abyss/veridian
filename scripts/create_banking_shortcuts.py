"""Create Windows desktop shortcuts for all 3 Deus Oculus banking apps."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def find_desktop() -> Path:
    """Find the Windows Desktop path, handling OneDrive."""
    # Try USERPROFILE/OneDrive/Desktop first
    for env_var in ("ONEDRIVE", "USERPROFILE", "HOMEDRIVE"):
        base = os.environ.get(env_var, "")
        if base:
            candidate = Path(base) / "Desktop"
            if candidate.exists():
                return candidate
    # Fallback
    return Path.home() / "Desktop"


def find_python() -> str:
    """Return absolute path to current Python interpreter."""
    return sys.executable


def find_package_script(script_name: str) -> str | None:
    """Find a console_scripts entry point path."""
    scripts_dir = Path(sys.executable).parent / "Scripts"
    for ext in ("", ".cmd", ".exe"):
        candidate = scripts_dir / f"{script_name}{ext}"
        if candidate.exists():
            return str(candidate)
    return None


def create_shortcut(desktop: Path, name: str, target: str, args: str, icon_path: str | None, description: str) -> None:
    """Create a Windows .lnk shortcut using PowerShell."""
    lnk_path = desktop / f"{name}.lnk"

    icon_part = ""
    if icon_path and Path(icon_path).exists():
        icon_part = f"$shortcut.IconLocation = '{icon_path}'"

    ps_script = f"""
$ws = New-Object -ComObject WScript.Shell
$shortcut = $ws.CreateShortcut('{lnk_path}')
$shortcut.TargetPath = '{target}'
$shortcut.Arguments = '{args}'
$shortcut.Description = '{description}'
$shortcut.WorkingDirectory = '{Path(target).parent}'
{icon_part}
$shortcut.Save()
"""
    result = subprocess.run(
        ["powershell", "-Command", ps_script],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode == 0:
        print(f"  ✔ Created: {lnk_path}")
    else:
        print(f"  ✘ Failed: {lnk_path}")
        print(f"    {result.stderr.strip()}")


def main() -> None:
    python = find_python()
    desktop = find_desktop()
    print(f"\nCreating shortcuts on: {desktop}\n")

    apps = [
        {
            "name": "DeusOculus BankServer",
            "module": "deus_oculus.server_app",
            "description": "Deus Oculus Bank Server — Start the banking server",
        },
        {
            "name": "DeusOculus OfficerConsole",
            "module": "deus_oculus.officer_app",
            "description": "Deus Oculus Officer Console — Bank compliance officer interface",
        },
        {
            "name": "DeusOculus CustomerClient",
            "module": "deus_oculus.customer_app",
            "description": "Deus Oculus Customer Client — Personal banking interface",
        },
    ]

    # Find icon
    icon_path = str(Path(__file__).resolve().parent.parent / "src" / "deus_oculus" / "static" / "deus_oculus_logo.ico")
    if not Path(icon_path).exists():
        icon_path_png = icon_path.replace(".ico", ".png")
        icon_path = icon_path_png if Path(icon_path_png).exists() else ""

    for app in apps:
        create_shortcut(
            desktop=desktop,
            name=app["name"],
            target=python,
            args=f"-m {app['module']}",
            icon_path=icon_path if icon_path else None,
            description=app["description"],
        )

    print(f"\nDone. Start order:\n  1. DeusOculus BankServer\n  2. DeusOculus OfficerConsole (or CustomerClient)")


if __name__ == "__main__":
    main()
