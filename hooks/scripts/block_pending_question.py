#!/usr/bin/env python3
"""Deny recognized state changes while this agent's own user question is pending.

Native callers correlate their current root input with host provenance.
The shared normalized-input contract uses guidance.py's identity-local marker.
Read-only research remains available, and a new instruction clears the restriction.
Research children check only their own launch-bound assignment, never a parent's state.
Shell matching catches common accidental actions, not every possible
interpreter or shell construct.
"""

import json
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from classify_question import has_marker, is_root  # noqa: E402
import claude_question  # noqa: E402
import codex_question  # noqa: E402
import question_research  # noqa: E402
from hook_adapter_common import InvocationDeadline, invocation_deadline, unavailable  # noqa: E402
from plugin_config import enabled  # noqa: E402
from rule_engine import (  # noqa: E402
    is_shell_operator, tokenize_command, split_into_simple_commands, skip_wrappers,
    without_redirections,
)

ALWAYS_MUTATING_TOOLS = {"Edit", "Write", "NotebookEdit", "MultiEdit", "apply_patch"}

WORK_CONTROL_TOOLS = {
    'Agent', 'Task', 'task', 'spawn_agent', 'run_dynamic_workflow', 'Workflow',
    'write_agent', 'send_input', 'resume_agent', 'SendMessage', 'TaskStop', 'stop_agent',
    'TodoWrite', 'TaskCreate', 'TaskUpdate',
}

# Bash commands that change state - git/gh mutations, filesystem writes,
# package installs, and arbitrary-code interpreters that can do any of the
# above without ever matching a specific pattern. Read-only commands (git
# log/diff/show/status, ls, cat, grep, gh pr view) are
# intentionally not matched here. `gh api graphql` is handled separately
# (see _is_graphql_mutation_document), since it can be either a read or
# a write.
# File redirects are checked separately: quoted operators and arithmetic
# comparisons must not be mistaken for persistent writes.
BASH_MUTATION_PATTERNS = re.compile(
    r"\bgit\s+checkout\s+--(?=\s|$)|"
    r"\bgit\s+("
    r"commit|push|reset|worktree\s+remove|branch\s+-[fD]\b|"
    r"rebase|merge|cherry-pick|clean\s+-"
    r")\b|"
    r"\bgh\s+("
    r"pr\s+(create|merge|close|edit)|"
    r"issue\s+(create|close|edit)|repo\s+(delete|create)"
    r")\b|"
    r"\b(rm|mv|cp|mkdir|touch|chmod|chown)\s|"
    r"\bnpm\s+(install|uninstall|remove|update)\b|"
    # node -e/--eval and python -c run arbitrary code that could write
    # anything; treated as mutating outright rather than trying to parse
    # whether the inline snippet actually touches the filesystem, an
    # occasional false positive on a pure read-only one-liner is a small
    # cost next to what these can otherwise do unnoticed.
    r"\b(node|nodejs)\s+(-e|--eval)\b|"
    r"\bpython3?\s+-c\b|"
    r"\btee\b",
    re.IGNORECASE,
)

# Redirecting to one of these doesn't persist anything; the extremely
# common `2>/dev/null` idiom for suppressing stderr noise on an otherwise
# read-only command shouldn't itself count as a mutation.
NULL_REDIRECT_TARGETS = {"/dev/null", "/dev/stdout", "/dev/stderr"}


# Redirect operators that always take a real target (no fd-duplication
# form exists for any of them): `>`/`>>` (write/append), `>|` (force
# write past noclobber), `&>`/`&>>` (both stdout+stderr, write/append),
# `<>` (open for read+write, creating the target if it doesn't exist).
FILE_REDIRECT_OPERATORS = {">", ">>", ">|", "&>", "&>>", "<>"}


def _redirects_to_a_file(simple_command):
    if simple_command and is_shell_operator(simple_command[0], {"(("}):
        # Arithmetic evaluation: `>`/`<` are comparison operators here,
        # never a redirect.
        return False
    for i, token in enumerate(simple_command):
        if is_shell_operator(token, FILE_REDIRECT_OPERATORS):
            if i + 1 < len(simple_command) and simple_command[i + 1] not in NULL_REDIRECT_TARGETS:
                return True
        elif is_shell_operator(token, {">&"}):
            if i + 1 < len(simple_command):
                target = simple_command[i + 1]
                if target != "-" and not target.isdigit() and target not in NULL_REDIRECT_TARGETS:
                    return True
    return False


def has_file_redirect(command):
    """True if `command` contains a real Bash redirect into a file
    (`>`, `>>`, `>|`, `<>`, `>&file`, `&>file`, `&>>file`), tokenized
    rather than text-matched so `>` inside a quoted argument or a
    `((...))` comparison isn't mistaken for one. Excludes descriptor
    duplication/closing (`>&1`, `2>&1`, `>&-`) and redirects to
    /dev/null-style sinks, neither persists anything.

    Known, accepted gap: named-fd redirects (`{fd}>file`) aren't
    recognized, rare enough in practice not to be worth the added
    complexity here.
    """
    tokens = tokenize_command(command)
    return any(_redirects_to_a_file(sc) for sc in split_into_simple_commands(tokens))

