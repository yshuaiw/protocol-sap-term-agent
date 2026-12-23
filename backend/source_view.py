"""A temporary copy of an original PDF with one occurrence highlighted, for the browser's own PDF reader.

A web page cannot draw inside that reader, so the highlight is a standard PDF annotation appended to a copy in memory.
The stored original is never changed and the copy is never saved. When the occurrence cannot be located exactly (text
inside an image, an unmatched reading order) the caller shows the original instead; a position is never guessed.
"""
import difflib
import io
import logging
from urllib.parse import quote

import pdfplumber
from pypdf import PdfWriter
from pypdf.annotations import Highlight
from pypdf.generic import ArrayObject, FloatObject

from .ai.vision import RENDER_LOCK
from .pdf_marks import _by_line, block_words

COLOR = 'ffd54a'
log = logging.getLogger(__name__)


def find_occurrence(project, doc_id, occurrence_id):
    """The registered mention, or a preview row that is not a mention (a phrase or nested form); newest preview first."""
    rows = [*project['mentions'], *(i for plan in reversed(project['plans']) for i in plan['items'])]
    return next((r for r in rows if r['id'] == occurrence_id and r['doc_id'] == doc_id), None)


def covered_words(text, start, end):
    """{word index: (from, to) characters} of the words behind text[start:end], split at single spaces."""
    covered, position = {}, 0
    for k, word in enumerate(text.split(' ')):
        a, b = max(start - position, 0), min(end - position, len(word))
        if a < b:
            covered[k] = (a, b)
        position += len(word) + 1
    return covered


def original_words(block, start, end):
    """{index of the original word: (from, to) characters, or None for the whole word} behind text[start:end].

    Applied renames change the block text, so a changed word leads back to the original words it replaced.
    """
    before, after = block.get('original_text', block['text']).split(' '), block['text'].split(' ')
    covered = covered_words(block['text'], start, end)
    codes = ([('equal', 0, len(before), 0, len(after))] if before == after else
             difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes())
    spans = {}
    for tag, i1, i2, j1, j2 in codes:
        for k, span in covered.items():
            if j1 <= k < j2:
                spans.update({i1 + k - j1: span} if tag == 'equal' else {i: None for i in range(i1, i2)})
    return spans


def char_boxes(order, spans):
    """One box per line around these characters of the block's words, in pdfplumber page coordinates."""
    parts = []
    for i, span in sorted(spans.items()):
        chars = order[i].get('chars', [])
        # A ligature is one glyph for several letters: mark the whole word rather than count characters wrongly.
        parts += chars[slice(*span)] if span and len(chars) == len(order[i]['text']) else [order[i]]
    return _by_line(parts)


def to_pdf(page, rotation, mediabox, box):
    """pdfplumber's top-left coordinates of the displayed page -> the PDF's own coordinates [x0, y0, x1, y1]."""
    left, bottom, right, top = mediabox
    corners = []
    for x, y in ((box[0], box[1]), (box[2], box[3])):
        x, y = x - page.mediabox[0], page.height - (y - page.mediabox[1])
        corners.append({90: (right - y, bottom + x), 180: (right - x, top - y), 270: (left + y, top - x)}
                       .get(rotation, (left + x, bottom + y)))
    (xa, ya), (xb, yb) = corners
    return [min(xa, xb), min(ya, yb), max(xa, xb), max(ya, yb)]


def highlighted_copy(path, doc, occurrence):
    """PDF bytes with the occurrence highlighted, or None when it cannot be located or the PDF cannot be annotated."""
    block = next((b for b in doc['blocks'] if b['id'] == occurrence['block_id']), None)
    start, end = occurrence['start'], occurrence['end']
    # A row of an older preview may no longer describe the current text.
    if not block or block['text'][start:end] != occurrence['text']:
        return None
    with RENDER_LOCK, pdfplumber.open(path) as pdf:
        page = pdf.pages[block['page'] - 1]
        order = block_words(page.extract_words(x_tolerance=2, y_tolerance=3, return_chars=True), block)
        boxes = char_boxes(order, original_words(block, start, end)) if order else []
        if not boxes:
            return None
        try:
            writer = PdfWriter(path, incremental=True)
            target = writer.pages[block['page'] - 1]
            for box in boxes:
                x0, y0, x1, y1 = to_pdf(page, target.rotation % 360, [float(v) for v in target.mediabox], box)
                corners = ArrayObject(FloatObject(v) for v in (x0, y1, x1, y1, x0, y0, x1, y0))
                writer.add_annotation(target, Highlight(rect=(x0, y0, x1, y1), quad_points=corners,
                                                        highlight_color=COLOR))
            result = io.BytesIO()
            writer.write(result)
        except Exception as error:  # a malformed or protected PDF must still open, only without the highlight
            log.warning('PDF could not be annotated: %s', type(error).__name__)
            return None
    return result.getvalue()


def inline_name(name):
    return "inline; filename*=utf-8''" + quote(name.rsplit('.', 1)[0] + ' (highlighted).pdf')
