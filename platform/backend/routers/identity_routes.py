"""identity routes (split out of app.py)."""
from fastapi import APIRouter
from api_core import *  # noqa: F401,F403

router = APIRouter()


@router.get("/api/v1/auth/csrf")
def csrf(req: Request):
    token = req.cookies.get(CSRF) or secrets.token_urlsafe(32)
    response = reply(req, {"csrf": token})
    set_cookie(response, CSRF, token)
    return response

@router.post("/api/v1/auth/login")
def login(req: Request, body: Login):
    with engine.begin() as db:
        # Atomic, fixed windows shared by all API processes.
        for key, limit in (("ip:" + req.client.host, 40), ("login:" + body.login, 5)):
            attempts = db.scalar(text("""
                INSERT INTO login_limits VALUES (:key, now(), 1)
                ON CONFLICT (bucket) DO UPDATE SET
                  started_at=CASE WHEN login_limits.started_at < now()-interval '1 minute'
                                  THEN now() ELSE login_limits.started_at END,
                  attempts=CASE WHEN login_limits.started_at < now()-interval '1 minute'
                                THEN 1 ELSE login_limits.attempts+1 END
                RETURNING attempts
            """), dict(key=digest(key)))
            if attempts > limit:
                return reply(req, status=429, code="limited")
        account = db.execute(text("SELECT id,password_hash FROM users WHERE login=:login AND active"),
                             dict(login=body.login)).first()
        try:
            hasher.verify(account.password_hash if account else dummy, body.password)
        except VerifyMismatchError:
            account = None
        available = spaces(db, account.id) if account else []
        if not available:
            audit(db, req, "login_denied")
            return reply(req, status=401, code="denied")
        active = available[0]
        token = secrets.token_urlsafe(32)
        db.execute(text("UPDATE sessions SET revoked_at=now() WHERE token_digest=:old AND revoked_at IS NULL"),
                   dict(old=digest(req.cookies.get(SESSION, ""))))
        db.execute(text("""INSERT INTO sessions(token_digest,csrf_digest,user_id,workspace_id)
                           VALUES (:token,:csrf,:user,:space)"""),
                   dict(token=digest(token), csrf=digest(req.cookies[CSRF]), user=account.id, space=active["id"]))
        audit(db, req, "login", account.id, active["id"])
        response = reply(req, context(db, account.id, body.login, available, active))
        set_cookie(response, SESSION, token)
        set_cookie(response, CSRF, req.cookies[CSRF])
        return response

@router.get("/api/v1/auth/me")
def me(req: Request):
    return authenticated(req, "me")

@router.get("/api/v1/user/preferences")
def get_user_preferences(req: Request):
    import user_preferences
    def lookup(db, space, user):
        return reply(req, user_preferences.get_prefs(db, user))
    return authenticated(req, "user_preferences_read", task_handler=lookup, permission="workspace.read")

@router.put("/api/v1/user/preferences")
def put_user_preferences(req: Request, body: dict):
    import user_preferences
    try:
        parsed = user_preferences.PreferencesPatch(**body)
    except Exception:
        return reply(req, status=422, code="INVALID_PREFERENCES")
    def save(db, space, user):
        data = user_preferences.save_prefs(db, user, parsed)
        audit(db, req, "user_preferences_updated", user, space)
        return reply(req, data)
    return authenticated(req, "user_preferences_write", task_handler=save, permission="workspace.read")

@router.post("/api/v1/auth/workspace")
def switch(req: Request, body: Switch):
    return authenticated(req, "switch", body.workspace_id)

@router.post("/api/v1/auth/logout")
def logout(req: Request):
    return authenticated(req, "logout")

@router.get("/api/v1/members")
def members(req: Request):
    return authenticated(req, "members")

@router.post("/api/v1/auth/logout-all")
def logout_all(req: Request):
    return authenticated(req, "logout_all")

