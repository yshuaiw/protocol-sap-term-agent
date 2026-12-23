"""Words around the renamed name keep the text's case; ordinary uses of "previous" do not block a rename; no network."""
import pytest

from backend.mapping_forms import corrected
from backend.revisions import preview, replacement_case

REQUEST = 'Rename ESRD to ESKD (End Stage Kidney Disease). Always capitalize the new name.'
OLD, NEW = 'Reaching end stage renal disease (ESRD)', 'Reaching End Stage Kidney Disease (ESKD)'


def new_form(old, new, request):
    return corrected([{'old': old, 'new': new}], request)[0]['new']


def test_a_word_the_request_does_not_write_follows_each_occurrence():
    new = new_form(OLD, NEW, REQUEST)
    assert new == 'reaching End Stage Kidney Disease (ESKD)'
    assert replacement_case('reaching end stage renal disease (ESRD)', OLD, new) == new
    assert replacement_case(OLD, OLD, new) == NEW
    assert replacement_case('Reaching End Stage Renal Disease (ESRD)', OLD, new) == NEW


def test_a_shared_word_at_the_end_follows_too():
    new = new_form('ESRD Event', 'End Stage Kidney Disease Event', REQUEST)
    assert replacement_case('ESRD event', 'ESRD Event', new) == 'End Stage Kidney Disease event'
    assert replacement_case('ESRD Event', 'ESRD Event', new) == 'End Stage Kidney Disease Event'


@pytest.mark.parametrize('old,new,request_text', [
    ('Study closure visit', 'End of Study Visit', 'Rename the study closure visit to End of Study Visit.'),
    ('Primary endpoint', 'Primary Efficacy Endpoint', 'Rename primary endpoint to Primary Efficacy Endpoint.'),
    ('SCV', 'EOSV', 'Rename SCV to EOSV.')])
def test_words_of_the_new_name_keep_the_requested_capitals(old, new, request_text):
    assert new_form(old, new, request_text) == new
    assert replacement_case(old.lower(), old, new) == new


@pytest.mark.parametrize('old,new', [('Reaching ESRD', 'Reaching ESKD'), ('Adverse events of interest', 'Adverse events of special interest')])
def test_a_replacement_without_capitals_of_its_own_is_left_to_the_occurrence_case(old, new):
    assert new_form(old, new, REQUEST) == new
    assert replacement_case(old, old, new) == new
    assert replacement_case(old[0].lower() + old[1:], old, new) == new[0].lower() + new[1:]


def plan_for(text):
    start = text.index('ESRD')
    mention = {'id': 'm', 'block_id': 'b', 'start': start, 'end': start + 4, 'text': 'ESRD', 'context': text, 'role': 'Protocol',
               'concept_id': 'c', 'candidates': [], 'status': 'confirmed'}
    return preview({'revision': 1, 'concepts': [{'id': 'c', 'name': 'ESRD', 'aliases': []}],
                    'documents': [{'blocks': [{'id': 'b', 'text': text}]}], 'mentions': [mention]}, 'c', {'ESRD': 'ESKD'})['items'][0]


@pytest.mark.parametrize('text,proposal', [
    ('ESRD has also been used in a number of previous outcome studies.', 'update'),
    ('File the original consent form when ESRD is reported.', 'update'),
    ('This endpoint was formerly named ESRD.', 'preserve'),
    ('The endpoint, previously called ESRD, is unchanged.', 'preserve'),
    ('The historical ESRD definition is kept.', 'preserve'),
    ('In previous ESRD studies and historical data', 'update')])
def test_only_a_statement_about_a_former_name_is_preserved(text, proposal):
    assert plan_for(text)['proposal'] == proposal
