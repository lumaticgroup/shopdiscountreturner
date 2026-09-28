"""
Web Admin Panel for shopdiscountreturner.
Provides a modern visual interface for managing bot users, subscriptions,
trials, and manual payment approvals.
"""

from __future__ import annotations

import hmac
import os
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Header, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import config
import db

from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield

app = FastAPI(
    title="Shop Discount Returner Admin Panel",
    description="Control center for bot users, subscriptions, and payment approvals",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

TEMPLATE_DIR = Path(__file__).parent / "templates"
ADMIN_HTML_PATH = TEMPLATE_DIR / "admin.html"


def verify_admin_auth(
    x_admin_password: Optional[str] = Header(None, alias="X-Admin-Password"),
    password: Optional[str] = Query(None),
) -> bool:
    """
    Verify admin password if configured in environment.
    If ADMIN_PASSWORD is empty, open access is allowed (e.g. local development).
    """
    configured_pw = config.ADMIN_PASSWORD
    if not configured_pw:
        return True

    provided = x_admin_password or password
    if not provided or not hmac.compare_digest(str(provided), str(configured_pw)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing admin credentials",
        )
    return True


class GrantSubscriptionRequest(BaseModel):
    days: int = 30


@app.get("/", response_class=HTMLResponse)
@app.get("/admin", response_class=HTMLResponse)
@app.get("/admin.html", response_class=HTMLResponse)
@app.get("/templates/admin.html", response_class=HTMLResponse)
def index() -> HTMLResponse:
    """Serve the single-page admin dashboard UI."""
    if not ADMIN_HTML_PATH.exists():
        raise HTTPException(status_code=404, detail="Admin HTML template not found")
    content = ADMIN_HTML_PATH.read_text(encoding="utf-8")
    return HTMLResponse(content=content)


@app.get("/api/users")
def get_all_users(_auth: bool = Depends(verify_admin_auth)):
    """Return all bot users with subscription, trial, and configuration details."""
    users = db.list_all_users_for_admin()
    return {"users": users, "count": len(users)}


@app.post("/api/users/{chat_id}/grant")
def grant_user_subscription(
    chat_id: int,
    req: GrantSubscriptionRequest,
    _auth: bool = Depends(verify_admin_auth),
):
    """Grant or extend subscription by specified days (default 30 days)."""
    if req.days <= 0 or req.days > 3650:
        raise HTTPException(status_code=400, detail="Days must be between 1 and 3650")
    sub = db.grant_subscription_days(chat_id, days=req.days)
    return {
        "status": "success",
        "chat_id": chat_id,
        "subscription": sub,
    }


@app.post("/api/users/{chat_id}/revoke")
def revoke_user_subscription(
    chat_id: int,
    _auth: bool = Depends(verify_admin_auth),
):
    """Immediately revoke or expire user's subscription."""
    sub = db.revoke_subscription(chat_id)
    return {
        "status": "revoked",
        "chat_id": chat_id,
        "subscription": sub,
    }


@app.post("/api/users/{chat_id}/reset_trial")
def reset_user_trial(
    chat_id: int,
    _auth: bool = Depends(verify_admin_auth),
):
    """Reset free trial flag for a user."""
    db.reset_user_trial(chat_id)
    sub = db.get_user_subscription(chat_id)
    return {
        "status": "reset",
        "chat_id": chat_id,
        "subscription": sub,
    }


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("ADMIN_PORT", "8001"))
    host = os.environ.get("ADMIN_HOST", "0.0.0.0")
    print(f"Starting Shop Discount Returner Admin Web Panel at http://{host}:{port}")
    uvicorn.run("web_admin:app", host=host, port=port, reload=True)
