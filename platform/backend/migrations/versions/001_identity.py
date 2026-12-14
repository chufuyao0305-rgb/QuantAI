"""Workspace identity and revocable sessions."""
from alembic import op

revision = "001_identity"
down_revision = None


def upgrade():
    op.execute("""
    CREATE TABLE users (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        login text UNIQUE NOT NULL CHECK (length(login) BETWEEN 1 AND 128),
        password_hash text NOT NULL, active boolean NOT NULL DEFAULT true
    );
    CREATE TABLE workspaces (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        name text NOT NULL CHECK (length(name) BETWEEN 1 AND 128),
        active boolean NOT NULL DEFAULT true
    );
    CREATE TABLE roles (code text PRIMARY KEY);
    CREATE TABLE role_permissions (
        role text REFERENCES roles, permission text, PRIMARY KEY(role, permission)
    );
    INSERT INTO roles VALUES ('admin'), ('researcher'), ('viewer');
    INSERT INTO role_permissions VALUES
        ('admin','workspace.read'), ('admin','members.read'),
        ('researcher','workspace.read'), ('viewer','workspace.read');
    CREATE TABLE memberships (
        user_id uuid REFERENCES users, workspace_id uuid REFERENCES workspaces,
        role text NOT NULL REFERENCES roles, PRIMARY KEY(user_id, workspace_id)
    );
    CREATE TABLE sessions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        token_digest text UNIQUE NOT NULL, csrf_digest text NOT NULL,
        user_id uuid NOT NULL, workspace_id uuid NOT NULL,
        FOREIGN KEY(user_id,workspace_id) REFERENCES memberships ON DELETE CASCADE,
        expires_at timestamptz NOT NULL DEFAULT (now()+interval '8 hours'),
        revoked_at timestamptz
    );
    CREATE TABLE login_limits (
        bucket text PRIMARY KEY, started_at timestamptz NOT NULL, attempts integer NOT NULL
    );
    CREATE TABLE audit_events (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        actor_id uuid REFERENCES users, workspace_id uuid REFERENCES workspaces,
        action text NOT NULL, request_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
    );
    """)


def downgrade():
    op.execute("DROP TABLE audit_events, login_limits, sessions, memberships, role_permissions, roles, workspaces, users")
