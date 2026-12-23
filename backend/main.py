import hashlib
import io
import json
import os
import zipfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .input_documents import inspect_input, parse_input
from .ai.client import ModelError
from .ai.routes import router as ai_router, failed_run, new_client
from .ai.settings_routes import router as settings_router
from .ai.review import review_plan
from .exporting import export_pair
from .pdf_marks import router as pdf_marks_router
from .registry import CATEGORIES, build_registry, reindex_after_edits, rescan, uid
from .revisions import changed_numbers, patch_blocks, preview
from .store import LOCK, Store
from .project_lifecycle import ProjectOperationMiddleware
from .source_view import find_occurrence, highlighted_copy, inline_name
from .project_routes import router as project_router
from .operation_routes import router as operation_router, OperationMiddleware
from .explanation_routes import router as explanation_router

ROOT = Path(__file__).resolve().parents[1]
# Without this a browser may reuse an old page or an old download response after an update.
REVALIDATE = {'Cache-Control': 'no-cache'}
store = Store(os.environ.get('TERM_AGENT_DATA', ROOT / 'data' / 'projects'))
app = FastAPI(title='Protocol SAP Terminology Agent', version='0.2.0')
app.include_router(ai_router)
app.include_router(settings_router)
app.include_router(project_router)
app.include_router(operation_router)
app.include_router(explanation_router)
app.include_router(pdf_marks_router)
app.add_middleware(ProjectOperationMiddleware, store_getter=lambda: store)
app.add_middleware(OperationMiddleware, store_getter=lambda: store)


@app.exception_handler(ValueError)
async def invalid_request(request, exc):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=getattr(exc, 'status_code', 400), content={'detail': str(exc)})


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ConceptEdit(Strict):
    revision: int
    name: str = Field(min_length=1, max_length=200)
    category: str
    aliases: list[str] = Field(default_factory=list, max_length=50)
    confirmed: bool = False
    note: str = Field(default='', max_length=2000)


class MentionEdit(Strict):
    revision: int
    concept_id: str
    status: str


class PlanRequest(Strict):
    revision: int
    concept_id: str
    mappings: dict[str, str]
    mode: str = 'ai'
    request: str = Field(default='', max_length=3000)  # the naming request the mappings came from, if any
    scope: str = 'both'  # Protocol or SAP when the request limits the rename to that document


class ApplyRequest(Strict):
    revision: int
    approved_ids: list[str]
    coverage_acknowledged: bool = False
    export: bool = True  # False: apply only; POST /exports later writes every applied change together


class ExportRequest(Strict):
    revision: int
    coverage_acknowledged: bool = False


class RestoreRequest(Strict):
    revision: int
    snapshot: int


def guard(project, revision):
    if project['revision'] != revision:
        raise ValueError('Project changed in another tab. Reload before saving.')


def load(pid):
    project = store.load(pid)
    store.validate_sources(project)
    return project


async def read_upload(file, max_size=50 * 1024 * 1024):
    content = await file.read(max_size + 1)
    if len(content) > max_size:
        raise ValueError('Upload exceeds size limit.')
    return content


@app.get('/api/health')
def health():
    return {'status': 'ok', 'version': app.version, 'engine': 'provider-ai-v1', 'model_calls_on_startup': False}


@app.post('/api/inspect')
async def inspect(file: UploadFile = File(...)):
    content = await read_upload(file)
    try:
        return inspect_input(content)
    except Exception as exc:
        raise ValueError('Could not inspect document. Use a valid unlocked PDF or macro-free DOCX.') from exc


@app.get('/api/projects')
def projects():
    return store.list()


