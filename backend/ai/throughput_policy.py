"""Throughput settings: application starting points, not claims about provider capacity or quality.

Concurrency/retries/link budget only shape scheduling or request packing (the packed payload itself is part
of cache identity). Chunk and link batch sizes keep their historical provenance names so that the earlier
values (7000/8/8) reproduce byte-identical requests and reuse accepted caches."""

EFFORTS = ('default', 'none', 'minimal', 'low', 'medium', 'high')
REASONING_STAGES = ('vision', 'discovery', 'linking', 'explanation')
DEFAULT_REASONING = {'vision': 'low', 'discovery': 'low', 'linking': 'medium', 'explanation': 'medium'}
DEFAULT_THROUGHPUT = {'concurrency': 8, 'retries': 1, 'chunk_chars': 20000, 'chunk_units': 16,
                      'link_batch_size': 16, 'link_input_chars': 60000, 'reasoning': DEFAULT_REASONING}
THROUGHPUT_RANGES = {'concurrency': (1, 64), 'retries': (0, 5), 'chunk_chars': (1000, 60000), 'chunk_units': (1, 64),
                     'link_batch_size': (1, 40), 'link_input_chars': (20000, 400000)}
# Groq GPT-OSS requests historically carried these efforts; equal values keep earlier cache identities.
LEGACY_GROQ_EFFORT = {'discovery': 'low', 'discovery_repair': 'low', 'boundary_scan': 'low', 'boundary_review': 'medium'}
REASONING_MODELS = {'groq': ('openai/gpt-oss-20b', 'openai/gpt-oss-120b')}


def stage_group(stage):
    if stage in ('vision', 'boundary_vision'):
        return 'vision'
    if stage.startswith('discovery'):
        return 'discovery'
    if stage.startswith('linking'):
        return 'linking'
    if stage.startswith('explanation'):
        return 'explanation'
    return None


def legacy_effort(provider, model, stage):
    if provider == 'groq' and model in REASONING_MODELS['groq']:
        return LEGACY_GROQ_EFFORT.get(stage)
    return None


def requested_effort(provider, model, stage, reasoning):
    """Effort to send, or None. Only OpenAI and Groq GPT-OSS accept the field; others keep model defaults."""
    group = stage_group(stage)
    value = reasoning.get(group, 'default') if group else 'default'
    if value == 'default':
        return legacy_effort(provider, model, stage)
    if provider == 'openai' or (provider == 'groq' and model in REASONING_MODELS['groq']):
        return value
    return None


def validate_throughput(value):
    message = ('Throughput settings require integers in range (concurrency 1-64, retries 0-5, chunk characters '
               '1000-60000, chunk units 1-64, link batch 1-40, link characters 20000-400000) and reasoning '
               'efforts from: ' + ', '.join(EFFORTS) + '; contents withheld.')
    if not isinstance(value, dict) or set(value) - set(DEFAULT_THROUGHPUT):
        raise ValueError(message)
    result = {**DEFAULT_THROUGHPUT, **value}
    for key, (low, high) in THROUGHPUT_RANGES.items():
        if type(result[key]) is not int or not low <= result[key] <= high:
            raise ValueError(message)
    reasoning = result['reasoning']
    if (not isinstance(reasoning, dict) or set(reasoning) - set(REASONING_STAGES) or
            any(v not in EFFORTS for v in reasoning.values())):
        raise ValueError(message)
    result['reasoning'] = {**DEFAULT_REASONING, **reasoning}
    return result
