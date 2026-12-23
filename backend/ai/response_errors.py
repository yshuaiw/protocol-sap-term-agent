"""Safe provider failure mapping. Never expose vendor error bodies, keys or raw HTTP exceptions."""
import json
import math
import re

from .diagnostics import rejected_output_summary



class OutputError(ValueError):
    """Only predefined reason strings may leave response normalization."""
    pass


class ModelError(ValueError):
    """fatal=True stops the whole run; other failures may be isolated to one batch and retried."""
    def __init__(self, message='', fatal=False):
        super().__init__(message)
        self.fatal = fatal


class UnusableAnswer(ModelError):
    """The model answered in a wrong format or incompletely; asking the same question again may succeed."""


# Account, credential, model-access or configuration problems recur for every batch.
FATAL_STATUS = {401, 402, 403, 404}
FATAL_CODES = {'invalid_api_key', 'insufficient_quota', 'model_not_found', 'model_decommissioned'}


def retry_delay(response):
    if response.status_code != 429:
        return .25
    try:
        seconds = float(response.headers.get('retry-after', '2'))
    except ValueError:
        seconds = 2
    if not math.isfinite(seconds) or seconds > 60:
        raise ModelError('Provider rate limit requires a longer wait. This run stopped without upgrading or making further requests.', fatal=True)
    return min(60, max(.25, seconds) + .5)


def error_details(response):
    try:
        error = response.json().get('error', {})
    except (ValueError, AttributeError):
        error = {}
    if not isinstance(error, dict):
        error = {}
    message = error.get('message', '')
    return error, error.get('code'), message.lower() if isinstance(message, str) else ''


def provider_error(response, stage, model, api_key, schema=None, provider='groq'):
    """Map provider details to local messages; never echo arbitrary response text."""
    from .providers import PROVIDERS
    error, code, message = error_details(response)
    reasons = {
        'invalid_json_schema': 'The provider rejected the output schema.',
        'json_validate_failed': 'Generated output failed provider JSON/schema validation.',
        'model_not_found': 'The model is unavailable or this account lacks access.',
        'model_decommissioned': 'The configured model was retired; select an available model.',
        'context_length_exceeded': 'The request exceeds the model context limit; reduce the document batch size.',
        'invalid_api_key': 'The API key was rejected; check local credentials.',
        'rate_limit_exceeded': 'The account/model rate limit was reached; wait before retrying.',
        'insufficient_quota': 'The account quota is exhausted; check the provider account.',
    }
    known_code = code if isinstance(code, str) and code in reasons and code != api_key else None
    reason = reasons.get(known_code, {
        400: 'The provider rejected the request; this status alone does not establish a credential or quota problem.',
        401: 'Authentication failed; check local credentials.',
        402: 'Billing or credit access is required; no automatic upgrade or retry was attempted.',
        403: 'Access was denied; check account/model permissions.',
        404: 'The endpoint or model is unavailable.',
        413: 'The request is too large.',
        429: 'A rate or quota limit was reached; check the provider account.',
    }.get(response.status_code, 'The provider could not complete this request.'))
    if not known_code:
        if 'schema' in message:
            reason = 'The provider rejected the output schema or generated output; inspect schema compatibility.'
        elif 'image' in message and any(word in message for word in ('support', 'invalid', 'limit')):
            reason = 'The provider rejected image input; check vision-model support and image limits.'
    # Only predefined parameter names/keywords are exposed, never source text or failed_generation.
    fields = ('response_format', 'max_completion_tokens', 'reasoning_format', 'reasoning_effort', 'include_reasoning',
              'image_url', 'minLength', 'maxLength', 'minItems', 'maxItems', 'minimum', 'maximum',
              'additionalProperties', 'required', 'strict')
    hints = [field for field in fields if re.search(r'\b' + re.escape(field.lower()) + r'\b', message)]
    metadata = (' Code: ' + known_code + '.') if known_code else ''
    if hints:
        metadata += ' Referenced request fields: ' + ', '.join(hints) + '.'
    if schema is not None and known_code == 'json_validate_failed':
        metadata += ' Rejected output analysis: ' + json.dumps(rejected_output_summary(error, schema)) + '.'
    safe_model = model if re.fullmatch(r'[A-Za-z0-9_./-]{1,100}', model) and api_key not in model else '[configured model]'
    fatal = response.status_code in FATAL_STATUS or known_code in FATAL_CODES
    return ModelError(f'{PROVIDERS[provider]["name"]} request failed (HTTP {response.status_code}; stage={stage}; model={safe_model}). '
                      + reason + metadata + ' Raw provider content withheld. No rule fallback was used.', fatal=fatal)


def rejects_reasoning(response):
    """A non-reasoning model refusing the optional reasoning_effort field (one recovery allowed)."""
    if response.status_code != 400:
        return False
    _, code, message = error_details(response)
    return 'reasoning_effort' in message or (isinstance(code, str) and 'reasoning' in code)
