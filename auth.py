"""Authentication and RBAC helpers.

Roles and their access-tier permissions live in the database
(ad_role / ad_user / ad_user_roles / ad_role_access_level — modeled on
Adempiere's AD_Role/AD_User/AD_User_Roles/AD_*_Access pattern), not in
config.yaml. An admin can add/edit roles and permissions via SQL or
pgAdmin without touching code or redeploying.
"""

import os
import time

import bcrypt
import jwt
import psycopg2
from dotenv import load_dotenv

import config
from paths import BASE_DIR

load_dotenv(BASE_DIR / ".env")

JWT_SECRET = os.getenv(config.get("jwt_secret_env"))
JWT_EXPIRY_SECONDS = config.get("jwt_expiry_minutes") * 60
ALGORITHM = "HS256"


class AuthError(Exception):
    pass


def get_db_conn():
    return psycopg2.connect(os.getenv("DATABASE_URL"))


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_token(email: str, role: str, name: str) -> str:
    now = int(time.time())
    payload = {
        "sub": email,
        "role": role,
        "name": name,
        "iat": now,
        "exp": now + JWT_EXPIRY_SECONDS,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[ALGORITHM])
    except jwt.PyJWTError as e:
        raise AuthError(f"Invalid or expired token: {e}")


def allowed_access_levels(role: str) -> list:
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT al.access_level
                FROM ad_role r
                JOIN ad_role_access_level al ON al.ad_role_id = r.ad_role_id AND al.is_active
                WHERE r.name = %s AND r.is_active
                """,
                (role,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    if not rows:
        raise AuthError(f"Unknown or unconfigured role '{role}' — check ad_role / ad_role_access_level")
    return [r[0] for r in rows]


def permitted_ui_features(role: str) -> list:
    """Return list of feature_key strings the given role is allowed to see."""
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT f.feature_key
                FROM ad_role r
                JOIN ad_role_ui_access ua ON ua.ad_role_id = r.ad_role_id AND ua.is_active
                JOIN ad_ui_feature f ON f.feature_id = ua.feature_id AND f.is_active
                WHERE r.name = %s AND r.is_active
                """,
                (role,),
            )
            return [row[0] for row in cur.fetchall()]
    finally:
        conn.close()


def authenticate_user(email: str, password: str) -> dict:
    """Returns {"role": ..., "name": ...} if credentials are valid, raises AuthError otherwise.

    Note: ad_user_roles supports multiple roles per user (as in Adempiere),
    but this app's login flow currently issues one role per session token.
    If a user has more than one active role assigned, login fails with a
    clear error rather than silently picking one.
    """
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT password_hash, name FROM ad_user WHERE email = %s AND is_active",
                (email,),
            )
            row = cur.fetchone()
            if row is None:
                raise AuthError("Invalid email or password")
            password_hash, name = row

            if not verify_password(password, password_hash):
                raise AuthError("Invalid email or password")

            cur.execute(
                """
                SELECT r.name
                FROM ad_user u
                JOIN ad_user_roles ur ON ur.ad_user_id = u.ad_user_id AND ur.is_active
                JOIN ad_role r ON r.ad_role_id = ur.ad_role_id AND r.is_active
                WHERE u.email = %s
                """,
                (email,),
            )
            roles = [r[0] for r in cur.fetchall()]
    finally:
        conn.close()

    if len(roles) == 0:
        raise AuthError(f"User '{email}' has no active role assigned")
    if len(roles) > 1:
        raise AuthError(
            f"User '{email}' has multiple active roles ({', '.join(roles)}); "
            f"single-role-per-session login is not yet supported for multi-role users"
        )
    return {"role": roles[0], "name": name}
