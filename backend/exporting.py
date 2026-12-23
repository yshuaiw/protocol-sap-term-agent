"""Exports of the applied renames: a commented copy of a PDF, or a tracked and a clean copy of a DOCX.

Originals stay separate and hash-verified unchanged.
"""
import hashlib
import json
from pathlib import Path

from .docx_export import export_docx
from .docx_tracked import export_tracked
from .pdf_export import export_pdf


def export_pair(project, folder: Path, log: list, export_id: str):
    out = folder / 'exports' / export_id
    out.mkdir(parents=True, exist_ok=True)
    files, checks = [], []
    for source in project['documents']:
        original = (folder / 'inputs' / source['source']).read_bytes()
        if hashlib.sha256(original).hexdigest() != source['sha256']:
            raise ValueError('Original source file changed; exports were not published.')
        blocks = {b['id'] for b in source['blocks']}
        changes = [c for c in log if c['block_id'] in blocks]
        if source.get('format') == 'docx':
            clean, tracked = (f"{source['role']}_{kind}.docx" for kind in ('revised', 'tracked_changes'))
            check = export_docx(source, original, out / clean)
            check['tracked_changes'] = export_tracked(source, original, out / tracked, changes)
            checks.append(check)
            files += [tracked, clean]
        else:
            name = f"{source['role']}_suggested_changes.pdf"
            checks.append(export_pdf(source, original, out / name, changes, export_id))
            if not checks[-1].get('not_written'):
                files.append(name)
    for source, check in zip(project['documents'], checks):
        original = (folder / 'inputs' / source['source']).read_bytes()
        check['original_source_hashes_match'] = hashlib.sha256(original).hexdigest() == source['sha256']
    report = {'export_id': export_id, 'approved_changes': log, 'documents': checks,
              'verified': all(c['exact_text_match'] and c['original_source_hashes_match'] for c in checks),
              'limits': ['Verification covers exact text, approved patch reconciliation and original source hashes, not semantic correctness.',
                         'PDF copies carry the changes as comments; the page text is not rewritten. Comments on a whole block or page mark text whose exact position could not be located.',
                         'The tracked Word copy gives the original text when all changes are rejected and the clean copy when all are accepted; the result is not opened in Word by this check.']}
    for name, value in (('verification.json', report), ('change-log.json', log), ('mention-index.json', project['mentions'])):
        (out / name).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
    if not report['verified']:
        raise ValueError('Original source file changed; exports were not published.')
    return {'id': export_id, 'files': files + ['verification.json', 'change-log.json', 'mention-index.json'], 'verification': report}
