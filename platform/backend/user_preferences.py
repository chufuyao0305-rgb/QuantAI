"""GAP-27: Server-side user preferences persistence and validation."""
import json
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import text

DEFAULTS = dict(
    theme='light',
    locale='zh',
    convention='cn',
    timezone='Asia/Shanghai',
    defaultMarket='CN',
    defaultDateRange='6m',
    density='compact',
)


class PreferencesPatch(BaseModel, extra='forbid'):
    theme: Literal['light', 'dark'] | None = None
    locale: Literal['zh', 'en'] | None = None
    convention: Literal['cn', 'intl'] | None = None
    timezone: Literal['Asia/Shanghai', 'Asia/Hong_Kong', 'UTC', 'America/New_York', 'Europe/London'] | None = None
    defaultMarket: Literal['CN', 'HK', 'US'] | None = None
    defaultDateRange: Literal['1m', '3m', '6m', '1y'] | None = None
    density: Literal['compact', 'comfortable'] | None = None


def _merge(stored: dict | None) -> dict:
    merged = dict(DEFAULTS)
    if isinstance(stored, dict):
        for k, v in stored.items():
            if k in DEFAULTS and v is not None:
                merged[k] = v
    return merged


def get_prefs(db, user_id) -> dict:
    row = db.execute(
        text('SELECT prefs, updated_at FROM user_preferences WHERE user_id=:uid'),
        dict(uid=user_id),
    ).first()
    prefs = _merge(row.prefs if row else None)
    return dict(
        prefs=prefs,
        synced=row is not None,
        updated_at=row.updated_at.isoformat() if row and row.updated_at else None,
    )


def save_prefs(db, user_id, patch: PreferencesPatch) -> dict:
    current = get_prefs(db, user_id)['prefs']
    updates = {k: v for k, v in patch.model_dump(mode='json').items() if v is not None}
    merged = _merge({**current, **updates})
    row = db.execute(
        text("""
        INSERT INTO user_preferences (user_id, prefs, updated_at)
        VALUES (:uid, CAST(:prefs AS jsonb), now())
        ON CONFLICT (user_id) DO UPDATE
          SET prefs = CAST(:prefs AS jsonb), updated_at = now()
        RETURNING prefs, updated_at
        """),
        dict(uid=user_id, prefs=json.dumps(merged)),
    ).one()
    return dict(
        prefs=_merge(row.prefs),
        synced=True,
        updated_at=row.updated_at.isoformat(),
    )
