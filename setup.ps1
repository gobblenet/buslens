<#
Sets up BusLens on this PC: a private Python environment in .venv with the exact library
versions BusLens was tested with, and a BusLens shortcut on the desktop.
Double-click setup.bat to run it. Safe to run again.
#>
param([string]$ShortcutDir = [Environment]::GetFolderPath('Desktop'))

$root = $PSScriptRoot
Set-Location $root

function Stop-Setup([string]$message) {
    Write-Host ""
    Write-Host $message -ForegroundColor Red
    exit 1
}

function Find-Python {
    # Prefer 3.13 (what BusLens was tested with), else the newest installed Python 3.13 or later.
    foreach ($candidate in @(@('py', '-3.13'), @('py', '-3'), @('python'))) {
        $exe = $candidate[0]
        $pyArgs = @($candidate | Select-Object -Skip 1)
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        & $exe @pyArgs -c "import sys; sys.exit(0 if sys.version_info >= (3, 13) else 1)" 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { return ,$candidate }
    }
    return $null
}

Write-Host "Setting up BusLens in $root"

$venvPython = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython)) {
    $python = Find-Python
    if (-not $python) {
        Stop-Setup ("Python 3.13 or newer is needed. Install it from https://www.python.org/downloads/ " +
                    "(tick 'Add python.exe to PATH'), then run setup.bat again.")
    }
    Write-Host "Creating the Python environment (.venv)..."
    $exe = $python[0]
    $pyArgs = @($python | Select-Object -Skip 1)
    & $exe @pyArgs -m venv (Join-Path $root '.venv')
    if ($LASTEXITCODE -ne 0) { Stop-Setup "Couldn't create the Python environment (.venv)." }
}

Write-Host "Installing libraries. PySide6 is a large download, so this can take a few minutes..."
& $venvPython -m pip install --disable-pip-version-check -r (Join-Path $root 'requirements-lock.txt')
if ($LASTEXITCODE -ne 0) { Stop-Setup "Installing the libraries failed. Check the internet connection and run setup.bat again." }

& $venvPython -c "import PySide6.QtWidgets, cantools, serial"
if ($LASTEXITCODE -ne 0) { Stop-Setup "The libraries installed but won't load. See the messages above." }

$shortcut = Join-Path $ShortcutDir 'BusLens.lnk'
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
$link.TargetPath = Join-Path $root '.venv\Scripts\pythonw.exe'
$link.Arguments = '-m buslens'
$link.WorkingDirectory = $root
$link.IconLocation = (Join-Path $root 'buslens\resources\buslens.ico') + ',0'
$link.Description = 'BusLens - CAN bus monitor'
$link.Save()

Write-Host ""
Write-Host "Done. Start BusLens with the BusLens shortcut: $shortcut" -ForegroundColor Green
