import io
import os
import secrets
import shutil
import threading
import time
import webbrowser

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from dotenv import dotenv_values
import psycopg2

import auth
import config
from paths import BASE_DIR, RESOURCE_DIR
# NOTE: "from chatbot import ask" REMOVED from top level — moved inside /ask endpoint
# so it doesn't execute (and crash on missing GEMINI_API_KEY) before /setup can load.

app = FastAPI()

# Configuration and state initialization
ENV_PATH = BASE_DIR / ".env"
REQUIRED_KEYS = ["DATABASE_URL", "GEMINI_API_KEY", "JWT_SECRET"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

bearer_scheme = HTTPBearer()

# --- Pydantic Schemas ---

class Question(BaseModel):
    question: str

class LoginRequest(BaseModel):
    email: str
    password: str

class TestConnSchema(BaseModel):
    database_url: str

class SetupSchema(BaseModel):
    database_url: str
    gemini_api_key: str

class ReportRequest(BaseModel):
    title: str = "QHSE Report"
    query: str

# --- Phase 2 & 3: Security & Verification Logic ---

def is_first_run() -> bool:
    if not ENV_PATH.exists():
        return True
    vals = dotenv_values(ENV_PATH)
    return any(not vals.get(k) for k in REQUIRED_KEYS)

# Route Protection Guard Middleware
@app.middleware("http")
async def force_setup_routing(request: Request, call_next):
    allowed_prefixes = ["/setup", "/api/setup", "/error", "/static"]
    if is_first_run() and not any(request.url.path.startswith(p) for p in allowed_prefixes):
        return RedirectResponse(url="/setup")
    return await call_next(request)

# --- Authentication Dependencies ---

def get_current_role(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)) -> str:
    try:
        payload = auth.decode_token(credentials.credentials)
        return payload["role"]
    except auth.AuthError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))

def get_current_token(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)) -> dict:
    try:
        payload = auth.decode_token(credentials.credentials)
        return payload
    except auth.AuthError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))

# --- Phase 2: Setup System Endpoints ---

@app.get("/setup")
def setup_page():
    return FileResponse(RESOURCE_DIR / "setup.html")

@app.post("/api/setup/test")
def test_connection(payload: TestConnSchema):
    try:
        conn = psycopg2.connect(payload.database_url, connect_timeout=5)
        conn.close()
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}

@app.post("/api/setup")
def save_setup(payload: SetupSchema):
    jwt_secret = secrets.token_hex(32)
    lines = [
        f"DATABASE_URL={payload.database_url}",
        f"GEMINI_API_KEY={payload.gemini_api_key}",
        f"JWT_SECRET={jwt_secret}",
    ]
    ENV_PATH.write_text("\n".join(lines))
    return {"status": "ok"}

@app.post("/api/setup/schema")
def run_schema(payload: TestConnSchema):
    """Run schema.sql against the database — creates all tables idempotently."""
    try:
        conn = psycopg2.connect(payload.database_url, connect_timeout=5)
        schema_sql = (RESOURCE_DIR / "schema.sql").read_text()
        with conn.cursor() as cur:
            cur.execute(schema_sql)
        conn.commit()
        conn.close()
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}

# --- Admin: Document Classification & Upload ---

# Friendly department label → internal access tier
DEPARTMENT_MAP = {
    "public":               "public",
    "internal_hse":         "internal_hse",
    "internal_operations":  "internal_operations",
    "internal_procurement": "internal_procurement",
    "internal_sales":       "internal_sales",
    "confidential":         "confidential",
}

_CLASSIFY_PROMPT = """You are a document classifier for a QHSE (Quality, Health, Safety & Environment) system.
Classify the document excerpt below into exactly one access tier using these definitions:

  public             — Client-facing material, general company info, marketing, regulatory guides, blank templates
  internal_hse       — HSE-specific internal docs: safety audits, incident reports, compliance logs, risk assessments, HSE performance data
  internal_operations — Operations docs: SOPs, equipment logs, fleet/shipping data, operational procedures
  internal_procurement — Procurement docs: purchase orders, vendor certifications, inventory reports, supply chain data
  internal_sales     — Sales docs: sales orders, invoices, customer contracts, revenue data
  confidential       — Highly sensitive: payroll, personnel records, confidential investigations, executive-only reports

Document excerpt:
---
{text}
---

Reply in this exact format (one line only):
TIER_NAME | one sentence explaining why
"""


