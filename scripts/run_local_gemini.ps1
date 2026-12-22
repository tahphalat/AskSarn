# Start the loopback-only AskSarn server with public Gemini enabled.
$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Create .venv and install requirements.txt first."
}

$apiKey = $env:GEMINI_API_KEY
$localModel = $env:GEMINI_MODEL
$uploadBeta = $env:ASKSARN_UPLOAD_BETA
$uploadCode = $env:ASKSARN_UPLOAD_CODE
$envFile = Join-Path $projectRoot ".env"
if (Test-Path $envFile -PathType Leaf) {
    foreach ($line in Get-Content -LiteralPath $envFile -Encoding UTF8) {
        if ($line -match '^\s*(GEMINI_API_KEY|GEMINI_MODEL|ASKSARN_UPLOAD_BETA|ASKSARN_UPLOAD_CODE)\s*=\s*(.*?)\s*$') {
            $name = $Matches[1]
            $value = $Matches[2].Trim().Trim('"').Trim("'")
            if ($name -eq "GEMINI_API_KEY" -and -not $apiKey) { $apiKey = $value }
            if ($name -eq "GEMINI_MODEL" -and -not $localModel) { $localModel = $value }
            if ($name -eq "ASKSARN_UPLOAD_BETA" -and -not $uploadBeta) { $uploadBeta = $value }
            if ($name -eq "ASKSARN_UPLOAD_CODE" -and -not $uploadCode) { $uploadCode = $value }
        }
    }
}
if ([string]::IsNullOrWhiteSpace($apiKey)) {
    throw "Set GEMINI_API_KEY in .env or the environment first."
}

$previousKey = $env:GEMINI_API_KEY
$previousModel = $env:GEMINI_MODEL
$previousPublic = $env:ASKSARN_PUBLIC_GEMINI
$previousCloud = $env:ASKSARN_ALLOW_CLOUD
$previousUploadBeta = $env:ASKSARN_UPLOAD_BETA
$previousUploadCode = $env:ASKSARN_UPLOAD_CODE
try {
    $env:GEMINI_API_KEY = $apiKey
    if ($localModel) { $env:GEMINI_MODEL = $localModel }
    $env:ASKSARN_PUBLIC_GEMINI = "1"
    $env:ASKSARN_ALLOW_CLOUD = "1"
    $env:ASKSARN_UPLOAD_BETA = $uploadBeta
    $env:ASKSARN_UPLOAD_CODE = $uploadCode
    Push-Location $projectRoot
    try {
        # Reload Python code when the local checkout changes so metadata stays in sync.
        & $python -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload --no-access-log
    } finally {
        Pop-Location
    }
} finally {
    $env:GEMINI_API_KEY = $previousKey
    $env:GEMINI_MODEL = $previousModel
    $env:ASKSARN_PUBLIC_GEMINI = $previousPublic
    $env:ASKSARN_ALLOW_CLOUD = $previousCloud
    $env:ASKSARN_UPLOAD_BETA = $previousUploadBeta
    $env:ASKSARN_UPLOAD_CODE = $previousUploadCode
}
