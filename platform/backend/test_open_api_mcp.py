"""Tests for GAP-25: Read-only Open API and MCP bearer token RBAC."""
from test_identity import client, sign_in


def test_open_api_token_rbac_mcp_and_revocation(client):
    sign_in(client)

    # 1. Create scoped read-only token (only strategies.read)
    res = client.post('/api/v1/open-api/tokens', json=dict(
        name='External AI Reader',
        scopes=['strategies.read'],
    ))
    assert res.status_code == 201, res.text
    created = res.json()['data']
    token = created['token']
    token_id = created['id']
    assert token.startswith('qai_')
    assert created['scopes'] == ['strategies.read']

    # List tokens must NOT leak plaintext token
    listed = client.get('/api/v1/open-api/tokens').json()['data']['items']
    assert any(t['id'] == token_id and 'token' not in t for t in listed)

    # Reject unsupported write scope
    bad_scope = client.post('/api/v1/open-api/tokens', json=dict(
        name='Bad Write Token',
        scopes=['strategies.manage'],
    ))
    assert bad_scope.status_code == 422

    headers = {'Authorization': f'Bearer {token}'}

    # 2. Authorized read-only Open API succeeds
    s_res = client.get('/api/v1/open/strategies', headers=headers)
    assert s_res.status_code == 200, s_res.text
    assert 'items' in s_res.json()['data']

    # 3. Out-of-scope endpoint is rejected with 403
    d_res = client.get('/api/v1/open/datasets', headers=headers)
    assert d_res.status_code == 403
    assert d_res.json()['error']['code'] == 'OPEN_API_FORBIDDEN'

    # 4. MCP tool discovery & call enforce token scopes
    tools_res = client.get('/api/v1/open/mcp/tools', headers=headers)
    assert tools_res.status_code == 200
    tool_names = [t['name'] for t in tools_res.json()['data']['tools']]
    assert tool_names == ['list_strategies']

    call_ok = client.post('/api/v1/open/mcp/call', headers=headers, json=dict(tool='list_strategies', arguments={}))
    assert call_ok.status_code == 200, call_ok.text
    assert call_ok.json()['data']['tool'] == 'list_strategies'

    call_denied = client.post('/api/v1/open/mcp/call', headers=headers, json=dict(tool='list_datasets', arguments={}))
    assert call_denied.status_code == 403

    # 5. Revoke token -> subsequent calls return 401
    rev = client.delete(f'/api/v1/open-api/tokens/{token_id}')
    assert rev.status_code == 200
    after = client.get('/api/v1/open/strategies', headers=headers)
    assert after.status_code == 401
