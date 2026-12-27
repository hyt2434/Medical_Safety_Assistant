<#
.SYNOPSIS
Run the system (UI) tests with coverage of both the browser code and the API.
.DESCRIPTION
Playwright starts its own API (port 8014, separate SQLite auth database, no
PostgreSQL needed) and web client (port 5184). For this run:
  - the web client serves istanbul-instrumented code (VITE_COVERAGE=true);
  - the API runs under coverage (scripts/coverage_server.py, E2E_API_COVERAGE=1)
    and stops cleanly at the end so that its data is saved.
Then the scenarios in tests-system run on the real API and PostgreSQL, each run in a new
database (port 8016 and 5186, scripts/system_server.py). They need SYSTEM_TEST_ADMIN_DSN
or the DB_* settings in apps/backend/.env, and are reported as not run without them.
intake-real.spec.ts is skipped unless dedicated test databases are set up.

  .\scripts\test-system.ps1
  .\scripts\test-system.ps1 -Grep "OCR"    # only tests whose title matches

Results: artifacts/test-results/playwright-report/index.html, playwright.xml
Coverage: artifacts/coverage/frontend-system/index.html, artifacts/coverage/backend-system/html/index.html,
          summary table in artifacts/coverage/summary.md
Features: artifacts/coverage/functional.md (scenarios of each feature in tests/system/features.toml)
#>
param([string]$Python, [string]$Grep)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'local-env.ps1')
$python = (Resolve-Path (Initialize-SourceEnvironment -Python $Python)).Path   # .venv or venv
$npm = Get-NodeTool 'npm'
$npx = Get-NodeTool 'npx'
# From here on, failures are checked explicitly: test tools print progress on stderr.
$ErrorActionPreference = 'Continue'
$root = Split-Path $PSScriptRoot -Parent
$frontend = Join-Path $root 'apps/frontend'
& $python -c "import coverage" 2>$null
if ($LASTEXITCODE) { throw "Missing test packages. Run: & '$python' -m pip install -r requirements.txt" }
if (-not (Test-Path (Join-Path $frontend 'node_modules/@playwright/test'))) {
    throw "Missing frontend packages. Run: cd apps/frontend; $npm install"
}

$backendCoverage = Join-Path $root 'artifacts/coverage/backend-system'
$results = Join-Path $root 'artifacts/test-results'
foreach ($old in (Join-Path $frontend '.nyc_output'), (Join-Path $root 'artifacts/coverage/frontend-system'), $backendCoverage) {
    $target = [IO.Path]::GetFullPath($old)
    if (-not $target.StartsWith($root + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Coverage output must stay inside the repository: $target"
    }
    if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force -ErrorAction Stop }
}
New-Item -ItemType Directory -Force $results -ErrorAction Stop | Out-Null
Get-ChildItem -Path $results -Filter 'playwright*.json' | Remove-Item -Force   # an old result must not count

$names = 'VITE_COVERAGE', 'E2E_API_COVERAGE', 'E2E_PYTHON', 'PLAYWRIGHT_HTML_REPORT', 'PLAYWRIGHT_HTML_OPEN', 'PLAYWRIGHT_JUNIT_OUTPUT_FILE', 'PLAYWRIGHT_JSON_OUTPUT_FILE'
$previous = @{}
foreach ($name in $names) { $previous[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
$failed = @()
Push-Location $root
try {
    $env:VITE_COVERAGE = 'true'
    $env:E2E_API_COVERAGE = '1'
    $env:E2E_PYTHON = $python
    $env:PLAYWRIGHT_HTML_REPORT = Join-Path $results 'playwright-report'
    $env:PLAYWRIGHT_HTML_OPEN = 'never'
    $env:PLAYWRIGHT_JUNIT_OUTPUT_FILE = Join-Path $results 'playwright.xml'
    $env:PLAYWRIGHT_JSON_OUTPUT_FILE = Join-Path $results 'playwright.json'
    Push-Location $frontend
    try {
        Write-Output '== System tests (Playwright, API and browser coverage)'
        $arguments = @('playwright', 'test', '--reporter=list,html,junit,json')
        if ($Grep) { $arguments += @('--grep', $Grep) }
        & $npx @arguments
        if ($LASTEXITCODE) { $failed += 'system tests' }

        Write-Output '== System tests on PostgreSQL'
        & $python -X utf8 (Join-Path $root 'scripts/system_server.py') --check
        if ($LASTEXITCODE) {
            $failed += 'system tests on PostgreSQL (not run: no database server, see above)'
        } else {
            $env:PLAYWRIGHT_HTML_REPORT = Join-Path $results 'playwright-postgres-report'
            $env:PLAYWRIGHT_JUNIT_OUTPUT_FILE = Join-Path $results 'playwright-postgres.xml'
            $env:PLAYWRIGHT_JSON_OUTPUT_FILE = Join-Path $results 'playwright-postgres.json'
            & $npx @arguments '-c' 'playwright.system.config.ts'
            if ($LASTEXITCODE) { $failed += 'system tests on PostgreSQL' }
        }
        Write-Output '== Browser coverage report'
        & $npm run coverage:system:report
        if ($LASTEXITCODE) { $failed += 'browser coverage report' }
    } finally { Pop-Location }

    Write-Output '== API coverage report'
    if (-not (Test-Path -LiteralPath (Join-Path $backendCoverage 'stop.saved'))) {
        $failed += 'API coverage shutdown acknowledgement missing'
    }
    $data = Join-Path $backendCoverage '.coverage'
    & $python -m coverage combine --data-file=$data $backendCoverage
    if ($LASTEXITCODE) {
        $failed += 'API coverage (no data saved; see the warning from the global teardown)'
    } else {
        & $python -m coverage json -q --data-file=$data -o (Join-Path $backendCoverage 'coverage.json')
        if ($LASTEXITCODE) { $failed += 'API coverage JSON' }
        & $python -m coverage html -q --data-file=$data -d (Join-Path $backendCoverage 'html')
        if ($LASTEXITCODE) { $failed += 'API coverage HTML' }
    }
    Write-Output '== Coverage summary'
    Push-Location $root
    try {
        & $python -X utf8 scripts/coverage_summary.py
        if ($LASTEXITCODE) { $failed += 'coverage summary' }
        if (-not $Grep) {
            Write-Output '== Functional coverage'
            & $python -X utf8 scripts/functional_coverage.py
            if ($LASTEXITCODE) { $failed += 'functional coverage' }
        }
    } finally { Pop-Location }
} finally {
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name, $previous[$name], 'Process') }
    Pop-Location
}
if ($failed) { Write-Output ('Failed: ' + ($failed -join ', ') + '. See the output above and artifacts/test-results/.'); exit 1 }
Write-Output 'All system tests passed.'
