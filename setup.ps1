<#
Sakshya-Trail: one-time setup for a fresh copy of the project (Windows 10/11).

HOW TO RUN (open PowerShell in the project folder, then type):
    powershell -ExecutionPolicy Bypass -File .\setup.ps1
Options:
    -WithExtras   also install the Word/PDF paper libraries (requirements-extras.txt)
    -SkipModel    do not download the local AI model

What it does, step by step (each step explains itself as it runs):
  1. checks Python 3.12            6. gets the screenshot OCR models (PaddleOCR), tests them offline
  2. makes the .venv folder        7. checks Graphviz
  3. installs the Python packages  8. checks Ollama, sets where models are kept, gets qwen2.5:3b
  4. turns on the team git hook    9. runs the contract self-checks
  5. checks Tesseract OCR with Hindi (the fallback when PaddleOCR cannot run)
It ends with a PASS/FAIL table. It is safe to run again at any time, and after the first
successful run it works with the internet off. It never installs a program by itself: for
anything missing it prints the winget command for you to run.
#>
param([switch]$WithExtras, [switch]$SkipModel)

$ErrorActionPreference = 'Continue'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$VenvPy = Join-Path $Root '.venv\Scripts\python.exe'
$Results = New-Object System.Collections.ArrayList

function Add-Result([string]$Step, [bool]$Ok, [string]$Note) {
    $word = 'FAIL'
    if ($Ok) { $word = 'PASS' }
    [void]$Results.Add([pscustomobject]@{ Step = $Step; Result = $word; Note = $Note })
    if ($Ok) { Write-Host "   -> PASS  $Note" -ForegroundColor Green }
    else { Write-Host "   -> FAIL  $Note" -ForegroundColor Yellow }
}
function Show-Step([string]$Title) { Write-Host ''; Write-Host "== $Title" -ForegroundColor Cyan }
function Show-Info([string]$Text) { Write-Host "   $Text" }

# Finds a program on PATH or in its usual install folders; returns the full path or $null.
function Find-Tool([string]$Name, [string[]]$Places) {
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    foreach ($p in $Places) { if ($p -and (Test-Path $p)) { return $p } }
    return $null
}

# Runs a program, shows its output, and returns only its exit code.
function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments | Out-Host
    return $LASTEXITCODE
}

Write-Host 'Sakshya-Trail setup. Folder:' $Root
$PythonOk = $false

# ---------------------------------------------------------------- 1. Python 3.12
Show-Step 'Step 1 of 9: Python 3.12'
Show-Info 'The tool is written in Python. Everyone on the team uses the same version, 3.12.'
$Py312 = $null
# (no double quotes inside python -c: Windows PowerShell 5.1 would drop them)
$probe = 'import sys; print(sys.version_info[0], sys.version_info[1], sys.executable)'
function Get-Py312([string]$Exe, [string[]]$Pre) {
    $out = & $Exe @Pre -c $probe 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }
    $line = "$($out | Select-Object -Last 1)".Trim()
    if ($line -like '3 12 *') { return $line.Substring(5) }
    return $null
}
# The newer Python install manager can download a missing version when asked for it; switch that off
# while we only look (this window only, put back afterwards).
$oldAutoInstall = $env:PYTHON_MANAGER_AUTOMATIC_INSTALL
$env:PYTHON_MANAGER_AUTOMATIC_INSTALL = 'false'
if (Get-Command py -ErrorAction SilentlyContinue) { $Py312 = Get-Py312 'py' @('-3.12') }
if (-not $Py312 -and (Get-Command python -ErrorAction SilentlyContinue)) { $Py312 = Get-Py312 'python' @() }
$env:PYTHON_MANAGER_AUTOMATIC_INSTALL = $oldAutoInstall
if ($Py312) {
    $PythonOk = $true
    Add-Result 'Python 3.12' $true $Py312
} else {
    Add-Result 'Python 3.12' $false 'Not found. Install it, then run setup again: winget install -e --id Python.Python.3.12'
}

