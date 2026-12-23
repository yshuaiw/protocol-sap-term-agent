"""PDF input is exported as the original PDF with one comment per applied change; no network."""
import io

import pdfplumber
import pytest
from pypdf import PdfReader

from backend import pdf_export
from backend.pdf_export import export_pdf
from tests.test_source_highlight import document, make_pdf
from tests.test_workflow import client, confirm, create, plan  # noqa: F401  (client is a fixture)


def comments(data):
    return [a.get_object() for page in PdfReader(io.BytesIO(data)).pages for a in page.get('/Annots') or []]


def source(path):
    return {'role': 'Protocol', 'warnings': [], **document(path)}


def rename(doc, old, new):
    block = doc['blocks'][0]
    start = block['text'].index(old)
    block['text'] = block['text'][:start] + new + block['text'][start + len(old):]
    return [{'block_id': 'b', 'old': old, 'new': new, 'start': start}]


@pytest.mark.parametrize('rotation', [0, 90])
def test_each_change_is_a_comment_on_its_words(tmp_path, rotation):
    path, out = tmp_path / 'a.pdf', tmp_path / 'out.pdf'
    make_pdf(path, rotation)
    original, doc = path.read_bytes(), source(path)
    report = export_pdf(doc, original, out, rename(doc, 'Arm A', 'Group 1') + rename(doc, 'SCV', 'EOSV'), 'x')
    data = out.read_bytes()
    assert report['suggestions'] == 2 and report['marked_whole_block'] == report['page_notes'] == 0
    assert data.startswith(original) and path.read_bytes() == original
    found = comments(data)
    assert [c['/Contents'] for c in found] == ['Replace “Arm A” with “Group 1”', 'Replace “SCV” with “EOSV”']
    assert all(c['/Subtype'] == '/Highlight' and c['/T'] == pdf_export.AUTHOR for c in found)
    with pdfplumber.open(out) as pdf:  # the page text itself is not rewritten
        assert 'Patients in Arm A attend the SCV on site.' in ' '.join(w['text'] for w in pdf.pages[0].extract_words())


def test_text_without_an_exact_position_is_said_to_be_so(tmp_path):
    path, out = tmp_path / 'a.pdf', tmp_path / 'out.pdf'
    make_pdf(path)
    doc = source(path)
    doc['blocks'][0]['text'] = doc['blocks'][0]['original_text'] = 'Other reading order: Arm A'
    report = export_pdf(doc, path.read_bytes(), out, rename(doc, 'Arm A', 'Group 1'), 'x')
    assert report['marked_whole_block'] == 1 and 'whole block' in comments(out.read_bytes())[0]['/Contents']
    doc['blocks'][0]['bbox'] = None  # text a model read from an image
    report = export_pdf(doc, path.read_bytes(), out, [], 'x')
    note, = comments(out.read_bytes())
    assert report['page_notes'] == 1 and note['/Subtype'] == '/Text' and 'Replace “Arm A” with “Group 1”' in note['/Contents']


def test_a_protected_pdf_is_reported_instead_of_unlocked(tmp_path):
    path, out = tmp_path / 'a.pdf', tmp_path / 'out.pdf'
    make_pdf(path, password='owner')
    doc = source(path)
    report = export_pdf(doc, path.read_bytes(), out, rename(doc, 'SCV', 'EOSV'), 'x')
    assert 'protected' in report['not_written'] and report['suggestions'] == 0 and not out.exists()


def test_a_missing_comment_stops_the_export(tmp_path, monkeypatch):
    path = tmp_path / 'a.pdf'
    make_pdf(path)
    doc = source(path)
    monkeypatch.setattr(pdf_export, '_reread', lambda data, export_id: {})
    with pytest.raises(ValueError, match='verification failed'):
        export_pdf(doc, path.read_bytes(), tmp_path / 'out.pdf', rename(doc, 'SCV', 'EOSV'), 'x')
    assert not (tmp_path / 'out.pdf').exists()


def test_the_exported_pair_is_two_commented_pdfs(client):  # noqa: F811
    p = create(client)
    p, arm = confirm(client, p)
    p = plan(client, p, arm)
    ids = [i['id'] for i in p['plans'][-1]['items'] if i['proposal'] == 'update']
    p = client.post(f"/api/projects/{p['id']}/plans/{p['plans'][-1]['id']}/apply",
                    json={'revision': p['revision'], 'approved_ids': ids, 'coverage_acknowledged': True}).json()
    export = p['exports'][-1]
    assert export['files'][:2] == ['Protocol_suggested_changes.pdf', 'SAP_suggested_changes.pdf']
    total = sum(len(comments(client.get(f"/api/projects/{p['id']}/exports/{export['id']}/{name}").content))
                for name in export['files'][:2])
    assert total == len(ids) == sum(d['suggestions'] for d in export['verification']['documents'])
