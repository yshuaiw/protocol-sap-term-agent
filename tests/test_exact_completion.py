"""Exact-form completion after linking (D29). Deterministic; it does not measure recall or label precision."""
import copy

from backend.ai.completion import complete_exact_forms
from backend.revisions import preview


def concept(cid, name, confirmed=True):
    return {'id': cid, 'name': name, 'category': 'label', 'aliases': [], 'confirmed': confirmed}


def mention(block, start, text, cid, status='confirmed'):
    return {'id': f'm-{block}-{start}', 'doc_id': 'd1', 'role': 'SAP', 'page': 1, 'region': 'body', 'block_id': block,
            'start': start, 'end': start + len(text), 'text': text, 'context': '', 'concept_id': cid, 'candidates': [cid],
            'status': status, 'manual': False, 'review_origin': 'model'}


def project(texts, concepts, mentions):
    blocks = [{'id': f'b{i}', 'page': 1, 'region': 'body', 'text': t} for i, t in enumerate(texts)]
    return {'revision': 1, 'documents': [{'id': 'd1', 'role': 'SAP', 'blocks': blocks}], 'concepts': concepts, 'mentions': mentions}


def added(p):
    return [m for m in p['mentions'] if m.get('link_basis') == 'exact_form']


def test_single_owner_forms_are_completed_with_case_whitespace_and_compound_rules():
    texts = ['The FAS includes all patients.',
             'Results in the FAS and the Full analysis\nset; fas is lowercase.',
             'A non-FAS sensitivity set and placebo-controlled design.']
    p = project(texts, [concept('c1', 'Full analysis set')],
                [mention('b0', 4, 'FAS', 'c1'), mention('b1', texts[1].index('Full'), 'Full analysis\nset', 'c1')])
    before = copy.deepcopy(p['mentions'])
    summary = complete_exact_forms(p)
    new = added(p)
    assert p['mentions'][:2] == before  # Existing mentions are untouched.
    assert [(m['block_id'], m['text']) for m in new] == [('b1', 'FAS')]  # "fas" (case) and "non-FAS" (compound) skipped.
    assert new[0]['status'] == 'confirmed' and new[0]['review_origin'] == 'program' and new[0]['concept_id'] == 'c1'
    assert new[0]['context'] == texts[1] and texts[1][new[0]['start']:new[0]['end']] == 'FAS'
    assert summary == {'added': 1, 'confirmed': 1, 'unresolved': 0, 'skipped_forms': []}


def test_whitespace_variants_and_longer_forms_win():
    texts = ['Treatment Arm A was defined.', 'Patients in Treatment\nArm A and Arm A.']
    p = project(texts, [concept('c1', 'Treatment Arm A'), concept('c2', 'Arm A')],
                [mention('b0', 0, 'Treatment Arm A', 'c1'), mention('b1', texts[1].rindex('Arm A'), 'Arm A', 'c2')])
    complete_exact_forms(p)
    assert [(m['text'], m['concept_id']) for m in added(p)] == [('Treatment\nArm A', 'c1')]  # Nested "Arm A" not added.


def test_flagged_or_shared_forms_are_added_unresolved():
    texts = ['CEA reviews events.', 'The CEA charter.', 'dapagliflozin 10 mg', 'take dapagliflozin 10 mg', 'more dapagliflozin 10 mg']
    p = project(texts, [concept('c1', 'CEA Committee'), concept('c2', 'Clinical Event Adjudication'), concept('c3', 'Dapagliflozin group')],
                [mention('b0', 0, 'CEA', 'c1'), mention('b1', 4, 'CEA', 'c2'), mention('b2', 0, 'dapagliflozin 10 mg', 'c3', 'unresolved')])
    summary = complete_exact_forms(p)
    by_text = {m['block_id']: m for m in added(p)}
    assert set(by_text) == {'b3', 'b4'}  # CEA occurs only where already linked.
    assert all(m['status'] == 'unresolved' and m['concept_id'] == 'c3' for m in by_text.values())
    p2 = project(['CEA reviews events.', 'The CEA charter.', 'CEA again.'], p['concepts'],
                 [mention('b0', 0, 'CEA', 'c1'), mention('b1', 4, 'CEA', 'c2')])
    complete_exact_forms(p2)
    shared, = added(p2)
    assert shared['status'] == 'unresolved' and shared['concept_id'] is None and shared['candidates'] == ['c1', 'c2']
    assert summary['unresolved'] == 2


