"""Application starting caps, not statements about provider/account quotas."""
from .providers import PROVIDERS

DEFAULT_RPM = {provider: 10 for provider in PROVIDERS} | {'groq': 20, 'google': 4}
TPM_RANGE = (1000, 100_000_000)


def valid_rpm(value):
    return type(value) is int and 1 <= value <= 1000


def valid_tpm(value):
    return type(value) is int and TPM_RANGE[0] <= value <= TPM_RANGE[1]


def validate_profiles(value, check=valid_rpm, label='RPM must be an integer from 1 to 1000'):
    from .settings_store import valid_model
    if not isinstance(value, dict) or any(p not in PROVIDERS for p in value):
        raise ValueError('Invalid local rate settings; contents withheld.')
    for profiles in value.values():
        if not isinstance(profiles, dict) or len(profiles) > 64 or any(
                not valid_model(m) or not check(limit) for m, limit in profiles.items()):
            raise ValueError(label + ' for a valid provider/model; contents withheld.')
    return value


def validate_token_profiles(value):
    return validate_profiles(value, valid_tpm, 'TPM must be an integer from 1,000 to 100,000,000')
