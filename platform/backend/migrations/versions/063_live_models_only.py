"""Live models only: DeepSeek model configurations, retire offline fixtures, record calls for replay.

Offline-fixture configurations stay readable so admitted runs and reports remain verifiable,
but they are disabled and cannot be re-enabled. Each one gets a DeepSeek counterpart with the
same name and output limit.

Revision ID: 063_live_models_only
Revises: 062_ai_governance
Create Date: 2026-12-28
"""
from hashlib import sha256
import json

from alembic import op
from sqlalchemy import text

revision = "063_live_models_only"
down_revision = "062_ai_governance"
branch_labels = None
depends_on = None


def _fingerprint(values):
    return sha256(json.dumps(values, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def upgrade():
    op.execute("""
        ALTER TABLE model_configs DROP CONSTRAINT model_configs_provider_check;
        ALTER TABLE model_configs DROP CONSTRAINT model_configs_model_check;
        ALTER TABLE model_configs ADD CONSTRAINT model_configs_catalog CHECK (
            (provider = 'deepseek' AND model = 'deepseek-flash')
            OR (provider = 'offline-fixture' AND model = 'contract-fixture-v1'));
        ALTER TABLE model_configs ADD CONSTRAINT model_configs_fixture_disabled CHECK (
            provider <> 'offline-fixture' OR disabled_at IS NOT NULL) NOT VALID;
    """)
    bind = op.get_bind()
    legacy = bind.execute(text("""SELECT workspace_id, created_by, name, max_output_tokens
        FROM model_configs WHERE provider = 'offline-fixture' ORDER BY created_at, id""")).all()
    for row in legacy:
        values = dict(name=row.name, provider='deepseek', model='deepseek-flash',
                      max_output_tokens=row.max_output_tokens)
        bind.execute(text("""INSERT INTO model_configs
            (workspace_id, created_by, name, provider, model, max_output_tokens, input_hash)
            VALUES (:space, :user, :name, 'deepseek', 'deepseek-flash', :tokens, :fingerprint)
            ON CONFLICT (workspace_id, input_hash) DO NOTHING"""),
            dict(space=row.workspace_id, user=row.created_by, name=row.name,
                 tokens=row.max_output_tokens, fingerprint=_fingerprint(values)))
    op.execute("""
        UPDATE model_configs SET disabled_at = now() WHERE provider = 'offline-fixture' AND disabled_at IS NULL;
        ALTER TABLE model_configs VALIDATE CONSTRAINT model_configs_fixture_disabled;

        CREATE TABLE model_call_recordings (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL REFERENCES workspaces,
            kind text NOT NULL CHECK (kind IN ('analysis', 'joint_evaluate', 'multi_agent')),
            request_sha256 text NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{64}$'),
            transport text NOT NULL CHECK (transport IN ('provider', 'loopback_test_double')),
            provider text NOT NULL,
            model text NOT NULL,
            result jsonb NOT NULL,
            result_sha256 text NOT NULL CHECK (result_sha256 ~ '^[0-9a-f]{64}$'),
            source_task_id uuid,
            recorded_by uuid REFERENCES users,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (workspace_id, kind, transport, request_sha256)
        );
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM model_configs m WHERE m.provider = 'deepseek' AND (
                    EXISTS (SELECT 1 FROM analysis_runs a WHERE a.inputs->>'model_config_version_id' = m.id::text)
                    OR EXISTS (SELECT 1 FROM joint_runs j WHERE j.inputs->'model'->>'id' = m.id::text))) THEN
                RAISE EXCEPTION 'Runs reference DeepSeek model configurations: restore the pre-063 backup to preserve history';
            END IF;
        END $$;
        DROP TABLE model_call_recordings;
        DELETE FROM model_configs WHERE provider = 'deepseek';
        ALTER TABLE model_configs DROP CONSTRAINT model_configs_fixture_disabled;
        ALTER TABLE model_configs DROP CONSTRAINT model_configs_catalog;
        ALTER TABLE model_configs ADD CONSTRAINT model_configs_provider_check CHECK (provider = 'offline-fixture');
        ALTER TABLE model_configs ADD CONSTRAINT model_configs_model_check CHECK (model = 'contract-fixture-v1');
    """)