@router.put("/api/v1/members/{member_id}/role")
def change_member_role(req: Request, member_id: UUID, body: MemberRole):
    def change(db, space, user):
        old = db.scalar(text("SELECT role FROM memberships WHERE workspace_id=:space AND user_id=:member AND active"),dict(space=space,member=member_id))
        if old is None:
            return reply(req,status=404,code="missing")
        if old != body.expected_role:
            return reply(req,status=409,code="VERSION_CONFLICT")
        if old == 'admin' and body.role != 'admin':
            count = db.scalar(text("SELECT count(*) FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=:space AND m.role='admin' AND m.active AND u.active"),dict(space=space))
            if count <= 1:
                return reply(req,status=409,code="LAST_ADMIN")
        if old != body.role:
            db.execute(text("UPDATE memberships SET role=:role WHERE workspace_id=:space AND user_id=:member"),dict(role=body.role,space=space,member=member_id))
            audit(db,req,"member_role_changed",user,space)
        return reply(req,dict(id=str(member_id),role=body.role))
    return authenticated(req,"member_role",task_handler=change,permission="members.manage")

@router.post("/api/v1/members")
def add_member(req: Request, body: MemberAdd):
    def change(db, space, user):
        member = db.scalar(text("SELECT id FROM users WHERE login=:login AND active"),dict(login=body.login.strip()))
        if member is None:
            return reply(req,status=404,code="missing")
        existing = db.execute(text("SELECT role,active FROM memberships WHERE workspace_id=:space AND user_id=:member"),dict(space=space,member=member)).first()
        if existing and existing.active:
            return reply(req,status=409,code="MEMBER_EXISTS")
        if existing:
            # Old sessions remain unusable after reactivation.
            db.execute(text("UPDATE sessions SET revoked_at=now() WHERE user_id=:member AND workspace_id=:space"),dict(member=member,space=space))
        db.execute(text("INSERT INTO memberships(user_id,workspace_id,role) VALUES (:member,:space,:role) ON CONFLICT(user_id,workspace_id) DO UPDATE SET role=EXCLUDED.role,active=true"),dict(member=member,space=space,role=body.role))
        audit(db,req,"member_added",user,space)
        return reply(req,dict(id=str(member),role=body.role))
    return authenticated(req,"member_add",task_handler=change,permission="members.manage")

@router.post("/api/v1/users")
def create_local_user(req: Request, body: LocalUser):
    def change(db, space, user):
        login = body.login.strip()
        if not login or any(ord(c) < 32 for c in login):
            return reply(req, status=422, code="LOGIN_INVALID")
        if db.scalar(text("SELECT 1 FROM users WHERE login=:login"), dict(login=login)):
            return reply(req, status=409, code="LOGIN_EXISTS")
        try:
            member = db.scalar(text("INSERT INTO users(login,password_hash) VALUES (:login,:pw) RETURNING id"),
                               dict(login=login, pw=hasher.hash(body.password)))
        except IntegrityError:
            return reply(req, status=409, code="LOGIN_EXISTS")
        db.execute(text("INSERT INTO memberships(user_id,workspace_id,role) VALUES (:member,:space,:role)"),
                   dict(member=member, space=space, role=body.role))
        audit(db, req, "local_user_created", user, space)
        return reply(req, dict(id=str(member), login=login, role=body.role), 201)
    return authenticated(req, "user_create", task_handler=change, permission="members.manage")

@router.delete("/api/v1/members/{member_id}")
def remove_workspace_member(req: Request, member_id: UUID):
    def change(db, space, user):
        role = db.scalar(text("SELECT role FROM memberships WHERE user_id=:member AND workspace_id=:space AND active"),dict(member=member_id,space=space))
        if role is None:
            return reply(req,status=404,code="missing")
        if role == 'admin' and db.scalar(text("SELECT count(*) FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=:space AND m.active AND m.role='admin' AND u.active"),dict(space=space)) <= 1:
            return reply(req,status=409,code="LAST_ADMIN")
        db.execute(text("UPDATE memberships SET active=false WHERE user_id=:member AND workspace_id=:space"),dict(member=member_id,space=space))
        audit(db,req,"member_removed",user,space)
        return Response(status_code=204)
    return authenticated(req,"member_remove",task_handler=change,permission="members.manage")
