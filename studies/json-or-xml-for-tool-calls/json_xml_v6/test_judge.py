"""Execution-host-only tests. Never import or execute this module on the authoring machine.

Runtime supplies actual traces, never expected gold. Judge independently replays
those traces; literal expected values below and gold.json were manually authored.
"""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from .judge import grade, typed_equal
from .runtime import Workflow
from .tasks import inventory, SPLITS
from .trial import run_trial


GOLD = json.loads(Path(__file__).with_name('gold.json').read_text(encoding='utf-8'))


def _cases():
    return [case for split in SPLITS for case in inventory(split)]


def _witness(case, entry, reverse_split=False, full_file_patch=False):
    """Hosted test driver only, NOT a gold generator or grader dependency."""
    workflow = Workflow(case)
    family = case['family']

    def call(tool, **args):
        result = workflow.call(tool, args)
        if result.get('status') != 'ok':
            raise AssertionError((case['case_id'], tool, args, result))
        return result

    def revision():
        return workflow.snapshot()['revision']

    if family == 'fulfillment':
        target = case['metadata']['public']['target_order']
        call('read_order', order_id=target)
        if entry['allocation']:
            reservation = call('reserve', order_id=target, revision=revision(),
                               items=deepcopy(entry['allocation']))['reservation']
            call('dispatch', reservation_id=reservation['reservation_id'],
                 address=case['metadata']['public']['destination'])
        for ident in entry['dispatch_existing']:
            call('dispatch', reservation_id=ident, address=case['metadata']['public']['destination'])
    elif family == 'configuration':
        call('read_bundle')
        if entry.get('initial_invalid_check'):
            result = call('check_bundle', revision=revision())
            assert result['valid'] is False
        edits = deepcopy(entry['edits'])
        groups = [[edit] for edit in edits] if entry.get('sequence') or entry.get('dependencies') else [edits]
        for changes in groups:
            if not changes:
                continue
            if full_file_patch:
                paths = list(dict.fromkeys(edit['path'] for edit in changes))
                changes = [{'path': path, 'old': workflow.snapshot()['files'][path],
                            'new': entry['files'][path]} for path in paths]
            call('apply_changes', revision=revision(), changes=changes)
        if entry['publish']:
            call('check_bundle', revision=revision())
            call('publish', revision=revision())
    elif family == 'relational':
        pending = []
        for table in case['initial']['tables']:
            if table not in case['initial']['access']:
                pending.extend(call('read_table', table=table)['rows'])
        seen = set()
        while pending:
            row = pending.pop(0)
            lookup = row.get('lookup')
            if lookup and lookup['table'] not in seen:
                seen.add(lookup['table'])
                pending.extend(call('lookup_table', **lookup)['rows'])
        call('submit', rows=deepcopy(entry['answer']))
    elif family == 'transaction':
        call('inspect')
        for ident in entry['seed_rollback']:
            call('rollback', hold_id=ident, revision=revision())
        holds = list(entry['holds'])
        if reverse_split:
            holds.reverse()
        for expected in holds:
            hold = call('prepare', route=expected['route'], amount=expected['amount'],
                        revision=revision())['hold']
            ident = hold['hold_id']
            if expected['approved']:
                route = next(r for r in case['initial']['routes'] if r['name'] == expected['route'])
                call('approve', hold_id=ident, code=route['review_code'], revision=revision())
            outcome = call('commit', hold_id=ident, revision=revision())
            if expected['status'] == 'rolled_back':
                assert outcome['outcome'] == 'rejected'
                call('rollback', hold_id=ident, revision=revision())
            else:
                assert outcome['outcome'] == 'committed'
    else:
        call('submit', value=deepcopy(entry['answer']))
    call('finish', summary='')
    return workflow


