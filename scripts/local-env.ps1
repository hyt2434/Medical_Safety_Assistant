# Dot-source this file from development scripts. All generated files stay under
# the allowed trees. The root project does not need an editable installation.
function Initialize-SourceEnvironment {
    param([string]$Python)
    $root=Split-Path $PSScriptRoot -Parent
    $env:PYTHONPATH=Join-Path $root 'src'
    $env:PYTHONDONTWRITEBYTECODE='1'
    if ($Python) { return $Python }
    # scripts/setup.ps1 creates .venv; an environment created by hand is often named venv.
    foreach ($name in '.venv','venv') {
        $interpreter=Join-Path $root "$name/Scripts/python.exe"
        if (Test-Path -LiteralPath $interpreter) { return $interpreter }
    }
    throw 'No .venv or venv found. Run scripts/setup.ps1 first, or pass -Python with an existing interpreter.'
}