@app.post('/api/projects')
async def create(name: str = Form(...), selections: str = Form(...), version_note: str = Form(''),
                 files: list[UploadFile] = File(...), engine: str = Form('ai')):
    if not name.strip() or len(name) > 200:
        raise ValueError('Enter a project name of 1 to 200 characters.')
    try:
        choices = json.loads(selections)
    except json.JSONDecodeError as exc:
        raise ValueError('Invalid document selections.') from exc
    if len(files) not in (1, 2) or len(choices) != 2 or {c['role'] for c in choices} != {'Protocol', 'SAP'}:
        raise ValueError('Select independent Protocol/SAP PDF or DOCX files, or nonoverlapping ranges in one combined PDF.')
    contents = [await read_upload(f) for f in files]
    documents, inputs = [], {}
    for choice in choices:
        index = choice['file_index']
        if type(index) is not int or not 0 <= index < len(contents):
            raise ValueError('Invalid input file selection.')
        if type(choice['start']) is not int or type(choice['end']) is not int:
            raise ValueError('Page bounds must be integers.')
        content = contents[index]
        try:
            doc = parse_input(content, choice['role'], choice['start'], choice['end'], Path(files[index].filename or 'input').name)
        except Exception as exc:
            raise ValueError(f"Could not parse {choice['role']}: {exc}") from exc
        source = hashlib.sha256(content).hexdigest()[:16] + '.' + doc['format']
        doc['source'] = source
        inputs[source] = content
        documents.append(doc)
    a, b = documents
    if a['source'] == b['source'] and max(a['start'], b['start']) <= min(a['end'], b['end']):
        raise ValueError('Protocol and SAP page ranges must not overlap in a combined file.')
    if engine not in ('ai', 'rules'):
        raise ValueError('Unknown registry engine.')
    if engine == 'rules' and any(not any(p['words'] for p in d['pages']) for d in documents):
        raise ValueError('A selected document has no extractable text. OCR is required before registry generation.')
    with LOCK:
        project = store.create(name.strip(), documents, inputs, version_note.strip())
        if engine == 'rules':
            build_registry(project)
            project['engine'] = 'rules-v1; explicit baseline'
            return store.save(project, 'Generated explicit rule baseline; no model calls or semantic linking')
        project['engine'] = 'pending-ai'
        return store.save(project, 'Ready for explicit AI generation; import made no model requests')


@app.get('/api/projects/{pid}')
def project(pid: str):
    with LOCK:
        return load(pid)


@app.put('/api/projects/{pid}/concepts/{cid}')
def edit_concept(pid: str, cid: str, edit: ConceptEdit):
    with LOCK:
        p = load(pid)
        guard(p, edit.revision)
        if edit.category not in CATEGORIES or any(not a.strip() or len(a) > 200 for a in edit.aliases):
            raise ValueError('Invalid category or alias.')
        concept = next((c for c in p['concepts'] if c['id'] == cid), None)
        if not concept:
            raise ValueError('Unknown concept.')
        # Old standard name remains searchable after a metadata-only name correction.
        aliases = list(dict.fromkeys(a.strip() for a in edit.aliases))
        if edit.name.strip().casefold() != concept['name'].casefold() and concept['name'] not in aliases:
            aliases.append(concept['name'])
        concept.update(name=edit.name.strip(), category=edit.category, aliases=aliases,
                       confirmed=edit.confirmed, note=edit.note, review_origin='reviewer')
        rescan(p, {cid})
        return store.save(p, f"Corrected registry concept {cid}; document text unchanged")


@app.post('/api/projects/{pid}/concepts')
def add_concept(pid: str, edit: ConceptEdit):
    with LOCK:
        p = load(pid)
        guard(p, edit.revision)
        if edit.category not in CATEGORIES or not edit.name.strip() or any(not a.strip() or len(a) > 200 for a in edit.aliases):
            raise ValueError('Invalid concept or alias.')
        p['concepts'].append({'id': uid(), 'name': edit.name.strip(), 'category': edit.category,
                              'aliases': edit.aliases, 'confirmed': edit.confirmed, 'note': edit.note, 'evidence': 'Added by reviewer.'})
        rescan(p, {p['concepts'][-1]['id']})
        return store.save(p, 'Added reviewer concept and indexed exact forms throughout selected documents')


