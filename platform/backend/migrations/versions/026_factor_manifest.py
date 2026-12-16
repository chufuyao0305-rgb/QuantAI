"""Freeze the fixed M3-A factor definition on each dataset version."""
import json
from alembic import op
import sqlalchemy as sa

revision = '026_factor_manifest'
down_revision = '025_prediction_backtests'


def upgrade():
    # Migration data is deliberately frozen, independent of future application factors.
    spec = dict(name='synthetic_ohlcv_factors_v1', expressions={
        'return_1':'close[t] / close[t-1] - 1', 'return_3':'close[t] / close[t-3] - 1',
        'intraday':'close[t] / open[t] - 1', 'range':'(high[t] - low[t]) / open[t]'},
        window_sessions=3, available_at='session_close_15:00_Asia/Shanghai',
        source='versioned_synthetic_ohlcv', label='close[t+1] / open[t+1] - 1')
    op.execute('ALTER TABLE datasets ADD COLUMN factor_spec jsonb')
    op.get_bind().execute(sa.text('UPDATE datasets SET factor_spec=CAST(:spec AS jsonb)'), dict(spec=json.dumps(spec)))
    op.execute('ALTER TABLE datasets ALTER COLUMN factor_spec SET NOT NULL')


def downgrade():
    op.execute('ALTER TABLE datasets DROP COLUMN factor_spec')
