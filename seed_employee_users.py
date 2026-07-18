"""Seeds login accounts for the mock employees mentioned in the staff
directory documents, mapped to the existing 5 roles. Demo credentials
only — replace/remove before real deployment.
"""

from dotenv import load_dotenv

import auth

load_dotenv()

EMPLOYEE_USERS = [
    {"username": "layla.hussain", "name": "Layla Hussain", "email": "layla.hussain@company.com",
     "password": "Layla@123", "role": "hse_manager"},
    {"username": "yousef.abdullah", "name": "Yousef Abdullah", "email": "yousef.abdullah@company.com",
     "password": "Yousef@123", "role": "hse_manager"},
    {"username": "mariam.khalfan", "name": "Mariam Khalfan", "email": "mariam.khalfan@company.com",
     "password": "Mariam@123", "role": "hse_manager"},

    {"username": "khalid.hassan", "name": "Khalid Hassan", "email": "khalid.hassan@company.com",
     "password": "Khalid@123", "role": "operations_team"},
    {"username": "rashid.almarri", "name": "Rashid Al-Marri", "email": "rashid.almarri@company.com",
     "password": "Rashid@123", "role": "operations_team"},
    {"username": "salim.nasser", "name": "Salim Nasser", "email": "salim.nasser@company.com",
     "password": "Salim@123", "role": "operations_team"},
    {"username": "imran.qureshi", "name": "Imran Qureshi", "email": "imran.qureshi@company.com",
     "password": "Imran@123", "role": "operations_team"},

    {"username": "omar.saeed", "name": "Omar Saeed", "email": "omar.saeed@company.com",
     "password": "Omar@123", "role": "procurement_team"},
    {"username": "huda.rahman", "name": "Huda Rahman", "email": "huda.rahman@company.com",
     "password": "Huda@123", "role": "procurement_team"},
    {"username": "tariq.farouk", "name": "Tariq Farouk", "email": "tariq.farouk@company.com",
     "password": "Tariq@123", "role": "procurement_team"},

    {"username": "fatima.almansoori", "name": "Fatima Al-Mansoori", "email": "fatima.almansoori@company.com",
     "password": "Fatima@123", "role": "sales_team"},
]


def main():
    conn = auth.get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name, ad_role_id FROM ad_role")
            role_ids = dict(cur.fetchall())

            for u in EMPLOYEE_USERS:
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
                print(f"Seeded '{u['name']}' ({u['email']}) with role '{u['role']}'")
        conn.commit()
    finally:
        conn.close()

    print("\nEmployee demo credentials (email / password / role):")
    for u in EMPLOYEE_USERS:
        print(f"  {u['email']} / {u['password']} / {u['role']}")


if __name__ == "__main__":
    main()
