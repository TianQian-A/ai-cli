$ErrorActionPreference = 'Stop'

$base = if ($env:AI_CLI_BASE_URL) { $env:AI_CLI_BASE_URL } else { 'https://github.com/TianQian-A/ai-cli/releases/latest/download' }
$cacheDir = Join-Path $HOME '.cache/ai'
New-Item -ItemType Directory -Force -Path $cacheDir | Out-Null
$tmp = Join-Path $cacheDir ("install-" + [guid]::NewGuid().ToString('N') + ".py")

try {
    Invoke-WebRequest -Uri "$base/ai_cli.py" -OutFile $tmp -UseBasicParsing

    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'
        if ($LASTEXITCODE -ne 0) { throw 'install-ai-cli: 需要 Python 3.11+' }
        & py -3 $tmp install
    } else {
        $python = Get-Command python -ErrorAction SilentlyContinue
        if (-not $python) { throw 'install-ai-cli: 需要 Python 3.11+' }
        & $python.Source -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'
        if ($LASTEXITCODE -ne 0) { throw 'install-ai-cli: 需要 Python 3.11+' }
        & $python.Source $tmp install
    }
} finally {
    Remove-Item -Force -ErrorAction SilentlyContinue $tmp
}
