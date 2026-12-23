"""Bounded provider requests. Never expose vendor error bodies, keys or raw HTTP exceptions."""
import contextlib
import copy
import json
import os
import threading
import time
from pathlib import Path

import httpx
from pydantic import ValidationError

from .config import Settings
from .providers import PROVIDERS, ADAPTER_VERSION, request_spec, response_content
from .diagnostics import rejected_output_summary
from .throughput_policy import legacy_effort, output_budget, requested_effort

from .prompts import SYSTEM, TASKS
from .request_limits import REQUEST_LIMITER
from .cache_identity import CacheIdentity
from .response_errors import OutputError, ModelError, UnusableAnswer, provider_error, rejects_reasoning, retry_delay  # noqa: F401 (re-exported)
from ..operations import CURRENT, check, wait



IMAGE_TOKENS = 3000


class ModelClient:
    def __init__(self, settings=None, transport=None, cache_dir=None, limiter=None):
        self.settings = copy.deepcopy(settings or Settings.load())
        self.transport = transport
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.records = []
        self.http_attempts = 0
        self._cache_identity = CacheIdentity(self.cache_dir)
        # complete()/accept() pairs run on the same worker thread; attempts are shared across workers.
        self._local = threading.local()
        self._budget = threading.Lock()
        # Scripted contract fixtures skip wall-clock waits unless explicitly testing admission.
        self.limiter = limiter if limiter is not None else (None if isinstance(transport, httpx.MockTransport) else REQUEST_LIMITER)

    @property
    def _pending_cache(self):
        return getattr(self._local, 'pending', None)

    @_pending_cache.setter
    def _pending_cache(self, value):
        self._local.pending = value

    def last_cached(self):
        """Whether this thread's most recent complete() was served from cache."""
        return getattr(self._local, 'cached', False)

    def _record(self, record):
        self._local.cached = record['cached']
        self.records.append(record)

    def complete(self, stage, payload, schema, images=None, pdf=None, cache_only=False):
        check()
        operation = CURRENT.get()
        if operation:
            operation.stage = stage
        self._pending_cache = None
        settings = self.settings
        if settings.offline:
            raise ModelError('Model requests are disabled by TERM_AGENT_OFFLINE=1.', fatal=True)
        visual = bool(images or pdf)
        provider = settings.vision_provider if visual else settings.provider
        if provider not in PROVIDERS:
            raise ModelError('Unsupported provider; no request made.', fatal=True)
        key = settings.visual_key() if visual else settings.api_key
        if not key:
            raise ModelError(f'{PROVIDERS[provider]["name"]} key is missing. Save a local key in API settings.', fatal=True)
        if stage not in TASKS:
            raise ModelError('Unknown model stage. No request was made.')
        model = settings.vision_model if visual else settings.model
        if not model:
            raise ModelError('A visual model is required for this content; configure API settings.')
        if pdf and not PROVIDERS[provider]['native_pdf']:
            raise ModelError('This adapter does not support native PDF; select a supported provider or processing mode.')
        if images and not PROVIDERS[provider]['vision']:
            raise ModelError('This adapter does not support image input; select a visual provider.')
        text = json.dumps(payload, ensure_ascii=False)
        if len(text) > max(100000, getattr(settings, 'link_input_chars', 0) + 20000):
            if cache_only:
                return None
            raise ModelError('Model payload is too large. Reduce batch size; content was not silently truncated.')
        simulation = isinstance(self.transport, httpx.MockTransport)
        prompt_version = {'discovery': 'discovery-v9-product-names', 'linking': 'linking-v2-compact-refs',
                          'explanation_scan': 'explanation-v2-occurrences', 'interpretation': 'interpretation-v6-request-forms',
                          'rename_review': 'rename-review-v10-companion-documents'}.get(stage, 'prompt-v1')
        if stage in ('linking_scan', 'linking_verify', 'linking_create'):
            prompt_version = 'linking-v5-referent'
        if stage == 'linking_merge':
            prompt_version = 'merge-v1-referent'
        effort = requested_effort(provider, model, stage, settings.reasoning)
        config = settings.provenance()
        if effort != legacy_effort(provider, model, stage):
            config['request_reasoning_effort'] = effort  # Only a changed request changes cache identity.
        digest, candidates = self._cache_identity.paths([stage, provider, model, config, schema.model_json_schema(), payload, images or [], pdf, prompt_version, simulation, ADAPTER_VERSION])
        cache = self.cache_dir / (digest + '.json') if self.cache_dir else None
        for candidate in candidates:
            staged = operation.cache.get(candidate) if operation else None
            if not staged and not candidate.is_file():
                continue
            try:
                result = schema.model_validate_json(staged or candidate.read_text(encoding='utf-8'))
            except (ValidationError, ValueError):
                raise ModelError('Invalid local model cache; remove the affected ai-cache file and retry.') from None
            self.check_credentials(result)
            self._record({'stage': stage, 'provider': provider, 'model': model, 'configuration': settings.provenance(), 'request_hash': candidate.stem, 'cached': True, 'usage': {}, 'simulation': simulation})
            return result.model_dump()
        if cache_only:
            return None
        prompt = SYSTEM + '\nTASK: ' + TASKS[stage] + '\nJSON schema: ' + json.dumps(schema.model_json_schema())
        output_tokens = output_budget(settings, provider, stage)
        path, headers, body, format_name = request_spec(provider, model, key, stage, prompt, text,
                                                      schema.model_json_schema(), output_tokens, images, pdf)
        body.pop('reasoning_effort', None)
        if effort:
            body['reasoning_effort'] = effort
        reasoning_recovery = False
        strict = provider == 'groq' and body.get('response_format', {}).get('type') == 'json_schema'
        started = time.monotonic()
        format_recovery, transient_retry = False, False
        rate_retries, rate_waited = 0, 0
        request_attempts = 0
        rate_waited_seconds = 0
        rpm, tpm = settings.request_rpm(provider, model), settings.request_tpm(provider, model)
        # ~3 characters per token for text/JSON, media by encoded size. OpenAI counts the requested output maximum
        # toward TPM; elsewhere reserve a modest output share and raise it to reported usage after the response.
        reserved_output = output_tokens if provider == 'openai' else min(output_tokens, 1024)
        # A rendered page costs ~1-3K tokens however large its base64 encoding is (run 0b780bba: 2.6K median).
        estimate = (len(prompt) + len(text) + len(pdf or '')) // 3 + IMAGE_TOKENS * len(images or []) + reserved_output
        ticket = {}
        rejected_outputs = []
        status = None
        try:
            with httpx.Client(base_url=PROVIDERS[provider]['base'], timeout=90, trust_env=False,
                              transport=self.transport, follow_redirects=False) as client:
                # Each format permits two rate waits totaling <=60s, one format recovery and one server retry.
                while True:
                    if self.limiter is not None:
                        rate_waited_seconds += self.limiter.acquire(provider, model, rpm, tpm, estimate, ticket)
                    check()
                    with self._budget:
                        if self.http_attempts >= settings.max_calls:
                            raise ModelError(f'Per-run HTTP attempt budget reached ({settings.max_calls}); cache hits are free. Increase Run budgets for the next operation. No partial run was marked complete.', fatal=True)
                        self.http_attempts += 1
                    request_attempts += 1
                    try:
                        response = client.post(path, headers=headers, json=body)
                        status = response.status_code
                    except httpx.HTTPError:
                        check()
                        raise ModelError(PROVIDERS[provider]['name'] + ' network/timeout error. Credentials and provider response bodies are withheld.') from None
                    check()
                    if response.status_code == 429 and rate_retries < 2:
                        delay = retry_delay(response)
                        if rate_waited + delay > 60:
                            raise ModelError('Provider rate-limit wait budget exceeded; no further request sent or account upgrade attempted.')
                        rate_retries += 1
                        rate_waited += delay
                        if self.limiter is not None:
                            self.limiter.defer(provider, model, delay)
                        else:
                            wait(delay)
                        continue
                    if 'reasoning_effort' in body and not reasoning_recovery and rejects_reasoning(response):
                        body.pop('reasoning_effort')  # This model keeps its default; the record says so.
                        reasoning_recovery = True
                        continue
                    if response.status_code in (500, 502, 503) and not transient_retry:
                        transient_retry = True
                        wait(retry_delay(response))
                        continue
                    if response.status_code == 400 and strict and not format_recovery:
                        try:
                            error = response.json().get('error', {})
                        except (ValueError, AttributeError):
                            error = {}
                        if isinstance(error, dict) and error.get('code') == 'json_validate_failed':
                            rejected_outputs.append(rejected_output_summary(error, schema))
                            # Same model, full input and schema prompt. Local/evidence validation still mandatory.
                            body['response_format'] = {'type': 'json_object'}
                            format_recovery = True
                            rate_retries, rate_waited = 0, 0
                            continue
                    if response.status_code != 200:
                        error = provider_error(response, stage, model, key, schema, provider)
                        if format_recovery:
                            raise ModelError(str(error) + ' JSON format recovery was attempted once. Earlier rejected output analysis: '
                                             + json.dumps(rejected_outputs) + '.')
                        raise error
                    break
            try:
                data = response.json()
                content, usage = response_content(provider, data)
                if any(secret and secret in content for secret in (settings.api_key, settings.visual_key())):
                    raise ModelError('Model output contained credential material and was rejected; contents withheld.')
                result = schema.model_validate_json(content)
                self.check_credentials(result)
            except OutputError as exc:
                raise ModelError(f'{PROVIDERS[provider]["name"]} response {exc}; stage={stage}; output budget={output_tokens} tokens. No partial response or rule fallback was accepted.') from None
            except ValidationError:
                try:
                    json.loads(content)
                    reason = 'failed schema validation'
                except (ValueError, TypeError):
                    reason = 'contained invalid JSON'
                raise UnusableAnswer(f'{PROVIDERS[provider]["name"]} response {reason}; stage={stage}; output budget={output_tokens} tokens. Provider content withheld; no partial response or rule fallback was accepted.') from None
            except ModelError:
                raise
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                raise ModelError(f'Malformed provider response; stage={stage}. Provider content withheld; no partial response or rule fallback was accepted.') from None
        except ModelError as exc:
            if status == 429:
                exc.retryable = False  # The in-call waits already ran; an immediate unit retry would only add attempts.
            if request_attempts:
                self._record({'stage': stage, 'provider': provider, 'model': model, 'configuration': settings.provenance(),
                              'request_hash': digest, 'cached': False, 'failed': True, 'usage': {}, 'simulation': simulation,
                              'error': str(exc)[:300], 'http_status': status, 'request_attempts': request_attempts,
                              'rate_wait_seconds': round(rate_waited_seconds, 3), 'estimated_tokens': estimate,
                              'elapsed_seconds': round(time.monotonic() - started, 3)})
            raise
        if self.limiter is not None:
            self.limiter.settle(ticket, usage.get('total_tokens'))
        self._record({'stage': stage, 'provider': provider, 'model': model, 'configuration': settings.provenance(), 'request_hash': digest, 'cached': False,
                             'usage': usage, 'simulation': simulation, 'response_format': body.get('response_format', {}).get('type', format_name),
                             'format_recovery': format_recovery, 'request_attempts': request_attempts,
                             'rpm_limit': rpm, 'rate_wait_seconds': round(rate_waited_seconds, 3),
                             'reasoning_effort': body.get('reasoning_effort', 'model default'), 'reasoning_recovery': reasoning_recovery,
                             'tpm_limit': tpm, 'estimated_tokens': estimate,
                             'max_completion_tokens': output_tokens, 'rejected_outputs': rejected_outputs,
                             'elapsed_seconds': round(time.monotonic() - started, 3)})
        if cache:
            self._pending_cache = (cache, result.model_dump_json())
        return result.model_dump()

    def check_credentials(self, result):
        decoded = result.model_dump_json()
        if any(secret and secret in decoded for secret in (self.settings.api_key, self.settings.visual_key())):
            raise ModelError('Model output contained credential material and was rejected; contents withheld.')

    def accept(self):
        """Cache only after the caller has also checked source evidence and coverage IDs."""
        check()
        if self._pending_cache:
            cache, payload = self._pending_cache
            operation = CURRENT.get()
            # Accepted responses persist immediately so an interrupted or cancelled run resumes from cache.
            # The operation lock orders this write against cancel(): nothing is written once cancellation began.
            with operation.lock if operation else _NO_LOCK:
                check()
                write_cache(cache, payload)
            self._pending_cache = None


_NO_LOCK = contextlib.nullcontext()


def write_cache(cache, payload):
    """Atomic write; never recreates a deleted project folder (no parents=True)."""
    if cache.exists():
        return
    try:
        cache.parent.mkdir(exist_ok=True)
        temp = cache.with_suffix(f'.{threading.get_ident()}.tmp')
        temp.write_text(payload, encoding='utf-8')
        os.replace(temp, cache)
    except FileNotFoundError:
        raise ModelError('The model cache directory no longer exists. No deleted project was recreated.') from None


# Compatibility for existing local scripts; all application calls use the common client.
GroqClient = ModelClient