@app.put('/api/projects/{pid}/mentions/{mid}')
def edit_mention(pid: str, mid: str, edit: MentionEdit):
    with LOCK:
        p = load(pid)
        guard(p, edit.revision)
        if edit.status not in ('confirmed', 'unresolved', 'preserve') or edit.concept_id not in {c['id'] for c in p['concepts']}:
            raise ValueError('Invalid concept association or review status.')
        mention = next((m for m in p['mentions'] if m['id'] == mid), None)
        if not mention:
            raise ValueError('Unknown occurrence.')
        mention.update(concept_id=edit.concept_id, status=edit.status, manual=True, review_origin='reviewer')
        if edit.concept_id not in mention['candidates']:
            mention['candidates'].append(edit.concept_id)
        return store.save(p, f'Corrected occurrence association {mid}; document text unchanged')


@app.post('/api/projects/{pid}/plans')
def make_plan(pid: str, request: PlanRequest):
    with LOCK:
        p = load(pid)
        guard(p, request.revision)
    if request.mode == 'ai':
        client = new_client(pid)
        try:
            plan = review_plan(p, request.concept_id, request.mappings, client, request.request, request.scope)
        except (ValueError, ModelError) as exc:
            # Keep why the preview failed with the project (calls included), then report it.
            failed_run(pid, {'id': uid(), 'stage': 'rename_review', 'concept_id': request.concept_id,
                             'mappings': request.mappings, 'error': str(exc),
                             'configuration': client.settings.provenance()}, client)
            raise
        p.setdefault('ai_runs', []).append({'id': uid(), 'stage': 'rename_review', 'status': 'completed',
                                          'configuration': client.settings.provenance(), 'calls': client.records})
    elif request.mode == 'rules':
        plan = preview(p, request.concept_id, request.mappings, request.scope)
        plan['engine'] = 'rules-v1; explicit baseline'
    else:
        raise ValueError('Unknown review mode.')
    with LOCK:
        guard(load(pid), request.revision)
        p['plans'].append(plan)
        # A preview is valid at the revision that contains it; persist once atomically.
        plan['base_revision'] = p['revision'] + 1
        return store.save(p, 'Created replacement preview with update, preserve and unresolved evidence')


def verify_patch_delta(before, after, plan, approved):
    from collections import defaultdict
    changes = defaultdict(list)
    for item in plan['items']:
        if item['id'] in approved:
            changes[item['block_id']].append(item)
    new_blocks = {b['id']: b['text'] for d in after['documents'] for b in d['blocks']}
    for doc in before['documents']:
        for block in doc['blocks']:
            text, cursor, pieces = block['text'], 0, []
            for item in sorted(changes[block['id']], key=lambda i: i['start']):
                pieces.extend((text[cursor:item['start']], item['new']))
                cursor = item['end']
            pieces.append(text[cursor:])
            expected = ''.join(pieces)
            if new_blocks[block['id']] != expected:
                raise ValueError('Unexpected difference detected; nothing committed.')
    # Approved spans are the only changes. A proposed update may add or remove a number (a relabel) but never
    # replace one; a reviewer-approved unresolved occurrence may, because the reviewer decided it.
    if any(i['id'] in approved and i['proposal'] == 'update' and changed_numbers(i['text'], i['new'])
           for i in plan['items']):
        raise ValueError('Unexpected numerical change in a proposed update; nothing committed.')


@app.post('/api/projects/{pid}/plans/{plan_id}/apply')
def apply(pid: str, plan_id: str, request: ApplyRequest):
    with LOCK:
        p = load(pid)
        guard(p, request.revision)
        if request.export and not request.coverage_acknowledged:
            raise ValueError('Acknowledge coverage and reconstruction limits before export.')
        plan = next((r for r in p['plans'] if r['id'] == plan_id), None)
        if not plan:
            raise ValueError('Unknown preview.')
        before = store.clone(p)
        log = patch_blocks(p, plan, request.approved_ids)
        verify_patch_delta(before, p, plan, set(request.approved_ids))
        reindex_after_edits(p, plan, set(request.approved_ids))
        change_log(p).extend({**entry, 'plan_id': plan['id'], 'request': plan.get('request', '')} for entry in log)
        if not request.export:
            return store.save(p, f"Applied {len(log)} individually approved changes; export pending")
        p['exports'].append(export_applied(p, pid))
        return store.save(p, f"Applied {len(log)} individually approved changes; exported and verified both documents")


def change_log(p):
    """Every applied change since import; a project from before the log is seeded from its exports' change logs."""
    return p.setdefault('change_log', [c for e in p['exports'] for c in e['verification']['approved_changes']])


