"""Seeds one demo user per existing ad_role. Run after schema.sql has
created and populated ad_role / ad_role_access_level.

Login is by email (see auth.py / main.py's /login endpoint). These are
intentionally simple demo credentials for local testing — replace/remove
before any real deployment.
"""

from dotenv import load_dotenv

import auth

load_dotenv()

DEMO_USERS = [
    {"username": "admin", "name": "Admin User", "email": "admin@hsechatbot.local",
     "password": "Admin@123", "role": "admin"},
    {"username": "hse_manager", "name": "HSE Manager", "email": "hse.manager@hsechatbot.local",
     "password": "HseManager@123", "role": "hse_manager"},
    {"username": "operations_team", "name": "Operations Team", "email": "operations.team@hsechatbot.local",
     "password": "Operations@123", "role": "operations_team"},
    {"username": "procurement_team", "name": "Procurement Team", "email": "procurement.team@hsechatbot.local",
     "password": "Procurement@123", "role": "procurement_team"},
    {"username": "sales_team", "name": "Sales Team", "email": "sales.team@hsechatbot.local",
     "password": "Sales@123", "role": "sales_team"},
]


def main():
    conn = auth.get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name, ad_role_id FROM ad_role")
            role_ids = dict(cur.fetchall())

            for u in DEMO_USERS:
                if u["role"] not in role_ids:
                    print(f"Skipping {u['email']}: role '{u['role']}' not found in ad_role table")
                    continue

                password_hash = auth.hash_password(u["password"])
                cur.execute(
                    """
                    INSERT INTO ad_user (username, name, email, password_hash)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (username) DO UPDATE
                        SET name = EXCLUDED.name,
                            email = EXCLUDED.email,
                            password_hash = EXCLUDED.password_hash
                    RETURNING ad_user_id
                    """,
                    (u["username"], u["name"], u["email"], password_hash),
                )
                ad_user_id = cur.fetchone()[0]

                cur.execute(
                    """
                    INSERT INTO ad_user_roles (ad_user_id, ad_role_id)
                    VALUES (%s, %s)
                    ON CONFLICT (ad_user_id, ad_role_id) DO NOTHING
                    """,
                    (ad_user_id, role_ids[u["role"]]),
                )
                print(f"Seeded user '{u['email']}' ({u['name']}) with role '{u['role']}'")
        conn.commit()
    finally:
        conn.close()

    print("\nDemo credentials (email / password):")
    for u in DEMO_USERS:
        print(f"  {u['email']} / {u['password']}")


if __name__ == "__main__":
    main()
