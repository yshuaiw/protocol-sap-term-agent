"""DOCX input is exported as a tracked-changes copy and a clean copy; no network."""
import hashlib
import io

import pytest
from docx import Document

from backend.docx_input import NS, P, paragraph_text, parse_docx, read_package, xml
from backend.docx_tracked import AUTHOR, export_tracked, rejected_text
from backend.exporting import export_pair


def word_file():
    word = Document()
    paragraph = word.add_paragraph('At the ')
    paragraph.add_run('Study clo').bold = True
    paragraph.add_run('sure visit').italic = True
    paragraph.add_run('\tand SCV.')
    word.add_table(1, 1).cell(0, 0).text = 'SCV'
    word.sections[0].header.paragraphs[0].text = 'SCV header'
    result = io.BytesIO()
    word.save(result)
    return result.getvalue()


def rename(doc, old, new):
    log = []
    for block in doc['blocks']:
        while old in block['text']:
            start = block['text'].rindex(old)
            log.append({'block_id': block['id'], 'old': old, 'new': new, 'start': start})
            block['text'] = block['text'][:start] + new + block['text'][start + len(old):]
    return log


def test_changes_are_tracked_with_formatting_and_can_be_rejected(tmp_path):
    content = word_file()
    doc = parse_docx(content, 'Protocol', 1, 1, 'a.docx')
    log = rename(doc, 'Study closure visit', 'End of Trial Visit') + rename(doc, 'SCV', 'EOTV')
    assert export_tracked(doc, content, tmp_path / 't.docx', log) == 4
    package = read_package((tmp_path / 't.docx').read_bytes())
    tree = xml(package['word/document.xml'])
    paragraph = next(tree.iter(P))
    assert paragraph_text(paragraph) == 'At the End of Trial Visit\tand EOTV.'
    assert rejected_text(paragraph) == 'At the Study closure visit\tand SCV.'
    deleted = paragraph.xpath('./w:del', namespaces=NS)
    assert [''.join(d.itertext()) for d in deleted] == ['Study clo', 'sure visit', 'SCV']
    assert deleted[0].xpath('boolean(./w:r/w:rPr/w:b)', namespaces=NS) and deleted[1].xpath('boolean(./w:r/w:rPr/w:i)', namespaces=NS)
    assert [''.join(i.itertext()) for i in paragraph.xpath('./w:ins', namespaces=NS)] == ['End of Trial Visit', 'EOTV']
    assert paragraph.xpath('boolean(./w:ins[1]/w:r/w:rPr/w:b)', namespaces=NS)  # the new name takes the first run's format
    marks = tree.xpath('.//w:ins|.//w:del', namespaces=NS)
    ids = [m.get('{' + NS['w'] + '}id') for m in marks]
    assert len(set(ids)) == len(ids) and {m.get('{' + NS['w'] + '}author') for m in marks} == {AUTHOR}
    assert not tree.xpath('.//w:del//w:t', namespaces=NS)
    before = read_package(content)
    assert {n for n in package if package[n] != before[n]} == {'word/document.xml', *(b['part'] for b in doc['blocks'] if b['region'] == 'header')}


def test_the_export_holds_a_tracked_and_a_clean_copy(tmp_path):
    (tmp_path / 'inputs').mkdir()
    content, documents, log = word_file(), [], []
    for role in ('Protocol', 'SAP'):
        (tmp_path / 'inputs' / f'{role}.docx').write_bytes(content)
        doc = parse_docx(content, role, 1, 1, role + '.docx')
        doc.update(source=role + '.docx', sha256=hashlib.sha256(content).hexdigest())
        log += rename(doc, 'SCV', 'EOTV')
        documents.append(doc)
    result = export_pair({'documents': documents, 'mentions': []}, tmp_path, log, 'x')
    assert result['files'][:4] == ['Protocol_tracked_changes.docx', 'Protocol_revised.docx', 'SAP_tracked_changes.docx', 'SAP_revised.docx']
    assert result['verification']['verified'] and [d['tracked_changes'] for d in result['verification']['documents']] == [3, 3]
    tracked, clean = ([paragraph_text(p) for p in xml(read_package((tmp_path / 'exports/x' / name).read_bytes())['word/document.xml']).iter(P)]
                      for name in result['files'][:2])
    assert tracked == clean and all((tmp_path / 'inputs' / f'{r}.docx').read_bytes() == content for r in ('Protocol', 'SAP'))


def test_a_changed_original_stops_the_export(tmp_path):
    (tmp_path / 'inputs').mkdir()
    content = word_file()
    (tmp_path / 'inputs' / 'a.docx').write_bytes(content + b'x')
    doc = {**parse_docx(content, 'Protocol', 1, 1, 'a.docx'), 'source': 'a.docx', 'sha256': hashlib.sha256(content).hexdigest()}
    with pytest.raises(ValueError, match='Original source file changed'):
        export_pair({'documents': [doc], 'mentions': []}, tmp_path, [], 'x')
