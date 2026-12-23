"""One occurrence highlighted in a temporary copy of the original PDF; no network."""
import io

import pdfplumber
import pypdfium2
import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject
from reportlab.pdfgen.canvas import Canvas

from backend.source_view import highlighted_copy, original_words
from tests.test_workflow import client, confirm, create, plan  # noqa: F401  (client is a fixture)


def make_pdf(path, rotation=0, box=(0, 0, 612, 792), password=None):
    canvas = Canvas(str(path), pagesize=(612, 792))
    # The text is turned against the page rotation, as on real landscape pages, so that it is displayed upright.
    canvas.translate(306, 396)
    canvas.rotate(rotation)
    canvas.drawString(-120, 90, 'Patients in Arm A attend the SCV on site.')
    canvas.save()
    writer = PdfWriter(clone_from=str(path))
    writer.pages[0].mediabox = writer.pages[0].cropbox = RectangleObject(box)
    writer.pages[0].rotate(rotation)
    if password is not None:
        writer.encrypt('', password)
    writer.write(str(path))


def document(path):
    """The page as one block in the order pdfplumber reads it, as the parser stores it."""
    with pdfplumber.open(path) as pdf:
        words = pdf.pages[0].extract_words(x_tolerance=2, y_tolerance=3)
    text = ' '.join(w['text'] for w in words)
    box = [min(w['x0'] for w in words), min(w['top'] for w in words), max(w['x1'] for w in words), max(w['bottom'] for w in words)]
    return {'blocks': [{'id': 'b', 'page': 1, 'bbox': box, 'text': text, 'original_text': text}]}


def occurrence(doc, text):
    start = doc['blocks'][0]['text'].index(text)
    return {'block_id': 'b', 'start': start, 'end': start + len(text), 'text': text}


def rects(data):
    return [[float(v) for v in a.get_object()['/Rect']] for a in PdfReader(io.BytesIO(data)).pages[0].get('/Annots', [])
            if a.get_object()['/Subtype'] == '/Highlight']


def drawn_box(path, text):
    """Where PDFium, the reader's engine, places the text, in the PDF's own coordinates."""
    page = pypdfium2.PdfDocument(str(path))[0].get_textpage()
    start = page.get_text_range().index(text)
    boxes = [page.get_charbox(i, loose=True) for i in range(start, start + len(text))]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


@pytest.mark.parametrize('rotation', [0, 90, 180, 270])
@pytest.mark.parametrize('box', [(0, 0, 612, 792), (20, 30, 600, 780)])
def test_highlight_covers_exactly_the_occurrence(tmp_path, rotation, box):
    path = tmp_path / 'a.pdf'
    make_pdf(path, rotation, box)
    original = path.read_bytes()
    doc = document(path)
    assert doc['blocks'][0]['text'] == 'Patients in Arm A attend the SCV on site.'
    data = highlighted_copy(path, doc, occurrence(doc, 'SCV'))
    assert path.read_bytes() == original and data.startswith(original)
    (rect,), expected = rects(data), drawn_box(path, 'SCV')
    assert all(abs(a - b) < 4 for a, b in zip(rect, expected)), (rect, expected)


def test_a_renamed_occurrence_leads_back_to_the_original_words():
    block = {'original_text': 'Attend the SCV (SCV) on site.', 'text': 'Attend the End of Study Visit (SCV) on site.'}
    start = block['text'].index('End')
    assert original_words(block, start, start + len('End of Study Visit')) == {2: None}
    assert original_words(block, block['text'].index('SCV'), block['text'].index('SCV') + 3) == {3: (1, 4)}


def test_nothing_is_guessed_when_the_occurrence_cannot_be_located(tmp_path):
    path = tmp_path / 'a.pdf'
    make_pdf(path)
    doc = document(path)
    row = occurrence(doc, 'SCV')
    assert highlighted_copy(path, doc, {**row, 'text': 'EOSV'}) is None  # row of an older preview
    assert highlighted_copy(path, doc, {**row, 'block_id': 'other'}) is None
    doc['blocks'][0]['original_text'] = doc['blocks'][0]['text'] + ' unread'
    assert highlighted_copy(path, doc, row) is None
    doc['blocks'][0]['bbox'] = None  # text read from an image
    assert highlighted_copy(path, doc, row) is None


def test_a_protected_pdf_is_highlighted_or_left_to_the_original(tmp_path):
    path = tmp_path / 'a.pdf'
    make_pdf(path, password='owner')
    doc = document(path)
    data = highlighted_copy(path, doc, occurrence(doc, 'SCV'))
    assert data is None or (PdfReader(io.BytesIO(data)).is_encrypted and len(rects(data)) == 1)


def test_source_address_serves_the_copy_and_falls_back_to_the_original(client):  # noqa: F811
    p = create(client)
    mention = next(m for m in p['mentions'] if m['text'] == 'Arm A')
    address = f"/api/projects/{p['id']}/documents/{mention['doc_id']}/source?view=1"
    original, marked = client.get(address), client.get(address + '&occurrence=' + mention['id'])
    assert rects(original.content) == [] and marked.content.startswith(original.content)
    assert marked.headers['content-disposition'].startswith('inline') and marked.headers['content-type'] == 'application/pdf'
    reader = PdfReader(io.BytesIO(marked.content))
    assert sum(len(page.get('/Annots', [])) for page in reader.pages) == 1
    assert client.get(address + '&occurrence=unknown').content == original.content
    # After the rename the same occurrence is still found on the unchanged original page.
    p, arm = confirm(client, p)
    p = plan(client, p, arm)
    item = next(i for i in p['plans'][-1]['items'] if i['proposal'] == 'update' and i['doc_id'] == mention['doc_id'])
    client.post(f"/api/projects/{p['id']}/plans/{p['plans'][-1]['id']}/apply",
                json={'revision': p['revision'], 'approved_ids': [item['id']], 'export': False})
    after = client.get(address + '&occurrence=' + item['id'])
    assert after.content != original.content and after.content.startswith(original.content)
