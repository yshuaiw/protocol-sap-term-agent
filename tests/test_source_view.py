"""PDF originals are displayed by the browser's own reader; Word originals stay downloads."""
import backend.main as main


def test_pdf_source_is_shown_inline_and_docx_is_downloaded(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    folder = tmp_path / 'p' / 'inputs'
    folder.mkdir(parents=True)
    (folder / 'a.pdf').write_bytes(b'%PDF-1.4 synthetic')
    (folder / 'b.docx').write_bytes(b'PK synthetic')
    project = {'id': 'p', 'documents': [{'id': 'a', 'source': 'a.pdf', 'name': 'Protocol é.pdf', 'format': 'pdf'},
                                        {'id': 'b', 'source': 'b.docx', 'name': 'SAP.docx', 'format': 'docx'}]}
    monkeypatch.setattr(main, 'load', lambda pid: project)
    monkeypatch.setattr(main.store, 'folder', lambda pid: tmp_path / 'p')
    client = TestClient(main.app)
    pdf, docx = (client.get(f'/api/projects/p/documents/{d}/source') for d in 'ab')
    assert pdf.headers['content-type'] == 'application/pdf' and pdf.content == b'%PDF-1.4 synthetic'
    assert pdf.headers['content-disposition'].startswith('inline')
    assert docx.headers['content-disposition'].startswith('attachment')
    assert pdf.headers['cache-control'] == docx.headers['cache-control'] == 'no-cache'


def test_page_is_revalidated_after_a_rebuild(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    (tmp_path / 'index.html').write_text('<p>page</p>', encoding='utf8')
    app = FastAPI()
    app.mount('/', main.FrontendFiles(directory=tmp_path, html=True))
    first = TestClient(app).get('/')
    again = TestClient(app).get('/', headers={'If-None-Match': first.headers['etag']})
    assert first.headers['cache-control'] == again.headers['cache-control'] == 'no-cache'
    assert (first.status_code, again.status_code) == (200, 304)
