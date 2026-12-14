"""Database-clock process presence, not proof of successful task consumption."""
import threading
from uuid import uuid4
from sqlalchemy import text

def pulse(db,kind,instance):
    db.execute(text("INSERT INTO process_heartbeats VALUES (:kind,:id,clock_timestamp()) ON CONFLICT(kind,instance) DO UPDATE SET seen_at=EXCLUDED.seen_at"),dict(kind=kind,id=instance))
    db.execute(text("DELETE FROM process_heartbeats WHERE seen_at<clock_timestamp()-interval '1 day'"))

def start(engine,kind):
    stop=threading.Event(); instance=uuid4()
    def run():
        while not stop.is_set():
            try:
                with engine.begin() as db: pulse(db,kind,instance)
            except Exception: pass
            stop.wait(5)
        try:
            with engine.begin() as db:
                db.execute(text("DELETE FROM process_heartbeats WHERE kind=:kind AND instance=:id"),dict(kind=kind,id=instance))
        except Exception: pass
    thread=threading.Thread(target=run,daemon=True); thread.start()
    return stop
