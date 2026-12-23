"""Replacement case and plural forms in rename previews; deterministic, no model calls."""
import pytest

from backend.revisions import case_style, pluralize, preview, replacement_case


@pytest.mark.parametrize('occurrence,form,new,expected', [
    # A lowercase occurrence gets a lowercase replacement; codes and abbreviations keep their case.
    ('premature treatment discontinuation visit', 'Premature Treatment Discontinuation Visit',
     'Early treatment discontinuation visit (ETDV)', 'early treatment discontinuation visit (ETDV)'),
    # A replacement written with capitals inside the name keeps them, also at a lowercase or sentence-case occurrence.
    ('stage 2 expansion', 'Stage 2 Expansion', 'Part B Expansion', 'Part B Expansion'),
    ('study closure visit', 'Study closure visit', 'End of Study Visit', 'End of Study Visit'),
    ('Data monitoring committee', 'Data Monitoring Committee', 'Data Safety Monitoring Board', 'Data Safety Monitoring Board'),
    # Spelled like the mapped form: the replacement as requested.
    ('Premature Treatment Discontinuation Visit', 'Premature Treatment Discontinuation Visit',
     'Early treatment discontinuation visit', 'Early treatment discontinuation visit'),
    # A different case from the mapped form takes the occurrence's style.
    ('Primary analysis censoring date', 'primary analysis censoring date', 'efficacy censoring date', 'Efficacy censoring date'),
    ('Study Closure Visit', 'Study closure visit', 'End of study visit', 'End of Study Visit'),
    # An all-lowercase replacement shows no case of its own.
    ('Immune-Related Adverse Event', 'Immune-Related Adverse Event', 'immune-related toxicity', 'Immune-Related Toxicity'),
    # One plain word shows no style.
    ('Visit 2', 'visit 2', 'Randomization Visit', 'Randomization Visit'),
    ('DLT', 'DLT', 'DLE', 'DLE'),
])
def test_replacement_follows_the_occurrence_case(occurrence, form, new, expected):
    assert replacement_case(occurrence, form, new) == expected


def test_case_style_ignores_codes_and_single_letters():
    assert case_style('Part A (D-28)') is None and case_style('Part A (D-28 to D-1)') == 'sentence'
    assert case_style('irTox events') == 'lower' and case_style('reaching ESRD') == 'lower' and case_style('Visit 2') is None
    assert case_style('Data monitoring committee') == 'sentence' and case_style('End of Study Visit') == 'title'


@pytest.mark.parametrize('word,plural', [('immune-related toxicity', 'immune-related toxicities'), ('DLE', 'DLEs'),
                                         ('irTox', 'irToxes'), ('visit', 'visits'), ('Part 2', 'Part 2s')])
def test_pluralize(word, plural):
    assert pluralize(word) == plural


def project(text, forms):
    found = []
    for form in forms:
        start = text.index(form)
        found.append({'id': form, 'block_id': 'b', 'start': start, 'end': start + len(form), 'text': form,
                      'context': text, 'concept_id': 'c', 'candidates': [], 'status': 'confirmed'})
    return {'revision': 1, 'concepts': [{'id': 'c', 'name': 'Immune-Related Adverse Event', 'aliases': ['irAE']}],
            'documents': [{'blocks': [{'id': 'b', 'text': text}]}], 'mentions': found}


def test_a_plural_occurrence_joins_its_s_and_is_pluralized():
    text = 'Report irAEs and Immune-Related Adverse Events; one irAE.'
    plan = preview(project(text, ['irAE', 'Immune-Related Adverse Event']),
                   'c', {'irAE': 'irTox', 'Immune-Related Adverse Event': 'immune-related toxicity'})
    got = {(i['text'], i['new'], i['mapped']) for i in plan['items']}
    assert got == {('irAEs', 'irToxes', 'irTox'), ('Immune-Related Adverse Events', 'Immune-Related Toxicities', 'immune-related toxicity')}
    assert all(text[i['start']:i['end']] == i['text'] for i in plan['items'])


def test_a_plural_mapping_wins_over_the_singular():
    text = 'Report irAEs; one irAE.'
    p = project(text, ['irAE'])
    p['mentions'].append({**p['mentions'][0], 'id': 'single', 'start': text.rindex('irAE'), 'end': text.rindex('irAE') + 4})
    plan = preview(p, 'c', {'irAE': 'irTox', 'irAEs': 'irTox'})
    assert [(i['text'], i['new']) for i in plan['items']] == [('irAEs', 'irTox'), ('irAE', 'irTox')]
