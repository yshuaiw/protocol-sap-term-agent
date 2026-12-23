"""Replacements keep the request's spelling; scripted model answers, no network or measured quality."""
import pytest

from backend.ai.review import interpret_request
from backend.revisions import join_line_breaks, preview, requested_case
from tests.test_interpretation_payload import Recorder

VISIT = {'id': 'v1', 'name': 'Visit 1, enrolment (day -14 ±7)', 'category': 'visit',
         'aliases': ['visit 1', 'visit 1 (enrollment)']}
PTDV = {'id': 'ptdv', 'name': 'Premature Treatment Discontinuation Visit', 'category': 'visit',
        'aliases': ['PTDV', 'Premature treatment discontinua- tion visit']}


@pytest.mark.parametrize('new,asked,expected', [
    ('enrollment visit', 'Rename Visit 1 to Enrollment Visit.', 'Enrollment Visit'),
    ('enrollment visit (enrollment)', 'Rename Visit 1 to Enrollment Visit.', 'Enrollment Visit (enrollment)'),
    ('Enrollment Visit, enrolment (day -14 ±7)', 'Rename Visit 1 to Enrollment Visit.', 'Enrollment Visit, enrolment (day -14 ±7)'),
    ('end of study visits', 'Rename the study closure visit to End of Study Visit (EOSV).', 'End of Study Visits'),
    # one word, a lowercase request, or a request that writes the lowercase form itself: unchanged
    ('induction', 'Rename the Priming Phase to Induction Phase.', 'induction'),
    ('primary endpoint', 'In the SAP, say primary endpoint instead of primary variable.', 'primary endpoint'),
    ('enrollment visit', 'Use Enrollment Visit in headings and enrollment visit in text.', 'enrollment visit'),
    ('ETDV', 'Rename PTDV to ETDV (early treatment discontinuation visit).', 'ETDV'),
])
def test_requested_capitals_are_restored(new, asked, expected):
    assert requested_case(new, asked) == expected


def test_a_copied_line_break_hyphen_is_joined_only_for_a_known_word():
    known = 'Rename PTDV to ETDV (early treatment discontinuation visit). Premature Treatment Discontinuation Visit'
    assert join_line_breaks('Early treatment discontinua- tion visit', known) == 'Early treatment discontinuation visit'
    assert join_line_breaks('pre- and post-dose sample', known) == 'pre- and post-dose sample'


def interpret(concept, request, mappings):
    answer = {'concept_id': concept['id'], 'reason': 'Rename.', 'semantic_risk': False, 'mappings': mappings}
    return interpret_request({'concepts': [concept]}, request, Recorder(answer))


def test_interpretation_returns_mappings_in_the_requested_spelling():
    result = interpret(VISIT, 'Rename Visit 1 to Enrollment Visit.',
                       [{'old': 'visit 1', 'new': 'enrollment visit'},
                        {'old': 'visit 1 (enrollment)', 'new': 'enrollment visit (enrollment)'}])
    assert [m['new'] for m in result['mappings']] == ['Enrollment Visit', 'Enrollment Visit (enrollment)']
    result = interpret(PTDV, 'Rename PTDV to ETDV (early treatment discontinuation visit).',
                       [{'old': 'Premature treatment discontinua- tion visit', 'new': 'Early treatment discontinua- tion visit'}])
    assert result['mappings'][0]['new'] == 'Early treatment discontinuation visit'


def test_a_lowercase_registered_form_takes_the_requested_spelling_where_it_shows_no_case():
    text = 'Patients return at visit 1. At Visit 1 sites record the visit 1 (enrollment) data.'
    spans = [(text.index('visit 1.'), 'visit 1'), (text.index('Visit 1 sites'), 'Visit 1'),
             (text.index('visit 1 (enrollment)'), 'visit 1 (enrollment)')]
    project = {'revision': 1, 'concepts': [VISIT],
               'documents': [{'blocks': [{'id': 'b', 'text': text}]}],
               'mentions': [{'id': f'm{i}', 'block_id': 'b', 'concept_id': 'v1', 'candidates': ['v1'], 'status': 'confirmed',
                             'start': s, 'end': s + len(t), 'text': t, 'context': text, 'page': 1, 'role': 'protocol',
                             'region': 'body'} for i, (s, t) in enumerate(spans)]}
    plan = preview(project, 'v1', {'visit 1': 'Enrollment Visit', 'visit 1 (enrollment)': 'Enrollment Visit (enrollment)'})
    # the request's capitals hold at a lowercase multiword occurrence too
    assert [i['new'] for i in plan['items']] == ['Enrollment Visit', 'Enrollment Visit', 'Enrollment Visit (enrollment)']
