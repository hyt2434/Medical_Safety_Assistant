# PA5 test code

`test-code/` contains the 53 test files that were added for the PA5 testing documents in [docs/pa/pa5](../../docs/pa/pa5/README.md). They test commit `a1f7228`. The paths below `test-code/` are the paths in the project.

| Files in `test-code/` | Content |
|---|---|
| `tests/unit/agents/` | 10 testing agents: rules of each component, generator, runner and report |
| `tests/unit/generated/`, `apps/frontend/src/unit.generated.test.ts` | The 426 generated unit tests |
| `tests/unit/`, `tests/backend/` (other files) | Added server unit tests |
| `apps/frontend/src/unit.*.test.tsx`, `apps/frontend/tests/unit/` | Added web client unit tests and their recorded, synthetic answers |
| `apps/frontend/tests-live/pa5-*.spec.ts`, `playwright.pa5.config.ts` | Live test cases of the workbook; `pa5.cases.txt` is the case list |
| `tests/acceptance/`, `tests/integration/` | API scenarios, model failures, first start and command-line tests |
| `tests/coverage_layers.py` | Statement, method and branch coverage by layer |

## Run

Copy the files over a checkout of `a1f7228`. The commands are in [section 8 of the PA5 README](../../docs/pa/pa5/README.md#8-running-the-tests).

## Why the files are not in the normal test folders

- They need functions that are only in pull request #172 (branch `dragon/chatbot-optimization`), for example `thanks` and `is_confirmation` in the message routing and `historySummary` in the history page.
- `dev` changed after `a1f7228`. A trial on `dev` commit `86eca19` gave 13 failed of 513 server tests and 36 failed of 261 web client tests, and the type check of the web client failed. The tests expect the older screens and functions; these failures are not new defects.
- `dev` has its own testing agents in `tests/agents/`. They accept only unit test files that belong to an agent definition. `tests/unit/module3/test_format_results.py` exists in both sets with different content.

`conftest.py` stops pytest from collecting the files here. To use a test on `dev`, adapt it to the current code, move it to the normal folder and add it to a definition in `tests/agents/definitions/`.
