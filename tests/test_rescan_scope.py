"""A registry edit rescans only the edited concept and applies the generation rules; no model calls."""
import copy

from backend.ai.completion import complete_exact_forms
from backend.registry import rescan
from tests.test_exact_completion import concept, mention, project


def model(block, start, text, cid, status='confirmed'):
    return {**mention(block, start, text, cid, status), 'model_link_status': 'supported' if status == 'confirmed' else 'ambiguous'}


def spans(p, cid=None):
    return {(m['block_id'], m['start'], m['end']): (m['text'], m['concept_id'], m['status'])
            for m in p['mentions'] if cid is None or m['concept_id'] == cid}


def generated():
    texts = ['Two DLTs were seen; a DLT is defined below.', 'Pembrolizumab (Keytruda®) is given.',
             'pembrolizumab dosing at visit 5.', 'E = enrolment. Treatment period starts.', 'treatment ends; DLT review.']
    concepts = [{**concept('dlt', 'Dose-Limiting Toxicity'), 'aliases': ['DLT']},
                {**concept('pem', 'Pembrolizumab (Keytruda®)'), 'aliases': ['Pembrolizumab', 'Keytruda®']},
                {**concept('enr', 'Enrolment'), 'aliases': ['E', '5']},
                {**concept('trt', 'Treatment period'), 'aliases': ['treatment']}]
    p = project(texts, concepts, [model('b0', texts[0].index('DLT is'), 'DLT', 'dlt'), model('b1', 0, 'Pembrolizumab', 'pem'),
                                  model('b3', texts[3].index('enrolment'), 'enrolment', 'enr'),
                                  model('b3', texts[3].index('Treatment'), 'Treatment period', 'trt')])
    complete_exact_forms(p)
    return p


def test_editing_one_concept_leaves_every_other_link_unchanged():
    p = generated()
    before = copy.deepcopy(p['mentions'])
    assert ('b0', 4, 7) in spans(p) and ('b2', 0, 13) in spans(p)  # Plural "DLTs" and lowercase pembrolizumab.
    p['concepts'][2]['note'] = 'Reviewed.'
    rescan(p, {'enr'})
    others = lambda ms: sorted((m for m in ms if m['concept_id'] != 'enr'), key=lambda m: m['id'])
    assert others(p['mentions']) == others(before)
    # Generic "E", bare "5" and "treatment" are not indexed: completion's single-word rule applies to aliases too.
    assert {m['text'] for m in p['mentions']} == {m['text'] for m in before}


def test_edited_concept_keeps_model_and_completion_links_and_drops_removed_registry_forms():
    p = generated()
    p['concepts'][0]['aliases'] = ['DLT', 'Dose-limiting event']
    p['documents'][0]['blocks'][4]['text'] += ' A Dose-limiting event too.'
    rescan(p, {'dlt'})
    dlt = spans(p, 'dlt')
    assert ('b0', 4, 7) in dlt  # The plural completion is kept, though "DLT" alone does not match inside "DLTs".
    assert any(t == 'Dose-limiting event' for t, _, _ in dlt.values())  # A new alias is indexed throughout.
    p['concepts'][0]['aliases'] = ['DLT']
    rescan(p, {'dlt'})
    assert not any(t == 'Dose-limiting event' for t, _, _ in spans(p, 'dlt').values())
    assert ('b0', 4, 7) in spans(p, 'dlt')


def test_status_follows_flags_and_a_reviewer_resolution_unlocks_the_spelling():
    texts = ['study drug 10 mg arm', 'study drug at 5 mg', 'more study drug', 'and study drug']
    p = project(texts, [concept('d10', 'Dapagliflozin 10 mg'), concept('d5', 'Dapagliflozin 5 mg')],
                [model('b0', 0, 'study drug', 'd10'), model('b1', 0, 'study drug', 'd5')])
    complete_exact_forms(p)
    shared = [m for m in p['mentions'] if m.get('link_basis') == 'exact_form']
    assert len(shared) == 2 and all(m['status'] == 'unresolved' and m['concept_id'] is None for m in shared)
    rescan(p, {'d10'})  # Saving the concept does not hide that the spelling has two owners.
    assert all(m['status'] == 'unresolved' for m in p['mentions'] if m.get('link_basis') == 'exact_form')
    stray = next(m for m in p['mentions'] if m['block_id'] == 'b1')
    stray.update(concept_id='d10', candidates=['d10'], manual=True, review_origin='reviewer')  # Reviewer reassigns it.
    rescan(p, {'d10', 'd5'})
    assert {m['block_id']: (m['concept_id'], m['status']) for m in p['mentions']} == {
        'b0': ('d10', 'confirmed'), 'b1': ('d10', 'confirmed'), 'b2': ('d10', 'confirmed'), 'b3': ('d10', 'confirmed')}


def test_bare_numbers_are_never_completed():
    texts = ['Visit 5 occurs.', 'At 5 weeks.']
    p = project(texts, [concept('v', 'Visit 5')], [model('b0', 6, '5', 'v')])
    assert complete_exact_forms(p)['skipped_forms'] == ['5']
