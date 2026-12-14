"""Create a personal account and its first workspace atomically."""
import argparse
import os
from getpass import getpass

from argon2 import PasswordHasher
from sqlalchemy import create_engine, text


def create_admin(db, login, password, workspace):
    if not login.strip() or not workspace.strip() or not 12 <= len(password) <= 256:
        raise ValueError("Provide login, workspace and a 12–256 character password")
    user = db.scalar(text("INSERT INTO users(login,password_hash) VALUES (:login,:pw) RETURNING id"),
                     dict(login=login.strip(), pw=PasswordHasher().hash(password)))
    space = db.scalar(text("INSERT INTO workspaces(name) VALUES (:name) RETURNING id"),
                      dict(name=workspace.strip()))
    db.execute(text("INSERT INTO memberships(user_id,workspace_id,role) VALUES (:user,:space,'admin')"), dict(user=user, space=space))
    db.execute(text("INSERT INTO audit_events(actor_id,workspace_id,action,request_id) "
                    "VALUES (:user,:space,'bootstrap',gen_random_uuid())"), dict(user=user, space=space))
    return user, space


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("login")
    parser.add_argument("workspace")
    args = parser.parse_args()
    password = getpass()
    if password != getpass("Confirm password: "):
        parser.error("Passwords differ")
    with create_engine(os.environ["QUANTAI_DATABASE_URL"]).begin() as connection:
        create_admin(connection, args.login, password, args.workspace)
