# Dot-source this file from development scripts. All generated files stay under
# the allowed trees. The root project does not need an editable installation.
function Initialize-SourceEnvironment {
    param([string]$Python)
    $root=Split-Path $PSScriptRoot -Parent
    $env:PYTHONPATH=Join-Path $root 'src'
    $env:PYTHONDONTWRITEBYTECODE='1'
    if ($Python) { return $Python }
    # scripts/setup.ps1 creates .venv; an environment created by hand is often named venv.
    # Windows puts the interpreter in Scripts/, Linux and macOS (and the CI runner) in bin/.
    foreach ($name in '.venv','venv') {
        foreach ($interpreter in (Join-Path $root "$name/Scripts/python.exe"), (Join-Path $root "$name/bin/python")) {
            if (Test-Path -LiteralPath $interpreter) { return $interpreter }
        }
    }
    throw 'No .venv or venv found. Run scripts/setup.ps1 first, or pass -Python with an existing interpreter.'
}

# npm and npx: on Windows call the .cmd launchers, because Windows PowerShell may refuse to
# run the .ps1 ones; elsewhere (Linux CI runner, macOS) the plain names.
function Get-NodeTool {
    param([string]$Name)
    if ($env:OS -eq 'Windows_NT') { return "$Name.cmd" }
    return $Name
}