def test_generic_single_words_need_the_name_a_marked_token_or_repeated_links():
    texts = ['primary objective', 'the primary aim', 'placebo arm', 'placebo arm', 'placebo arm', 'placebo again',
             'MedDRA coding', 'coded with MedDRA']
    p = project(texts, [concept('c1', 'Primary endpoint'), concept('c2', 'Placebo group'), concept('c3', 'Medical dictionary')],
                [mention('b0', 0, 'primary', 'c1'), mention('b2', 0, 'placebo', 'c2'), mention('b3', 0, 'placebo', 'c2'),
                 mention('b4', 0, 'placebo', 'c2'), mention('b6', 0, 'MedDRA', 'c3')])
    summary = complete_exact_forms(p)
    assert summary['skipped_forms'] == ['primary']
    assert sorted(m['block_id'] for m in added(p)) == ['b5', 'b7']


def test_plural_s_and_the_name_before_a_parenthetical_are_completed():
    texts = ['Pembrolizumab (Keytruda®) is given.', 'pembrolizumab and Pembrolizumab-based care',
             'A DLT occurred.', 'Two DLTs and DLT-related delays; DLTsx is not a plural.',
             'Stage 2 (Expansion) opens.', 'expansion of the cohort']
    p = project(texts, [{**concept('c1', 'Pembrolizumab (Keytruda®)'), 'aliases': ['Pembrolizumab']},
                        {**concept('c2', 'Dose-Limiting Toxicity'), 'aliases': ['DLT']},
                        {**concept('c3', 'Stage 2 (Expansion)'), 'aliases': ['Expansion']}],
                [mention('b0', 0, 'Pembrolizumab', 'c1'), mention('b2', 2, 'DLT', 'c2'), mention('b4', 9, 'Expansion', 'c3')])
    summary = complete_exact_forms(p)
    got = [(m['block_id'], texts[int(m['block_id'][1:])][m['start']:m['end']]) for m in added(p)]
    assert got == [('b1', 'pembrolizumab'), ('b3', 'DLT')]  # "-based", "-related" and "DLTsx" are not occurrences.
    assert texts[3][added(p)[1]['end']] == 's'  # The plural "s" stays outside the span.
    assert summary['skipped_forms'] == ['Expansion']  # Only the head of "Stage 2 (Expansion)" counts as the name.
    plan = preview(p, 'c2', {'DLT': 'DLE'})
    assert sorted(i['block_id'] for i in plan['items'] if i['proposal'] == 'update') == ['b2', 'b3']


def test_rename_preview_includes_completed_occurrences():
    texts = ['The PACD is fixed.', 'Events after the PACD are excluded.']
    p = project(texts, [{**concept('c1', 'Primary analysis censoring date'), 'aliases': ['PACD']}], [mention('b0', 4, 'PACD', 'c1')])
    complete_exact_forms(p)
    plan = preview(p, 'c1', {'PACD': 'PCD'})
    assert [(i['block_id'], i['proposal']) for i in plan['items']] == [('b0', 'update'), ('b1', 'update')]


def test_generation_runs_completion_after_linking(tmp_path):
    from backend.ai.workflow import generate_registry
    from tests.test_discovery_anchors import client_for, mention as proposal, project as one_block
    text = 'Arm A receives 10 mg. Later Arm A is followed up.'
    p, run = one_block(text), {}
    generate_registry(p, client_for([proposal('Arm A', 'Arm A receives 10 mg.')], tmp_path), run)
    assert [(m['start'], m.get('review_origin')) for m in p['mentions']] == [(0, 'model'), (text.rindex('Arm A'), 'program')]
    assert run['exact_form_completion']['added'] == 1 and run['mentions'] == 2
