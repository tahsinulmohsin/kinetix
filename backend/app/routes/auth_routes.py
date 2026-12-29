from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from ..auth import (
    COOKIE_NAME,
    create_session_token,
    get_current_user,
    hash_password,
    verify_user_credentials,
)
from ..config import settings
from ..db import get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginBody(BaseModel):
    username: str
    password: str


class PasswordChangeBody(BaseModel):
    current_password: str
    new_password: str


@router.post("/login")
async def login(body: LoginBody, response: Response):
    db = await get_db()
    ok = await verify_user_credentials(db, body.username.strip(), body.password)
    if not ok:
        raise HTTPException(status_code=401, detail="Invalid username or password")

    token = create_session_token(body.username.strip())
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=settings.session_ttl_sec,
        httponly=True,
        samesite="lax",
        secure=False,
        path="/",
    )
    return {"ok": True, "username": body.username.strip()}


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
async def me(request: Request):
    user = await get_current_user(request)
    return {"authenticated": True, "username": user["username"]}


@router.post("/password")
async def change_password(body: PasswordChangeBody, user: dict = Depends(get_current_user)):
    if len(body.new_password) < 8:
        raise HTTPException(status_code=400, detail="New password must be at least 8 characters")
    db = await get_db()
    ok = await verify_user_credentials(db, user["username"], body.current_password)
    if not ok:
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    now = int(time.time())
    await db.execute(
        "UPDATE users SET password_hash = ?, updated_at = ? WHERE username = ?",
        (hash_password(body.new_password), now, user["username"]),
    )
    await db.commit()
    return {"ok": True}
