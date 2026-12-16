"""Immutable strategy versions, frozen runs and comparison reports."""
import hashlib
import json
from alembic import op
from sqlalchemy import text

revision = '027_strategy_comparisons'
down_revision = '026_factor_manifest'


def upgrade():
    op.execute("""ALTER TABLE strategies DROP CONSTRAINT strategies_kind_check;
    ALTER TABLE strategies ADD CONSTRAINT strategies_kind_check CHECK(kind IN ('close_momentum','prediction_topk_dropout'));
    CREATE TABLE strategy_versions (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      workspace_id uuid NOT NULL REFERENCES workspaces,
      family_id uuid NOT NULL REFERENCES strategies,
      ordinal integer NOT NULL CHECK(ordinal>0),
      parent_id uuid REFERENCES strategy_versions,
      created_by uuid NOT NULL REFERENCES users,
      config jsonb NOT NULL, sha256 text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(family_id,ordinal), UNIQUE(family_id,sha256)
    );
    CREATE TABLE strategy_version_keys (
      workspace_id uuid NOT NULL REFERENCES workspaces, owner_id uuid NOT NULL REFERENCES users,
      key uuid NOT NULL, input_hash text NOT NULL, version_id uuid NOT NULL REFERENCES strategy_versions,
      PRIMARY KEY(workspace_id,owner_id,key)
    );
    CREATE TABLE versioned_runs (
      task_id uuid PRIMARY KEY REFERENCES tasks,
      version_id uuid NOT NULL REFERENCES strategy_versions,
      frozen_input jsonb NOT NULL, input_sha256 text NOT NULL,
      reproduced_from uuid REFERENCES tasks
    );
    CREATE TABLE backtest_comparisons (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL REFERENCES workspaces,
      owner_id uuid NOT NULL REFERENCES users, idempotency_key uuid NOT NULL,
      input_hash text NOT NULL, payload jsonb NOT NULL, sha256 text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(workspace_id,owner_id,idempotency_key)
    );
    INSERT INTO role_permissions VALUES ('admin','comparisons.manage'),('researcher','comparisons.manage');
    """)
    db = op.get_bind()
    for row in db.execute(text('SELECT * FROM strategies')).all():
        config = dict(name=row.name,kind=row.kind,params=row.params,provenance=row.provenance)
        digest = hashlib.sha256(json.dumps(config,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        db.execute(text('INSERT INTO strategy_versions(workspace_id,family_id,ordinal,created_by,config,sha256) VALUES (:space,:id,1,:owner,CAST(:config AS jsonb),:hash)'),
                   dict(space=row.workspace_id,id=row.id,owner=row.created_by,config=json.dumps(config),hash=digest))


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS(SELECT 1 FROM versioned_runs) OR EXISTS(SELECT 1 FROM backtest_comparisons)
        OR EXISTS(SELECT 1 FROM strategy_versions)
        OR EXISTS(SELECT 1 FROM strategies WHERE kind='prediction_topk_dropout') THEN
        RAISE EXCEPTION 'Restore the pre-M3-B backup to preserve history';
      END IF;
    END $$;
    DELETE FROM role_permissions WHERE permission='comparisons.manage';
    DROP TABLE backtest_comparisons,versioned_runs,strategy_version_keys,strategy_versions;
    ALTER TABLE strategies DROP CONSTRAINT strategies_kind_check;
    ALTER TABLE strategies ADD CONSTRAINT strategies_kind_check CHECK(kind='close_momentum');
    """)
