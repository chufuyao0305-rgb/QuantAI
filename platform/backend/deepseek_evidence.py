"""Manual DeepSeek analysis of a verified daily snapshot."""
import json
import os

import httpx

import model_catalog
from live_model_budget import MODEL

OUTPUT_LIMIT = 1536


class ProviderBilledError(ValueError):
    """The provider accepted (and billed) the request but the reply is unusable."""

    def __init__(self, code, usage):
        super().__init__(code)
        self.usage = usage


def require_enabled():
    token = os.environ.get('DEEPSEEK_API_KEY')
    if os.environ.get('QUANTAI_LIVE_MODELS_ENABLED') != '1' or not token:
        raise ValueError('DEEPSEEK_DISABLED')
    model_catalog.base_url()
    return token


def usage_tokens(payload):
    raw = payload.get('usage') if isinstance(payload, dict) else None
    if not isinstance(raw, dict):
        return {}
    return dict(inputTokens=raw.get('prompt_tokens'), outputTokens=raw.get('completion_tokens'))


def analyze(history):
    token = require_enabled()
    fields = ('trade_date', 'open', 'high', 'low', 'close', 'previous_close', 'volume_shares', 'turnover_amount')
    evidence = dict(symbol=history['provider_symbol'], price_basis=history['price_basis'],
                    rows=[{key: row[key] for key in fields} for row in history['items']])
    try:
        with httpx.Client(timeout=25, follow_redirects=False, trust_env=False) as client:
            response = client.post(model_catalog.base_url() + '/chat/completions',
                headers={'Authorization': f'Bearer {token}'}, json=dict(
                    model=MODEL, max_tokens=OUTPUT_LIMIT, thinking={'type': 'disabled'},
                    messages=[
                        {'role': 'system', 'content': '仅分析提供的日线。用中文区分可核对的观察、解读和数据局限。不要补写行情、解释未知原因或给出交易建议。'},
                        {'role': 'user', 'content': json.dumps(evidence, ensure_ascii=False)},
                    ]))
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        code = {401: 'DEEPSEEK_KEY_REJECTED', 402: 'DEEPSEEK_BALANCE_REQUIRED',
                429: 'DEEPSEEK_RATE_LIMITED'}.get(exc.response.status_code, 'DEEPSEEK_FAILED')
        raise ValueError(code) from None
    except httpx.HTTPError:
        raise ValueError('DEEPSEEK_FAILED') from None
    try:
        payload = response.json()
    except ValueError:
        raise ProviderBilledError('DEEPSEEK_FAILED', {}) from None
    try:
        choice = payload['choices'][0]
        content = choice['message']['content']
        # length = hit max_tokens; still usable when content is present.
        if choice['finish_reason'] not in ('stop', 'length') or not isinstance(content, str) or not content.strip():
            raise ValueError
        import ai_hallucination_guard
        verification = ai_hallucination_guard.verify_market_report(
            content, history['items'], history.get('provider_symbol'),
        )
        return dict(kind='deepseek_market_report', schema_version=1, provider='DeepSeek',
                    model=payload['model'], usage=payload['usage'], analysis=content,
                    truncated=choice['finish_reason'] == 'length',
                    as_of=history['items'][-1]['trade_date'], evidence=history,
                    verification=verification, risks=verification['risks'])
    except (ValueError, KeyError, IndexError, TypeError):
        raise ProviderBilledError('DEEPSEEK_FAILED', usage_tokens(payload)) from None
