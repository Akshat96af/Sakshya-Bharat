<#
Sakshya-Trail: run every check, then open the app (offline, on this computer only).

HOW TO RUN (open PowerShell in the project folder, then type):
    powershell -ExecutionPolicy Bypass -File .\run_demo.ps1
Options:
    -Case C01   the case the smoke test runs on (default C01)
    -NoApp      run the checks only, do not start the app
    -Fresh      before the app opens, move the old case runs aside (to local\runs-before-<time>), so every
                decision on screen is made in the app by the officer; the OCR cache is kept (feedback A5)

What it does:
  1. uses the .venv made by setup.ps1
  2. runs all tests (pytest -q), the screenshot OCR smoke test (a warning only: the app falls back to
     Tesseract) and, once it exists, the smoke test on the case
  3. if everything passes, starts the officer app at http://localhost:8503 (only this computer can open it;
     the browser opens by itself)
  4. if something fails, saves the details in local\last_error.txt and stops
#>
param([string]$Case = 'C01', [switch]$NoApp, [switch]$Fresh)

$ErrorActionPreference = 'Continue'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$VenvPy = Join-Path $Root '.venv\Scripts\python.exe'
$CodeDir = Join-Path $Root 'code'
$ErrorFile = Join-Path $Root 'local\last_error.txt'

function Save-Error([string]$Step, [string]$Details) {
    New-Item -ItemType Directory -Force -Path (Join-Path $Root 'local') | Out-Null
    $commit = (& git -C $Root rev-parse --short HEAD 2>$null)
    $lines = @(
        'Sakshya-Trail run_demo.ps1: a step failed',
        "When:    $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))",
        "Step:    $Step",
        "Commit:  $commit",
        "Folder:  $Root",
        '',
        $Details
    )
    Set-Content -Path $ErrorFile -Value $lines -Encoding UTF8
    Write-Host ''
    Write-Host "FAILED at: $Step" -ForegroundColor Yellow
    Write-Host "Details saved in local\last_error.txt" -ForegroundColor Yellow
}

if (-not (Test-Path $VenvPy)) {
    Save-Error 'find .venv' 'No .venv folder. Run setup first: powershell -ExecutionPolicy Bypass -File .\setup.ps1'
    exit 1
}
$activate = Join-Path $Root '.venv\Scripts\Activate.ps1'
if (Test-Path $activate) { . $activate }
$env:PYTHONPATH = $CodeDir
$env:PYTHONUTF8 = '1'

# ---------------------------------------------------------------- 1. tests
Write-Host '== Running all tests (pytest -q) ...' -ForegroundColor Cyan
Push-Location $CodeDir
$testOut = & $VenvPy -m pytest -q -p no:cacheprovider 2>&1 | ForEach-Object { "$_" }
$testCode = $LASTEXITCODE
Pop-Location
$testOut | ForEach-Object { Write-Host $_ }
if ($testCode -ne 0) {
    Save-Error 'tests (pytest -q)' ("pytest exit code $testCode`r`n`r`n" + ($testOut -join "`r`n"))
    exit 1
}

# ---------------------------------------------------------------- 1b. screenshot OCR smoke test
# Reads one sample screenshot as the app does: PaddleOCR in the OCR worker process with the network blocked
# (it fails if the engine even tries to go online). A failure does not stop the demo: the app then reads
# screenshots with Tesseract, or asks the officer to type the payment. It is shown in yellow so it is fixed first.
Write-Host '== Screenshot OCR smoke test (PaddleOCR, offline) ...' -ForegroundColor Cyan
Push-Location $CodeDir
$ocrOut = & $VenvPy -m sakshya_trail.claims --selftest 2>&1 | ForEach-Object { "$_" }
$ocrCode = $LASTEXITCODE
Pop-Location
$ocrLine = $ocrOut | Where-Object { $_ -match '^(PASS|FAIL) ' } | Select-Object -Last 1
if ($ocrCode -eq 0) {
    Write-Host "   $ocrLine" -ForegroundColor Green
} else {
    if (-not $ocrLine) { $ocrLine = ($ocrOut | Select-Object -Last 3) -join ' ' }
    Write-Host "   OCR WARNING: $ocrLine" -ForegroundColor Yellow
    Write-Host '   Screenshots will be read by Tesseract, or typed by hand. Run setup.ps1 to fix PaddleOCR.' -ForegroundColor Yellow
}

# ---------------------------------------------------------------- 2. smoke test (once it exists)
$smoke = (Test-Path (Join-Path $CodeDir 'sakshya_trail\smoke.py')) -or (Test-Path (Join-Path $CodeDir 'sakshya_trail\smoke\__init__.py'))
if ($smoke) {
    Write-Host "== Smoke test on case $Case (offline) ..." -ForegroundColor Cyan
    Push-Location $CodeDir
    $smokeOut = & $VenvPy -m sakshya_trail.smoke $Case 2>&1 | ForEach-Object { "$_" }
    $smokeCode = $LASTEXITCODE
    Pop-Location
    $smokeOut | ForEach-Object { Write-Host $_ }
    if ($smokeCode -ne 0) {
        Save-Error "smoke test on $Case" ("smoke exit code $smokeCode`r`n`r`n" + ($smokeOut -join "`r`n"))
        exit 1
    }
} else {
    Write-Host '== Smoke test: not built yet (code\sakshya_trail\smoke); skipped.' -ForegroundColor Cyan
}

if (Test-Path $ErrorFile) { Remove-Item $ErrorFile -ErrorAction SilentlyContinue }
Write-Host 'All checks passed.' -ForegroundColor Green
if ($NoApp) { exit 0 }

# ---------------------------------------------------------------- 3. the app
if ($Fresh) {
    # the tests and the smoke test may have written decisions into code\data\runs: move each case's run aside
    $runs = Join-Path $CodeDir 'data\runs'
    $old = Join-Path $Root ('local\runs-before-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
    if (Test-Path $runs) {
        # each case is a folder (its copies) and <case>.sqlite (its readings and decisions): move both
        Get-ChildItem $runs | Where-Object { $_.Name -ne 'ocr_cache' -and ($_.PSIsContainer -or $_.Name -like '*.sqlite*') } | ForEach-Object {
            New-Item -ItemType Directory -Force -Path $old | Out-Null
            Move-Item -LiteralPath $_.FullName -Destination $old
        }
        if (Test-Path $old) { Write-Host "== Old case runs moved to $old; the cases start fresh." -ForegroundColor Cyan }
    }
}
$app = Join-Path $CodeDir 'app\main.py'
if (-not (Test-Path $app)) {
    Write-Host 'The officer app is missing (code\app\main.py); nothing to open.' -ForegroundColor Cyan
    exit 0
}
Write-Host '== Starting the officer app at http://localhost:8503 (close this window to stop it) ...' -ForegroundColor Cyan
Push-Location $CodeDir      # Streamlit reads code\.streamlit\config.toml (theme, port) from the folder it starts in
& $VenvPy -m streamlit run $app --server.address 127.0.0.1 --server.port 8503 --browser.serverAddress localhost --browser.gatherUsageStats false --server.showEmailPrompt false
$appCode = $LASTEXITCODE
Pop-Location
if ($appCode -ne 0) {
    Save-Error 'start the app (streamlit)' "streamlit exit code $appCode"
    exit 1
}
exit 0
