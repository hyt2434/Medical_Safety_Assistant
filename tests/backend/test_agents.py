"""Testing agents: every file has one owner, and a generation step can change tests only."""
import json
import subprocess
import sys

import pytest

from tests.agents import run as runner


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """A small Git repository with one agent, away from the real one."""
    (tmp_path / 'src').mkdir()
    (tmp_path / 'tests').mkdir()
    (tmp_path / 'src/a.py').write_text('x = 1\n', encoding='utf-8')
    (tmp_path / 'tests/test_a.py').write_text('', encoding='utf-8')
    subprocess.run(['git', 'init', '-q'], cwd=tmp_path, check=True)
    monkeypatch.setattr(runner, 'ROOT', tmp_path)
    monkeypatch.setattr(runner, 'OUTPUT', tmp_path / 'artifacts/agents')
    monkeypatch.setattr(runner, 'BACKEND', tmp_path / 'artifacts/coverage')
    (tmp_path / '.gitignore').write_text('artifacts/\n', encoding='utf-8')
    agent = {'id': 'a', 'title': 'Part A', 'runner': 'pytest', 'sources': ['src/a.py'], 'tests': ['tests/test_a.py'], 'focus': 'Limits {of} a',
             'note': '', 'alone': []}
    return tmp_path, agent


def test_every_source_and_test_file_has_exactly_one_agent():
    assert runner.ownership_problems(runner.load()) == []


def test_a_file_without_or_with_two_agents_is_reported():
    agents = runner.load()
    moved = agents['support']['sources'].pop()
    agents['hcp']['tests'].append(agents['support']['tests'][0])
    problems = runner.ownership_problems(agents)
    assert f'{moved}: no agent owns it' in problems
    assert any('owned by hcp, support' in p for p in problems)


@pytest.mark.parametrize('name', list(runner.load()))
def test_the_prompt_names_the_files_and_leaves_no_placeholder(name):
    agent = runner.load()[name]
    text = runner.prompt(agent)
    assert all(f'`{f}`' in text for f in agent['sources'] + agent['tests'])
    assert all(word in agent['focus'] for word in ('Normal:', 'Boundary:', 'Error:'))
    assert not any('{' + key + '}' in text for key in ('title', 'sources', 'tests', 'focus', 'gaps'))


def coding_agent(folder, code):
    """Stands in for the AI coding agent: a script that reads the prompt and edits the workspace."""
    script = folder / 'artifacts/fake_agent.py'
    script.parent.mkdir(exist_ok=True)
    script.write_text('import pathlib, sys\nprompt = sys.stdin.buffer.read().decode("utf-8")\n' + code, encoding='utf-8')
    return f'"{sys.executable}" "{script}"'


def test_generation_sends_the_prompt_and_records_the_changed_tests(workspace):
    folder, agent = workspace
    runner.generate(agent, coding_agent(folder, 'pathlib.Path("tests/test_b.py").write_text("# " + str("Part A" in prompt))'))
    assert (folder / 'tests/test_b.py').read_text() == '# True'
    saved = json.loads((folder / 'artifacts/agents/a/generation.json').read_text(encoding='utf-8'))
    assert (saved['changed'], saved['not_allowed']) == (['tests/test_b.py'], [])


@pytest.mark.parametrize('code,message', [
    ('pathlib.Path("src/a.py").write_text("x = 2")', 'not tests: src/a.py'), ('pathlib.Path("tests/test_a.py").unlink(); sys.exit(3)', 'exit code 3')])
def test_generation_stops_when_code_changed_or_the_agent_failed(workspace, code, message):
    folder, agent = workspace
    with pytest.raises(SystemExit, match=message):
        runner.generate(agent, coding_agent(folder, code))
    assert (folder / 'artifacts/agents/a/generation.json').exists()


@pytest.mark.parametrize('name,allowed', [('tests/unit/test_x.py', True), ('apps/frontend/src/a.test.ts', True), ('src/a.py', False),
                                          ('tests/agents/definitions/hcp.toml', False), ('.coveragerc', False)])
def test_only_test_files_may_be_generated(name, allowed):
    assert runner.is_test(name) is allowed


def test_cases_keep_the_script_the_result_and_the_reason(tmp_path):
    (tmp_path / 'tests.xml').write_text('''<testsuites><testsuite>
      <testcase classname="tests.backend.test_agents.Group" name="one" time="0.5"/>
      <testcase classname="tests.backend.test_agents" name="two"><failure message="1 != 2"/></testcase>
      <testcase classname="src/a.test.ts" name="three"><skipped message="later"/></testcase></testsuite></testsuites>''', encoding='utf-8')
    assert [(c['script'], c['name'], c['result'], c['reason']) for c in runner.cases(tmp_path)] == [
        ('tests/backend/test_agents.py', 'Group::one', 'passed', ''), ('tests/backend/test_agents.py', 'two', 'failed', '1 != 2'),
        ('apps/frontend/src/a.test.ts', 'three', 'skipped', 'later')]


@pytest.mark.parametrize('code,xml,ok', [(0, '<testcase classname="t" name="a"/>', True), (1, '<testcase classname="t" name="a"/>', False), (0, '', False)])
def test_an_agent_without_a_passing_test_is_not_a_success(workspace, monkeypatch, code, xml, ok):
    folder, agent = workspace
    out = folder / 'artifacts/agents/a'
    out.mkdir(parents=True)
    (out / 'tests.xml').write_text(f'<testsuite>{xml}</testsuite>', encoding='utf-8')
    low = {k: runner.ratio(1, 2) for k in runner.KINDS}
    monkeypatch.setattr(runner, 'component_coverage', lambda *_: (low, None, []))
    result = runner.report(agent, code, 1, None, 'abc')
    assert result['ok'] is ok and result['target_reached'] is False
    assert 'no reason recorded' in runner.overview({'a': agent})
    assert 'Part A' in (folder / 'artifacts/agents/index.html').read_text(encoding='utf-8')
