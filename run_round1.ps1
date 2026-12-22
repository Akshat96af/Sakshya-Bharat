<#
Sakshya-Trail, Round 1 demo: open the officer app on this computer only (http://localhost:8503), offline.

    powershell -ExecutionPolicy Bypass -File .\run_round1.ps1          start the app
    powershell -ExecutionPolicy Bypass -File .\run_round1.ps1 -Fresh   first move earlier case runs aside
                                                                       (to local\runs-before-<time>), so every
                                                                       decision is made again on screen

Round 1 sets SAKSHYA_ROUND1=1: screenshots and chat pictures are kept with their sha256 but not read
(their OCR returns in Round 2). Everything else is the full engine. Needs the .venv made by setup.ps1.
#>
param([switch]$Fresh)

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Py = Join-Path $Root '.venv\Scripts\python.exe'
$Code = Join-Path $Root 'code'
if (-not (Test-Path $Py)) {
    Write-Host 'No .venv here. Run first: powershell -ExecutionPolicy Bypass -File .\setup.ps1' -ForegroundColor Yellow
    exit 1
}
if ($Fresh) {
    $runs = Join-Path $Code 'data\runs'
    if (Test-Path $runs) {
        $dest = Join-Path $Root ("local\runs-before-" + (Get-Date).ToString('yyyyMMdd-HHmmss'))
        New-Item -ItemType Directory -Force -Path (Split-Path $dest) | Out-Null
        Move-Item $runs $dest
        Write-Host "Earlier case runs moved to $dest"
    }
}
$env:SAKSHYA_ROUND1 = '1'
$env:PYTHONPATH = $Code
$env:PYTHONUTF8 = '1'
Set-Location $Code
Write-Host 'Sakshya-Trail Round 1: http://localhost:8503  (Ctrl+C to stop)' -ForegroundColor Cyan
# headless: no first-run e-mail prompt in a new environment (it waits for Enter); the browser is opened here instead
Start-Job { Start-Sleep 6; Start-Process 'http://localhost:8503' } | Out-Null
& $Py -m streamlit run app/main.py --server.address 127.0.0.1 --server.port 8503 --server.headless true