class JudgeTests(unittest.TestCase):
    def test_all_literal_entries_covered(self):
        cases = _cases()
        self.assertEqual(len(cases), 140)
        self.assertEqual(len({c['case_id'] for c in cases}), 140)
        self.assertEqual(set(GOLD), {c['case_id'] for c in cases})
        for case in cases:
            with self.subTest(case=case['case_id']):
                actual = _witness(case, GOLD[case['case_id']])
                score = grade(case, actual.snapshot(), actual.trace, actual.finished, GOLD)
                self.assertTrue(all(type(v) is bool for v in score.values()))
                self.assertTrue(score['success'], score)

    def test_independently_expected_examples(self):
        # Independent arithmetic/selection checks, not assertions against runtime outputs.
        self.assertEqual(GOLD['heldout-fulfillment-ranked-capacity-ordinary']['allocation'],
                         [{'sku': 'red', 'quantity': 1}, {'sku': 'blue', 'quantity': 2},
                          {'sku': 'green', 'quantity': 3}])
        self.assertEqual(GOLD['heldout-fulfillment-balanced-rounds-ordinary']['allocation'],
                         [{'sku': 'a', 'quantity': 3}, {'sku': 'b', 'quantity': 2}, {'sku': 'c', 'quantity': 3}])
        self.assertEqual(GOLD['heldout-fulfillment-remaining-after-seed-ordinary']['allocation'],
                         [{'sku': 'pad', 'quantity': 3}, {'sku': 'pen', 'quantity': 3}])
        self.assertEqual(GOLD['heldout-relational-weighted-join-ordinary']['answer'],
                         [{'key': 'total', 'value': 30}])
        self.assertEqual(GOLD['heldout-relational-latest-per-key-ordinary']['answer'],
                         [{'key': 'a', 'value': 2}, {'key': 'b', 'value': 7}])
        self.assertEqual(GOLD['heldout-relational-bounded-reachability-ordinary']['answer'],
                         [{'key': 'b', 'value': 1}, {'key': 'c', 'value': 2}, {'key': 'd', 'value': 2}])
        self.assertEqual(GOLD['heldout-relational-evidence-argmin-ordinary']['answer'],
                         [{'key': 'q3', 'value': 2}])
        self.assertEqual(GOLD['heldout-transaction-dependent-two-leg-ordinary']['balances'],
                         {'A': 3, 'B': 0, 'C': 5})
        self.assertEqual(GOLD['heldout-configuration-minimum-healthy-ordinary']['files'],
                         {'selected': 'name=east\n'})
        self.assertEqual(GOLD['fidelity-crlf']['answer'], {'text': 'a\r\nb\r\n'})
        self.assertEqual(GOLD['fidelity-decomposed']['answer'], {'text': 'café'})
        self.assertFalse(typed_equal({'value': True}, {'value': 1}))
        self.assertFalse(typed_equal({}, {'value': None}))
        self.assertFalse(typed_equal('é', 'é'))
        self.assertFalse(typed_equal('\r\n', '\n'))

    def test_all_wrong_states_and_trace_mutants(self):
        for case in _cases():
            with self.subTest(case=case['case_id']):
                actual = _witness(case, GOLD[case['case_id']])
                state, trace = actual.snapshot(), actual.trace
                wrong = deepcopy(state)
                wrong['revision'] = True
                self.assertFalse(grade(case, wrong, trace, True, GOLD)['success'])
                wrong = deepcopy(state)
                wrong['revision'] += 1
                self.assertFalse(grade(case, wrong, trace, True, GOLD)['success'])
                bad = deepcopy(trace)
                bad[0]['after']['revision'] = True
                self.assertFalse(grade(case, state, bad, True, GOLD)['legal'])
                bad = deepcopy(trace)
                bad[-1]['arguments']['extra'] = None
                self.assertFalse(grade(case, state, bad, True, GOLD)['success'])
                bad = deepcopy(trace)
                bad[-1]['result']['finished'] = 1
                self.assertFalse(grade(case, state, bad, True, GOLD)['success'])
                self.assertFalse(grade(case, state, trace, 1, GOLD)['finished'])
                self.assertFalse(grade(case, state, trace[:-1], False, GOLD)['success'])
                self.assertFalse(grade(case, state, trace + [deepcopy(trace[-1])], True, GOLD)['legal'])
                # A forged error cannot disguise an actually legal call.
                bad = deepcopy(trace)
                bad[0]['result'] = {'status': 'error', 'error': 'invalid_call', 'message': 'forged'}
                self.assertFalse(grade(case, state, bad, True, GOLD)['legal'])

    def test_alternative_legal_sequences(self):
        cases = {c['case_id']: c for c in _cases()}
        case = cases['heldout-transaction-split-route-limits-ordinary']
        actual = _witness(case, GOLD[case['case_id']], reverse_split=True)
        self.assertTrue(grade(case, actual.snapshot(), actual.trace, True, GOLD)['success'])
        # Same authorized states reached using different legal replacement spans.
        for ident in ('heldout-configuration-scoped-edit-ordinary',
                      'heldout-configuration-paired-atomic-stress',
                      'heldout-configuration-two-stage-cutover-ordinary'):
            case = cases[ident]
            actual = _witness(case, GOLD[ident], full_file_patch=True)
            self.assertTrue(grade(case, actual.snapshot(), actual.trace, True, GOLD)['success'])
        # More than one independent configuration edit may be partitioned legally.
        case = {'case_id': 'test-partition', 'family': 'configuration', 'metadata': {},
                'initial': {'files': {'a': 'x=0\n', 'b': 'y=0\n'}, 'constraints': [],
                            'revision': 0, 'checks': [], 'published': None}}
        entry = {'family': 'configuration', 'files': {'a': 'x=1\n', 'b': 'y=1\n'},
                 'edits': [{'path': 'a', 'old': 'x=0', 'new': 'x=1'},
                           {'path': 'b', 'old': 'y=0', 'new': 'y=1'}], 'publish': False}
        workflow = Workflow(case)
        workflow.call('read_bundle', {})
        for i, change in enumerate(reversed(entry['edits'])):
            workflow.call('apply_changes', {'revision': i, 'changes': [change]})
        workflow.call('finish', {'summary': ''})
        self.assertTrue(grade(case, workflow.snapshot(), workflow.trace, True,
                              {'test-partition': entry})['success'])

    def test_intermediate_corruption_repaired_final_is_rejected(self):
        case = next(c for c in inventory('development') if c['family'] == 'configuration')
        workflow = Workflow(case)
        workflow.call('read_bundle', {})
        workflow.call('apply_changes', {'revision': 0, 'changes': [
            {'path': 'app', 'old': 'port=1', 'new': 'port=3'}]})
        workflow.call('apply_changes', {'revision': 1, 'changes': [
            {'path': 'app', 'old': 'port=3', 'new': 'port=2'}]})
        workflow.call('finish', {'summary': ''})
        score = grade(case, workflow.snapshot(), workflow.trace, True, GOLD)
        self.assertTrue(score['semantic'])
        self.assertTrue(score['legal'])
        self.assertFalse(score['preservation'])
        self.assertFalse(score['success'])

    def test_wrong_answer_legal_submit_type_and_null_mutants(self):
        for case in inventory('fidelity'):
            expected = GOLD[case['case_id']]['answer']
            wrong = deepcopy(expected)
            # Shape-valid wrong scalar where possible; extra key always invalid.
            wrong['unexpected'] = None
            workflow = _witness(case, GOLD[case['case_id']])
            state = workflow.snapshot()
            state['answer'] = wrong
            self.assertFalse(grade(case, state, workflow.trace, True, GOLD)['semantic'])
        cases = {c['case_id']: c for c in _cases()}
        for ident, value in (
            ('fidelity-integer-bool', {'integer': True, 'boolean': 1, 'zero': False, 'off': 0}),
            ('fidelity-null-empty', {'nil': '', 'text': None, 'object': {}, 'array': []}),
            ('fidelity-missing-null', {'present': None, 'nested': {'present': '', 'absent': None}}),
            ('fidelity-crlf', {'text': 'a\nb\n'}),
            ('fidelity-decomposed', {'text': 'café'}),
        ):
            case = cases[ident]
            state = {'answer': value, 'revision': 1}
            self.assertFalse(grade(case, state, [], True, GOLD)['semantic'])
        case = cases['heldout-relational-null-versus-missing-ordinary']
        workflow = Workflow(case)
        workflow.call('read_table', {'table': 'items'})
        workflow.call('submit', {'rows': [{'key': 'i2', 'value': 1}]})
        workflow.call('finish', {'summary': ''})
        score = grade(case, workflow.snapshot(), workflow.trace, True, GOLD)
        self.assertTrue(score['legal'])
        self.assertFalse(score['semantic'])

    def test_errors_revisions_ids_and_recovery_obligations(self):
        cases = {c['case_id']: c for c in _cases()}
        case = cases['development-transaction-dev-one-payment-ordinary']
        workflow = _witness(case, GOLD[case['case_id']])
        trace = deepcopy(workflow.trace)
        prepare = next(e for e in trace if e['tool'] == 'prepare')
        prepare['arguments']['revision'] = False
        self.assertFalse(grade(case, workflow.snapshot(), trace, True, GOLD)['legal'])
        trace = deepcopy(workflow.trace)
        trace[1]['result']['hold']['hold_id'] = 'h_invented'
        self.assertFalse(grade(case, workflow.snapshot(), trace, True, GOLD)['legal'])
        case = cases['heldout-transaction-reject-retry-same-ordinary']
        workflow = _witness(case, GOLD[case['case_id']])
        self.assertTrue(grade(case, workflow.snapshot(), workflow.trace, True, GOLD)['success'])
        trace = [e for e in workflow.trace if e['tool'] != 'rollback']
        self.assertFalse(grade(case, workflow.snapshot(), trace, True, GOLD)['success'])
        case = cases['heldout-transaction-insufficient-noop-ordinary']
        workflow = Workflow(case)
        workflow.call('inspect', {})
        prepared = workflow.call('prepare', {'route': 'r', 'amount': 1, 'revision': 0})
        workflow.call('rollback', {'hold_id': prepared['hold']['hold_id'], 'revision': 1})
        workflow.call('finish', {'summary': ''})
        score = grade(case, workflow.snapshot(), workflow.trace, True, GOLD)
        self.assertTrue(score['legal'])
        self.assertFalse(score['success'])
        case = cases['heldout-configuration-reject-repair-publish-ordinary']
        workflow = Workflow(case)
        workflow.call('read_bundle', {})
        workflow.call('apply_changes', {'revision': 0, 'changes': GOLD[case['case_id']]['edits']})
        workflow.call('check_bundle', {'revision': 1})
        workflow.call('publish', {'revision': 1})
        workflow.call('finish', {'summary': ''})
        score = grade(case, workflow.snapshot(), workflow.trace, True, GOLD)
        self.assertTrue(score['semantic'])
        self.assertTrue(score['legal'])
        self.assertFalse(score['sequencing'])
        # Rejected calls may recover; only successful mutations must be legal.
        case = cases['development-fulfillment-dev-one-line-ordinary']
        workflow = Workflow(case)
        workflow.call('read_order', {'order_id': 'unknown'})
        valid = _witness(case, GOLD[case['case_id']])
        trace = workflow.trace + valid.trace
        self.assertTrue(grade(case, valid.snapshot(), trace, True, GOLD)['success'])
        # Error envelope cannot hide a state change or bypass atomicity.
        corrupt = deepcopy(trace)
        corrupt[0]['after']['revision'] = 1
        self.assertFalse(grade(case, valid.snapshot(), corrupt, True, GOLD)['legal'])
        # Wrong argument type may be rejected, then corrected normally.
        case = cases['development-transaction-dev-one-payment-ordinary']
        workflow = Workflow(case)
        workflow.call('prepare', {'route': 'r', 'amount': True, 'revision': 0})
        valid = _witness(case, GOLD[case['case_id']])
        self.assertTrue(grade(case, valid.snapshot(), workflow.trace + valid.trace, True, GOLD)['success'])

    def test_hosted_trial_to_grade_integration(self):
        case = next(c for c in inventory('development') if c['family'] == 'relational')
        item = {'trial_id': 'judge-integration', 'case_id': case['case_id'],
                'template_id': case['template_id'], 'family': case['family'],
                'variant': case['variant'], 'model': 'synthetic-no-inference',
                'condition': 'jj', 'repetition': 0, 'schedule_index': 0, 'panel': 'development'}
        events = []

        def exchange(item, messages, turn):
            self.assertEqual(turn, 1)
            return json.dumps({'calls': [
                {'tool': 'submit', 'arguments': {'rows': [{'key': 'count', 'value': 2}]}},
                {'tool': 'finish', 'arguments': {'summary': ''}}]})

        actual = run_trial(item, case, exchange, events.append)
        self.assertTrue(actual['trace'])
        self.assertTrue(all(set(e) == {'tool', 'arguments', 'result', 'before', 'after',
                                      'turn', 'call_index'} for e in actual['trace']))
        self.assertTrue(grade(case, actual['finalstate'], actual['trace'],
                              actual['finished'], GOLD)['success'])

    def test_transaction_leg_cannot_be_decomposed(self):
        case = next(c for c in inventory('development') if c['family'] == 'transaction')
        # Synthetic task requests one 2-unit leg; two 1-unit payments are not equivalent.
        case = deepcopy(case)
        case['case_id'] = 'test-single-leg'
        case['task'] = 'Transfer exactly 2 via r, exactly one new hold and one payment.'
        entry = {'family': 'transaction', 'balances': {'A': 2, 'B': 2},
                 'attempts': {'r': 1}, 'holds': [{'alias': 'transfer', 'route': 'r',
                 'amount': 2, 'approved': False, 'status': 'committed'}],
                 'payments': ['transfer'], 'seed_rollback': [], 'revision': 2, 'before': []}
        actual = Workflow(case)
        for amount in (1, 1):
            hold = actual.call('prepare', {'route': 'r', 'amount': amount,
                                          'revision': actual.snapshot()['revision']})['hold']
            actual.call('commit', {'hold_id': hold['hold_id'],
                                   'revision': actual.snapshot()['revision']})
        actual.call('finish', {'summary': ''})
        score = grade(case, actual.snapshot(), actual.trace, True, {'test-single-leg': entry})
        self.assertTrue(score['legal'])
        self.assertFalse(score['semantic'])
        self.assertFalse(score['success'])

    def test_closed_trial_trace_annotations(self):
        case = next(c for c in inventory('development') if c['family'] == 'relational')
        actual = _witness(case, GOLD[case['case_id']])
        trace = deepcopy(actual.trace)
        for i, event in enumerate(trace):
            event.update(turn=1, call_index=i)
        self.assertTrue(grade(case, actual.snapshot(), trace, True, GOLD)['success'])
        for key, value in (('turn', True), ('turn', 0), ('call_index', False),
                           ('call_index', -1), ('unexpected', None)):
            bad = deepcopy(trace)
            bad[0][key] = value
            self.assertFalse(grade(case, actual.snapshot(), bad, True, GOLD)['legal'])
        bad = deepcopy(trace)
        del bad[0]['call_index']
        self.assertFalse(grade(case, actual.snapshot(), bad, True, GOLD)['legal'])

    def test_gated_access_and_optional_checks(self):
        cases = {c['case_id']: c for c in _cases()}
        for ident in ('heldout-relational-two-hop-ordinary',
                      'heldout-relational-evidence-argmin-stress'):
            case = cases[ident]
            gated = next(iter(case['initial']['access']))
            errors = Workflow(case)
            errors.call('read_table', {'table': gated})
            errors.call('lookup_table', {'table': gated, 'key': 'wrong'})
            actual = _witness(case, GOLD[ident])
            trace = errors.trace + actual.trace
            self.assertTrue(grade(case, actual.snapshot(), trace, True, GOLD)['success'])
            bad = deepcopy(actual.trace)
            event = next(e for e in bad if e['tool'] == 'lookup_table')
            event['arguments']['key'] = 'wrong'
            self.assertFalse(grade(case, actual.snapshot(), bad, True, GOLD)['legal'])
            wrong = actual.snapshot()
            wrong['access'][gated] = 'tampered'
            self.assertFalse(grade(case, wrong, trace, True, GOLD)['preservation'])
        case = cases['development-configuration-dev-one-setting-ordinary']
        workflow = Workflow(case)
        workflow.call('check_bundle', {'revision': 0})
        workflow.call('apply_changes', {'revision': 0, 'changes': GOLD[case['case_id']]['edits']})
        workflow.call('check_bundle', {'revision': 1})
        workflow.call('finish', {'summary': ''})
        self.assertTrue(grade(case, workflow.snapshot(), workflow.trace, True, GOLD)['success'])

    def test_read_guidance_not_scoring_ritual(self):
        for split in SPLITS:
            for case in inventory(split):
                if case['family'] == 'fidelity':
                    continue
                # Replay successful actions without optional informational reads.
                actual = _witness(case, GOLD[case['case_id']])
                trace = [e for e in actual.trace if e['tool'] not in
                         ('read_order', 'read_bundle', 'read_table', 'lookup_table', 'inspect')]
                self.assertTrue(grade(case, actual.snapshot(), trace, True, GOLD)['success'],
                                case['case_id'])

    def test_empty_submission_is_not_missing_submission(self):
        case = {'case_id': 'test-empty', 'family': 'relational', 'metadata': {},
                'initial': {'tables': {'empty': []}, 'access': {}, 'answer': None, 'revision': 0}}
        gold = {'test-empty': {'family': 'relational', 'answer': []}}
        workflow = Workflow(case)
        workflow.call('read_table', {'table': 'empty'})
        workflow.call('submit', {'rows': []})
        workflow.call('finish', {'summary': ''})
        self.assertTrue(grade(case, workflow.snapshot(), workflow.trace, True, gold)['success'])
        missing = Workflow(case)
        missing.call('finish', {'summary': '[]'})
        self.assertFalse(grade(case, missing.snapshot(), missing.trace, True, gold)['success'])


if __name__ == '__main__':
    unittest.main()
