"""Revision highlights on original PDF pages: word boxes for replaced words, whole-block fallback; no network."""
from backend.pdf_marks import block_marks
from tests.test_workflow import client, confirm, create, plan  # noqa: F401  (client is a fixture)


def word(text, x0, top):
    return {'text': text, 'x0': x0, 'x1': x0 + 6 * len(text), 'top': top, 'bottom': top + 10}


def test_replaced_words_get_their_boxes_and_new_wording():
    words = [word('Arm', 40, 100), word('A', 70, 100), word('receives', 80, 100), word('10', 40, 112), word('mg.', 60, 112)]
    block = {'id': 'b', 'bbox': [40, 100, 140, 122], 'original_text': 'Arm A receives 10 mg.',
             'text': 'Investigational Arm A receives 10 mg.'}
    assert block_marks(words, block) == [{'block_id': 'b', 'boxes': [[40, 100, 58, 110]], 'old': '',
                                          'new': 'Investigational', 'exact': True}]
    block['text'] = 'Arm B receives 10 mg.'
    assert block_marks(words, block)[0]['boxes'] == [[70, 100, 76, 110]]
    block['original_text'] = 'Different words entirely'  # the parsed words no longer reproduce it
    assert block_marks(words, block) == [{'block_id': 'b', 'boxes': [[40, 100, 140, 122]],
                                          'old': 'Different words entirely', 'new': 'Arm B receives 10 mg.',
                                          'exact': False}]


def test_applied_changes_are_marked_on_the_original_page(client):
    p = create(client)
    p, arm = confirm(client, p)
    p = plan(client, p, arm)
    ids = [i['id'] for i in p['plans'][-1]['items'] if i['proposal'] == 'update']
    p = client.post(f"/api/projects/{p['id']}/plans/{p['plans'][-1]['id']}/apply",
                    json={'revision': p['revision'], 'approved_ids': ids, 'export': False}).json()
    pages = client.get(f"/api/projects/{p['id']}/revised-pages").json()
    assert {x['role'] for x in pages} == {'Protocol', 'SAP'} and all(x['page'] == 1 for x in pages)
    protocol = next(x for x in pages if x['role'] == 'Protocol')
    marks = client.get(f"/api/projects/{p['id']}/documents/{protocol['doc_id']}/pages/1/marks").json()
    assert marks['width'] == 612 and marks['marks'] and all(m['exact'] for m in marks['marks'])
    assert {m['new'] for m in marks['marks']} == {'Investigational', 'an Investigational'}  # a -> an joins the mark
    assert all(0 < b[0] < b[2] < 612 and 0 < b[1] < b[3] < 792 for m in marks['marks'] for b in m['boxes'])
    image = client.get(f"/api/projects/{p['id']}/documents/{protocol['doc_id']}/pages/1/image")
    assert image.status_code == 200 and image.content[:8] == b'\x89PNG\r\n\x1a\n'
    assert client.get(f"/api/projects/{p['id']}/documents/{protocol['doc_id']}/pages/9/marks").status_code == 400
