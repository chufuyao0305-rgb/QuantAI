"""Read immutable, owner-scoped research results without executing engines."""
from hashlib import sha256
import json
from sqlalchemy import text


class InvalidReport(ValueError):
    pass


def read(db,space,user,identifier=None,before=None,after_id=None,limit=21,instrument_id=None):
    rows=db.execute(text("""SELECT t.id,t.run_id,t.created_at,r.payload,r.sha256
      FROM tasks t JOIN task_results r ON r.task_id=t.id
      WHERE t.workspace_id=:space AND t.owner_id=:user AND t.operation='analysis'
      AND t.status='succeeded' AND (CAST(:id AS uuid) IS NULL OR t.id=:id)
      AND (CAST(:instrument AS text) IS NULL OR r.payload->'inputs'->>'instrument_id'=:instrument)
      AND (CAST(:before AS timestamptz) IS NULL OR t.created_at<:before
        OR (t.created_at=:before AND t.id>CAST(:after_id AS uuid)))
      ORDER BY t.created_at DESC,t.id LIMIT :limit"""),
      dict(space=space,user=user,id=identifier,before=before,after_id=after_id,limit=limit,
           instrument=str(instrument_id) if instrument_id else None))
    result=[]
    for row in rows:
        encoded=json.dumps(row.payload,sort_keys=True,separators=(',',':'))
        if sha256(encoded.encode()).hexdigest()!=row.sha256:
            raise InvalidReport('REPORT_INTEGRITY_FAILED')
        if row.payload.get('kind') not in ('offline_research_report','live_research_report'):
            raise InvalidReport('REPORT_INTEGRITY_FAILED')
        result.append(dict(id=str(row.id),run_id=str(row.run_id),created_at=row.created_at.isoformat(),
          sha256=row.sha256,report=row.payload))
    return result
