"""Groq evidence review; its output never makes or queues a trading decision."""

import json
from dataclasses import dataclass, field
from collections.abc import Mapping
import os
from time import monotonic
from typing import Any

import requests

from maxtrade.ai_review import REVIEW_PROMPT, REVIEW_SCHEMA, token_usage, validate_review


GROQ_URL = 'https://api.groq.com/openai/v1/chat/completions'
DEFAULT_MODEL = 'openai/gpt-oss-120b'
MODELS = {DEFAULT_MODEL, 'openai/gpt-oss-20b'}
PUBLIC_FIELDS = ('product', 'symbol', 'evidence', 'sentiment', 'news', 'derivatives',
                 'historical_shadow', 'quality')


@dataclass(frozen=True)
class GroqConfig:
    model: str
    api_key: str = field(repr=False)


def groq_config(secrets: Mapping[str, Any] | None = None,
                environment: Mapping[str, Any] | None = None) -> GroqConfig | None:
    secrets = {} if secrets is None else secrets
    environment = os.environ if environment is None else environment
    key = str(environment.get('GROQ_API_KEY') or secrets.get('GROQ_API_KEY') or '').strip()
    if not key:
        return None
    model = str(environment.get('GROQ_MODEL') or secrets.get('GROQ_MODEL') or DEFAULT_MODEL).strip()
    if model not in MODELS or any(character.isspace() for character in key):
        raise ValueError('Groq configuration invalid; check the key and supported model privately.')
    return GroqConfig(model, key)


def review_groq(config: GroqConfig, report: dict[str, Any]) -> dict[str, Any]:
    evidence = json.dumps({name: report[name] for name in PUBLIC_FIELDS if name in report},
                          allow_nan=False, separators=(',', ':'))
    if len(evidence) > 24000:
        raise ValueError('Groq evidence exceeds the request size limit.')
    body = {
        'model': config.model,
        'messages': [{'role': 'system', 'content': REVIEW_PROMPT},
                     {'role': 'user', 'content': evidence}],
        'max_completion_tokens': 2048, 'reasoning_effort': 'low',
        'response_format': {'type': 'json_schema', 'json_schema': {
            'name': 'maxtrade_evidence_review', 'strict': True, 'schema': REVIEW_SCHEMA}},
    }
    started = monotonic()
    try:
        with requests.Session() as session:
            response = session.post(GROQ_URL, json=body,
                                    headers={'Authorization': f'Bearer {config.api_key}'},
                                    timeout=(5, 20), allow_redirects=False)
            if response.status_code != 200:
                raise ValueError(f'Groq unavailable (HTTP {response.status_code}).')
            if len(response.content) > 100000:
                raise ValueError('Groq response exceeds the size limit.')
            document = json.loads(response.content)
            choices = document['choices']
            if len(choices) != 1 or choices[0]['finish_reason'] != 'stop':
                raise ValueError('Groq did not return a complete review.')
            message = choices[0]['message']
            if message.get('refusal') or message.get('tool_calls'):
                raise ValueError('Groq did not return a plain evidence review.')
            result = validate_review(json.loads(message['content']))
    except requests.RequestException:
        raise ValueError('Groq connection failed.') from None
    except (KeyError, IndexError, TypeError, AttributeError, json.JSONDecodeError, UnicodeError):
        raise ValueError('Groq review response was malformed.') from None
    result.update(provider='Groq', model=config.model, status='AVAILABLE',
                  shadow_only=True, execution_enabled=False,
                  latency_ms=round((monotonic() - started) * 1000), usage=token_usage(document))
    return result


def add_groq_review(report: dict[str, Any],
                    secrets: Mapping[str, Any] | None = None, *,
                    session_config: GroqConfig | None = None) -> None:
    failure = 'Groq is not configured; set a session key or hosting secret.'
    try:
        config = session_config or groq_config(secrets)
        if config is not None:
            report['groq_review'] = review_groq(config, report)
        else:
            report['groq_review'] = {'provider': 'Groq', 'status': 'UNAVAILABLE',
                                     'shadow_only': True, 'execution_enabled': False, 'error': failure}
    except ValueError:
        report['groq_review'] = {
            'provider': 'Groq', 'status': 'UNAVAILABLE', 'shadow_only': True,
            'execution_enabled': False, 'error': 'Check Groq configuration, quota or response.',
        }
    if report.get('agent') == 'research-manager-v1':
        from maxtrade.research import manager_reports

        report['agents'] = manager_reports(report)
