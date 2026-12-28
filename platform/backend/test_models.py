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
    body = dict(name='DeepSeek baseline', max_output_tokens=512)
    result = client.post(url, json=body)
    assert result.status_code == 201
    saved = result.json()['data']
    assert (saved['provider'], saved['model'], saved['mode'], saved['legacy']) == ('deepseek', 'deepseek-flash', 'live', False)
    assert client.post(url, json=body).json()['data']['id'] == saved['id']
    changed = client.post(url, json={**body, 'max_output_tokens':1024})
    assert changed.status_code == 201 and changed.json()['data']['id'] != saved['id']
    for invalid in ({**body,'provider':'openai'}, {**body,'provider':'offline-fixture','model':'contract-fixture-v1'},
                    {**body,'model':'deepseek-reasoner'}, {**body,'secret':'hidden'}, {**body,'max_output_tokens':True},
                    {**body,'max_output_tokens':8192}, {**body,'name':' '}):
        assert client.post(url,json=invalid).status_code == 422
    catalog = client.get('/api/v1/model-catalog').json()['data']
    assert [p['id'] for p in catalog['providers']] == ['deepseek'] and catalog['legacy_providers'] == ['offline-fixture']
    assert catalog['providers'][0]['models'][0]['max_output_tokens'] == 4096
    assert 'http' not in str(catalog) and 'KEY' not in str(catalog)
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


def test_legacy_fixture_config_cannot_be_enabled(client):
    space, _ = sign_in(client)
    with engine.begin() as db:
        legacy = db.scalar(text("""INSERT INTO model_configs
            (workspace_id,created_by,name,provider,model,max_output_tokens,input_hash,disabled_at)
            SELECT :space,user_id,'Old fixture','offline-fixture','contract-fixture-v1',512,'legacy-test',now()
            FROM memberships WHERE workspace_id=:space AND role='admin' RETURNING id"""), dict(space=space))
    listed = {m['id']: m for m in client.get('/api/v1/model-configs').json()['data']['items']}
    assert listed[str(legacy)]['legacy'] is True and listed[str(legacy)]['mode'] == 'legacy_fixture'
    response = client.put(f'/api/v1/model-configs/{legacy}/status', json={'enabled': True})
    assert response.status_code == 409 and response.json()['error']['code'] == 'MODEL_CONFIG_LEGACY'
    with engine.begin() as db, pytest.raises(Exception, match='model_configs_fixture_disabled'):
        db.execute(text('UPDATE model_configs SET disabled_at=NULL WHERE id=:id'), dict(id=legacy))
    precheck = client.post('/api/v1/analyses/precheck', json=dict(
        instrument_id=str(uuid4()), model_config_version_id=str(legacy), as_of='2026-01-05'))
    assert precheck.status_code == 422 and precheck.json()['error']['code'] in ('MODEL_CONFIG_LEGACY', 'MODEL_CONFIG_DISABLED')
