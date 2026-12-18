"""Tests for GAP-27: server-side user preferences persistence and cross-device sync."""
from test_identity import client, sign_in


def test_user_preferences_default_update_and_validation(client):
    sign_in(client)

    # 1. Default preferences before first write
    res = client.get('/api/v1/user/preferences')
    assert res.status_code == 200, res.text
    data = res.json()['data']
    assert data['synced'] is False
    assert data['prefs']['theme'] == 'light'
    assert data['prefs']['locale'] == 'zh'
    assert data['prefs']['convention'] == 'cn'

    # 2. Partial update persists server-side
    upd = client.put('/api/v1/user/preferences', json=dict(
        theme='dark',
        locale='en',
        convention='intl',
        defaultDateRange='1y',
        density='comfortable',
    ))
    assert upd.status_code == 200, upd.text
    u = upd.json()['data']
    assert u['synced'] is True
    assert u['updated_at'] is not None
    assert u['prefs']['theme'] == 'dark'
    assert u['prefs']['locale'] == 'en'
    assert u['prefs']['convention'] == 'intl'
    assert u['prefs']['defaultDateRange'] == '1y'
    assert u['prefs']['density'] == 'comfortable'
    assert u['prefs']['timezone'] == 'Asia/Shanghai'

    # 3. Re-read returns persisted preferences (cross-device sync)
    again = client.get('/api/v1/user/preferences').json()['data']
    assert again['synced'] is True
    assert again['prefs']['theme'] == 'dark'
    assert again['prefs']['locale'] == 'en'

    # 4. Unknown fields or invalid values rejected with 422
    bad = client.put('/api/v1/user/preferences', json=dict(theme='neon'))
    assert bad.status_code == 422
    bad_extra = client.put('/api/v1/user/preferences', json=dict(unknown_key=123))
    assert bad_extra.status_code == 422
