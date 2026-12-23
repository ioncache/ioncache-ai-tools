"""Bind a read-only research assignment to Claude's own recorded launch identity."""
import json
import os
from pathlib import Path
import re
import stat

from question_history import bounded_read

IDENTIFIER = re.compile(r'[A-Za-z0-9_-]{1,200}')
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


def transcript_directory(data):
    session = data.get('session_id')
    path = data.get('transcript_path')
    if not valid_id(session) or not isinstance(path, str):
        return None
    root = Path(path)
    if not root.is_absolute() or root.name != session + '.jsonl':
        return None
    return root.parent.resolve() / session / 'subagents'


def record_directory(data):
    subagents = transcript_directory(data)
    return None if subagents is None else subagents.parent / 'ioncache-research'


def check_directory(path):
    if path.resolve() != path:
        raise ValueError('unsafe research transcript directory')


def record_launch(data):
    """Record a fresh research launch without changing the call.

    Rewriting the input would make Claude's auto mode refuse the launch.
    """
    if data.get('_ioncache_harness', 'claude') != 'claude' or data['tool_name'] != 'Agent':
        return False
    args = data.get('tool_input')
    if not isinstance(args, dict) or not isinstance(args.get('prompt'), str):
        return False
    if (any(args.get(key) for key in ('resume', 'name', 'team_name', 'isolation'))
            or args.get('subagent_type') == 'fork'):
        return False
    directory, tool_id = record_directory(data), data.get('tool_use_id')
    if directory is None or not valid_id(tool_id):
        return False
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    check_directory(directory)
    os.close(os.open(directory / tool_id, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
    return True


def is_research(data):
    agent = data.get('agent_id')
    if data.get('_ioncache_harness', 'claude') != 'claude' or not valid_id(agent) or agent == 'root':
        return False
    records = record_directory(data)
    if records is None or not records.exists():
        return False
    subagents = transcript_directory(data)
    check_directory(subagents)
    check_directory(records)
    content, truncated = bounded_read(subagents / f'agent-{agent}.meta.json', 64 * 1024, from_end=False)
    if truncated:
        raise ValueError('research metadata exceeds the history budget')
    launch = json.loads(content)
    if not isinstance(launch, dict) or not valid_id(launch.get('toolUseId')):
        raise ValueError('missing research launch identity')
    try:
        info = (records / launch['toolUseId']).lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError('unsafe research launch record')
    return True
