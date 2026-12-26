<#
.SYNOPSIS
Run every unit test with coverage: pytest (tests/unit + tests/backend) and vitest.
.DESCRIPTION
Needs no database, model or running server. Tests that read the research datasets
(data/DDInter, data/reference; not in git) are skipped with their reason when the
data is missing; -ResearchData makes a missing dataset fail instead.

  .\scripts\test-unit.ps1                  # backend + frontend
  .\scripts\test-unit.ps1 -BackendOnly
  .\scripts\test-unit.ps1 -FrontendOnly
  .\scripts\test-unit.ps1 -ResearchData    # on a machine that has the datasets

Results: artifacts/test-results/backend-unit.html (+ .xml), frontend-unit.xml
Coverage: artifacts/coverage/backend/html/index.html (+ coverage.json, coverage.xml), artifacts/coverage/frontend-unit/index.html,
          summary table in artifacts/coverage/summary.md
#>
param([string]$Python, [switch]$BackendOnly, [switch]$FrontendOnly, [switch]$ResearchData)
$ErrorActionPreference = 'Stop'
if ($BackendOnly -and $FrontendOnly) { throw 'Choose either -BackendOnly or -FrontendOnly, not both.' }
. (Join-Path $PSScriptRoot 'local-env.ps1')
$python = Initialize-SourceEnvironment -Python $Python   # .venv or venv
$npm = Get-NodeTool 'npm'
# From here on, failures are checked explicitly: test tools print progress on stderr.
$ErrorActionPreference = 'Continue'
$root = Split-Path $PSScriptRoot -Parent
$results = Join-Path $root 'artifacts/test-results'
New-Item -ItemType Directory -Force $results | Out-Null
if (-not $FrontendOnly) {
    & $python -c "import pytest_cov, pytest_html" 2>$null
    if ($LASTEXITCODE) { throw "Missing test packages. Run: & '$python' -m pip install -r requirements.txt" }
}
if (-not $BackendOnly -and -not (Test-Path (Join-Path $root 'apps/frontend/node_modules/vitest'))) {
    throw "Missing frontend packages. Run: cd apps/frontend; $npm install"
}

$failed = @()
$previous = $env:MSA_REQUIRE_RESEARCH_DATA
Push-Location $root
try {
    if (-not $FrontendOnly) {
        if ($ResearchData) { $env:MSA_REQUIRE_RESEARCH_DATA = '1' } else { Remove-Item Env:MSA_REQUIRE_RESEARCH_DATA -ErrorAction SilentlyContinue }
        Write-Output '== Backend unit tests (pytest + coverage)'
        & $python -X utf8 -m pytest tests/unit tests/backend -q -rfEs `
            --cov --cov-report=html --cov-report=json --cov-report=xml `
            --junitxml artifacts/test-results/backend-unit.xml `
            --html artifacts/test-results/backend-unit.html --self-contained-html
        if ($LASTEXITCODE) { $failed += 'backend unit tests' }
    }
    if (-not $BackendOnly) {
        Write-Output '== Frontend unit tests (vitest + coverage)'
        Push-Location apps/frontend
        try {
            & $npm run test:unit
            if ($LASTEXITCODE) { $failed += 'frontend unit tests' }
        } finally { Pop-Location }
    }
    Write-Output '== Coverage summary'
    & $python -X utf8 scripts/coverage_summary.py
    if ($LASTEXITCODE) { $failed += 'coverage summary' }
} finally {
    $env:MSA_REQUIRE_RESEARCH_DATA = $previous
    Pop-Location
}
if ($failed) { Write-Output ('Failed: ' + ($failed -join ', ') + '. See the output above and artifacts/test-results/.'); exit 1 }
Write-Output 'All unit tests passed.'
