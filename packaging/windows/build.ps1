# Builds dist\VidEd (PyInstaller) and then the installer
# (packaging\windows\Output\VidEd-Setup-<version>.exe) with Inno Setup 6.
# Run from the repository root on Windows:  powershell -File packaging\windows\build.ps1
$ErrorActionPreference = "Stop"

$version = (Select-String -Path pyproject.toml -Pattern '^version\s*=\s*"(.+)"').Matches[0].Groups[1].Value
Write-Host "Building VidEd $version"

python -m pip install --upgrade pip
python -m pip install . pyinstaller

python -m PyInstaller --noconfirm --clean --windowed --name VidEd `
    --exclude-module tkinter `
    packaging\windows\vided_launcher.py

# Check the frozen app starts and its Qt Multimedia plugins load.
$env:QT_QPA_PLATFORM = "offscreen"
$p = Start-Process -FilePath dist\VidEd\VidEd.exe -ArgumentList "--self-test" -Wait -PassThru
Remove-Item Env:QT_QPA_PLATFORM
if ($p.ExitCode -ne 0) { throw "VidEd.exe --self-test failed with exit code $($p.ExitCode)" }

$iscc = Get-Command iscc.exe -ErrorAction SilentlyContinue
$isccPath = if ($iscc) { $iscc.Source } else { "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
if (-not (Test-Path $isccPath)) {
    throw "Inno Setup 6 not found. Install it with:  winget install JRSoftware.InnoSetup"
}
& $isccPath "/DAppVersion=$version" packaging\windows\VidEd.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Get-ChildItem packaging\windows\Output
