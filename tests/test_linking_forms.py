"""Merged identical spellings, concurrent index pages and isolated linking groups. Scripted transports only."""
import json
import threading
import time

import httpx

from backend.ai.client import ModelClient
from backend.ai.config import Settings
from backend.ai.linking import form_units, link_registry, resolve_group
from tests.test_bounded_linking import assignment, candidate, ledger


def occurrence(text, ident, role='Protocol', page=1, context=None):
    c = candidate(text, context or f'{text} appears on page {page}.', ident)
    return {**c, 'role': role, 'page': page}


def client_for(callback, cache=None, **settings):
    lock, state = threading.Lock(), {'active': 0, 'peak': 0, 'calls': []}
    def reply(request):
        payload = json.loads(json.loads(request.content)['messages'][1]['content'])
        with lock:
            state['active'] += 1
            state['peak'] = max(state['peak'], state['active'])
            state['calls'].append(payload)
        try:
            answer = callback(payload)
            if answer is None:
                return httpx.Response(200, json={'choices': [{'finish_reason': 'length', 'message': {'content': '{'}}]})
            return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(answer)}}]})
        finally:
            with lock:
                state['active'] -= 1
    client = ModelClient(Settings(api_key='fixture-key', **settings), httpx.MockTransport(reply), cache)
    client.state = state
    return client


def test_case_variants_merge_except_abbreviation_like_spellings():
    items = [occurrence('Full analysis set', 'f1'), occurrence('full analysis set', 'f2', role='SAP', page=2),
             occurrence('FULL ANALYSIS SET', 'f3', page=3), occurrence('eGFR', 'e1'), occurrence('EGFR', 'e2')]
    units = form_units(items)
    assert [u['text'] for u in units] == ['Full analysis set', 'eGFR', 'EGFR']
    assert units[0]['occurrences'] == 3 and units[0]['other_spellings'] == ['full analysis set', 'FULL ANALYSIS SET']
    project = {'id': 'fixture'}
    link_registry(project, items[:3], client_for(lambda p: {'assignments': [
        assignment(c, 'new:fas', 'full analysis set') for c in p['candidates']]}), {})
    concept, = project['concepts']
    assert concept['aliases'] == [] and {m['concept_id'] for m in project['mentions']} == {concept['id']}


def test_uncertain_evidence_check_keeps_matched_concept_with_unresolved_occurrences():
    items = [occurrence('Full analysis set', 'f1'), occurrence('Full analysis set', 'f2', role='SAP', page=2)]
    concepts, reps = ledger(1)
    def reply(p):
        uncertain = p['phase'] == 'evidence_page'
        return {'assignments': [assignment(c, p['ledger'][0]['id'], 'Target group', uncertain) for c in p['candidates']]}
    result = resolve_group(form_units(items), concepts, reps, client_for(reply), {})
    assert result[0]['group_id'] == 'concept-0' and result[0]['hold'] == 'match'
    assert result[0]['reason'].startswith("Matched to existing concept 'Target group'")
    assert 'different meanings' not in result[0]['reason']


def test_index_page_uncertainty_holds_under_the_named_concept_or_falls_through_to_creation():
    concepts, reps = ledger(1)
    unit = form_units([occurrence('Study end date', 's1'), occurrence('SED', 's2')])
    phases = []
    def reply(p):
        phases.append(p['phase'])
        if p['phase'] == 'index_page':
            # The model names L1 for the first form but is unsure; the second is "related, not on this page".
            return {'assignments': [assignment(c, p['ledger'][0]['id'] if c['text'] == 'Study end date' else 'new:none',
                                               'Target group' if c['text'] == 'Study end date' else c['text'], True)
                                    for c in p['candidates']]}
        return {'assignments': [assignment(c, 'new:' + c['text'], c['text']) for c in p['candidates']]}
    held, created = resolve_group(unit, concepts, reps, client_for(reply), {})
    assert held['group_id'] == 'concept-0' and held['hold'] == 'match' and 'on the index' in held['reason']
    assert created['group_id'] == 'new:SED' and not created['ambiguous']
    assert phases == ['index_page', 'new_groups']  # No evidence check for a held match; the unmatched form is created.


def test_identical_spellings_merge_with_diverse_contexts():
    items = [occurrence('CAB LA', 'p1'), occurrence('CAB LA', 'p1b'), occurrence('CAB LA', 'p7', page=7),
             occurrence('CAB LA', 's3', role='SAP', page=3), occurrence('cab la', 'lower'),
             *[occurrence('CAB LA', f'x{i}', page=20 + i) for i in range(6)]]
    units = form_units(items)
    assert [u['text'] for u in units] == ['CAB LA', 'cab la']
    merged = units[0]
    assert merged['id'] == 'p1' and merged['occurrences'] == 10 and len(merged['members']) == 10
    roles_pages = [(o['role'], o['page']) for o in merged['other_contexts']]
    assert roles_pages[0] == ('SAP', 3) and len(roles_pages) == 4 and ('Protocol', 7) in roles_pages


def merge_everything(p):
    return {'assignments': [assignment(c, 'new:cab', 'CAB LA', ambiguous=False) for c in p['candidates']]}


