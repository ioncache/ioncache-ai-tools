"""Bind a read-only research assignment to Claude's own recorded launch identity."""
import json
from pathlib import Path
import re

from question_history import bounded_read, history_head

IDENTIFIER = re.compile(r'[A-Za-z0-9_-]{1,200}')
PREFIX = '<ioncache-question-research>\n'
CONTRACT = (
    'This assignment is read-only research for an answer-only question. '
    'Read, search, and fetch the evidence needed to answer. Do not edit files, '
    'run mutating commands, create tasks, or direct existing workers. '
    'Fresh research subagents inherit this restriction. Return findings to the caller. '
    'Later messages to the parent do not change this assignment.'
)
DENIAL_REASON = (
    'BLOCKED: this agent was launched for read-only question research. '
    'This operation changes state or directs other work. Read-only research remains '
    'available: read, search, fetch, or launch a fresh local research subagent, '
    'then return findings without making changes. Other workers are unaffected.'
)
LAUNCH_RECOVERY = (
    ' For delegated research, use a fresh local Agent call without resume, name, '
    'team_name, fork, or isolation options. Existing workers remain unchanged.'
)


def valid_id(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def header(session, tool_id):
    return identity_prefix(session, tool_id) + CONTRACT + '\n</ioncache-question-research>\n\n'


def identity_prefix(session, tool_id):
    identity = {'version': 1, 'session_id': session, 'tool_use_id': tool_id}
    return PREFIX + json.dumps(identity, sort_keys=True) + '\n'


def transcript_directory(data):
    session = data.get('session_id')
    path = data.get('transcript_path')
    if not valid_id(session) or not isinstance(path, str):
        return None
    root = Path(path)
    if not root.is_absolute() or root.name != session + '.jsonl':
        return None
    return root.parent.resolve() / session / 'subagents'


def rewrite_launch(data):
    if data.get('_ioncache_harness', 'claude') != 'claude' or data['tool_name'] != 'Agent':
        return None
    args = data.get('tool_input')
    if not isinstance(args, dict) or not isinstance(args.get('prompt'), str):
        return None
    if (any(args.get(key) for key in ('resume', 'name', 'team_name', 'isolation'))
            or args.get('subagent_type') == 'fork'):
        return None
    session, tool_id = data.get('session_id'), data.get('tool_use_id')
    if not valid_id(tool_id) or transcript_directory(data) is None:
        return None
    prefix = header(session, tool_id)
    prompt = args['prompt']
    return {**args, 'prompt': prompt if prompt.startswith(prefix) else prefix + prompt}


def child_paths(data):
    if data.get('_ioncache_harness', 'claude') != 'claude':
        return None
    agent = data.get('agent_id')
    if not valid_id(agent) or agent == 'root':
        return None
    directory = transcript_directory(data)
    if directory is None:
        return None
    if directory.resolve() != directory:
        raise ValueError('unsafe research transcript directory')
    return directory / f'agent-{agent}.jsonl', directory / f'agent-{agent}.meta.json'


def original_assignment(path, data):
    lines, truncated = history_head(path)
    for line in lines:
        event = json.loads(line)
        if not isinstance(event, dict):
            raise ValueError('invalid research transcript event')
        if event.get('type') != 'user':
            continue
        if (event.get('sessionId') != data['session_id']
                or event.get('agentId') != data['agent_id']
                or event.get('isSidechain') is not True or event.get('isMeta')
                or 'parentUuid' not in event or event['parentUuid'] is not None):
            return None
        message = event.get('message')
        if not isinstance(message, dict) or message.get('role') != 'user':
            return None
        content = message.get('content')
        return content if isinstance(content, str) else None
    detail = 'exceeds the history budget' if truncated else 'is not recorded yet'
    raise ValueError(f'original research assignment {detail}')


def is_research(data):
    paths = child_paths(data)
    if paths is None:
        return False
    transcript, metadata = paths
    prompt = original_assignment(transcript, data)
    if not prompt or not prompt.startswith(PREFIX):
        return False
    content, truncated = bounded_read(metadata, 64 * 1024, from_end=False)
    if truncated:
        raise ValueError('research metadata exceeds the history budget')
    record = json.loads(content)
    if not isinstance(record, dict) or not valid_id(record.get('toolUseId')):
        raise ValueError('missing research launch identity')
    return prompt.startswith(identity_prefix(data['session_id'], record['toolUseId']))