GRAPHQL_FIELD_FLAGS = {"-f", "-F", "--raw-field", "--field"}
GRAPHQL_VALUE_FLAGS = GRAPHQL_FIELD_FLAGS | {
    "-H", "--header", "-t", "--template", "-q", "--jq", "-p", "--preview",
    "--cache", "--hostname", "-X", "--method",
}
GRAPHQL_SWITCH_FLAGS = {
    "-i", "--include", "--paginate", "--slurp", "--silent", "--verbose",
    "--allow-escape-sequences",
}
GRAPHQL_REDIRECT_OPERATORS = FILE_REDIRECT_OPERATORS | {"<", "<<", "<<-", "<<<", ">&", "<&"}


def _graphql_option(tokens, index):
    token = tokens[index]
    if is_shell_operator(token, GRAPHQL_REDIRECT_OPERATORS):
        return ("redirect", tokens[index + 1], index + 2) if index + 1 < len(tokens) else None
    flag, separator, value = token.partition("=")
    if token[:2] in GRAPHQL_VALUE_FLAGS:
        flag, value = token[:2], token[2:]
        separator = bool(value)
        value = value.removeprefix("=")
    if flag in GRAPHQL_SWITCH_FLAGS:
        return flag, value, index + 1
    if flag not in GRAPHQL_VALUE_FLAGS:
        return None
    if not separator:
        index += 1
        if index >= len(tokens):
            return None
        value = tokens[index]
    return flag, value, index + 1


def _extract_graphql_query_document(simple_command):
    """Return an inline document only when no operation selector overrides it.

    A selector can choose a later mutation. Without a full document parser,
    selected operations remain unverified and must take the blocking path.
    Unknown options, body files, and duplicate query fields are unverified too.
    """
    tokens = skip_wrappers(simple_command)[3:]
    query = None
    index = 0
    while index < len(tokens):
        if (tokens[index].isdigit() and index + 1 < len(tokens)
                and is_shell_operator(tokens[index + 1], GRAPHQL_REDIRECT_OPERATORS)):
            index += 1
        option = _graphql_option(tokens, index)
        if option is None:
            return None
        flag, field, index = option
        if flag not in GRAPHQL_FIELD_FLAGS:
            continue
        name, separator, value = field.partition("=")
        if separator and name == "operationName":
            return None
        if separator and name == "query":
            if query is not None:
                return None
            query = value
    return query


def _strip_ignored_tokens(text):
    # GraphQL's grammar treats commas and "#"-to-end-of-line comments as
    # insignificant, ignorable tokens that may legally precede the real
    # operation keyword. Stripping only whitespace let a mutation
    # prefixed with either slip past as unrecognized instead of matched.
    return re.sub(r"^(?:\s+|,+|#[^\n]*\n?)+", "", text)


def _skip_leading_fragments(query_text):
    """Skips any number of leading GraphQL fragment definitions (and the
    ignored tokens around them). A fragment isn't itself an operation,
    and one commonly precedes the real query/mutation; checking only the
    document's literal prefix treated `fragment F on X { id } mutation
    { ... }` as unrecognized (not a mutation) instead of skipping past
    the fragment to the operation that follows it.
    """
    while True:
        query_text = _strip_ignored_tokens(query_text)
        if not re.match(r"fragment\b", query_text, re.IGNORECASE):
            return query_text
        brace_index = query_text.find("{")
        if brace_index == -1:
            return query_text  # malformed; nothing more to safely skip
        depth = 0
        end = None
        for i in range(brace_index, len(query_text)):
            if query_text[i] == "{":
                depth += 1
            elif query_text[i] == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end is None:
            return ""  # unbalanced braces; nothing safely left to check
        query_text = query_text[end:]


def _is_graphql_mutation_document(query_text):
    """True if a GraphQL query document (after skipping any leading
    fragments) is a mutation.

    Only an explicit `query` operation, or GraphQL's anonymous-query
    shorthand (a bare `{`, which the spec permits only for queries, never
    mutation/subscription), is treated as safe. Everything else,
    including an explicit mutation/subscription or a document that
    couldn't be confidently extracted, defaults to mutating: treating an
    unrecognized document as read-only risks letting a real mutation
    through unexamined.
    """
    query_text = _strip_ignored_tokens(_skip_leading_fragments(query_text))
    return not (query_text.startswith("{") or bool(re.match(r"query\b", query_text, re.IGNORECASE)))


def _is_graphql_call(simple_command):
    executable = skip_wrappers(simple_command)
    return executable[:3] == ["gh", "api", "graphql"]


