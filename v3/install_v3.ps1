# Installs v3: Python 3.12 (winget, if missing), venv with packages, config.ini from existing v1/v2 settings.
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $dir

function Find-Python {
    try { $p = & py -3.12 -c "import sys;print(sys.executable)" 2>$null; if ($LASTEXITCODE -eq 0 -and $p) { return $p.Trim() } } catch {}
    foreach ($c in @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe", "C:\Program Files\Python312\python.exe")) {
        if (Test-Path $c) { return $c }
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    Write-Host "Python 3.12 not found - installing via winget..."
    winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
    $py = Find-Python
}
if (-not $py) { Write-Host "ERROR: Python 3.12 was not installed. Install it from python.org and run this again."; exit 1 }
Write-Host "Python: $py"

if (-not (Test-Path "$dir\.venv\Scripts\python.exe")) {
    & $py -m venv "$dir\.venv"
}
$vpy = "$dir\.venv\Scripts\python.exe"
& $vpy -m pip install --upgrade pip --quiet
& $vpy -m pip install -r "$dir\requirements.txt" --quiet
if ($LASTEXITCODE -ne 0) { Write-Host "ERROR: packages were not installed (see messages above)"; exit 1 }

function Read-Ini($path, $key) {
    if (-not (Test-Path $path)) { return "" }
    foreach ($l in Get-Content $path) { if ($l -match "^\s*$key\s*=\s*(.*)$") { return $Matches[1].Trim() } }
    return ""
}

$cfg = "$dir\config.ini"
if (-not (Test-Path $cfg)) {
    $url = Read-Ini "$root\settings.ini" "DiamondsUrl"; if (-not $url) { $url = "http://localhost:4000" }
    $tok = Read-Ini "$root\settings.ini" "DiamondsToken"
    $tg = Read-Ini "$root\v2\v2_settings.ini" "token"
    $chat = Read-Ini "$root\v2\v2_settings.ini" "chat"
    $ahk = "C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe"
    $lines = @(
        "[app]", "url = $url", "token = $tok", "",
        "[telegram]", "token = $tg", "chat = $chat", "",
        "[watchdog]", "; how often to check clients when nobody uses the PC, minutes (0 = off)", "every_min = 120", "",
        "[paths]", "autohotkey = $ahk", "v1_script = $root\game-launcher.ahk", "clients_map = $root\v2\clients_map.ini"
    )
    [System.IO.File]::WriteAllLines($cfg, $lines, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "config.ini created (app token, Telegram copied from v1/v2 settings)"
}

& $vpy -c "import winocr, mss, pystray, yaml, psutil; print('OK: packages work')"
& $vpy -c "import sys; sys.path.insert(0, r'$dir'); from core import vision; o = vision.Ocr('ru'); print('OCR Windows:', 'OK' if o.available else 'NOT available: ' + o.error)"
Write-Host ""
Write-Host "Done. Next: run switch_to_v3.bat"
