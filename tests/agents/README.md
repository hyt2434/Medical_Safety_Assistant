# Testing agents

One testing agent looks after the unit tests of one component. It has three steps: **generate** missing tests with an AI coding agent, **run** the tests of the component, and **report** the test cases and the coverage. PA5 (c.1) asks for this.

```text
definitions/<name>.toml   the component: source files, test files, what to test
prompt.md                 the instructions every agent gives to the coding agent
run.py                    generates, runs and reports
```

## Run

`scripts\test-unit.ps1` runs every agent. No database, AI model or network is needed. One agent, from the repository folder:

```powershell
venv\Scripts\python.exe tests\agents\run.py --list
venv\Scripts\python.exe tests\agents\run.py --agent hcp
```

The exit code is 1 when a test fails and 2 when the definitions do not match the repository. Every source file and every unit test file must belong to exactly one agent, so a new file has to be added to a definition.

| Report in `artifacts/agents/` | Content |
|---|---|
| `index.html`, `summary.json`, `summary.md` | The last result of every agent, with its commit and time |
| `<name>/index.html`, `<name>/report.json` | Each test case (name, script, result) and the coverage of each file |
| `<name>/coverage/index.html` | Which lines ran |
| `<name>/output.log` | The output of pytest or Vitest |

Coverage counts only the files of the component and is given twice: from the agent's own tests, and from all unit tests together. The second one needs a run of all backend agents. Below 80% of statements the report repeats the reason from the definition, or says that none is recorded. Low coverage does not fail the run.

## Generate

```powershell
venv\Scripts\python.exe tests\agents\run.py --prompt hcp
venv\Scripts\python.exe tests\agents\run.py --generate hcp --with "<coding agent command>"
```

`--prompt` prints the prompt: the rules, the files, the cases to cover (normal, boundary, error) and the functions with the most lines not run in the last report. Paste it into any AI coding agent, or let `--generate` do it. The command after `--with` must read the prompt from standard input and be allowed to edit files, for example the non-interactive mode of a coding agent installed on your machine. The coding agent works under your own account.

`--generate` then runs the component's tests and writes the report without further steps. It stops when the coding agent fails, and when it changed anything other than tests; it never commits and never undoes a change. `generation.json`, `generation.log` and `prompt.md` in the agent's report folder show what was asked and which files changed.

## Review before the commit

The person who starts the generation reviews its result and answers for it:

1. Read `git diff`. Only test files changed, and there is no real name, prescription, password or key.
2. Each test checks a result that matters. Break the code on purpose once: the test must fail.
3. Normal, boundary and error cases are there, and the limits match the requirement, not only the code.
4. A failing test is either a wrong test or a bug. Report a bug as an issue. Do not change the test so that it passes.
5. Run `scripts\test-unit.ps1`. All agents pass.

Tests in the repository before this framework were written before the prompts above existed. The agents run and report them, but did not generate them.