def _mutating_shell_command(simple_command):
    executable = skip_wrappers(without_redirections(simple_command))
    prefixes = {"if", "then", "elif", "else", "while", "until", "do", "!", "{"}
    while executable and (
        executable[0] in prefixes or re.match(r"^[A-Za-z_][A-Za-z_0-9]*=", executable[0])
    ):
        executable = skip_wrappers(executable[1:])
    if not executable:
        return False
    command = shlex.join([os.path.basename(executable[0]), *executable[1:]])
    return bool(BASH_MUTATION_PATTERNS.match(command))


# Case is kept so a camelCase boundary (createIssue) counts as the end of the verb.
MCP_MUTATION = re.compile(r'(?i:create|update|delete|edit|write|remove|merge|push)(?:[_.-]|[A-Z]|$)')


def is_mutating(tool_name, tool_input):
    if tool_name in ALWAYS_MUTATING_TOOLS:
        return True
    if isinstance(tool_name, str) and tool_name.startswith('mcp'):
        canonical = tool_name.split('__', 2)
        operation = (canonical[2] if len(canonical) == 3 and canonical[0] == 'mcp'
                     else re.split(r'__|[.-]', tool_name)[-1])
        if MCP_MUTATION.match(operation):
            return True
    if tool_name == "Bash":
        command = (tool_input or {}).get("command", "")
        simple_commands = split_into_simple_commands(tokenize_command(command))
        # Each `gh api graphql` call in a compound command is checked on
        # its own: GraphQL over this transport is a single mechanism for
        # two different things, reading (a `query`) and writing (a
        # `mutation`), and one simple command's query document says
        # nothing about another's. Checking the whole command as one
        # unit meant a read-only call followed by `&& gh api graphql -f
        # query='mutation {...}'` let the first match win and the
        # second, mutating call was never examined.
        for simple_command in simple_commands:
            if _mutating_shell_command(simple_command) or _redirects_to_a_file(simple_command):
                return True
            if not _is_graphql_call(simple_command):
                continue
            query_text = _extract_graphql_query_document(simple_command)
            if query_text is None or _is_graphql_mutation_document(query_text):
                return True
        return False
    return False


DENIAL_REASON = (
    'BLOCKED: the current user prompt to this agent was classified as a question, so '
    'this turn is answer-only. This tool call changes state, creates tasks, or starts '
    'or directs other work. Read-only research remains available: answer the question '
    'with its reasoning and end the turn instead of retrying this or another '
    'state-changing call. A new non-question user instruction to this agent clears the '
    'restriction. Other agents are unaffected.'
)


def is_question_blocked(tool_name, tool_input):
    """Mutations plus actions that would hand the work to, or change, another worker."""
    return tool_name in WORK_CONTROL_TOOLS or is_mutating(tool_name, tool_input)


def evaluate(data):
    if not isinstance(data, dict):
        raise ValueError('hook input must be an object')
    tool_name = data.get('tool_name')
    if not isinstance(tool_name, str):
        raise ValueError('missing tool_name')
    if not enabled('answer-questions', data):
        return None
    tool_input = data.get('tool_input') or {}
    if not is_question_blocked(tool_name, tool_input):
        return None
    research_enabled = enabled('answer-questions-research', data)
    if not is_root(data):
        if not research_enabled or not question_research.is_research(data):
            return None
        return question_decision(data, research=True)
    if not root_question(data):
        return None
    return question_decision(data, research=False, delegation=research_enabled)


def root_question(data):
    pending = data.get('_ioncache_native_question')
    if (data.get('_ioncache_harness', 'claude') == 'claude'
            and ('transcript_path' in data or 'prompt_id' in data)):
        pending = claude_question.question_turn(data)
    elif data.get('_ioncache_harness') == 'codex' and 'transcript_path' in data:
        pending = codex_question.question_turn(data)
    if pending is None:
        pending = has_marker(data)
    return pending is True


def question_decision(data, *, research, delegation=True):
    rewrite = question_research.rewrite_launch(data) if delegation else None
    if rewrite is not None:
        return {'hookSpecificOutput': {
            'hookEventName': 'PreToolUse', 'updatedInput': rewrite,
        }}
    reason = question_research.DENIAL_REASON if research else DENIAL_REASON
    if delegation and data['tool_name'] == 'Agent':
        reason += question_research.LAUNCH_RECOVERY
    return {'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
        'permissionDecisionReason': reason,
    }}


def run_hook(data):
    if os.environ.get('IONCACHE_DOCS_DISTILLER'):
        return None
    try:
        with invocation_deadline(4):
            return evaluate(data)
    except (InvocationDeadline, Exception) as error:
        return unavailable('pending-question', error)


def main():
    try:
        output = run_hook(json.load(sys.stdin))
    except Exception as error:
        output = unavailable('pending-question', error)
    if output:
        print(json.dumps(output))


if __name__ == '__main__':
    main()
