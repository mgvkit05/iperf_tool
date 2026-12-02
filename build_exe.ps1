$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $buildPython = Join-Path $PSScriptRoot '.build-venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $buildPython)) {
        throw 'Create .build-venv with Python 3.11 (64-bit): python -m venv .build-venv'
    }
    & $buildPython -m pip install -r requirements-build.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
    & $buildPython -m PyInstaller --noconfirm --clean --onefile --windowed --name iperf_gui iperf_gui.py
    if ($LASTEXITCODE -ne 0) { throw 'EXE build failed.' }
    Write-Output 'Built dist\iperf_gui.exe'
} finally {
    Pop-Location
}
