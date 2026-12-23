"""Report-only image text: stored apart from blocks at generation, listed in rename previews; no network."""
from backend.ai.vision import add_image_text
from backend.revisions import preview


def project():
    sap = {'id': 's', 'role': 'SAP', 'blocks': [{'id': 'b1', 'page': 3, 'region': 'body', 'text': 'The DMC meets.'}],
           'image_text': []}
    protocol = {'id': 'p', 'role': 'Protocol', 'blocks': [], 'image_text': []}
    mention = {'id': 'm1', 'doc_id': 's', 'role': 'SAP', 'page': 3, 'region': 'body', 'block_id': 'b1', 'start': 4,
               'end': 7, 'text': 'DMC', 'context': 'The DMC meets.', 'concept_id': 'c', 'candidates': ['c'],
               'status': 'confirmed', 'manual': False}
    return {'revision': 1, 'documents': [protocol, sap], 'mentions': [mention],
            'concepts': [{'id': 'c', 'name': 'Data Monitoring Committee', 'aliases': ['DMC'], 'category': 'label'}]}


def test_image_text_skips_native_text_and_never_becomes_a_block():
    p = project()
    sap = p['documents'][1]
    add_image_text(sap, '3', 3, {'segments': [{'text': 'The DMC meets.'}, {'text': 'Study design: DMC review'}, {'text': ' '}],
                                 '_native': 'The DMC meets.'})
    assert [i['text'] for i in sap['image_text']] == ['Study design: DMC review'] and len(sap['blocks']) == 1


def test_a_preview_reports_image_text_holding_a_renamed_form_within_the_request_scope():
    p = project()
    p['documents'][1]['image_text'] = [{'source': '3', 'page': 3, 'text': 'Study design: DMC review'},
                                       {'source': '3', 'page': 3, 'text': 'non-DMC flow'}]
    p['documents'][0]['image_text'] = [{'source': 'word/media/image1.png', 'page': None, 'text': 'DMC charter'}]
    plan = preview(p, 'c', {'DMC': 'DSMB'})
    assert [(r['role'], r['page'], r['source'], r['forms']) for r in plan['image_reports']] == [
        ('Protocol', None, 'word/media/image1.png', ['DMC']), ('SAP', 3, '3', ['DMC'])]
    assert [r['role'] for r in preview(p, 'c', {'DMC': 'DSMB'}, 'SAP')['image_reports']] == ['SAP']
    assert [i['text'] for i in plan['items']] == ['DMC']  # image text adds no editable row