# ---------------------------------------------------------------- 2. .venv
Show-Step 'Step 2 of 9: the .venv folder'
Show-Info 'A private folder for this project''s Python packages, so nothing else on the PC changes.'
$VenvOk = $false
if (-not $PythonOk) {
    Add-Result '.venv folder' $false 'Skipped: needs Python 3.12 (step 1).'
} elseif (Test-Path $VenvPy) {
    $v = "$(& $VenvPy -c 'import sys; print(sys.version_info[0], sys.version_info[1])' 2>$null)".Trim()
    if ($v -eq '3 12') {
        $VenvOk = $true
        Add-Result '.venv folder' $true 'Already there (Python 3.12); kept.'
    } else {
        Add-Result '.venv folder' $false "It was made with Python $v. Delete the .venv folder and run setup again."
    }
} else {
    Show-Info 'Making .venv ...'
    $code = Invoke-Native $Py312 @('-m', 'venv', (Join-Path $Root '.venv'))
    if ($code -eq 0 -and (Test-Path $VenvPy)) {
        $VenvOk = $true
        Add-Result '.venv folder' $true 'Made.'
    } else {
        Add-Result '.venv folder' $false "python -m venv failed (exit $code)."
    }
}

# ---------------------------------------------------------------- 3. packages
Show-Step 'Step 3 of 9: Python packages'
Show-Info 'Installs the exact versions in requirements.txt (and constraints.txt for their own needs).'
$PackagesOk = $false
if (-not $VenvOk) {
    Add-Result 'Python packages' $false 'Skipped: needs the .venv folder (step 2).'
} else {
    $reqFiles = @('requirements.txt')
    if ($WithExtras) { $reqFiles += 'requirements-extras.txt' }
    $hashFiles = @($reqFiles) + @('constraints.txt')
    $want = ((Get-FileHash -Algorithm SHA256 -Path $hashFiles | ForEach-Object { $_.Hash }) -join ',')
    $stamp = Join-Path $Root '.venv\sakshya_requirements.sha256'
    $have = ''
    if (Test-Path $stamp) { $have = (Get-Content $stamp -Raw).Trim() }
    $imports = 'import pydantic, streamlit, pdfplumber, openpyxl, PIL, pytesseract, graphviz, networkx, requests, pytest'
    if ($WithExtras) { $imports += ', docx, reportlab' }
    & $VenvPy -c $imports 2>$null
    $importsOk = ($LASTEXITCODE -eq 0)
    # compare every pinned version with what is installed (a package changed by hand is caught here)
    $pinCheck = Join-Path $Root '.venv\sakshya_check_pins.py'
    Set-Content -Path $pinCheck -Encoding Ascii -Value @(
        'import re, sys',
        'from importlib.metadata import version, PackageNotFoundError',
        'bad = []',
        'for name in sys.argv[1:]:',
        '    for line in open(name, encoding=''utf-8''):',
        '        m = re.match(r''^([A-Za-z0-9_.-]+)==([^\s#;]+)'', line)',
        '        if m:',
        '            try:',
        '                have = version(m[1])',
        '            except PackageNotFoundError:',
        '                have = None',
        '            if have != m[2]:',
        '                bad.append(f''{m[1]} {have} (pinned {m[2]})'')',
        'print(''; ''.join(bad))',
        'sys.exit(1 if bad else 0)')
    $pinOut = & $VenvPy $pinCheck @($reqFiles | ForEach-Object { Join-Path $Root $_ }) 2>&1
    $pinsOk = ($LASTEXITCODE -eq 0)
    if (-not $pinsOk -and $importsOk) { Show-Info "Installed versions differ from the pins: $pinOut" }
    if ($have -eq $want -and $importsOk -and $pinsOk) {
        $PackagesOk = $true
        Add-Result 'Python packages' $true 'Already installed at the pinned versions (checked); nothing downloaded.'
    } else {
        Show-Info 'Installing (needs the internet the first time; a few minutes) ...'
        $pipArgs = @('-m', 'pip', 'install', '--disable-pip-version-check')
        foreach ($f in $reqFiles) { $pipArgs += @('-r', (Join-Path $Root $f)) }
        $pipArgs += @('-c', (Join-Path $Root 'constraints.txt'))
        $code = Invoke-Native $VenvPy $pipArgs
        if ($code -eq 0) {
            & $VenvPy -m pip check --disable-pip-version-check
            if ($LASTEXITCODE -eq 0) {
                Set-Content -Path $stamp -Value $want -Encoding Ascii
                $PackagesOk = $true
                Add-Result 'Python packages' $true 'Installed and checked (pip check).'
            } else {
                Add-Result 'Python packages' $false 'Installed, but pip check found a conflict (see above).'
            }
        } else {
            Add-Result 'Python packages' $false 'pip install failed. Is the internet on? (Needed only the first time.)'
        }
    }
}

