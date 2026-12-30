"""Phase 6: research archives, strategy reviews, and paper-trading admissions."""
from alembic import op

revision = "074_quant_phase6"
down_revision = "073_quant_phase4"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE quant_research_archives (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL REFERENCES workspaces(id),
            created_by uuid NOT NULL REFERENCES users(id),
            hypothesis text NOT NULL CHECK (length(trim(hypothesis)) BETWEEN 1 AND 500),
            dataset_id uuid NOT NULL REFERENCES datasets(id),
            training_task_id uuid REFERENCES tasks(id),
            model_id uuid REFERENCES models(id),
            prediction_id uuid REFERENCES predictions(id),
            backtest_task_id uuid REFERENCES tasks(id),
            strategy_version_id uuid REFERENCES strategy_versions(id),
            factor_spec jsonb NOT NULL,
            evidence jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX quant_research_archives_ws
            ON quant_research_archives (workspace_id, created_at DESC);

        CREATE TABLE quant_strategy_reviews (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL REFERENCES workspaces(id),
            created_by uuid NOT NULL REFERENCES users(id),
            archive_id uuid NOT NULL REFERENCES quant_research_archives(id),
            status text NOT NULL CHECK (status IN ('draft','pending','passed','rejected','archived')),
            rule_version text NOT NULL,
            rating jsonb NOT NULL,
            version integer NOT NULL CHECK (version > 0),
            reason text NOT NULL CHECK (length(trim(reason)) BETWEEN 1 AND 300),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX quant_strategy_reviews_ws
            ON quant_strategy_reviews (workspace_id, updated_at DESC);

        CREATE TABLE quant_strategy_review_events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            review_id uuid NOT NULL REFERENCES quant_strategy_reviews(id) ON DELETE CASCADE,
            workspace_id uuid NOT NULL REFERENCES workspaces(id),
            version integer NOT NULL CHECK (version > 0),
            status text NOT NULL CHECK (status IN ('draft','pending','passed','rejected','archived')),
            reason text NOT NULL CHECK (length(trim(reason)) BETWEEN 1 AND 300),
            actor uuid NOT NULL REFERENCES users(id),
            rating jsonb,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (review_id, version)
        );

        CREATE TABLE quant_paper_admissions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            workspace_id uuid NOT NULL REFERENCES workspaces(id),
            owner_id uuid NOT NULL REFERENCES users(id),
            review_id uuid NOT NULL REFERENCES quant_strategy_reviews(id),
            archive_id uuid NOT NULL REFERENCES quant_research_archives(id),
            strategy_version_id uuid NOT NULL REFERENCES strategy_versions(id),
            account_id uuid NOT NULL REFERENCES paper_accounts(id),
            status text NOT NULL CHECK (status IN ('confirmed','paused','revoked','restored')),
            frozen jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX quant_paper_admissions_ws
            ON quant_paper_admissions (workspace_id, updated_at DESC);

        CREATE TABLE quant_paper_admission_events (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            admission_id uuid NOT NULL REFERENCES quant_paper_admissions(id) ON DELETE CASCADE,
            workspace_id uuid NOT NULL REFERENCES workspaces(id),
            action text NOT NULL CHECK (action IN ('confirm','pause','revoke','restore')),
            reason text NOT NULL CHECK (length(trim(reason)) BETWEEN 1 AND 300),
            actor uuid NOT NULL REFERENCES users(id),
            created_at timestamptz NOT NULL DEFAULT now()
        );
    """)


def downgrade():
    op.execute("""
        DROP TABLE IF EXISTS quant_paper_admission_events;
        DROP TABLE IF EXISTS quant_paper_admissions;
        DROP TABLE IF EXISTS quant_strategy_review_events;
        DROP TABLE IF EXISTS quant_strategy_reviews;
        DROP TABLE IF EXISTS quant_research_archives;
    """)
