from types import SimpleNamespace
from uuid import uuid4

import pytest

import stock_research
from test_identity import client, sign_in
from test_snapshots import execute
import snapshots


class FakeDB:
    def __init__(self, ids):
        self.ids = ids

    def execute(self, *_args, **_kwargs):
        rows = [SimpleNamespace(id=identifier) for identifier in self.ids]
        return SimpleNamespace(all=lambda: rows)


def dataset(universe, fundamentals, source='zhitu'):
    manifest = dict(source_id=source, start_date='2024-01-01', end_date='2024-12-31',
                    restrictions=['scraped_public_unlicensed', 'personal_only'], universe=universe)
    return dict(manifest=manifest, fundamentals=fundamentals)


def test_research_key_only_accepts_a_share_codes():
    assert stock_research.research_key('000001.SZ') == 'CN:SZ:000001'
    assert stock_research.research_key('688001.SH') == 'CN:SH:688001'
    assert stock_research.research_key('000001', 'XSHE') == 'CN:SZ:000001'
    assert stock_research.research_key('600519', 'XSHG') == 'CN:SH:600519'
    assert stock_research.research_key('000001', 'SZ') == 'CN:SZ:000001'
    assert stock_research.research_key('SYNTH_01') is None
    assert stock_research.research_key('SYNTH_01', 'SYNTH') is None
    assert stock_research.research_key('000001.HK') is None
    assert stock_research.research_key('000001', 'XHKG') is None


def test_select_disclosures_filters_security_orders_newest_and_limits():
    rows = [
        dict(instrument='CN:SZ:000001', kind='income', report_period='2024-06-30', disclosed_at='2024-08-20'),
        dict(instrument='CN:SZ:000001', kind='balance', report_period='2024-03-31', disclosed_at='2024-04-25'),
        dict(instrument='CN:SZ:000001', kind='indicator', report_period='2024-09-30', disclosed_at=None),
        dict(instrument='CN:SH:600000', kind='income', report_period='2024-06-30', disclosed_at='2024-09-01'),
    ]
    selected = stock_research.select_disclosures(rows, 'CN:SZ:000001', 10)
    assert [item['disclosed_at'] for item in selected] == ['2024-08-20', '2024-04-25', None]
    assert selected[-1]['disclosure_basis'] == 'no_disclosure_date'
    assert len(stock_research.select_disclosures(rows, 'CN:SZ:000001', 1)) == 1


def test_missing_dataset_and_other_securities_never_fill_in():
    load = lambda *_: pytest.fail('no dataset should be loaded')
    empty = stock_research.fundamental_disclosures(FakeDB([]), uuid4(), '000001.SZ', 20, load)
    assert empty['reason'] == 'PIT_DATASET_MISSING' and empty['items'] == []

    other = dataset({'CN:SH:600000': '2000-01-01'}, [dict(instrument='CN:SH:600000', kind='income',
                                                         report_period='2024-03-31', disclosed_at='2024-04-30')])
    result = stock_research.fundamental_disclosures(FakeDB([uuid4()]), uuid4(), '000001.SZ', 20, lambda *_: other)
    assert result['reason'] == 'INSTRUMENT_NOT_IN_DATASET' and result['items'] == []

    covered = dataset({'CN:SZ:000001': '2000-01-01'}, [dict(instrument='CN:SH:600000', kind='income',
                                                           report_period='2024-03-31', disclosed_at='2024-04-30')])
    result = stock_research.fundamental_disclosures(FakeDB([uuid4()]), uuid4(), '000001.SZ', 20, lambda *_: covered)
    assert result['reason'] == 'FUNDAMENTALS_NOT_IN_DATASET' and result['items'] == []
    assert result['dataset']['restrictions'] == ['scraped_public_unlicensed', 'personal_only']


def test_matching_dataset_reports_source_window_and_disclosures():
    data = dataset({'CN:SZ:000001': '1991-04-03'}, [
        dict(instrument='CN:SZ:000001', kind='income', report_period='2024-03-31', disclosed_at='2024-04-25'),
    ])
    result = stock_research.fundamental_disclosures(FakeDB([uuid4()]), uuid4(), '000001.SZ', 20, lambda *_: data)
    assert result['reason'] is None
    assert result['research_key'] == 'CN:SZ:000001'
    assert result['dataset']['source_id'] == 'zhitu' and result['dataset']['end_date'] == '2024-12-31'
    assert result['items'] == [dict(kind='income', report_period='2024-03-31', disclosed_at='2024-04-25',
                                    disclosure_basis='plrq')]


def test_api_never_borrows_fixture_results_for_synthetic_instruments(client, monkeypatch, tmp_path):
    monkeypatch.setattr(snapshots, 'ROOT', tmp_path)
    space, other = sign_in(client)
    monkeypatch.setenv('QUANTAI_ZHITU_WORKSPACE', str(space))
    task = execute(client, space)
    snapshot = client.get('/api/v1/snapshots/' + task['result']['snapshot_id']).json()['data']
    url = '/api/v1/instruments/%s/fundamental-disclosures' % snapshot['instrument_id']
    response = client.get(url)
    assert response.status_code == 200, response.text
    data = response.json()['data']
    assert data['reason'] == 'NOT_CN_LISTED' and data['items'] == [] and data['dataset'] is None

    assert client.get('/api/v1/instruments/%s/fundamental-disclosures' % uuid4()).status_code == 404
    assert client.post('/api/v1/auth/workspace', json=dict(workspace_id=other)).status_code == 200
    foreign = client.get(url)
    assert foreign.status_code in (403, 404) and 'items' not in foreign.json().get('data', {})


def test_pit_datasets_enforce_workspace_authorization_and_source_toggle(client, monkeypatch):
    space, _ = sign_in(client)
    monkeypatch.delenv('QUANTAI_ZHITU_WORKSPACE', raising=False)
    body = dict(codes=['000001.SZ'], start_date='2024-01-02', end_date='2024-01-10')
    denied = client.post('/api/v1/pit-datasets', json=body, headers={'Idempotency-Key': str(uuid4())})
    assert denied.status_code == 403 and denied.json()['error']['code'] == 'forbidden'

    monkeypatch.setenv('QUANTAI_ZHITU_WORKSPACE', str(space))
    assert client.put('/api/v1/data-sources/zhitu', json=dict(enabled=False, expected_version=0)).status_code == 200
    disabled = client.post('/api/v1/pit-datasets', json=body, headers={'Idempotency-Key': str(uuid4())})
    assert disabled.status_code == 409 and disabled.json()['error']['code'] == 'SOURCE_DISABLED'

    assert client.put('/api/v1/data-sources/zhitu', json=dict(enabled=True, expected_version=1)).status_code == 200
    allowed = client.post('/api/v1/pit-datasets', json=body, headers={'Idempotency-Key': str(uuid4())})
    assert allowed.status_code == 202 and allowed.json()['data']['task_id']
