from alembic import op

revision = '018_analysis_prechecks'
down_revision = '017_research_budgets'


def upgrade():
    op.execute("""CREATE TABLE analysis_prechecks (
      token_hash text PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES workspaces,
      owner_id uuid NOT NULL REFERENCES users, input_hash text NOT NULL,
      inputs jsonb NOT NULL, budget_version integer NOT NULL,
      expires_at timestamptz NOT NULL DEFAULT now()+interval '10 minutes',
      consumed_at timestamptz
    );
    INSERT INTO role_permissions VALUES ('admin','analyses.submit'),('researcher','analyses.submit');
    """)


def downgrade():
    op.execute('DROP TABLE analysis_prechecks')
    op.execute("DELETE FROM role_permissions WHERE permission='analyses.submit'")