# ---------------------------------------------------------------- 4. git hook
Show-Step 'Step 4 of 9: team git hook'
Show-Info 'Turns on the shared commit check in .githooks (it keeps commit messages to the team rules).'
if (Get-Command git -ErrorAction SilentlyContinue) {
    $oldHp = (& git -C $Root config core.hooksPath)
    if ($oldHp -and $oldHp -ne '.githooks') {
        Show-Info "core.hooksPath was '$oldHp'; this project needs .githooks (team commit rules), so it is changed for this project only."
    }
    & git -C $Root config core.hooksPath .githooks
    $hp = (& git -C $Root config core.hooksPath)
    if ($hp -eq '.githooks') { Add-Result 'git hook' $true 'core.hooksPath = .githooks' }
    else { Add-Result 'git hook' $false "core.hooksPath is '$hp'" }
} else {
    Add-Result 'git hook' $false 'git not found: winget install -e --id Git.Git'
}

# ---------------------------------------------------------------- 5. Tesseract
Show-Step 'Step 5 of 9: Tesseract OCR with Hindi'
Show-Info 'Reads scanned pages, and screenshots when PaddleOCR (step 6) cannot run. English and Hindi. Works offline.'
$tess = Find-Tool 'tesseract' @("$env:ProgramFiles\Tesseract-OCR\tesseract.exe",
                                "${env:ProgramFiles(x86)}\Tesseract-OCR\tesseract.exe",
                                "$env:LOCALAPPDATA\Programs\Tesseract-OCR\tesseract.exe")
if ($tess) {
    $langs = (& $tess --list-langs 2>&1) | ForEach-Object { "$_".Trim() }
    if (($langs -contains 'hin') -and ($langs -contains 'eng')) {
        Add-Result 'Tesseract + Hindi' $true $tess
    } else {
        Add-Result 'Tesseract + Hindi' $false ("Tesseract found ($tess) but the Hindi data is missing. Re-run its installer and tick " +
            "'Hindi' under Additional language data, or copy hin.traineddata (github.com/tesseract-ocr/tessdata) into its tessdata folder.")
    }
} else {
    Add-Result 'Tesseract + Hindi' $false ("Not found. Install: winget install -e --id UB-Mannheim.TesseractOCR " +
        "(in its installer tick 'Hindi' under Additional language data).")
}

# ---------------------------------------------------------------- 6. screenshot OCR (PaddleOCR)
Show-Step 'Step 6 of 9: screenshot OCR (PaddleOCR models)'
Show-Info 'Reads payment screenshots on this PC. Two small models (about 21 MB) go into models\ocr once;'
Show-Info 'after that OCR never goes online. If PaddleOCR cannot run, the app uses Tesseract (step 5).'
if (-not $PackagesOk) {
    Add-Result 'OCR models' $false 'Skipped: needs the Python packages (step 3).'
    Add-Result 'OCR self-test' $false 'Skipped: needs the Python packages (step 3).'
} else {
    $env:PYTHONUTF8 = '1'
    $ocrModels = Join-Path $Root 'models\ocr\official_models'
    $haveModels = (Test-Path (Join-Path $ocrModels 'PP-OCRv5_mobile_det\inference.yml')) -and
                  (Test-Path (Join-Path $ocrModels 'PP-OCRv5_mobile_rec\inference.yml'))
    if ($haveModels) {
        Add-Result 'OCR models' $true 'Already in models\ocr; nothing downloaded.'
    } else {
        Show-Info 'Downloading PP-OCRv5_mobile_det and PP-OCRv5_mobile_rec (needs the internet once) ...'
        Push-Location (Join-Path $Root 'code')
        $code = Invoke-Native $VenvPy @('-m', 'sakshya_trail.ocr', '--download')
        Pop-Location
        if ($code -eq 0) { Add-Result 'OCR models' $true 'Downloaded into models\ocr.' }
        else { Add-Result 'OCR models' $false "Download failed (exit $code). Is the internet on? (Needed only the first time.)" }
    }
    Show-Info 'Self-test: reading one sample screenshot the way the app does: in the OCR worker process, with'
    Show-Info 'the network blocked (it fails if the engine even tries to go online); about 10 s ...'
    Push-Location (Join-Path $Root 'code')
    $out = & $VenvPy -m sakshya_trail.claims --selftest 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    Pop-Location
    $line = $out | Where-Object { $_ -match '^(PASS|FAIL) ' } | Select-Object -Last 1
    if (-not $line) { $line = ($out | Select-Object -Last 3) -join ' ' }
    Add-Result 'OCR self-test' ($code -eq 0) "$line"
}