def test_one_decision_applies_to_every_occurrence_of_a_merged_form():
    items = [occurrence('CAB LA', f'm{i}', page=i) for i in range(5)] + [occurrence('Arm B', 'b')]
    project, run = {'id': 'fixture'}, {}
    client = client_for(lambda p: {'assignments': [assignment(c, 'new:' + c['text'], c['text']) for c in p['candidates']]})
    link_registry(project, items, client, run)
    assert len(client.state['calls']) == 1 and len(client.state['calls'][0]['candidates']) == 2
    assert [m['id'] for m in project['mentions']] == [c['id'] for c in items]
    cab = {m['concept_id'] for m in project['mentions'] if m['text'] == 'CAB LA'}
    assert len(cab) == 1 and run['linking_progress']['forms_total'] == 2


def test_flagged_or_conflicting_merged_form_stays_one_concept_with_unresolved_occurrences():
    items = [occurrence('Step 2', 'a', page=1), occurrence('Step 2', 'b', role='SAP', page=9)]
    project = {'id': 'fixture'}
    flagged = client_for(lambda p: {'assignments': [assignment(c, 'new:step', 'Step 2', ambiguous=True) for c in p['candidates']]})
    link_registry(project, items, flagged, {})
    assert len(project['concepts']) == 1 and not project['concepts'][0]['confirmed']
    assert len({m['concept_id'] for m in project['mentions']}) == 1
    assert all(m['status'] == 'unresolved' and 'different meanings' in m['model_reason'] for m in project['mentions'])
    concepts, reps = ledger(1)
    unit = form_units(items)[0]
    # An unknown ledger reference is a program-detected problem; the form is held for review, never merged.
    conflicted = client_for(lambda p: {'assignments': [assignment(c, 'L999', 'Target group') for c in p['candidates']]})
    result = resolve_group([unit], concepts, reps, conflicted, {})
    assert result[0]['ambiguous'] and result[0]['group_id'].startswith('new:uncertain-')


def test_failed_group_is_isolated_after_retries(tmp_path):
    items = [occurrence('Arm A', 'a'), occurrence('Arm B', 'b')]
    fails = {'Arm B': 2}
    def reply(p):
        name = p['candidates'][0]['text']
        if fails.get(name):
            fails[name] -= 1
            return None
        return {'assignments': [assignment(c, 'new:' + c['text'], c['text']) for c in p['candidates']]}
    project, run = {'id': 'fixture'}, {}
    client = client_for(reply, tmp_path, link_batch_size=1, retries=1)
    link_registry(project, items, client, run)
    assert [u['stage'] for u in run['unprocessed']] == ['linking'] and run['unprocessed'][0]['ranges'][0]['block_id'] == 'b'
    b = next(m for m in project['mentions'] if m['text'] == 'Arm B')
    assert b['model_link_status'] == 'ambiguous' and 'failed after retries' in b['model_reason']
    a = next(m for m in project['mentions'] if m['text'] == 'Arm A')
    assert a['model_link_status'] == 'supported'


def test_concurrent_index_pages_match_serial_decisions():
    concepts, reps = ledger()
    def reply(p):
        time.sleep(.01)
        target = next((x for x in p.get('ledger', []) if x['name'] == 'Target group'), None)
        return {'assignments': [assignment(c, target['id'] if target else 'new:none', 'Target group' if target else 'Alias Z')
                                for c in p['candidates']]}
    serial = resolve_group([candidate()], concepts, reps, client_for(reply), {})
    parallel_client = client_for(reply, concurrency=4)
    progress = {}
    parallel = resolve_group([candidate()], concepts, reps, parallel_client, progress)
    assert parallel == serial and parallel[0]['group_id'] == 'concept-239'
    assert parallel_client.state['peak'] > 1 and progress['index_pages_checked'] == progress['index_pages_current']


def test_larger_link_budget_needs_fewer_index_pages():
    concepts, reps = ledger()
    def reply(p):
        return {'assignments': [assignment(c) for c in p['candidates']]}
    default, larger = {}, {}
    resolve_group([candidate()], concepts, reps, client_for(reply), default)
    resolve_group([candidate()], concepts, reps, client_for(reply, link_input_chars=240000), larger)
    assert larger['index_pages_current'] < default['index_pages_current']


def test_group_retry_resends_only_the_failed_page(tmp_path):
    from backend.ai.concurrency import with_retries
    concepts, reps = ledger()
    sent, failed = [], []
    def reply(p):
        names = [x['name'] for x in p.get('ledger', [])]
        sent.append(tuple(names))
        if 'Target group' in names and not failed:
            failed.append(1)
            return None
        target = 'Target group' in names
        return {'assignments': [assignment(c, p['ledger'][-1]['id'] if target else 'new:none',
                                           'Target group' if target else 'Alias Z') for c in p['candidates']]}
    client = client_for(reply, tmp_path, retries=1)
    result = with_retries(client, lambda: resolve_group([candidate()], concepts, reps, client, {}))
    scans = [names for names in sent if names and 'Existing group 0' in names]
    assert len(scans) == 1  # The first page was accepted once and served from cache on the retry.
    assert sum('Target group' in names for names in sent) >= 2 and result[0]['group_id'] == 'concept-239'