def _extract_text_from_bytes(filename: str, data: bytes, max_words: int = 500) -> str:
    """Extract plain text from file bytes without saving to disk."""
    ext = os.path.splitext(filename)[1].lower()
    try:
        if ext == ".pdf":
            import fitz
            doc = fitz.open(stream=data, filetype="pdf")
            text = " ".join(page.get_text() for page in doc)
        elif ext == ".docx":
            from docx import Document
            doc = Document(io.BytesIO(data))
            parts = [p.text for p in doc.paragraphs]
            for table in doc.tables:
                for row in table.rows:
                    parts.extend(cell.text for cell in row.cells)
            text = " ".join(parts)
        elif ext in (".txt", ".md"):
            text = data.decode("utf-8", errors="ignore")
        elif ext in (".xlsx", ".xls"):
            import pandas as pd
            sheets = pd.read_excel(io.BytesIO(data), sheet_name=None)
            text = " ".join(
                str(v) for df in sheets.values()
                for v in df.values.flatten() if v is not None
            )
        else:
            text = ""
    except Exception:
        text = ""
    words = text.split()
    return " ".join(words[:max_words])


@app.post("/api/classify")
async def classify_document(
    file: UploadFile = File(...),
    _role: str = Depends(get_current_role),
):
    """Read a file, extract text, ask the LLM which access tier it belongs to."""
    data = await file.read()
    text = _extract_text_from_bytes(file.filename, data)

    if not text.strip():
        return {"suggested_tier": "public", "reason": "Could not extract text — defaulting to public. Please confirm."}

    from providers import get_provider
    provider = get_provider()
    prompt = _CLASSIFY_PROMPT.format(text=text)

    try:
        raw = provider.chat(prompt).strip()
    except Exception as e:
        return {"suggested_tier": "public", "reason": f"Classification unavailable ({e}) — defaulting to public."}

    # Parse "TIER_NAME | reason" response
    if "|" in raw:
        parts = raw.split("|", 1)
        tier = parts[0].strip().lower()
        reason = parts[1].strip()
    else:
        tier = raw.split()[0].strip().lower()
        reason = raw

    if tier not in DEPARTMENT_MAP:
        tier = "public"
        reason = "Uncertain classification — defaulting to public. Please confirm."

    return {"suggested_tier": tier, "reason": reason}


