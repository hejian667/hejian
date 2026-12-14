import hashlib
import secrets
from datetime import timedelta

from fastapi import Request, Response
from pwdlib import PasswordHash
from sqlalchemy import update
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from .config import Settings
from .database import BrowserSession, Plot, Prediction, User, now_utc

COOKIE_NAME = "hejian_session"
password_hasher = PasswordHash.recommended()
DUMMY_HASH = password_hasher.hash(secrets.token_urlsafe(32))


def current_session(db: Session, request: HTTPConnection) -> BrowserSession | None:
    token = request.cookies.get(COOKIE_NAME, "")
    if len(token) != 43:
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    session = db.get(BrowserSession, digest)
    if session is None or session.expires_at <= now_utc():
        return None
    if session.user_id:
        user = db.get(User, session.user_id)
        if user is None or not user.is_active:
            return None
    return session


def issue_session(db: Session, response: Response, settings: Settings, user: User | None = None):
    token = secrets.token_urlsafe(32)
    age = timedelta(days=settings.session_days)
    digest = hashlib.sha256(token.encode()).hexdigest()
    session = BrowserSession(token_hash=digest, user_id=user.id if user else None, expires_at=now_utc() + age)
    db.add(session)
    response.set_cookie(
        COOKIE_NAME, token, max_age=int(age.total_seconds()), httponly=True,
        samesite="lax", secure=settings.cookie_secure,
    )
    return session


def change_session(
    db: Session, request: Request, response: Response, settings: Settings, user: User,
):
    old = current_session(db, request)
    if old:
        if old.user_id is None:
            db.execute(update(Plot).where(Plot.owner_key == old.token_hash).values(owner_key=user.id))
            db.execute(
                update(Prediction)
                .where(Prediction.owner_key == old.token_hash)
                .values(owner_key=user.id)
            )
        db.delete(old)
    issue_session(db, response, settings, user)


def owner(session: BrowserSession) -> str:
    return session.user_id or session.token_hash

