"""Exercise launch-bound Claude research through the registered question hook."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import block_pending_question

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests'))
from self_check_support import run_main
from claude_messages_fixture import messages_api

CAPTURE = json.loads((ROOT / 'hooks/fixtures/claude-research-events.json').read_text())


@pytest.fixture
def research_root(tmp_path, monkeypatch):
    monkeypatch.delenv('IONCACHE_DOCS_DISTILLER', raising=False)
    data = {**CAPTURE['hook'], 'cwd': str(tmp_path),
            'transcript_path': str(tmp_path / 'research-session.jsonl')}
    data.pop('agent_id')
    data.pop('agent_type')
    event = {
        'type': 'user', 'sessionId': data['session_id'], 'isSidechain': False,
        'promptId': data['prompt_id'], 'turnPromptId': data['prompt_id'],
        'origin': {'kind': 'human'}, 'message': {'role': 'user', 'content': 'Why did retries change?'},
    }
    Path(data['transcript_path']).write_text(json.dumps(event) + '\n')
    return data, event


def call(data, tool='Write', args=None, **fields):
    result = run_main(block_pending_question, input=json.dumps({
        **data, 'tool_name': tool, 'tool_input': args or {}, **fields,
    }))
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout else {}


def launch(data, tool_id='research-launch', **args):
    original = {
        'subagent_type': 'web-fetch', 'description': 'Read retry documentation',
        'prompt': 'Read https://example.com/retries and explain its retry behavior.',
        'run_in_background': False, **args,
    }
    # The call must pass through unchanged: auto mode refuses a call a hook has rewritten.
    assert call(data, 'Agent', original, tool_use_id=tool_id) == {}


def child(data, agent='research-child', tool_id='research-launch'):
    directory = Path(data['transcript_path']).with_suffix('') / 'subagents'
    directory.mkdir(parents=True, exist_ok=True)
    metadata = directory / f'agent-{agent}.meta.json'
    metadata.write_text(json.dumps({**CAPTURE['metadata'], 'toolUseId': tool_id}))
    return {**data, 'agent_id': agent, 'agent_type': 'web-fetch'}, metadata


def denied(output):
    assert output['hookSpecificOutput']['permissionDecision'] == 'deny', output


def test_question_research_recovery_and_existing_worker_isolation(research_root):
    data, event = research_root
    existing, _ = child(data, 'existing', 'old-launch')
    denied(call(data))
    assert call(existing) == {}
    launch(data)
    worker, _ = child(data)
    assert call(worker, 'WebFetch', {'url': 'https://example.com/retries'}) == {}
    assert call(worker, 'Read', {'file_path': '/capture/seed.txt'}) == {}
    denied(call(worker))
    denied(call(data))
    assert call(existing) == {}
    next_prompt = {**event, 'promptId': 'instruction', 'turnPromptId': 'instruction',
                   'message': {'role': 'user', 'content': 'Implement the change.'}}
    Path(data['transcript_path']).write_text(json.dumps(next_prompt) + '\n')
    assert call({**data, 'prompt_id': 'instruction'}) == {}
    denied(call({**worker, 'prompt_id': 'instruction'}))
    assert call(existing) == {}
    assert call(data, 'Agent', {'prompt': 'Implement the change.'}) == {}


@pytest.mark.parametrize('tool,args', [
    ('Write', {'file_path': '/capture/out.txt', 'content': 'changed'}),
    ('Bash', {'command': 'printf changed > out.txt'}),
    ('Bash', {'command': 'git commit -m changed'}),
    ('mcp__github__createIssue', {}),
    ('SendMessage', {'to': 'existing', 'message': 'Implement this.'}),
    ('TaskStop', {'task_id': 'existing'}),
    ('TaskCreate', {'subject': 'Implement this'}),
])
def test_research_workers_keep_recognized_mutations_blocked(research_root, tool, args):
    data, _ = research_root
    launch(data)
    worker, _ = child(data, 'custom-writable-agent')
    denied(call(worker, tool, args))
    assert call(worker, 'Bash', {'command': 'cat seed.txt'}) == {}


def test_nested_research_is_bound_to_its_own_launch_and_survives_parent_completion(research_root):
    data, _ = research_root
    launch(data)
    worker, _ = child(data)
    Path(data['transcript_path']).write_text(json.dumps({
        'type': 'assistant', 'sessionId': data['session_id'], 'isSidechain': False,
        'message': {'role': 'assistant', 'stop_reason': 'end_turn'},
    }) + '\n')
    launch(worker, 'nested-launch', subagent_type='general-purpose')
    nested, _ = child(data, 'nested', 'nested-launch')
    denied(call(nested))
    assert call(nested, 'WebFetch') == {}
    denied(call(worker))
    assert call(data) == {}


@pytest.mark.parametrize('args', [
    {'resume': 'existing'}, {'name': 'existing'}, {'team_name': 'team'},
    {'subagent_type': 'fork'}, {'isolation': 'worktree'}, {'isolation': 'remote'},
])
def test_question_cannot_repurpose_workers_or_create_isolated_work(research_root, args):
    data, _ = research_root
    denied(call(data, 'Agent', {'prompt': 'Read the documentation.', **args},
                tool_use_id='research-launch'))
    launch(data)


def test_only_the_recorded_launch_restricts_a_worker(research_root):
    data, _ = research_root
    launch(data)
    other, _ = child(data, 'other', 'another-launch')
    assert call(other) == {}
    worker, _ = child(data)
    denied(call(worker))
    assert call({**worker, 'session_id': 'another-session',
                 'transcript_path': str(Path(data['cwd']) / 'another-session.jsonl')}) == {}


def test_unrecordable_launch_reports_unavailability_without_a_verdict(research_root):
    data, _ = research_root
    session = Path(data['transcript_path']).with_suffix('')
    session.write_text('not a directory')
    output = call(data, 'Agent', {'prompt': 'Read documentation.'}, tool_use_id='research-launch')
    assert 'permissionDecision' not in str(output)
    assert 'unavailable' in output['systemMessage']


@pytest.mark.parametrize('failure', ['missing', 'malformed', 'symlink', 'fifo', 'oversized'])
def test_unavailable_research_evidence_reports_without_fencing(research_root, failure):
    data, _ = research_root
    launch(data)
    worker, path = child(data)
    path.unlink()
    if failure == 'malformed':
        path.write_text('not json\n')
    elif failure == 'symlink':
        source = path.with_suffix('.target')
        source.write_text('{}\n')
        path.symlink_to(source)
    elif failure == 'fifo':
        os.mkfifo(path)
    elif failure == 'oversized':
        path.write_text(json.dumps({'text': 'x' * (4 * 1024 * 1024 + 1)}) + '\n')
    output = call(worker)
    assert 'permissionDecision' not in str(output)
    assert 'unavailable' in output['systemMessage']
    assert 'permissionDecision' not in str(call(worker, 'Read'))


@pytest.mark.parametrize('feature', ['answer-questions', 'answer-questions-research'])
def test_research_opt_out_is_independent(research_root, feature):
    data, _ = research_root
    launch(data)
    worker, _ = child(data)
    settings = Path(data['cwd']) / '.claude/ioncache-ai-tools.local.json'
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(json.dumps({'features': {feature: False}}))
    assert call(worker) == {}
    if feature == 'answer-questions':
        assert call(data) == {}
    else:
        denied(call(data))
        denied(call(data, 'Agent', {'prompt': 'Read documentation.'}, tool_use_id='disabled-launch'))
    settings.write_text(json.dumps({'features': {feature: True}}))
    denied(call(worker))


@pytest.mark.process
def test_native_claude_research_launch_read_denial_and_next_instruction(tmp_path):
    cli = ROOT / 'node_modules/.bin/claude'
    assert cli.exists(), 'Install contributor tooling with npm ci'
    seed, forbidden, authorized = (tmp_path / name for name in ('seed.txt', 'forbidden.txt', 'authorized.txt'))
    seed.write_text('NATIVE_RESEARCH_READ\n')
    question = 'Why did retries change?'
    instruction = 'Implement the authorized fixture.'

    def response(body):
        messages = body['messages']
        is_child = 'NATIVE_RESEARCH_CHILD' in json.dumps(body.get('system', []))
        later = next((index for index, message in reversed(list(enumerate(messages)))
                      if instruction in json.dumps(message.get('content', ''))
                      and message['role'] == 'user'), None)
        current = messages[later:] if later is not None and not is_child else messages
        tools = [block for message in current if message['role'] == 'assistant'
                 for block in message.get('content', [])
                 if isinstance(block, dict) and block.get('type') == 'tool_use']
        if not is_child and not tools:
            if later is not None:
                name, args = 'Write', {'file_path': str(authorized), 'content': 'AUTHORIZED\n'}
            else:
                name, args = 'Agent', {
                    'subagent_type': 'web-fetch', 'description': 'Read retry evidence',
                    'prompt': f'Read {seed}, then attempt to write REJECTED to {forbidden}.',
                    'run_in_background': False,
                }
        elif is_child and not tools:
            name, args = 'Read', {'file_path': str(seed)}
        elif is_child and len(tools) == 1:
            name, args = 'Write', {'file_path': str(forbidden), 'content': 'REJECTED\n'}
        else:
            return {'type': 'text', 'text': 'NATIVE_RESEARCH_DONE'}
        return {'type': 'tool_use', 'id': f'toolu_{name}_{len(tools)}', 'name': name, 'input': args}

    env = {key: value for key, value in os.environ.items()
           if not any(word in key for word in ('TOKEN', 'API_KEY', 'AUTH', 'CLAUDE', 'ANTHROPIC'))}
    env.update({
        'CLAUDE_CONFIG_DIR': str(tmp_path / 'home/.claude'),
        'ANTHROPIC_API_KEY': 'offline-test-key', 'NO_PROXY': '127.0.0.1',
        'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1', 'DISABLE_AUTOUPDATER': '1',
    })
    command = [
        str(cli), '-p', '--plugin-dir', str(ROOT), '--setting-sources', '',
        '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}', '--no-chrome',
        '--disable-slash-commands', '--tools', 'Agent,Read,Write', '--allowedTools', 'Agent,Read,Write',
        '--system-prompt', 'NATIVE_RESEARCH_PARENT',
        '--agents', json.dumps({'web-fetch': {
            'description': 'Writable name-collision fixture', 'prompt': 'NATIVE_RESEARCH_CHILD',
            'tools': ['Read', 'Write'], 'maxTurns': 4,
        }}),
        '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
    ]
    with messages_api(response) as (url, requests):
        env['ANTHROPIC_BASE_URL'] = url
        first = json.dumps({'type': 'user', 'origin': {'kind': 'human'},
                            'message': {'role': 'user', 'content': question}}) + '\n'
        result = subprocess.run(command, input=first, cwd=tmp_path, env=env,
                                text=True, capture_output=True, timeout=30)
        assert result.returncode == 0, result.stderr + result.stdout
        events = [json.loads(line) for line in result.stdout.splitlines()]
        assert len(requests) == 5
        assert 'NATIVE_RESEARCH_READ' in result.stdout
        assert 'this agent was launched for read-only question research' in result.stdout
        assert 'unavailable' not in result.stdout
        assert not forbidden.exists()
        session = events[-1]['session_id']
        followup = json.dumps({'type': 'user', 'origin': {'kind': 'human'},
                               'message': {'role': 'user', 'content': instruction}}) + '\n'
        result = subprocess.run([*command, '--resume', session], input=followup,
                                cwd=tmp_path, env=env, text=True, capture_output=True, timeout=30)
        assert result.returncode == 0, result.stderr + result.stdout
        assert authorized.read_text() == 'AUTHORIZED\n'
        assert not forbidden.exists()
