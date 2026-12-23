"""An abbreviation and its full name never become the same text where one explains the other; no network."""
import pytest

from backend.registry import rescan
from backend.revisions import approvable, preview

FULL = 'Study closure visit'


def rows(texts, mappings, forms=(FULL, 'SCV'), region='body'):
    blocks = [{'id': f'b{i}', 'page': 1, 'region': region, 'text': t} for i, t in enumerate(texts)]
    p = {'revision': 1, 'mentions': [], 'documents': [{'id': 'd', 'role': 'Protocol', 'blocks': blocks}],
         'concepts': [{'id': 'c', 'name': forms[0], 'category': 'visit', 'aliases': list(forms[1:]), 'confirmed': True}]}
    rescan(p)
    return {(i['block_id'], i['text']): i for i in preview(p, 'c', mappings)['items']}


@pytest.mark.parametrize('text', ['SCV Study closure visit', 'Abbreviation or Explanation special term SCV Study closure visit',
                                  'SCV = Study closure visit', 'The Study closure visit (SCV) is last.',
                                  'The SCV (Study closure visit) is last.'])
def test_the_full_name_stays_beside_its_abbreviation(text):
    item = rows([text], {FULL: 'SCV'})['b0', FULL]
    assert (item['proposal'], item['new']) == ('preserve', FULL)


def test_running_text_still_uses_the_abbreviation():
    found = rows(['Patients attend the Study closure visit within 4 weeks.', 'SCV staff call the Study closure visit.',
                  'By the AZ Study closure visit'], {FULL: 'SCV'})
    assert all(found[f'b{i}', FULL]['proposal'] == 'update' for i in range(3))


@pytest.mark.parametrize('text', ['SCV Study closure visit', 'The Study closure visit (SCV) is last.'])
def test_a_new_abbreviation_without_a_new_full_name_leaves_the_full_name_open(text):
    found = rows([text], {FULL: 'EOSV', 'SCV': 'EOSV'})
    full = found['b0', FULL]
    assert (full['proposal'], full['new']) == ('unresolved', FULL) and not approvable(full)
    assert 'full name' in full['reason']
    assert (found['b0', 'SCV']['proposal'], found['b0', 'SCV']['new']) == ('update', 'EOSV')


def test_a_request_with_both_new_names_updates_both_sides():
    found = rows(['SCV Study closure visit'], {FULL: 'End of Study Visit', 'SCV': 'EOSV'})
    assert {k[1]: (i['proposal'], i['new']) for k, i in found.items()} == {
        FULL: ('update', 'End of Study Visit'), 'SCV': ('update', 'EOSV')}


def test_neighbouring_table_cells_are_one_row():
    found = rows(['SCV', FULL, 'Week 12', FULL], {FULL: 'SCV'}, region='table')
    assert found['b1', FULL]['proposal'] == 'preserve' and found['b3', FULL]['proposal'] == 'update'


def test_writing_out_an_abbreviation_keeps_it_where_it_is_explained():
    found = rows(['SCV Study closure visit', 'Attend the SCV.'], {'SCV': FULL})
    assert found['b0', 'SCV']['proposal'] == 'preserve' and found['b1', 'SCV']['proposal'] == 'update'


def test_a_registered_name_with_its_abbreviation_is_not_collapsed():
    both = 'Study closure visit (SCV)'
    item = lambda new, **more: rows([f'The {both} is last.'], {both: new, **more}, (both, FULL, 'SCV'))['b0', both]
    assert item('SCV (SCV)')['proposal'] == item('SCV')['proposal'] == 'preserve'
    assert item('EOSV', SCV='EOSV')['proposal'] == 'unresolved'
    assert (item('End of Study Visit (EOSV)', SCV='EOSV')['proposal']) == 'update'


def test_plurals_articles_and_a_trailing_explanation():
    forms = ('Serious adverse event', 'SAE')
    plural = rows(['Reporting of serious adverse events (SAEs) is required.'], {forms[0]: 'SEV', 'SAE': 'SEV'},
                  (*forms, 'Serious adverse events'))
    assert plural['b0', 'serious adverse events']['proposal'] == 'unresolved'
    article = rows(['Definition of a Serious adverse event (SAE)'], {forms[0]: 'SAE'}, forms)
    assert [i['proposal'] for i in article.values()] == ['preserve', 'preserve']
    listed = rows(['SAE Serious adverse event (any grade)'], {forms[0]: 'SAE'}, forms)
    assert listed['b0', forms[0]]['proposal'] == 'preserve'
