import os
import subprocess
from pathlib import Path

def get_desktop_path() -> Path:
    # Try dynamic registry lookup or fallback to common paths
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        )
        desktop_dir, _ = winreg.QueryValueEx(key, "Desktop")
        desktop_path = Path(os.path.expandvars(desktop_dir))
        if desktop_path.exists():
            return desktop_path
    except Exception:
        pass
        
    # Manual Fallbacks
    user_profile = Path(os.environ["USERPROFILE"])
    onedrive_desktop = user_profile / "OneDrive" / "Desktop"
    if onedrive_desktop.exists():
        return onedrive_desktop
    standard_desktop = user_profile / "Desktop"
    if standard_desktop.exists():
        return standard_desktop
    return user_profile

def main():
    desktop = get_desktop_path()
    print(f"Detected Desktop Path: {desktop}")
    
    target = Path("C:/Users/MOHIT KARMAKAR/deus_oculus/dist/DeusOculus.exe")
    working_dir = Path("C:/Users/MOHIT KARMAKAR/deus_oculus")
    
    ps_script = f"""
    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut("{desktop.as_posix()}/DeusOculus.lnk")
    $Shortcut.TargetPath = "{target.as_posix()}"
    $Shortcut.WorkingDirectory = "{working_dir.as_posix()}"
    $Shortcut.Save()
    """
    
    # Run powershell command
    subprocess.run(["powershell", "-Command", ps_script], check=True)
    print("Shortcut created successfully on Desktop!")

if __name__ == "__main__":
    main()
