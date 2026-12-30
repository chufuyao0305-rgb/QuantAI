from alembic import op

revision = '068_model_reviews'
down_revision = '067_watchlists_manage'
branch_labels = depends_on = None


def upgrade():
    op.execute('''
        CREATE TABLE model_reviews (
            model_id uuid NOT NULL REFERENCES models(id) ON DELETE CASCADE,
            version integer NOT NULL CHECK (version > 0),
            stage text NOT NULL CHECK (stage IN ('review','candidate','paper','paused','retired')),
            reason text NOT NULL CHECK (length(trim(reason)) BETWEEN 1 AND 300),
            reviewer uuid NOT NULL REFERENCES users(id),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (model_id, version)
        )
    ''')


def downgrade():
    op.execute('DROP TABLE model_reviews')
