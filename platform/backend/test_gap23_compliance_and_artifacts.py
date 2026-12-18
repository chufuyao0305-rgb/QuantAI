"""Tests for GAP-23: S/B/C/D data compliance tiers and externalized ML artifact storage."""
import os

import artifact_store
import data_compliance
from test_identity import client, sign_in


def test_data_compliance_tiers_and_api(client):
    sign_in(client)
    assert data_compliance.classify_source('csi_official')['tier'] == 'S'
    assert data_compliance.classify_source('zhitu')['tier'] == 'B'
    assert data_compliance.classify_source('baostock')['tier'] == 'C'
    assert data_compliance.classify_source('fixture')['tier'] == 'D'

    res = client.get('/api/v1/data-sources/compliance')
    assert res.status_code == 200, res.text
    body = res.json()['data']
    assert {t['tier'] for t in body['tiers']} == {'S', 'B', 'C', 'D'}
    assert any(s['source_id'] == 'zhitu' and s['tier'] == 'B' for s in body['sources'])


def test_artifact_store_externalizes_large_blobs_and_verifies_sha256(monkeypatch):
    monkeypatch.setenv('QUANTAI_ARTIFACT_EXTERNALIZE_BYTES', '32')

    big_model = 'tree=0\n' + 'leaf=0.123456\n' * 10
    ref_m, sha_m = artifact_store.maybe_externalize_text(big_model)
    assert isinstance(ref_m, dict) and ref_m['external'] is True and ref_m['sha256'] == sha_m
    assert artifact_store.load_text(ref_m, sha_m) == big_model

    big_preds = [{'datetime': '2024-01-02', 'instrument': f'CN:SZ:{i:06d}', 'score': 0.1 * i} for i in range(10)]
    ref_p, sha_p = artifact_store.maybe_externalize_json(big_preds)
    assert isinstance(ref_p, dict) and ref_p['external'] is True and ref_p['sha256'] == sha_p
    assert artifact_store.load_json(ref_p, sha_p) == big_preds

    # Tampered hash must raise integrity failure
    try:
        artifact_store.load_text(ref_m, '0' * 64)
    except ValueError as err:
        assert str(err) == 'MODEL_INTEGRITY_FAILED'
    else:
        raise AssertionError('Expected MODEL_INTEGRITY_FAILED')
