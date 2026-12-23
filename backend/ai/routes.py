from fastapi import APIRouter
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

from .client import ModelClient, ModelError
from .config import Settings
from .review import InterpretationFailed, audit_export, interpret_request
from .vision import enrich_visual_text
from .workflow import generate_registry
from .explanations import supplement
from ..registry import uid
from ..store import LOCK, now

router = APIRouter(prefix='/api')


class RunRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int
    replace_registry: bool = False
    pdf_mode: Literal['vision', 'text', 'native'] | None = None


class InterpretRequest(RunRequest):
    text: str = Field(min_length=1, max_length=3000)


class AuditRequest(RunRequest):
    export_id: str


class ExplanationRequest(RunRequest):
    concept_ids: list[str] | None = Field(default=None, min_length=1, max_length=50)


def new_client(pid=None):
    from .. import main
    cache = main.store.folder(pid) / 'ai-cache' if pid else None
    return ModelClient(Settings.load(), cache_dir=cache)


def failed_run(pid, run, client):
    from .. import main
    with LOCK:
        current = main.load(pid)
        run.update(status='failed', finished=now(), calls=list(client.records), http_attempts=client.http_attempts)
        current.setdefault('ai_runs', []).append(run)
        main.store.save(current, 'AI operation failed; existing document text and register retained')


@router.post('/projects/{pid}/ai/generate')
def generate(pid: str, request: RunRequest):
    from .. import main
    with LOCK:
        original = main.load(pid)
        main.guard(original, request.revision)
        if original['concepts'] and not request.replace_registry:
            raise ModelError('Confirm registry replacement; previous corrections remain recoverable in history.')
        working = main.store.clone(original)
    client = new_client(pid)
    if request.pdf_mode:
        client.settings.pdf_mode = request.pdf_mode
    run = {'id': uid(), 'stage': 'registry_generation', 'started': now(), 'base_revision': request.revision}
    run['configuration'] = client.settings.provenance()
    try:
        enrich_visual_text(working, main.store.folder(pid), client, run)
        generate_registry(working, client, run)
        if not any(d['blocks'] for d in working['documents']):
            raise ModelError('No readable native or visually transcribed content was produced.')
        if run['coverage_gaps']:
            run['status'] = 'completed_with_gaps'
        # Sourced explanations are on demand per concept; the register keeps discovery's definition and source.
        run.update(finished=now(), calls=list(client.records), http_attempts=client.http_attempts)
        working.setdefault('ai_runs', []).append(run)
        working['plans'] = []
        with LOCK:
            main.guard(main.load(pid), request.revision)
            return main.store.save(working, 'Generated evidence-validated AI register; supported links active, flagged associations need review')
    except (ValueError, ModelError) as exc:
        run['error'] = str(exc)
        failed_run(pid, run, client)
        raise


@router.post('/projects/{pid}/ai/explanations')
def explanations(pid: str, request: ExplanationRequest):
    from .. import main
    with LOCK:
        working = main.load(pid)
        main.guard(working, request.revision)
        if not working['concepts']:
            raise ModelError('Generate or add concepts before supplementing explanations.')
        if request.concept_ids and not set(request.concept_ids) <= {c['id'] for c in working['concepts']}:
            raise ModelError('Unknown concept selected for explanation.')
    client = new_client(pid)
    result = supplement(working, client, request.concept_ids)
    working.setdefault('ai_runs', []).append({'id': uid(), 'stage': 'explanations', 'status': result['status'],
        'finished': now(), 'configuration': client.settings.provenance(), 'calls': list(client.records), 'explanations': result})
    with LOCK:
        main.guard(main.load(pid), request.revision)
        return main.store.save(working, 'Updated document-sourced explanation proposals; gaps and conflicts require review')


@router.post('/projects/{pid}/ai/interpret')
def interpret(pid: str, request: InterpretRequest):
    from .. import main
    with LOCK:
        p = main.load(pid)
        main.guard(p, request.revision)
    client = new_client(pid)
    try:
        result = interpret_request(p, request.text, client)
    except InterpretationFailed as error:
        # Keep the failed outcome and its reason with the project, then report it.
        with LOCK:
            main.guard(main.load(pid), request.revision)
            p['last_interpretation'] = {'id': uid(), 'request': request.text, 'status': 'failed', 'reason': str(error),
                                        'concept_id': '', 'mappings': [], 'dropped_mappings': [], 'registered_forms': [], 'semantic_risk': False,
                                        'document_scope': 'both'}
            p.setdefault('ai_runs', []).append({'id': uid(), 'stage': 'interpretation', 'status': 'failed',
                                              'request': request.text, 'error': str(error),
                                              'configuration': client.settings.provenance(), 'calls': client.records})
            main.store.save(p, 'Recorded a failed naming request interpretation')
        raise
    with LOCK:
        main.guard(main.load(pid), request.revision)
        p['last_interpretation'] = {**result, 'id': uid(), 'request': request.text}
        p.setdefault('ai_runs', []).append({'id': uid(), 'stage': 'interpretation', 'status': result['status'],
                                          'request': request.text,
                                          'configuration': client.settings.provenance(), 'calls': client.records})
        added = ', '.join(f"{r['form']} ({r['occurrences']})" for r in result.get('registered_forms', []))
        note = f'; registered old forms named in the request: {added}' if added else ''
        return main.store.save(p, 'Interpreted natural-language naming request; proposed mappings require review' + note)


@router.post('/projects/{pid}/ai/audit')
def semantic_audit(pid: str, request: AuditRequest):
    from .. import main
    with LOCK:
        p = main.load(pid)
        main.guard(p, request.revision)
    result = audit_export(p, request.export_id, new_client(pid))
    with LOCK:
        main.guard(main.load(pid), request.revision)
        p.setdefault('semantic_audits', []).append(result)
        return main.store.save(p, 'Saved advisory AI semantic audit; deterministic verification remains separate')

