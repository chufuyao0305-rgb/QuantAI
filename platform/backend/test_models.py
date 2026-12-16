from uuid import uuid4
from pydantic import ValidationError
import pytest
from sqlalchemy import text
from app import engine
from model_configs import ModelConfig
from test_identity import client, sign_in


def test_model_versions_and_permissions(client):
    first, second = sign_in(client)
    url = '/api/v1/model-configs'
    assert client.get(url).json()['data']['items'] == []
    body = dict(name='Offline baseline', max_output_tokens=512)
    result = client.post(url, json=body)
    assert result.status_code == 201
    saved = result.json()['data']
    assert saved['external_calls_enabled'] is False
    assert client.post(url, json=body).json()['data']['id'] == saved['id']
    changed = client.post(url, json={**body, 'max_output_tokens':1024})
    assert changed.status_code == 201 and changed.json()['data']['id'] != saved['id']
    for invalid in ({**body,'provider':'openai'}, {**body,'secret':'hidden'}, {**body,'max_output_tokens':True}, {**body,'name':' '}):
        assert client.post(url,json=invalid).status_code == 422
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:id"),dict(id=first))
    assert len(client.get(url).json()['data']['items']) == 2
    assert client.post(url,json=body).status_code == 403
    assert client.post('/api/v1/auth/workspace',json=dict(workspace_id=second)).status_code == 200
    assert client.get(url).status_code == 403
    with engine.begin() as db:
        db.execute(text("UPDATE memberships SET role='researcher' WHERE workspace_id=:id"),dict(id=second))
    assert client.get(url).json()['data']['items'] == []
    assert client.post(url,json=body,headers={'X-CSRF-Token':''}).status_code == 403