# ---------------------------------------------------------------- 7. Graphviz
Show-Step 'Step 7 of 9: Graphviz'
Show-Info 'Draws the money trail as a picture file for exports. (The on-screen graph draws in the browser without it.)'
$dot = Find-Tool 'dot' @("$env:ProgramFiles\Graphviz\bin\dot.exe", "${env:ProgramFiles(x86)}\Graphviz\bin\dot.exe")
if ($dot) {
    $ver = (& $dot -V 2>&1 | Select-Object -First 1)
    if ($LASTEXITCODE -eq 0) { Add-Result 'Graphviz' $true "$ver" }
    else { Add-Result 'Graphviz' $false "dot was found ($dot) but did not run (exit $LASTEXITCODE). Reinstall: winget install -e --id Graphviz.Graphviz" }
} else {
    Add-Result 'Graphviz' $false 'Not found (needed only for picture exports). Install: winget install -e --id Graphviz.Graphviz'
}

# ---------------------------------------------------------------- 8. Ollama + model
Show-Step 'Step 8 of 9: Ollama (local AI) and the qwen2.5:3b model'
Show-Info 'Reads complaint text on this PC with no internet. Models are large, so they go on the E: drive when there is one.'
$ModelsDir = $null
$JustSet = $false
$current = [Environment]::GetEnvironmentVariable('OLLAMA_MODELS', 'User')
$defaultStore = Join-Path $env:USERPROFILE '.ollama\models'
$hasDefaultModels = (Test-Path (Join-Path $defaultStore 'manifests')) -and
    (@(Get-ChildItem (Join-Path $defaultStore 'manifests') -Recurse -File -ErrorAction SilentlyContinue).Count -gt 0)
$eDrive = New-Object System.IO.DriveInfo('E')
if ($current) {
    $ModelsDir = $current
    Show-Info "OLLAMA_MODELS = $current (already set; left as it is)."
    Add-Result 'OLLAMA_MODELS' $true $current
} elseif ($hasDefaultModels) {
    Show-Info "Ollama already keeps models in $defaultStore; left there so they stay visible (nothing moved)."
    Show-Info 'To use E: later: quit Ollama, move that folder to E:\ollama\models, set OLLAMA_MODELS, start Ollama.'
    Add-Result 'OLLAMA_MODELS' $true "Not set: existing models in $defaultStore are kept where they are."
} elseif ($eDrive.IsReady -and $eDrive.DriveType -eq [System.IO.DriveType]::Fixed) {
    $ModelsDir = 'E:\ollama\models'
    New-Item -ItemType Directory -Force -Path $ModelsDir | Out-Null
    [Environment]::SetEnvironmentVariable('OLLAMA_MODELS', $ModelsDir, 'User')
    $JustSet = $true
    Show-Info "Set OLLAMA_MODELS = $ModelsDir (for your user). If Ollama is already running, quit it from the tray icon so it uses this folder."
    Add-Result 'OLLAMA_MODELS' $true $ModelsDir
} else {
    Add-Result 'OLLAMA_MODELS' $true 'No fixed E: drive; Ollama keeps models in its default folder.'
}
if ($ModelsDir) { $env:OLLAMA_MODELS = $ModelsDir }

