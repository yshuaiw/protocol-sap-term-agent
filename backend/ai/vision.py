import base64
import hashlib
import io
import threading

import pdfplumber

from .client import ModelError
from .concurrency import run_units
from .providers import PROVIDERS
from .schemas import VisionResult
from ..docx_input import read_package


TEXTLESS_WORDS = 30  # Pages with fewer extracted words (e.g. scans with only a running header) get visual transcription.


def textless(page):
    return page['words'] < TEXTLESS_WORDS


def report_images(doc, pages, run):
    """Image text on pages with a text layer is reported as unsupported content, not transcribed."""
    listed = [str(p['page']) for p in pages if p['images'] and not textless(p)]
    if listed:
        run['coverage_gaps'].append(f"{doc['role']}: image objects on pages {', '.join(listed)} were not transcribed; "
                                    'any image text there is unsupported content and needs source review.')


def media_url(raw, mime):
    return 'data:' + mime + ';base64,' + base64.b64encode(raw).decode()


def page_renderer(source):
    """Render on demand; pdfplumber objects are not thread-safe, so rendering is serialized."""
    lock, state = threading.Lock(), {}
    def render(number):
        with lock:
            if 'pdf' not in state:
                state['pdf'] = pdfplumber.open(source)
            picture = state['pdf'].pages[number - 1].to_image(resolution=120).original
            buffer = io.BytesIO()
            picture.convert('RGB').save(buffer, format='PNG')
            return buffer.getvalue()
    def close():
        if 'pdf' in state:
            state.pop('pdf').close()
    return render, close


def enrich_visual_text(project, folder, client, run):
    run['visual_units_completed'] = 0
    run['coverage_gaps'] = []
    if client.settings.pdf_mode == 'native' and not PROVIDERS[client.settings.vision_provider]['native_pdf']:
        raise ModelError('Selected visual provider does not support native PDF. Change API settings; no fallback was used.', fatal=True)
    units, closers = [], []
    for doc in project['documents']:
        # Regeneration always starts from native source text rather than stacking OCR duplicates.
        doc['blocks'] = [b for b in doc['blocks'] if b.get('evidence_kind') != 'visual_transcription']
        if doc.get('format', 'pdf') == 'pdf':
            if client.settings.pdf_mode == 'text':
                if any(p['images'] or not p['words'] for p in doc['pages']):
                    run['coverage_gaps'].append(f"{doc['role']}: text-only route does not interpret image text/blank or scanned pages.")
                continue
            source = folder / 'inputs' / doc['source']
            if client.settings.pdf_mode == 'native':
                # Original bytes, one selected page target at a time; never convert through Word.
                # Explicitly bounded: a large native request must be changed by the reviewer.
                if source.stat().st_size > 15 * 1024 * 1024:
                    raise ModelError('Original PDF exceeds the native-route 15 MiB limit. Select page-image mode explicitly.', fatal=True)
                raw = source.read_bytes()
                report_images(doc, doc['pages'], run)
                for page in filter(textless, doc['pages']):
                    units.append((doc, str(page['page']), page['page'], lambda raw=raw: raw, 'application/pdf', True))
                continue
            render, close = page_renderer(source)
            closers.append(close)
            report_images(doc, doc['pages'], run)
            for page in filter(textless, doc['pages']):
                units.append((doc, str(page['page']), page['page'], lambda n=page['page'], r=render: r(n), 'image/png', True))
        else:
            package = read_package((folder / 'inputs' / doc['source']).read_bytes())
            # DOCX always has a text layer: embedded images are reported as unsupported content, not transcribed.
            for name in package:
                if name.startswith('word/media/'):
                    run['coverage_gaps'].append(f"{doc['role']}: embedded {name} was retained but not visually interpreted.")
            for warning in doc['warnings']:
                if 'Embedded charts/objects' in warning or 'Equations or alternate-content' in warning:
                    run['coverage_gaps'].append(f"{doc['role']}: {warning}")

    def work(unit):
        doc, label, page, raw, mime, _ = unit
        native = '\n'.join(b['text'] for b in doc['blocks'] if b['page'] == page) if doc.get('format', 'pdf') == 'pdf' else ''
        return transcribe(doc, label, page, raw(), mime, native, client)

    def progress(index, outcome):
        run['visual_units_completed'] += 1

    try:
        outcomes = run_units(client, units, work, progress, label='Visual pages') if units else []
    finally:
        for close in closers:
            close()
    # Apply in source order so block order, chunking and later cache identities stay deterministic.
    for index, ((response, error), unit) in enumerate(zip(outcomes, units)):
        doc, label, page, _, _, editable = unit
        if error:
            run.setdefault('unprocessed', []).append({'stage': 'vision', 'batch': index, 'role': doc['role'],
                                                      'source_unit': label, 'error': error[:600]})
            run['coverage_gaps'].append(f"{doc['role']} {label}: visual transcription failed after retries; page image text not interpreted.")
            continue
        add_segments(doc, label, page, response, run, editable)


def transcribe(doc, label, page, raw, mime, native, client):
    url = media_url(raw, mime)
    payload = {'role': doc['role'], 'source_unit': label, 'native_text': native}
    if mime == 'application/pdf':
        payload.update(target_pdf_page=page, instruction='Transcribe ONLY this 1-based original PDF page. Ignore all other pages, including versions outside the selected range.')
        response = client.complete('vision', payload, VisionResult, pdf=url)
    else:
        response = client.complete('vision', payload, VisionResult, images=[url])
    client.accept()
    return {**response, '_native': native}


def add_segments(doc, label, page, response, run, editable):
    native = response['_native']
    for limit in response['limitations']:
        run['coverage_gaps'].append(f"{doc['role']} {label}: {limit}")
    for i, segment in enumerate(response['segments']):
        if segment['text'] in native:
            continue
        bid = doc['id'] + ':visual:' + hashlib.sha256((label + ':' + str(i)).encode()).hexdigest()[:16]
        doc['blocks'].append({'id': bid, 'page': page, 'region': 'image_text', 'model_region': segment['region'],
                              'text': segment['text'], 'original_text': segment['text'], 'bbox': None,
                              'evidence_kind': 'visual_transcription', 'editable': editable,
                              'visual_source': label, 'notice': 'Model transcription; verify against original source.'})
