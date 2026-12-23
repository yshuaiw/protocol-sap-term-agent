"""Revision highlights on the original PDF pages (PDF input -> highlight revisions in the UI).

Each changed block's original text is matched back to the words the parser joined (same pdfplumber settings), and a
word-level diff between the original and the current text marks the replaced words with their new wording. A block
whose words cannot be matched exactly is marked as a whole block, labelled as such. The original PDF is never changed.
"""
import difflib
import io

import pdfplumber
from fastapi import APIRouter
from fastapi.responses import Response

from .ai.vision import RENDER_LOCK

router = APIRouter()
RESOLUTION = 110


def changed_pages(project):
    """[{doc_id, role, page, changes}] for PDF pages with at least one block whose text differs from the original."""
    counts = {}
    for doc in project['documents']:
        if doc.get('format') == 'docx':
            continue
        for block in doc['blocks']:
            if block['text'] != block.get('original_text', block['text']):
                key = (doc['id'], doc['role'], block['page'])
                counts[key] = counts.get(key, 0) + 1
    return [{'doc_id': d, 'role': r, 'page': p, 'changes': n} for (d, r, p), n in counts.items()]


def _inside(word, box):
    x, y = (word['x0'] + word['x1']) / 2, (word['top'] + word['bottom']) / 2
    return box[0] - .5 <= x <= box[2] + .5 and box[1] - .5 <= y <= box[3] + .5


def _lines(words):
    lines = []
    for word in sorted(words, key=lambda w: w['top']):
        if not lines or abs(lines[-1][0]['top'] - word['top']) > 3:
            lines.append([])
        lines[-1].append(word)
    return [w for line in lines for w in sorted(line, key=lambda w: w['x0'])]


def block_words(words, block):
    """The words the parser joined into this block, or None when no reading order reproduces its original text."""
    box, original = block.get('bbox'), block.get('original_text', block['text'])
    if not box:
        return None
    selected = [w for w in words if _inside(w, box)]
    for order in (selected, _lines(selected)):
        if ' '.join(w['text'] for w in order) == original:
            return order
    return None


def _union(words):
    return [min(w['x0'] for w in words), min(w['top'] for w in words),
            max(w['x1'] for w in words), max(w['bottom'] for w in words)]


def _by_line(words):
    groups = []
    for word in words:
        if groups and abs(groups[-1][-1]['top'] - word['top']) <= 3:
            groups[-1].append(word)
        else:
            groups.append([word])
    return [_union(g) for g in groups]


def block_marks(words, block):
    """Marks for one changed block: [{block_id, boxes, old, new, exact}]."""
    order = block_words(words, block)
    old, new = block.get('original_text', block['text']), block['text']
    if order is None:
        return [{'block_id': block['id'], 'boxes': [block['bbox']] if block.get('bbox') else [], 'old': old,
                 'new': new, 'exact': False}]
    before, after = old.split(' '), new.split(' ')
    marks = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        anchor = order[i1:i2] or order[max(i1 - 1, 0):max(i1, 1)]  # an insertion marks the word before it
        marks.append({'block_id': block['id'], 'boxes': _by_line(anchor), 'old': ' '.join(before[i1:i2]),
                      'new': ' '.join(after[j1:j2]), 'exact': True})
    return marks


def page_marks(source, doc, page):
    """{width, height, marks} for one page of a PDF document; source: path or bytes of the original PDF."""
    blocks = [b for b in doc['blocks'] if b['page'] == page and b['text'] != b.get('original_text', b['text'])]
    with RENDER_LOCK, pdfplumber.open(io.BytesIO(source) if isinstance(source, bytes) else source) as pdf:
        pdf_page = pdf.pages[page - 1]
        words = pdf_page.extract_words(x_tolerance=2, y_tolerance=3)
        width, height = pdf_page.width, pdf_page.height
    return {'width': width, 'height': height, 'marks': [m for b in blocks for m in block_marks(words, b)]}


def render_page(source, page):
    with RENDER_LOCK, pdfplumber.open(source) as pdf:
        picture = pdf.pages[page - 1].to_image(resolution=RESOLUTION).original
    buffer = io.BytesIO()
    picture.convert('RGB').save(buffer, format='PNG')
    return buffer.getvalue()


def _document(pid, doc_id, page):
    from . import main
    project = main.load(pid)
    doc = next((d for d in project['documents'] if d['id'] == doc_id and d.get('format') != 'docx'), None)
    if not doc or not any(p['page'] == page for p in doc['pages']):
        raise ValueError('Unknown PDF document page.')
    return main.store.folder(pid) / 'inputs' / doc['source'], doc


@router.get('/api/projects/{pid}/revised-pages')
def revised_pages(pid: str):
    from . import main
    return changed_pages(main.load(pid))


@router.get('/api/projects/{pid}/documents/{doc_id}/pages/{page}/marks')
def marks(pid: str, doc_id: str, page: int):
    source, doc = _document(pid, doc_id, page)
    return page_marks(source, doc, page)


@router.get('/api/projects/{pid}/documents/{doc_id}/pages/{page}/image')
def image(pid: str, doc_id: str, page: int):
    source, _ = _document(pid, doc_id, page)
    return Response(render_page(source, page), media_type='image/png', headers={'Cache-Control': 'max-age=3600'})