$ollama = Find-Tool 'ollama' @("$env:LOCALAPPDATA\Programs\Ollama\ollama.exe", "$env:ProgramFiles\Ollama\ollama.exe")
if (-not $ollama) {
    Add-Result 'Ollama' $false 'Not found. Install: winget install -e --id Ollama.Ollama   (then run setup again for the model)'
} else {
    Add-Result 'Ollama' $true $ollama
    if ($SkipModel) {
        Add-Result 'Model qwen2.5:3b' $true 'Skipped (-SkipModel).'
    } else {
        $api = 'http://127.0.0.1:11434/api/tags'
        $tags = $null
        try { $tags = Invoke-RestMethod -Uri $api -TimeoutSec 3 } catch { $tags = $null }
        $serverWasRunning = [bool]$tags
        if (-not $tags) {
            Show-Info 'Starting the Ollama server in the background ...'
            Start-Process -FilePath $ollama -ArgumentList 'serve' -WindowStyle Hidden
            for ($i = 0; $i -lt 20 -and -not $tags; $i++) {
                Start-Sleep -Seconds 1
                try { $tags = Invoke-RestMethod -Uri $api -TimeoutSec 3 } catch { $tags = $null }
            }
        }
        if (-not $tags) {
            Add-Result 'Model qwen2.5:3b' $false 'The Ollama server did not answer on localhost:11434. Start Ollama, then run setup again.'
        } elseif ($JustSet -and $serverWasRunning) {
            # that server still uses the old folder: a pull now would store 1.9 GB in the wrong place
            Add-Result 'Model qwen2.5:3b' $false ('Ollama was already running before OLLAMA_MODELS was set, so it still uses the old folder. ' +
                'Quit Ollama from the tray icon, then run setup again (nothing was downloaded).')
        } else {
            $names = @($tags.models | ForEach-Object { $_.name })
            if ($names -contains 'qwen2.5:3b') {
                $note = 'Already downloaded; nothing downloaded.'
            } else {
                Show-Info 'Downloading qwen2.5:3b (about 1.9 GB, needs the internet once) ...'
                $code = Invoke-Native $ollama @('pull', 'qwen2.5:3b')
                $note = "ollama pull exit $code"
            }
            $tags = $null
            try { $tags = Invoke-RestMethod -Uri $api -TimeoutSec 5 } catch { $tags = $null }
            $names = @()
            if ($tags) { $names = @($tags.models | ForEach-Object { $_.name }) }
            if ($names -contains 'qwen2.5:3b') {
                $manifest = $null
                if ($ModelsDir) { $manifest = Join-Path $ModelsDir 'manifests\registry.ollama.ai\library\qwen2.5\3b' }
                if ($manifest -and -not (Test-Path $manifest)) {
                    Add-Result 'Model qwen2.5:3b' $false ("Available, but not stored in $ModelsDir (Ollama was started before " +
                        'OLLAMA_MODELS was set). Quit Ollama from the tray, run setup again.')
                } else {
                    Add-Result 'Model qwen2.5:3b' $true $note
                }
            } else {
                Add-Result 'Model qwen2.5:3b' $false "Not available after the pull ($note). Is the internet on?"
            }
        }
    }
}

# ---------------------------------------------------------------- 9. self-checks
Show-Step 'Step 9 of 9: contract self-checks'
Show-Info 'Checks that the shared data shapes work on this PC (amounts in paise, Indian time, SOP split example).'
if ($PackagesOk) {
    Push-Location (Join-Path $Root 'code')
    $code = Invoke-Native $VenvPy @('-m', 'sakshya_trail.contracts')
    Pop-Location
    Add-Result 'Contract self-checks' ($code -eq 0) "python -m sakshya_trail.contracts (exit $code)"
} else {
    Add-Result 'Contract self-checks' $false 'Skipped: needs the Python packages (step 3).'
}

# ---------------------------------------------------------------- summary
Write-Host ''
Write-Host '================ RESULT ================' -ForegroundColor Cyan
$Results | Format-Table -AutoSize -Wrap Step, Result, Note | Out-String -Width 200 | Write-Host
$failed = @($Results | Where-Object { $_.Result -eq 'FAIL' })
if ($failed.Count -eq 0) {
    Write-Host 'All PASS. Next: powershell -ExecutionPolicy Bypass -File .\run_demo.ps1' -ForegroundColor Green
    exit 0
}
Write-Host "$($failed.Count) step(s) FAIL. Fix them as the Note column says, then run setup again (safe to repeat)." -ForegroundColor Yellow
exit 1
