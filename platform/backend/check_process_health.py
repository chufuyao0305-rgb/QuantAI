"""Real-process presence probe, restricted to the isolated test database."""
import os
import sys
import time
from sqlalchemy import create_engine,text
engine=create_engine(os.environ['QUANTAI_DATABASE_URL'])
assert engine.url.database=='qa_test'
mode=sys.argv[1]
if mode=='reset':
    with engine.begin() as db: db.execute(text('DELETE FROM process_heartbeats'))
else:
    expected=mode=='ready'
    for attempt in range(45):
        with engine.connect() as db:
            states=[db.scalar(text("SELECT EXISTS(SELECT 1 FROM process_heartbeats WHERE kind=:kind AND seen_at>clock_timestamp()-interval '30 seconds')"),dict(kind=kind)) for kind in ('worker','coordinator')]
        if all(bool(state)==expected for state in states):
            print('Real process heartbeat state verified: '+mode)
            break
        time.sleep(1)
    else: raise SystemExit('PROCESS_HEARTBEAT_PROBE_FAILED')
