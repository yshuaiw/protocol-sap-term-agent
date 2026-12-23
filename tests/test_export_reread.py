"""DOCX exports must preserve whitespace and reject a file whose reread text differs."""
import io
import zipfile

import pytest
from docx import Document

from backend import docx_export, docx_tracked
from backend.docx_input import P, paragraph_text, parse_docx, read_package, xml


def exporters(content, doc, folder):
    log = [{'block_id': doc['blocks'][0]['id'], 'old': 'Arm A', 'new': 'Group 1', 'start': 0}]
    return {'clean': lambda: docx_export.export_docx(doc, content, folder / 'clean.docx'),
            'tracked': lambda: docx_tracked.export_tracked(doc, content, folder / 'tracked.docx', log)}


def renamed_document():
    word = Document()
    word.add_paragraph('Arm A\nreceives\t10  mg. ')
    data = io.BytesIO()
    word.save(data)
    doc = parse_docx(data.getvalue(), 'Protocol', 1, 1, 'a.docx')
    doc['blocks'][0]['text'] = doc['blocks'][0]['text'].replace('Arm A', 'Group 1')
    return data.getvalue(), doc


@pytest.mark.parametrize('kind', ['clean', 'tracked'])
def test_breaks_tabs_and_spaces_survive(tmp_path, kind):
    content, doc = renamed_document()
    exporters(content, doc, tmp_path)[kind]()
    paragraph = next(xml(read_package((tmp_path / f'{kind}.docx').read_bytes())['word/document.xml']).iter(P))
    assert paragraph_text(paragraph) == 'Group 1\nreceives\t10  mg. '


@pytest.mark.parametrize('kind,module', [('clean', docx_export), ('tracked', docx_tracked)])
@pytest.mark.parametrize('part', ['word/document.xml', 'word/styles.xml'])
def test_a_damaged_file_is_rejected(tmp_path, monkeypatch, kind, module, part):
    content, doc = renamed_document()

    class Damaged(zipfile.ZipFile):
        def writestr(self, name, data, *args, **kwargs):
            if name == part:
                data = data.replace(b'receives', b'received').replace(b'Normal', b'Norman')
            super().writestr(name, data, *args, **kwargs)
    monkeypatch.setattr(module.zipfile, 'ZipFile', Damaged)
    with pytest.raises(ValueError, match='failed|unrelated'):
        exporters(content, doc, tmp_path)[kind]()
