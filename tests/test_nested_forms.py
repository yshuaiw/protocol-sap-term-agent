"""Renamed forms nested inside a longer mention of another concept; no network."""
from backend.registry import reindex_after_edits
from backend.revisions import patch_blocks, preview

TEXT = ['Reaching ESRD is a component. ESRD alone. Non-ESRD events and a non-CV death occur.',
        'Composite of CV death, MI or stroke (Reaching ESRD).']


def mention(mid, bid, text, form, concept, status='confirmed', occurrence=0):
    start = -1
    for _ in range(occurrence + 1):
        start = text.find(form, start + 1)
    return {'id': mid, 'doc_id': 'd', 'role': 'Protocol', 'page': 1, 'region': 'body', 'block_id': bid, 'start': start,
            'end': start + len(form), 'text': form, 'context': text, 'concept_id': concept,
            'candidates': [concept], 'status': status, 'manual': False}


def project(container_status='confirmed'):
    blocks = [{'id': f'b{i}', 'page': 1, 'region': 'body', 'text': t} for i, t in enumerate(TEXT)]
    mentions = [mention('reach', 'b0', TEXT[0], 'Reaching ESRD', 'reaching', container_status),
                mention('esrd', 'b0', TEXT[0], 'ESRD', 'esrd', occurrence=1),
                mention('noncv', 'b0', TEXT[0], 'non-CV death', 'noncv'),
                mention('comp', 'b1', TEXT[1], 'Composite of CV death, MI or stroke', 'comp'),
                mention('reach2', 'b1', TEXT[1], 'Reaching ESRD', 'reaching')]
    concepts = [{'id': cid, 'name': name, 'category': 'endpoint', 'aliases': [], 'confirmed': True}
                for cid, name in [('esrd', 'ESRD'), ('reaching', 'Reaching ESRD'), ('noncv', 'non-CV death'),
                                  ('comp', 'Composite of CV death, MI or stroke'), ('cv', 'CV death')]]
    return {'revision': 2, 'concepts': concepts, 'mentions': mentions,
            'documents': [{'id': 'd', 'role': 'Protocol', 'blocks': blocks}]}


def test_a_renamed_form_inside_another_concepts_longer_name_is_listed_with_its_container_status():
    plan = preview(project(), 'esrd', {'ESRD': 'ESKD'})
    rows = [(i['text'], i.get('container_text'), i['proposal']) for i in plan['items']]
    assert rows == [('ESRD', None, 'update'), ('ESRD', 'Reaching ESRD', 'update'), ('ESRD', 'Reaching ESRD', 'update')]
    assert 'longer name "Reaching ESRD"' in plan['items'][1]['reason']
    assert [i['proposal'] for i in preview(project('unresolved'), 'esrd', {'ESRD': 'ESKD'})['items']][1] == 'unresolved'
    assert [i['proposal'] for i in preview(project('preserve'), 'esrd', {'ESRD': 'ESKD'})['items']][1] == 'preserve'


def test_hyphenated_compounds_and_spans_of_the_renamed_concept_are_not_repeated():
    plan = preview(project(), 'cv', {'CV death': 'cardiovascular death'})
    assert [(i['text'], i['container_text']) for i in plan['items']] == [('CV death', 'Composite of CV death, MI or stroke')]
    assert plan['items'][0]['new'] == 'cardiovascular death'
    p = project()
    p['mentions'].append(mention('own', 'b0', TEXT[0], 'ESRD', 'esrd'))  # the nested span is already its own mention
    assert sum(i['start'] == 9 for i in preview(p, 'esrd', {'ESRD': 'ESKD'})['items']) == 1


def test_approving_a_nested_form_changes_only_those_words_and_keeps_the_container_link():
    p = project()
    plan = preview(p, 'esrd', {'ESRD': 'ESKD'})
    approved = [i['id'] for i in plan['items']]
    patch_blocks(p, plan, approved)
    reindex_after_edits(p, plan, approved)
    blocks = p['documents'][0]['blocks']
    assert blocks[0]['text'].startswith('Reaching ESKD is a component. ESKD alone. Non-ESRD events')
    assert blocks[1]['text'] == 'Composite of CV death, MI or stroke (Reaching ESKD).'
    by_id = {m['id']: m for m in p['mentions']}
    for mid, block in (('reach', 0), ('reach2', 1)):
        m = by_id[mid]
        assert (m['text'], m['concept_id'], m['status']) == ('Reaching ESKD', 'reaching', 'confirmed')
        assert blocks[block]['text'][m['start']:m['end']] == 'Reaching ESKD'
    noncv = by_id['noncv']
    assert blocks[0]['text'][noncv['start']:noncv['end']] == 'non-CV death'