@app.post("/api/upload")
async def upload_document(
    file: UploadFile = File(...),
    access_level: str = Form(...),
    token_data: dict = Depends(get_current_token)
):
    # ADempiere Layer 2: only admin role can reach this endpoint
    if token_data.get("role") != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required.")

    # Validate access level against known tiers (uses same map as /api/classify)
    if access_level not in DEPARTMENT_MAP:
        raise HTTPException(status_code=400, detail=f"Invalid access level: {access_level}")

    # Validate file type
    allowed_extensions = {".pdf", ".docx", ".txt", ".xlsx", ".xls"}
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in allowed_extensions:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {ext}")

    # Save file into correct docs/<access_level>/ subfolder
    dest_folder = BASE_DIR / "docs" / access_level
    dest_folder.mkdir(parents=True, exist_ok=True)
    dest_path = dest_folder / file.filename

    with open(dest_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    # Ingest just this one file into the DB
    try:
        from ingest import (
            read_pdf, read_docx, read_txt, read_excel,
            chunk_text, get_embedding
        )
        from psycopg2 import sql as pgsql
        from pgvector.psycopg2 import register_vector

        # Extract text based on file type
        if ext == ".pdf":
            text = read_pdf(str(dest_path))
        elif ext == ".docx":
            text = read_docx(str(dest_path))
        elif ext in (".txt", ".md"):
            text = read_txt(str(dest_path))
        elif ext in (".xlsx", ".xls"):
            text = read_excel(str(dest_path))
        else:
            text = ""

        if not text.strip():
            raise HTTPException(status_code=400, detail="Could not extract any text from this file.")

        chunks = chunk_text(text)
        table_name = config.get("table_name")
        db_url = dotenv_values(ENV_PATH)["DATABASE_URL"]
        source = f"{access_level}/{file.filename}"

        conn = psycopg2.connect(db_url)
        register_vector(conn)

        inserted = 0
        for chunk in chunks:
            if not chunk.strip():
                continue
            embedding = get_embedding(chunk)
            with conn.cursor() as cur:
                cur.execute(
                    pgsql.SQL(
                        "INSERT INTO {table} (source, content, embedding, access_level) "
                        "VALUES (%s, %s, %s, %s)"
                    ).format(table=pgsql.Identifier(table_name)),
                    (source, chunk, embedding, access_level)
                )
            conn.commit()
            inserted += 1

        conn.close()

    except HTTPException:
        raise
    except Exception as e:
        # Clean up saved file if ingestion fails so no orphaned files remain
        if dest_path.exists():
            dest_path.unlink()
        raise HTTPException(status_code=500, detail=f"Ingestion failed: {str(e)}")

    return {
        "status": "ok",
        "filename": file.filename,
        "chunks_inserted": inserted,
        "access_level": access_level
    }

# --- Report Generation ---

ROLE_DISPLAY = {
    "admin":             "System Administrator",
    "hse_manager":       "HSE Manager",
    "operations_team":   "Operations Team",
    "procurement_team":  "Procurement Team",
    "sales_team":        "Sales Team",
}

@app.post("/api/report")
def generate_report(payload: ReportRequest, token_data: dict = Depends(get_current_token)):
    from chatbot import ask
    from docx import Document
    from docx.shared import Pt, RGBColor, Inches
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from datetime import datetime

    role = token_data.get("role")
    name = token_data.get("name", "Unknown")

    try:
        answer, sources = ask(payload.query, role)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"AI service temporarily unavailable. Please try again in a moment. ({e})")

    doc = Document()

    # Page margins
    for section in doc.sections:
        section.top_margin    = Inches(1)
        section.bottom_margin = Inches(1)
        section.left_margin   = Inches(1.2)
        section.right_margin  = Inches(1.2)

    # Title
    title_para = doc.add_paragraph()
    title_para.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = title_para.add_run(payload.title)
    run.bold = True
    run.font.size = Pt(20)
    run.font.color.rgb = RGBColor(0x0d, 0x4f, 0x4a)

    doc.add_paragraph()

    # Metadata table
    table = doc.add_table(rows=3, cols=2)
    table.style = "Table Grid"
    meta = [
        ("Generated By", f"{name}  ·  {ROLE_DISPLAY.get(role, role)}"),
        ("Date & Time",  datetime.now().strftime("%d %B %Y, %H:%M")),
        ("Query",        payload.query),
    ]
    for i, (label, value) in enumerate(meta):
        table.cell(i, 0).text = label
        table.cell(i, 1).text = value
        table.cell(i, 0).paragraphs[0].runs[0].bold = True

    doc.add_paragraph()

    # Report body
    heading = doc.add_paragraph()
    run = heading.add_run("Report Content")
    run.bold = True
    run.font.size = Pt(13)
    run.font.color.rgb = RGBColor(0x0d, 0x4f, 0x4a)

    doc.add_paragraph(answer)
    doc.add_paragraph()

    # Sources
    if sources:
        src_heading = doc.add_paragraph()
        run = src_heading.add_run("Source Documents")
        run.bold = True
        run.font.size = Pt(11)
        for s in sources:
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(s).font.size = Pt(10)

        doc.add_paragraph()

    # Access disclaimer
    disclaimer = doc.add_paragraph()
    run = disclaimer.add_run(
        f"⚠  This report was generated from documents authorised for the "
        f"'{ROLE_DISPLAY.get(role, role)}' role only. Content outside this "
        f"role's access level has been automatically excluded."
    )
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)
    run.italic = True

    # Stream back as .docx download
    buffer = io.BytesIO()
    doc.save(buffer)
    buffer.seek(0)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    safe_title = "".join(c if c.isalnum() or c in " _-" else "_" for c in payload.title)[:40].strip()
    filename = f"QHSE_{safe_title}_{timestamp}.docx"

    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

# --- Admin: User & Role Management ---

class UserCreateSchema(BaseModel):
    name: str
    email: str
    password: str
    role: str

class UserUpdateSchema(BaseModel):
    name: str
    email: str
    role: str
    password: str = ""   # optional — blank means don't change

def _require_admin(token_data: dict = Depends(get_current_token)):
    if token_data.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required.")
    return token_data

