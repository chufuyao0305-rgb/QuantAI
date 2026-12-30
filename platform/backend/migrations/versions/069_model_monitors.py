from alembic import op

revision = '069_model_monitors'
down_revision = '068_model_reviews'
branch_labels = depends_on = None


def upgrade():
    op.execute('''
        CREATE TABLE model_monitors (
            model_id uuid PRIMARY KEY REFERENCES models(id) ON DELETE CASCADE,
            enabled boolean NOT NULL,
            changed_by uuid NOT NULL REFERENCES users(id),
            next_check timestamptz NOT NULL DEFAULT now(),
            checked_at timestamptz,
            claim uuid,
            status text NOT NULL DEFAULT 'pending',
            report jsonb
        );
        CREATE INDEX model_monitors_due ON model_monitors(next_check) WHERE enabled;
        CREATE TABLE model_observations (
            model_id uuid NOT NULL REFERENCES model_monitors(model_id) ON DELETE CASCADE,
            dataset_id uuid NOT NULL REFERENCES datasets(id),
            observed_at timestamptz NOT NULL DEFAULT now(),
            report jsonb NOT NULL,
            PRIMARY KEY(model_id,dataset_id)
        )
    ''')


def downgrade():
    op.execute('DROP TABLE model_observations; DROP TABLE model_monitors')
