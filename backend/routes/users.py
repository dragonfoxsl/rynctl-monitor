"""
User management routes — CRUD for admin users.
"""

from fastapi import APIRouter, HTTPException, Request

from backend.database import get_db, log_audit
from backend.models import UserCreateRequest, UserUpdateRequest
from backend.security import hash_password, require_role, validate_password_strength

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("")
async def list_users(request: Request):
    """List all users (admin only). Password hashes are excluded."""
    require_role(request, "admin")
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT id, username, role, created_at, last_login FROM users ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@router.post("")
async def create_user(payload: UserCreateRequest, request: Request):
    """Create a new user with a given role (admin only)."""
    user = require_role(request, "admin")

    username = payload.username
    password = payload.password
    role = payload.role

    if not username or not password:
        raise HTTPException(status_code=400, detail="username and password required")

    ok, msg = validate_password_strength(password)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)

    if role not in ("admin", "rsync", "readonly"):
        raise HTTPException(status_code=400, detail="Invalid role")

    conn = get_db()
    try:
        existing = conn.execute(
            "SELECT id FROM users WHERE username = ?", (username,)
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="Username already exists")

        pw_hash = hash_password(password)
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, pw_hash, role),
        )
        conn.commit()
        new_id = cur.lastrowid
    finally:
        conn.close()

    log_audit(user, "user_create", "user", str(new_id), f"Created user '{username}' with role '{role}'")
    return {"id": new_id, "username": username, "role": role}


@router.put("/{user_id}")
async def update_user(user_id: int, payload: UserUpdateRequest, request: Request):
    """Update a user's password, role, or username (admin only)."""
    user = require_role(request, "admin")
    body = payload.model_dump(exclude_unset=True)

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT id, role FROM users WHERE id = ?", (user_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="User not found")

        if "password" in body and body["password"]:
            ok, msg = validate_password_strength(body["password"])
            if not ok:
                raise HTTPException(status_code=400, detail=msg)
            pw_hash = hash_password(body["password"])
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?", (pw_hash, user_id)
            )
            # Whoever knew the old password is signed out; the admin making the change is not.
            conn.execute(
                "DELETE FROM sessions WHERE user_id = ? AND token != ?", (user_id, user["token_hash"])
            )

        if "role" in body:
            if body["role"] not in ("admin", "rsync", "readonly"):
                raise HTTPException(status_code=400, detail="Invalid role")
            if existing["role"] == "admin" and body["role"] != "admin":
                admins = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
                if admins == 1:
                    raise HTTPException(status_code=409, detail="Cannot demote the final admin")
            conn.execute("UPDATE users SET role = ? WHERE id = ?", (body["role"], user_id))

        if "username" in body and body["username"]:
            duplicate = conn.execute(
                "SELECT id FROM users WHERE username = ? AND id != ?",
                (body["username"], user_id),
            ).fetchone()
            if duplicate:
                raise HTTPException(status_code=409, detail="Username already exists")
            conn.execute(
                "UPDATE users SET username = ? WHERE id = ?", (body["username"], user_id)
            )

        conn.commit()

        result = conn.execute(
            "SELECT id, username, role, created_at, last_login FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()

    log_audit(user, "user_update", "user", str(user_id))
    return dict(result)


@router.delete("/{user_id}")
async def delete_user(user_id: int, request: Request):
    """Delete a user (admin only)."""
    user = require_role(request, "admin")
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT id, username, role FROM users WHERE id = ?", (user_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="User not found")
        if user_id == user["id"]:
            raise HTTPException(status_code=409, detail="Cannot delete your own account")
        if existing["role"] == "admin":
            admins = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
            if admins == 1:
                raise HTTPException(status_code=409, detail="Cannot delete the final admin")
        deleted_username = existing["username"]
        # Their jobs stay and keep running.
        conn.execute("UPDATE jobs SET created_by = NULL WHERE created_by = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.commit()
    finally:
        conn.close()

    log_audit(user, "user_delete", "user", str(user_id), f"Deleted user '{deleted_username}'")
    return {"ok": True}