@app.get("/api/admin/users")
def list_users(_: dict = Depends(_require_admin)):
    conn = psycopg2.connect(dotenv_values(ENV_PATH)["DATABASE_URL"])
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT u.ad_user_id, u.name, u.email, u.is_active,
                       COALESCE(r.name, '') AS role
                FROM ad_user u
                LEFT JOIN ad_user_roles ur ON ur.ad_user_id = u.ad_user_id AND ur.is_active
                LEFT JOIN ad_role r ON r.ad_role_id = ur.ad_role_id
                ORDER BY u.name
            """)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        conn.close()

@app.post("/api/admin/users")
def create_user(payload: UserCreateSchema, _: dict = Depends(_require_admin)):
    conn = psycopg2.connect(dotenv_values(ENV_PATH)["DATABASE_URL"])
    try:
        with conn.cursor() as cur:
            password_hash = auth.hash_password(payload.password)
            username = payload.email.split("@")[0]
            cur.execute(
                "INSERT INTO ad_user (username, name, email, password_hash) VALUES (%s,%s,%s,%s) RETURNING ad_user_id",
                (username, payload.name, payload.email, password_hash)
            )
            user_id = cur.fetchone()[0]
            cur.execute("SELECT ad_role_id FROM ad_role WHERE name=%s AND is_active", (payload.role,))
            role_row = cur.fetchone()
            if not role_row:
                raise HTTPException(status_code=400, detail=f"Role '{payload.role}' not found.")
            cur.execute(
                "INSERT INTO ad_user_roles (ad_user_id, ad_role_id) VALUES (%s,%s)",
                (user_id, role_row[0])
            )
        conn.commit()
        return {"status": "ok", "ad_user_id": user_id}
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

@app.put("/api/admin/users/{user_id}")
def update_user(user_id: int, payload: UserUpdateSchema, _: dict = Depends(_require_admin)):
    conn = psycopg2.connect(dotenv_values(ENV_PATH)["DATABASE_URL"])
    try:
        with conn.cursor() as cur:
            if payload.password:
                password_hash = auth.hash_password(payload.password)
                cur.execute(
                    "UPDATE ad_user SET name=%s, email=%s, password_hash=%s WHERE ad_user_id=%s",
                    (payload.name, payload.email, password_hash, user_id)
                )
            else:
                cur.execute(
                    "UPDATE ad_user SET name=%s, email=%s WHERE ad_user_id=%s",
                    (payload.name, payload.email, user_id)
                )
            cur.execute("SELECT ad_role_id FROM ad_role WHERE name=%s AND is_active", (payload.role,))
            role_row = cur.fetchone()
            if not role_row:
                raise HTTPException(status_code=400, detail=f"Role '{payload.role}' not found.")
            cur.execute("DELETE FROM ad_user_roles WHERE ad_user_id=%s", (user_id,))
            cur.execute(
                "INSERT INTO ad_user_roles (ad_user_id, ad_role_id) VALUES (%s,%s)",
                (user_id, role_row[0])
            )
        conn.commit()
        return {"status": "ok"}
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

@app.delete("/api/admin/users/{user_id}")
def delete_user(user_id: int, _: dict = Depends(_require_admin)):
    conn = psycopg2.connect(dotenv_values(ENV_PATH)["DATABASE_URL"])
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM ad_user WHERE ad_user_id=%s", (user_id,))
        conn.commit()
        return {"status": "ok"}
    finally:
        conn.close()

@app.get("/api/admin/roles")
def list_roles(_: dict = Depends(_require_admin)):
    conn = psycopg2.connect(dotenv_values(ENV_PATH)["DATABASE_URL"])
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name FROM ad_role WHERE is_active ORDER BY name")
            return [row[0] for row in cur.fetchall()]
    finally:
        conn.close()

# --- Core Application Endpoints ---

@app.post("/login")
def login(payload: LoginRequest):
    try:
        result = auth.authenticate_user(payload.email, payload.password)
    except auth.AuthError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))
    token = auth.create_token(payload.email, result["role"], result["name"])
    features = auth.permitted_ui_features(result["role"])
    return {"token": token, "role": result["role"], "name": result["name"], "features": features}

@app.post("/ask")
def ask_endpoint(payload: Question, role: str = Depends(get_current_role)):
    # Lazy import: only loads chatbot.py (and its provider/API key check)
    # once a real request comes in, by which point .env is guaranteed to exist.
    from chatbot import ask
    answer, sources = ask(payload.question, role)
    return {"answer": answer, "sources": sources}

@app.get("/")
def serve_frontend():
    return FileResponse(RESOURCE_DIR / "index.html")

@app.get("/health")
def health_check():
    return {"status": "ok"}


# --- Execution Entrypoint & Dynamic Browser Launcher ---

if __name__ == "__main__":
    import uvicorn

    host = config.get("server_host", "127.0.0.1")
    port = config.get("server_port", 8000)

    def open_browser():
        time.sleep(1.5)
        target = "/setup" if is_first_run() else "/"
        browser_host = "127.0.0.1" if host == "0.0.0.0" else host
        webbrowser.open(f"http://{browser_host}:{port}{target}")

    threading.Thread(target=open_browser, daemon=True).start()
    uvicorn.run(app, host=host, port=port)