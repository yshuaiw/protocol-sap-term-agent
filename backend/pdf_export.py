"""The original PDF with every applied change as a highlighted suggestion and a comment "old -> new".

Annotations are appended to a copy, so the original bytes, page layout and signatures stay as they are. The page text is
not rewritten: a PDF has no reflowing text, and the reviewer transfers the suggestions to the source document.
"""
import io
from datetime import datetime, timezone

import pdfplumber
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Highlight, Text
from pypdf.errors import DependencyError, FileNotDecryptedError
from pypdf.generic import ArrayObject, FloatObject, NameObject, TextStringObject

from .ai.vision import RENDER_LOCK
from .pdf_marks import block_words
from .revision_edits import block_edits
from .source_view import char_boxes, covered_words, to_pdf

AUTHOR = 'Protocol/SAP terminology agent'
EXACT, WHOLE_BLOCK = 'ffd54a', 'a9cdfb'
PROTECTED = 'The PDF is protected against changes, so no comments were added; the change log lists every change.'


def suggestion(original, start, end, new):
    old = original[start:end]
    if old and new:
        return f'Replace “{old}” with “{new}”'
    if old:
        return f'Delete “{old}”'
    before, after = original[:start].split(), original[start:].split()
    place = f' after “{before[-1]}”' if before else f' before “{after[0]}”' if after else ''
    return f'Insert “{new.strip()}”{place}'


def suggestions(words, block, changes):
    """[{text, boxes, kind}] for one changed block; kind: exact words, the whole block, or a page note."""
    original = block.get('original_text', block['text'])
    edits = block_edits(block, changes)
    order = block_words(words, block)
    if order is None:
        listing = '\n'.join(suggestion(original, *e) for e in edits)
        if block.get('bbox'):
            return [{'text': listing + '\n(The exact words could not be located; the whole block is marked.)',
                     'boxes': [block['bbox']], 'kind': 'block'}]
        return [{'text': listing + '\n(In text read from an image on this page.)', 'boxes': [], 'kind': 'page note'}]
    result = []
    for start, end, new in edits:
        # An insertion has no words of its own: mark the character next to it.
        a, b = (start, end) if end > start else (max(start - 1, 0), max(start, 1))
        while a > 0 and not original[a:b].strip():
            a -= 1
        result.append({'text': suggestion(original, start, end, new), 'kind': 'exact',
                       'boxes': char_boxes(order, covered_words(original, a, b))})
    return result


def _comment(annotation, name, text, stamp):
    for key, value in {'/NM': name, '/Contents': text, '/T': AUTHOR, '/Subj': 'Suggested change',
                       '/CreationDate': stamp, '/M': stamp}.items():
        annotation[NameObject(key)] = TextStringObject(value)
    return annotation


def _write(content, doc, planned, export_id):
    """(PDF bytes, {comment name: (page, text)})"""
    writer = PdfWriter(io.BytesIO(content), incremental=True)
    stamp, names, notes = datetime.now(timezone.utc).strftime("D:%Y%m%d%H%M%S+00'00'"), {}, {}
    for number, (page_number, geometry, mark) in enumerate(planned, 1):
        page = writer.pages[page_number - 1]
        rotation, mediabox = page.rotation % 360, [float(v) for v in page.mediabox]
        name = f'{export_id}-{number}'
        names[name] = (page_number, mark['text'])
        if mark['boxes']:
            corners = [to_pdf(geometry, rotation, mediabox, box) for box in mark['boxes']]
            quads = ArrayObject(FloatObject(v) for x0, y0, x1, y1 in corners for v in (x0, y1, x1, y1, x0, y0, x1, y0))
            rect = (min(c[0] for c in corners), min(c[1] for c in corners),
                    max(c[2] for c in corners), max(c[3] for c in corners))
            annotation = Highlight(rect=rect, quad_points=quads, printing=True,
                                   highlight_color=EXACT if mark['kind'] == 'exact' else WHOLE_BLOCK)
        else:
            shift = 24 * notes.get(page_number, 0)
            notes[page_number] = notes.get(page_number, 0) + 1
            box = to_pdf(geometry, rotation, mediabox, [12 + shift, 12, 32 + shift, 32])
            annotation = Text(rect=tuple(box), text=mark['text'])
        writer.add_annotation(page, _comment(annotation, name, mark['text'], stamp))
    result = io.BytesIO()
    writer.write(result)
    return result.getvalue(), names


def _reread(data, export_id):
    found = {}
    for number, page in enumerate(PdfReader(io.BytesIO(data)).pages, 1):
        for annotation in page.get('/Annots') or []:
            annotation = annotation.get_object()
            if str(annotation.get('/NM', '')).startswith(export_id + '-'):
                found[str(annotation['/NM'])] = (number, str(annotation['/Contents']))
    return found


class _Page:
    """The size and origin of a pdfplumber page, kept after the page is closed."""
    def __init__(self, page):
        self.height, self.mediabox = page.height, page.mediabox


def export_pdf(source, content, path, changes, export_id):
    """Write the commented copy and return its report; a protected PDF is reported and not written."""
    by_block = {}
    for change in changes:
        by_block.setdefault(change['block_id'], []).append(change)
    changed = [b for b in source['blocks'] if b['text'] != b.get('original_text', b['text'])]
    planned = []
    with RENDER_LOCK, pdfplumber.open(io.BytesIO(content)) as pdf:
        for number in sorted({b['page'] for b in changed}):
            page = pdf.pages[number - 1]
            words = page.extract_words(x_tolerance=2, y_tolerance=3, return_chars=True)
            for block in (b for b in changed if b['page'] == number):
                planned += [(number, _Page(page), mark) for mark in suggestions(words, block, by_block.get(block['id'], []))]
            page.close()
    report = {'role': source['role'], 'format': 'pdf', 'blocks_expected': len(changed), 'blocks_reread': len(changed),
              'exact_text_match': True, 'failed_anchors': [], 'suggestions': len(planned),
              'marked_whole_block': sum(m['kind'] == 'block' for _, _, m in planned),
              'page_notes': sum(m['kind'] == 'page note' for _, _, m in planned),
              'coverage_warnings': source['warnings']}
    data = content
    if planned:
        try:
            data, names = _write(content, source, planned, export_id)
        except (NotImplementedError, DependencyError, FileNotDecryptedError):
            return {**report, 'suggestions': 0, 'blocks_reread': 0, 'not_written': PROTECTED}
        if not data.startswith(content) or _reread(data, export_id) != names:
            raise ValueError('PDF comment verification failed; exports were not published.')
    path.write_bytes(data)
    if path.read_bytes() != data:
        raise ValueError('PDF comment verification failed; exports were not published.')
    return report
