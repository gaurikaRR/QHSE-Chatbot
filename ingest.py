import os
import time
import warnings
import psycopg2
from psycopg2 import sql
from pgvector.psycopg2 import register_vector
from dotenv import load_dotenv
import fitz  # PyMuPDF
from docx import Document
import pandas as pd
import config
import providers
from paths import BASE_DIR

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")

load_dotenv(BASE_DIR / ".env")

provider = providers.get_provider()

_docs_folder_setting = config.get("docs_folder")
DOCS_FOLDER = (
    _docs_folder_setting
    if os.path.isabs(_docs_folder_setting)
    else str(BASE_DIR / _docs_folder_setting)
)
CHUNK_SIZE = config.get("chunk_size")          # words per chunk
CHUNK_OVERLAP = config.get("chunk_overlap")    # words shared between consecutive chunks
TABLE_NAME = config.get("table_name")


def fetch_valid_access_levels():
    """Every distinct access tier assigned to any role in ad_role_access_level.
    A doc's tier is its top-level subfolder name under docs_folder; files
    placed directly in docs_folder's root (no subfolder) default to 'public'.
    """
    conn = psycopg2.connect(os.getenv("DATABASE_URL"))
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT DISTINCT access_level FROM ad_role_access_level")
            return {row[0] for row in cur.fetchall()} | {"public"}
    finally:
        conn.close()


def access_level_for(rel_path, valid_access_levels):
    parts = rel_path.split(os.sep)
    if len(parts) == 1:
        return "public"  # file sits directly in docs_folder's root
    tier = parts[0]
    if tier not in valid_access_levels:
        print(f"  Warning: folder '{tier}' is not a recognized access tier (see ad_role_access_level table). "
              f"Defaulting '{rel_path}' to 'public'.")
        return "public"
    return tier


def read_txt(path):
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def read_pdf(path):
    doc = fitz.open(path)
    text = ""
    for page in doc:
        text += page.get_text() or ""
    return text


def read_docx(path):
    doc = Document(path)
    parts = []
    for p in doc.paragraphs:
        if p.text.strip():
            parts.append(p.text)
    for table in doc.tables:
        for row in table.rows:
            row_text = " | ".join(cell.text.strip() for cell in row.cells)
            if row_text.strip(" |"):
                parts.append(row_text)
    return "\n".join(parts)


def read_excel(path):
    parts = []
    try:
        excel_file = pd.read_excel(path, sheet_name=None)
        for sheet_name, df in excel_file.items():
            parts.append(f"--- Sheet: {sheet_name} ---")
            df = df.dropna(how='all')
            for _, row in df.iterrows():
                row_values = [str(val).strip() for val in row.values if pd.notna(val)]
                if row_values:
                    parts.append(" | ".join(row_values))
    except Exception as e:
        print(f"Error reading Excel file {path}: {e}")
    return "\n".join(parts)


def load_documents(folder, valid_access_levels):
    documents = []
    if not os.path.exists(folder):
        print(f"Warning: Folder '{folder}' does not exist. Creating it now.")
        os.makedirs(folder)
        return documents

    for current_dir, _subdirs, filenames in os.walk(folder):
        for filename in filenames:
            path = os.path.join(current_dir, filename)
            if filename.lower().endswith(".pdf"):
                text = read_pdf(path)
            elif filename.lower().endswith(".docx"):
                text = read_docx(path)
            elif filename.lower().endswith((".txt", ".md")):
                text = read_txt(path)
            elif filename.lower().endswith((".xlsx", ".xls")):
                text = read_excel(path)
            else:
                continue
            source = os.path.relpath(path, folder)
            documents.append({
                "filename": source,
                "text": text,
                "access_level": access_level_for(source, valid_access_levels),
            })
    return documents


def chunk_text(text, chunk_size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    words = text.split()
    chunks = []
    start = 0
    while start < len(words):
        end = start + chunk_size
        chunks.append(" ".join(words[start:end]))
        start += chunk_size - overlap
    return chunks


def get_embedding(text):
    return provider.embed(text)


def main():
    valid_access_levels = fetch_valid_access_levels()
    documents = load_documents(DOCS_FOLDER, valid_access_levels)
    print(f"Loaded {len(documents)} documents from '{DOCS_FOLDER}'")

    conn = psycopg2.connect(os.getenv("DATABASE_URL"))
    register_vector(conn)

    with conn.cursor() as cur:
        cur.execute(sql.SQL("DELETE FROM {table}").format(table=sql.Identifier(TABLE_NAME)))
    conn.commit()
    print("Cleared existing chunks from local PostgreSQL.")

    total_inserted = 0
    for doc in documents:
        word_count = len(doc["text"].split())
        chunks = chunk_text(doc["text"])
        print(f"  {doc['filename']} [{doc['access_level']}]: {word_count} words extracted -> {len(chunks)} chunks")

        for chunk in chunks:
            if not chunk.strip():
                continue
            try:
                embedding = get_embedding(chunk)
                with conn.cursor() as cur:
                    cur.execute(
                        sql.SQL(
                            "INSERT INTO {table} (source, content, embedding, access_level) VALUES (%s, %s, %s, %s)"
                        ).format(table=sql.Identifier(TABLE_NAME)),
                        (doc["filename"], chunk, embedding, doc["access_level"]),
                    )
                conn.commit()
                total_inserted += 1
                time.sleep(1)
            except Exception as e:
                print(f"Error processing a chunk in {doc['filename']}: {e}")
                conn.rollback()
                time.sleep(5)

    conn.close()
    print(f"\nInserted {total_inserted} chunks into local PostgreSQL table '{TABLE_NAME}'.")


if __name__ == "__main__":
    main()