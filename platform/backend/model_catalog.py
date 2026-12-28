"""Server-side model catalog: the only providers and models a configuration may reference."""
import os
from decimal import Decimal
from urllib.parse import urlsplit

DEFAULT_BASE_URL = 'https://api.deepseek.com'
LOOPBACK_HOSTS = ('127.0.0.1', 'localhost', '::1')
LEGACY_PROVIDERS = ('offline-fixture',)

CATALOG = {
    'deepseek': dict(
        label='DeepSeek',
        models={
            'deepseek-flash': dict(
                label='DeepSeek Flash',
                context_tokens=1_048_576,
                max_output_tokens=4096,
                input_price_per_million=Decimal('2'),
                output_price_per_million=Decimal('8'),
                price_version='deepseek-flash-peak-2026-12-15',
            ),
        },
    ),
}


def model(provider, name):
    """Return the catalog entry, or None for anything not in the catalog (including legacy fixtures)."""
    return (CATALOG.get(provider) or {}).get('models', {}).get(name)


def base_url():
    """Provider origin; an override is accepted only for a loopback test double, never a remote host."""
    override = os.environ.get('QUANTAI_DEEPSEEK_BASE_URL')
    if not override:
        return DEFAULT_BASE_URL
    parts = urlsplit(override)
    if (parts.scheme != 'http' or parts.hostname not in LOOPBACK_HOSTS or parts.username or parts.password
            or parts.path not in ('', '/') or parts.query or parts.fragment):
        raise ValueError('DEEPSEEK_ENDPOINT_INVALID')
    return override.rstrip('/')


def endpoint_overridden():
    return bool(os.environ.get('QUANTAI_DEEPSEEK_BASE_URL'))


def public():
    return dict(
        providers=[dict(id=provider, label=entry['label'], models=[
            dict(id=name, label=spec['label'], context_tokens=spec['context_tokens'],
                 max_output_tokens=spec['max_output_tokens'],
                 input_price_per_million=str(spec['input_price_per_million']),
                 output_price_per_million=str(spec['output_price_per_million']),
                 price_version=spec['price_version'], currency='CNY')
            for name, spec in entry['models'].items()]) for provider, entry in CATALOG.items()],
        legacy_providers=list(LEGACY_PROVIDERS),
        endpoint_overridden=endpoint_overridden(),
    )
