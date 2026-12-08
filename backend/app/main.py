from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.routers import account, applications, auth, gmail, jobs, outbox, profile

app = FastAPI(title="AI Career Agent API", version="0.1.0")

app.include_router(auth.router)
app.include_router(account.router)
app.include_router(profile.router)
app.include_router(jobs.router)
app.include_router(applications.router)
app.include_router(gmail.router)
app.include_router(outbox.router)


@app.get("/health", tags=["meta"])
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
