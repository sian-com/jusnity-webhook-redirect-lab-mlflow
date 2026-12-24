"""だれの要求かを、Authorization: Bearer のトークンで決める。"""
import hmac
import os

from fastapi import Header, HTTPException

TOKENS = {"admin": os.environ["LAB_ADMIN_TOKEN"], "member": os.environ["LAB_MEMBER_TOKEN"]}


def role_of(authorization):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    for role, expected in TOKENS.items():
        if expected and hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8")):
            return role
    return None


def any_user(authorization: str | None = Header(default=None)):
    role = role_of(authorization)
    if role is None:
        raise HTTPException(401, "login_required")
    return role


def admin_only(authorization: str | None = Header(default=None)):
    role = any_user(authorization)
    if role != "admin":
        raise HTTPException(403, "admin_only")
    return role
