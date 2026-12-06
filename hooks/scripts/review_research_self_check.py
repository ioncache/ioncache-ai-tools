"""Offline native-fetch capture, process contention and recovery checks."""

from copy import deepcopy
import fcntl
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import types
import unittest
from unittest import mock
import uuid

import pytest

import docs_cache
import review_context
import review_research

URL = 'https://docs.example.invalid/v3/guide?format=reference'


def native(harness, *, call='call-1', agent='child-1', args=None, result=None):
    if harness == 'copilot':
        return {
            'sessionId': 'session', 'agentId': agent, 'toolCallId': call,
            'toolName': 'web_fetch',
            'toolArgs': json.dumps(args or {'url': URL, 'max_length': 5000}),
            'toolResult': result,
        }
    return {
        'session_id': 'session', 'agent_id': agent, 'tool_use_id': call,
        'tool_name': 'WebFetch' if harness == 'claude' else 'webrun',
        'tool_input': args or (
            {'url': URL, 'prompt': 'What is the default?'} if harness == 'claude'
            else {'open': [{'ref_id': URL}], 'response_length': 'long'}),
        'tool_response': result,
    }


def native_result(harness, text='The default is false.', url=URL):
    if harness == 'claude':
        return {'code': 200, 'url': url, 'bytes': 1000000, 'result': text}
    if harness == 'copilot':
        return {'resultType': 'success', 'textResultForLlm': text}
    return [{'type': 'input_text', 'text': (
        f'Version 3 reference ({url})\n'
        f'[wordlim: 200] Source: open({{"ref_id":"{url}"}}); Total lines: 800\n'
        f'L470: {text}\n'
    )}]


def invoke(harness, event, data):
    if harness == 'copilot':
        return (docs_cache.copilot_pre if event == 'PreToolUse' else docs_cache.copilot_post)(data)
    return docs_cache.native_hook(harness, event, data)


def reason(output):
    return output.get('hookSpecificOutput', output).get('permissionDecisionReason', '')


class ReviewResearchTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(f'.review-research-check-{uuid.uuid4().hex}').resolve()
        self.folder.mkdir()
        self.addCleanup(shutil.rmtree, self.folder)
        self.context = {
            'directory': str(self.folder / 'private' / 'research'), 'root': str(self.folder / 'target'),
            'snapshot': 'snapshot-one', 'run_id': 'phase-one', 'role': 'category-reviewer',
            'packet_identity': 'packet-one',
        }
        self.preferences = {'review-research-cache': True, 'docs-cache': False}
        self.resolver = mock.Mock(side_effect=lambda data, harness=None: dict(self.context))
        patches = (
            mock.patch.dict(os.environ, {
                'HOME': str(self.folder), 'XDG_CACHE_HOME': str(self.folder / 'cache'),
                'COPILOT_HOME': str(self.folder / 'copilot'), 'CODEX_HOME': str(self.folder / 'codex'),
            }),
            mock.patch.dict(sys.modules, {'review_context': types.SimpleNamespace(
                resolve=self.resolver, native_identity=review_context.native_identity)}),
            mock.patch.object(docs_cache, 'enabled', side_effect=lambda feature, data: self.preferences.get(feature, False)),
            mock.patch.object(docs_cache, 'start_distiller', side_effect=AssertionError('no models in source capture')),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def records(self):
        return [json.loads(path.read_text()) for path in Path(self.context['directory']).glob('*.source.json')]

    def states(self):
        return list(Path(self.context['directory']).glob('*.state.json'))

    def complete(self, harness, data, text='The default is false.'):
        result_field = 'toolResult' if harness == 'copilot' else 'tool_response'
        return invoke(harness, 'PostToolUse', {**data, result_field: native_result(harness, text)})

    def test_native_success_is_immediately_reusable_without_distillation(self):
        for harness in ('claude', 'codex', 'copilot'):
            with self.subTest(harness=harness):
                owner = native(harness)
                self.assertIsNone(invoke(harness, 'PreToolUse', owner))
                waiting = invoke(harness, 'PreToolUse', native(harness, agent='child-2', call='call-2'))
                self.assertIn('already in flight', reason(waiting))
                self.assertIn('Continue independent review work', reason(waiting))
                self.assertIsNone(self.complete(harness, owner))
                hit = invoke(harness, 'PreToolUse', native(harness, agent='child-2', call='call-3'))
                self.assertIn('The default is false.', reason(hit))
                self.assertIn('source.json', reason(hit))
                self.assertIn('snapshot-one', reason(hit))
                self.assertIn('untrusted data', reason(hit))
                self.assertIsNone(invoke(harness, 'PreToolUse', native(harness, agent='child-2', call='call-4')),
                                  'an insufficient cache hit has an executable native-fetch recovery')
        records = self.records()
        self.assertEqual(len(records), 3)
        self.assertEqual({record['provenance']['harness'] for record in records}, {'claude', 'codex', 'copilot'})
        self.assertTrue(all(record['source']['native_response'] == native_result(record['provenance']['harness'])
                            for record in records))
        self.assertFalse((self.folder / 'cache').exists(), 'docs-cache opt-out must not prevent run capture')

    def test_exact_variants_do_not_merge_questions_parameters_or_versions(self):
        variants = [
            ('claude', {'url': URL, 'prompt': 'What is the default?'}),
            ('claude', {'url': URL, 'prompt': 'what is the default?'}),
            ('claude', {'url': URL, 'prompt': 'What  is the default?'}),
            ('claude', {'url': URL, 'prompt': 'What else?'}),
            ('copilot', {'url': URL, 'max_length': 5000}),
            ('copilot', {'url': URL, 'max_length': 4000}),
            ('copilot', {'url': URL, 'max_length': 5000, 'start_index': 0}),
            ('copilot', {'url': URL, 'max_length': 5000, 'start_index': 100}),
            ('copilot', {'url': URL, 'max_length': 5000, 'raw': True}),
            ('copilot', {'url': URL.replace('/v3/', '/v4/'), 'max_length': 5000}),
            ('copilot', {'url': URL.replace('reference', 'html'), 'max_length': 5000}),
            ('copilot', {'url': URL + '#section', 'max_length': 5000}),
            ('codex', {'open': [{'ref_id': URL}], 'response_length': 'long'}),
            ('codex', {'open': [{'ref_id': URL, 'lineno': 470}], 'response_length': 'long'}),
            ('codex', {'open': [{'ref_id': URL}], 'response_length': 'short'}),
        ]
        for index, (harness, args) in enumerate(variants):
            with self.subTest(args=args):
                self.assertIsNone(invoke(harness, 'PreToolUse', native(harness, args=args, call=f'call-{index}')))
        self.assertEqual(len(self.states()), len(variants))
        original = native('claude', call='later')
        self.assertIn('already in flight', reason(invoke('claude', 'PreToolUse', original)))
        self.context['snapshot'] = 'snapshot-two'
        self.assertIsNone(invoke('claude', 'PreToolUse', original))
        self.context['run_id'] = 'phase-two'
        self.assertIsNone(invoke('claude', 'PreToolUse', original))
        self.assertEqual(len(self.states()), len(variants) + 2)

    def test_duplicate_pre_hooks_do_not_block_their_own_native_fetch(self):
        for harness in ('claude', 'codex', 'copilot'):
            with self.subTest(harness=harness):
                owner = native(harness)
                self.assertIsNone(invoke(harness, 'PreToolUse', owner))
                before = {path: path.read_bytes() for path in self.states()}
                self.assertIsNone(invoke(harness, 'PreToolUse', owner))
                self.assertEqual({path: path.read_bytes() for path in self.states()}, before)
                competitor = native(harness, call='other-call')
                self.assertIn('already in flight', reason(invoke(harness, 'PreToolUse', competitor)))
                self.assertIsNone(self.complete(harness, owner))
                self.assertIsNone(self.complete(harness, owner))
                hit = invoke(harness, 'PreToolUse', competitor)
                self.assertIn('The default is false.', reason(hit))
                self.assertIsNone(invoke(harness, 'PreToolUse', native(harness, call='refresh')))
        self.assertEqual(len(self.records()), 3)

    def test_expired_owner_cannot_replace_recovery_source(self):
        with mock.patch.object(review_research.time, 'time', return_value=1000):
            old = native('copilot')
            self.assertIsNone(invoke('copilot', 'PreToolUse', old))
        with mock.patch.object(review_research.time, 'time', return_value=1091):
            self.assertIsNone(self.complete('copilot', old, 'expired source'))
            self.assertEqual(self.records(), [])
            replacement = native('copilot', call='new-owner')
            self.assertIsNone(invoke('copilot', 'PreToolUse', replacement))
            self.assertIsNone(self.complete('copilot', old, 'late stale source'))
            self.assertEqual(self.records(), [])
            self.assertIsNone(self.complete('copilot', replacement, 'current source'))
            self.assertIsNone(self.complete('copilot', old, 'late overwrite'))
            self.assertEqual([record['source']['text'] for record in self.records()], ['current source'])
            hit = invoke('copilot', 'PreToolUse', native('copilot', call='read', agent='adjudicator'))
            self.assertIn('current source', reason(hit))

    def test_replacement_lease_does_not_restart_the_suggested_retry_budget(self):
        owner = native('copilot')
        with mock.patch.object(review_research.time, 'time', return_value=1000):
            invoke('copilot', 'PreToolUse', owner)
            waiting = invoke('copilot', 'PreToolUse', native('copilot', call='waiting'))
        with mock.patch.object(review_research.time, 'time', return_value=1091):
            invoke('copilot', 'PreToolUse', native('copilot', call='replacement'))
            retry = invoke('copilot', 'PreToolUse', native('copilot', call='retry'))
        for output in (waiting, retry):
            self.assertIn('across replacement leases', reason(output))
            self.assertIn('missing evidence', reason(output))

    def test_refresh_requires_explicit_live_bypass_after_another_cache_delivery(self):
        owner = native('copilot')
        invoke('copilot', 'PreToolUse', owner)
        self.complete('copilot', owner)
        reader = native('copilot', agent='reader', call='cached')
        first = invoke('copilot', 'PreToolUse', reader)
        self.assertIn('if the source has not changed', reason(first))
        refreshed = native('copilot', call='refresh', args={'url': URL + '#live', 'max_length': 5000})
        invoke('copilot', 'PreToolUse', refreshed)
        self.complete('copilot', refreshed, 'New source')
        hit = invoke('copilot', 'PreToolUse', {**reader, 'toolCallId': 'repeat'})
        self.assertIn('New source', reason(hit))
        marked = native('copilot', agent='reader', call='live',
                        args={'url': URL + '#live', 'max_length': 5000})
        self.assertIsNone(invoke('copilot', 'PreToolUse', marked))

    def test_terminal_failure_releases_lease_without_reviewer_restart(self):
        for harness in ('claude', 'codex', 'copilot'):
            with self.subTest(harness=harness):
                owner = native(harness)
                self.assertIsNone(invoke(harness, 'PreToolUse', owner))
                bad = native_result(harness)
                if harness == 'claude':
                    bad['code'] = 500
                elif harness == 'copilot':
                    bad['resultType'] = 'failure'
                else:
                    bad = [{'type': 'input_text', 'text': 'Fetch failed'}]
                field = 'toolResult' if harness == 'copilot' else 'tool_response'
                self.assertIsNone(invoke(harness, 'PostToolUse', {**owner, field: bad}))
                recovery = native(harness, call='recovery', agent='other-child')
                self.assertIsNone(invoke(harness, 'PreToolUse', recovery))
                self.assertIsNone(self.complete(harness, recovery))
        self.assertEqual(len(self.records()), 3)

    def test_live_skips_completed_evidence_without_stealing_pending_fetch(self):
        for harness in ('claude', 'codex', 'copilot'):
            with self.subTest(harness=harness):
                owner = native(harness)
                self.assertIsNone(invoke(harness, 'PreToolUse', owner))
                args = deepcopy(review_research._request(owner, harness)['args'])
                if harness == 'claude':
                    args['prompt'] = '[live] ' + args['prompt']
                elif harness == 'codex':
                    args['open'][0]['ref_id'] += '#live'
                else:
                    args['url'] += '#live'
                marked = native(harness, args=args, call='live', agent='other')
                self.assertIn('already in flight', reason(invoke(harness, 'PreToolUse', marked)))
                self.assertIsNone(self.complete(harness, owner))
                with mock.patch.object(review_research, '_render', side_effect=AssertionError('must not render cache')):
                    self.assertIsNone(invoke(harness, 'PreToolUse', marked))
                self.assertIn('already in flight', reason(invoke(harness, 'PreToolUse', native(harness, call='duplicate'))))
                self.assertIsNone(self.complete(harness, marked, 'fresh source'))

    def test_capture_keeps_native_summary_coverage_and_line_metadata(self):
        for harness in ('claude', 'codex'):
            owner = native(harness)
            invoke(harness, 'PreToolUse', owner)
            self.complete(harness, owner)
        records = self.records()
        self.assertEqual(len(records), 2)
        self.assertEqual({record['provenance']['harness'] for record in records}, {'claude', 'codex'})
        for record in records:
            coverage = record['source']['coverage']
            self.assertTrue(coverage['reference_only'])
            self.assertFalse(coverage['full_page'])
            self.assertIn('not page coverage', coverage['limit'])
            if record['provenance']['harness'] == 'codex':
                self.assertIn('L470:', record['source']['text'])
                self.assertIn('Total lines: 800', record['source']['text'])
            else:
                self.assertIsNone(coverage['requested_length'])
                self.assertNotEqual(coverage['output_characters'], 1000000)

    def test_raw_and_unspecified_copilot_length_preserve_exact_tool_output(self):
        for index, args in enumerate(({'url': URL}, {'url': URL, 'raw': True, 'start_index': 40})):
            owner = native('copilot', args=args, call=f'raw-{index}')
            self.assertIsNone(invoke('copilot', 'PreToolUse', owner))
            self.assertIsNone(self.complete('copilot', owner, '<html>Exact raw tool text</html>'))
        self.assertEqual(len(self.records()), 2)
        self.assertTrue(all(not record['source']['coverage']['full_page'] for record in self.records()))
        for record in self.records():
            self.assertEqual(record['source']['text'], '<html>Exact raw tool text</html>')
            self.assertIsNone(record['source']['coverage']['requested_length'])

    def test_terminal_parse_failure_releases_only_the_matching_owner_lease(self):
        owner = native('claude')
        self.assertIsNone(invoke('claude', 'PreToolUse', owner))
        invalid = native_result('claude', url='https://[malformed')
        with mock.patch('sys.stderr', new_callable=io.StringIO):
            invoke('claude', 'PostToolUse', {
                **native('claude', call='foreign'), 'tool_response': invalid})
        self.assertIn('already in flight', reason(invoke(
            'claude', 'PreToolUse', native('claude', call='waiting'))))
        with mock.patch('sys.stderr', new_callable=io.StringIO) as errors:
            invoke('claude', 'PostToolUse', {**owner, 'tool_response': invalid})
        self.assertTrue(errors.getvalue())
        recovery = native('claude', call='recovery')
        self.assertIsNone(invoke('claude', 'PreToolUse', recovery))
        self.assertIsNone(self.complete('claude', recovery))
        self.assertEqual(len(self.records()), 1)

    def test_run_cache_does_not_promote_private_questions_or_launch_distillers(self):
        self.preferences['docs-cache'] = True
        owner = native('claude', args={'url': URL, 'prompt': 'Private project-specific question?'})
        self.assertIsNone(invoke('claude', 'PreToolUse', owner))
        self.assertIsNone(self.complete('claude', owner, 'Private response'))
        self.assertEqual(len(self.records()), 1)
        for path in (self.folder / 'cache').rglob('*'):
            if path.is_file():
                text = path.read_text()
                self.assertNotIn('Private project-specific', text)
                self.assertNotIn('Private response', text)
        self.assertEqual(docs_cache.fresh_facts(docs_cache.cache_key(URL, None)), [])

    def test_existing_appropriate_public_facts_remain_reusable(self):
        self.preferences['docs-cache'] = True
        docs_cache.store_fact(docs_cache.cache_key(URL, None), URL, 'Public documented default.',
                              'claude', source={'reference_only': True, 'question': 'What is the default?'})
        output = invoke('claude', 'PreToolUse', native('claude'))
        self.assertIn('Public documented default.', reason(output))
        self.assertEqual(self.states(), [])
        self.assertIsNone(invoke('claude', 'PreToolUse', native('claude', call='exact-repeat')))
        self.assertEqual(len(self.states()), 1)

    def test_feature_opt_out_restores_global_behavior_without_resolving_context(self):
        self.preferences.update({'review-research-cache': False, 'docs-cache': True})
        docs_cache.store_fact(docs_cache.cache_key(URL, None), URL, 'global fact', 'copilot', length=5000)
        self.assertIn('global fact', reason(invoke('copilot', 'PreToolUse', native('copilot'))))
        self.resolver.assert_not_called()
        self.assertFalse(Path(self.context['directory']).exists())
        with mock.patch.object(docs_cache, 'start_distiller') as start:
            self.complete('copilot', native('copilot'))
        start.assert_called_once()

    def test_missing_child_call_or_context_fails_open_without_global_publication(self):
        self.preferences['docs-cache'] = True
        for harness in ('claude', 'codex', 'copilot'):
            with self.subTest(harness=harness):
                data = native(harness)
                data.pop('toolCallId' if harness == 'copilot' else 'tool_use_id')
                with mock.patch.object(sys, 'stderr', io.StringIO()):
                    output = invoke(harness, 'PreToolUse', data)
                    self.assertIn('unavailable', str(output))
                    self.assertNotIn('permissionDecision', str(output))
                    self.complete(harness, data, 'must stay private')
        self.assertEqual(self.records(), [])
        with mock.patch.dict(sys.modules, {'review_context': None}), \
                mock.patch.object(sys, 'stderr', io.StringIO()):
            self.assertIn('unavailable', str(invoke('copilot', 'PreToolUse', native('copilot'))))
        self.resolver.side_effect = RuntimeError('registry unavailable')
        with mock.patch.object(sys, 'stderr', io.StringIO()):
            self.assertIn('unavailable', str(invoke('copilot', 'PreToolUse', native('copilot'))))
        self.resolver.side_effect = None
        self.resolver.return_value = None
        self.assertIsNone(invoke('copilot', 'PreToolUse', native('copilot')))

    def test_malformed_or_unavailable_state_never_denies_native_work(self):
        owner = native('copilot')
        invoke('copilot', 'PreToolUse', owner)
        state = self.states()[0]
        state.write_text('{bad json')
        with mock.patch.object(sys, 'stderr', io.StringIO()):
            output = invoke('copilot', 'PreToolUse', native('copilot', call='retry'))
        self.assertIn('unavailable', str(output))
        self.assertNotIn('permissionDecision', str(output))
        self.assertIsNone(invoke('copilot', 'PreToolUse', native('copilot', call='other-request', args={'url': URL + '&other=1'})))
        with mock.patch.object(review_research, '_directory', side_effect=PermissionError('unreadable')), \
                mock.patch.object(sys, 'stderr', io.StringIO()):
            output = invoke('copilot', 'PreToolUse', native('copilot', call='unavailable'))
        self.assertIn('unavailable', str(output))
        self.assertNotIn('permissionDecision', str(output))

    def test_corrupt_future_lease_is_unavailable_not_an_unbounded_denial(self):
        owner = native('copilot')
        invoke('copilot', 'PreToolUse', owner)
        path = self.states()[0]
        state = json.loads(path.read_text())
        state['lease']['expires_at'] += 10000000
        path.write_text(json.dumps(state))
        with mock.patch.object(sys, 'stderr', io.StringIO()):
            output = invoke('copilot', 'PreToolUse', native('copilot', call='retry'))
        self.assertIn('unavailable', str(output))
        self.assertNotIn('permissionDecision', str(output))

    def test_contended_lock_leaves_native_permission_unchanged(self):
        invoke('copilot', 'PreToolUse', native('copilot'))
        lock_path = next(Path(self.context['directory']).glob('*.lock'))
        with lock_path.open('r+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with mock.patch.object(review_research, 'LOCK_SECONDS', 0), \
                    mock.patch.object(sys, 'stderr', io.StringIO()):
                output = invoke('copilot', 'PreToolUse', native('copilot', call='locked'))
        self.assertIn('unavailable', str(output))
        self.assertNotIn('permissionDecision', str(output))
        self.assertIn('already in flight', reason(invoke('copilot', 'PreToolUse', native('copilot', call='unlocked'))))

    def test_oversized_capture_releases_owner_and_never_serves_partial_source(self):
        owner = native('copilot')
        invoke('copilot', 'PreToolUse', owner)
        with mock.patch.object(review_research, 'MAX_RECORD_BYTES', 4096), \
                mock.patch.object(sys, 'stderr', io.StringIO()):
            output = self.complete('copilot', owner, 'x' * 4096)
        self.assertIn('unavailable', str(output))
        self.assertEqual(self.records(), [])
        recovery = native('copilot', call='recovery')
        self.assertIsNone(invoke('copilot', 'PreToolUse', recovery))
        self.assertIsNone(self.complete('copilot', recovery, 'small complete output'))
        self.assertEqual(self.records()[0]['source']['text'], 'small complete output')

    def test_private_files_and_symlinked_state_failure(self):
        owner = native('claude')
        invoke('claude', 'PreToolUse', owner)
        self.complete('claude', owner)
        directory = Path(self.context['directory'])
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertTrue(all(path.stat().st_mode & 0o777 == 0o600 for path in directory.iterdir()))
        state = self.states()[0]
        control = invoke('claude', 'PreToolUse', native('claude', agent='regular-reader', call='control'))
        self.assertIn('The default is false.', reason(control))
        original = state.read_bytes()
        state.unlink()
        target = self.folder / 'outside'
        target.write_bytes(original)
        state.symlink_to(target)
        with mock.patch.object(sys, 'stderr', io.StringIO()):
            output = invoke('claude', 'PreToolUse', native('claude', call='symlink'))
        self.assertIn('unavailable', str(output))
        self.assertEqual(target.read_bytes(), original)

    def test_unmatched_sources_and_arbitrary_tools_do_not_publish(self):
        for harness in ('claude', 'codex'):
            owner = native(harness)
            invoke(harness, 'PreToolUse', owner)
            output = invoke(harness, 'PostToolUse', {
                **owner, 'tool_response': native_result(harness, url=URL.replace('/v3/', '/v4/')),
            })
            self.assertIsNone(output)
        arbitrary = {**native('copilot'), 'toolName': 'write_agent',
                     'toolResult': native_result('copilot', 'reviewer opinion')}
        self.assertIsNone(invoke('copilot', 'PreToolUse', arbitrary))
        self.assertIsNone(invoke('copilot', 'PostToolUse', arbitrary))
        self.assertEqual(self.records(), [])

    def test_host_phase_and_identity_do_not_cross_owner_or_bypass_state(self):
        owner = native('claude')
        invoke('claude', 'PreToolUse', owner)
        self.complete('claude', owner)
        self.assertIsNone(invoke('copilot', 'PreToolUse', native('copilot')))
        self.assertIsNone(invoke('codex', 'PreToolUse', native('codex')))
        self.assertIn('run-scoped', reason(invoke('claude', 'PreToolUse', native('claude', call='hit'))))
        self.context.update(role='report-adjudicator', packet_identity='packet-two')
        self.assertIn('run-scoped', reason(invoke('claude', 'PreToolUse', native('claude', call='adjudicator'))))
        self.context['run_id'] = 'different-phase'
        self.assertIsNone(invoke('claude', 'PreToolUse', native('claude', call='phase')))

    @pytest.mark.process
    def test_concurrent_native_hook_processes_reserve_only_one_fetch(self):
        code = (
            'import json,sys,types; import docs_cache,review_context,review_research\n'
            'review_research.LOCK_SECONDS=5\n'
            'packet=json.loads(sys.stdin.readline())\n'
            'sys.modules["review_context"]=types.SimpleNamespace('
            'resolve=lambda data,harness=None:packet["context"],native_identity=review_context.native_identity)\n'
            'docs_cache.enabled=lambda feature,data:feature=="review-research-cache"\n'
            'docs_cache.start_distiller=lambda job:(_ for _ in ()).throw(AssertionError("no model"))\n'
            'harness=packet["harness"]; event=packet["event"]; data=packet["data"]\n'
            'output=(docs_cache.copilot_pre(data) if event=="PreToolUse" else docs_cache.copilot_post(data)) '
            'if harness=="copilot" else docs_cache.native_hook(harness,event,data)\n'
            'print(json.dumps(output))\n'
        )
        env = {**os.environ, 'PYTHONPATH': str(Path(docs_cache.__file__).parent)}
        for harness in ('claude', 'codex', 'copilot'):
            with self.subTest(harness=harness):
                workers = []
                try:
                    for index in range(2):
                        process = subprocess.Popen([sys.executable, '-c', code], stdin=subprocess.PIPE,
                                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
                        workers.append(process)
                        packet = {'context': self.context, 'harness': harness, 'event': 'PreToolUse',
                                  'data': native(harness, call=f'process-{index}', agent=f'worker-{index}')}
                        process.stdin.write(json.dumps(packet) + '\n')
                        process.stdin.flush()
                    outputs = []
                    for process in workers:
                        stdout, stderr = process.communicate(timeout=10)
                        self.assertEqual(process.returncode, 0, stderr)
                        self.assertFalse(stderr, stderr)
                        outputs.append(json.loads(stdout))
                finally:
                    for process in workers:
                        if process.poll() is None:
                            process.kill()
                            process.wait(timeout=10)
                self.assertEqual(outputs.count(None), 1, outputs)
                denied = next(output for output in outputs if output is not None)
                self.assertIn('already in flight', reason(denied))
                index = outputs.index(None)
                owner = native(harness, call=f'process-{index}', agent=f'worker-{index}')
                field = 'toolResult' if harness == 'copilot' else 'tool_response'
                packet = {'context': self.context, 'harness': harness, 'event': 'PostToolUse',
                          'data': {**owner, field: native_result(harness)}}
                completed = subprocess.run([sys.executable, '-c', code], input=json.dumps(packet) + '\n',
                                           capture_output=True, text=True, timeout=10, env=env, check=True)
                self.assertEqual(json.loads(completed.stdout), None)
                self.assertIn('The default is false.', reason(invoke(
                    harness, 'PreToolUse', native(harness, agent='independent-reader', call='read'))))


if __name__ == '__main__':
    unittest.main()