def export_applied(p, pid):
    """Both documents as they read now, with the change log of every applied rename (before = original text)."""
    log = change_log(p)
    result = export_pair(p, store.folder(pid), log, uid())
    changed = {i['block_id'] for i in log}
    blocks = [b for d in p['documents'] for b in d['blocks'] if b['id'] in changed]
    result['before_blocks'] = {b['id']: b.get('original_text', b['text']) for b in blocks}
    result['after_blocks'] = {b['id']: b['text'] for b in blocks}
    result['verification']['approved_delta_match'] = True
    result['plans'] = len({c.get('plan_id') for c in log})
    report_path = store.folder(pid) / 'exports' / result['id'] / 'verification.json'
    report_path.write_text(json.dumps(result['verification'], indent=2, ensure_ascii=False), encoding='utf-8')
    return result


@app.post('/api/projects/{pid}/exports')
def export_all(pid: str, request: ExportRequest):
    with LOCK:
        p = load(pid)
        guard(p, request.revision)
        if not request.coverage_acknowledged:
            raise ValueError('Acknowledge coverage and reconstruction limits before export.')
        if not change_log(p):
            raise ValueError('Apply at least one approved change before exporting.')
        p['exports'].append(export_applied(p, pid))
        return store.save(p, f"Exported all {len(p['change_log'])} applied changes; verified both documents")


@app.get('/api/projects/{pid}/exports/{export_id}/{filename}')
def download_export(pid: str, export_id: str, filename: str):
    p = load(pid)
    result = next((r for r in p['exports'] if r['id'] == export_id), None)
    if not result or filename not in result['files']:
        raise HTTPException(404, 'Export not found.')
    return FileResponse(store.folder(pid) / 'exports' / export_id / filename, filename=filename)


@app.get('/api/projects/{pid}/documents/{doc_id}/source')
def source(pid: str, doc_id: str, occurrence: str = ''):
    p = load(pid)
    doc = next((d for d in p['documents'] if d['id'] == doc_id), None)
    if not doc:
        raise ValueError('Unknown document.')
    word = doc.get('format') == 'docx'
    media = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' if word else 'application/pdf'
    path = store.folder(pid) / 'inputs' / doc['source']
    found = None if word or not occurrence else find_occurrence(p, doc_id, occurrence)
    copy = found and highlighted_copy(path, doc, found)
    if copy:
        return Response(copy, media_type=media, headers={'Content-Disposition': inline_name(doc['name']), **REVALIDATE})
    # Inline lets the browser's own PDF reader show the page; browsers can only download Word files.
    return FileResponse(path, media_type=media, filename=doc['name'],
                        content_disposition_type='attachment' if word else 'inline', headers=REVALIDATE)


@app.get('/api/projects/{pid}/bundle')
def bundle(pid: str):
    with LOCK:
        load(pid)
        return Response(store.bundle(pid), media_type='application/zip', headers={'Content-Disposition': f'attachment; filename="project-{pid}.zip"'})


@app.post('/api/bundles')
async def import_bundle(file: UploadFile = File(...)):
    content = await read_upload(file, 200 * 1024 * 1024)
    try:
        with LOCK:
            return store.import_bundle(content)
    except (zipfile.BadZipFile, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError('Invalid project archive.') from exc


@app.post('/api/projects/{pid}/restore')
def restore(pid: str, request: RestoreRequest):
    with LOCK:
        guard(load(pid), request.revision)
        return store.restore(pid, request.snapshot)


@app.get('/api/projects/{pid}/registry.json')
def registry_download(pid: str):
    p = load(pid)
    return Response(json.dumps({'concepts': p['concepts'], 'mentions': p['mentions']}, indent=2, ensure_ascii=False),
                    media_type='application/json', headers={'Content-Disposition': 'attachment; filename="registry.json"'})


class FrontendFiles(StaticFiles):
    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers.update(REVALIDATE)
        return response


dist = ROOT / 'frontend' / 'dist'
if dist.exists():
    app.mount('/', FrontendFiles(directory=dist, html=True), name='frontend')
