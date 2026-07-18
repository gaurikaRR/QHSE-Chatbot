import os
import time
import psycopg2
from psycopg2 import sql
from pgvector.psycopg2 import register_vector
from dotenv import load_dotenv
import config
import providers
import auth
from paths import BASE_DIR

load_dotenv(BASE_DIR / ".env")

provider = providers.get_provider()


def get_db_conn():
    conn = psycopg2.connect(os.getenv("DATABASE_URL"))
    register_vector(conn)
    return conn

TOP_K = config.get("top_k")
TABLE_NAME = config.get("table_name")
MAX_RETRIES = config.get("max_retries")
RETRY_BASE_DELAY = config.get("retry_base_delay")
SIMILARITY_THRESHOLD = config.get("similarity_threshold", 0.35)


def call_with_retry(func, *args, **kwargs):
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            return func(*args, **kwargs)
        except provider.retryable_errors:
            if attempt == MAX_RETRIES:
                raise
            wait = RETRY_BASE_DELAY * attempt
            print(f"  (provider is busy, retrying in {wait}s... attempt {attempt}/{MAX_RETRIES})")
            time.sleep(wait)


def embed_question(question):
    return call_with_retry(provider.embed, question)


def get_top_chunks(question_embedding, allowed_access_levels, k=TOP_K):
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                sql.SQL(
                    """
                    SELECT id, source, content,
                           1 - (embedding <=> %s::vector) AS similarity
                    FROM {table}
                    WHERE access_level = ANY(%s)
                    ORDER BY embedding <=> %s::vector
                    LIMIT %s
                    """
                ).format(table=sql.Identifier(TABLE_NAME)),
                (question_embedding, allowed_access_levels, question_embedding, k),
            )
            rows = cur.fetchall()
        return [{"id": r[0], "source": r[1], "content": r[2], "similarity": r[3]} for r in rows]
    finally:
        conn.close()


ROLE_DESCRIPTIONS = {
    "admin":              "System Administrator (access to all documents)",
    "hse_manager":        "HSE Manager (access to public and HSE documents only)",
    "operations_team":    "Operations Team member (access to public and Operations documents only)",
    "procurement_team":   "Procurement Team member (access to public and Procurement documents only)",
    "sales_team":         "Sales Team member (access to public and Sales documents only)",
}


def build_prompt(question, top_chunks, role):
    context = "\n\n".join(
        f"[Source: {c['source']}]\n{c['content']}" for c in top_chunks
    )
    role_desc = ROLE_DESCRIPTIONS.get(role, role)
    return f"""You are a QHSE document assistant. The user is a {role_desc}.

STRICT RULES — you must follow these without exception:
1. Answer ONLY using information explicitly present in the CONTEXT DOCUMENTS below.
2. Do NOT use your general knowledge, training data, or any information outside the provided context.
3. Do NOT reveal names, data, or details about other departments, roles, or employees beyond what the context documents contain.
4. If the answer is not found in the context documents, respond with exactly: "I don't have that information in the documents available to you."
5. Never guess, infer, or extrapolate beyond what is written in the context documents.

CONTEXT DOCUMENTS:
{context}

USER QUESTION: {question}

Answer (based strictly on the context documents above):"""


def ask(question, role):
    allowed_access_levels = auth.allowed_access_levels(role)
    question_embedding = embed_question(question)
    top_chunks = get_top_chunks(question_embedding, allowed_access_levels)

    # Hard exit: if no chunks meet the minimum relevance threshold, refuse without calling LLM
    relevant_chunks = [c for c in top_chunks if c["similarity"] >= SIMILARITY_THRESHOLD]
    if not relevant_chunks:
        return "I don't have that information in the documents available to you.", []

    prompt = build_prompt(question, relevant_chunks, role)
    answer = call_with_retry(provider.chat, prompt)
    used_sources = sorted(set(c["source"] for c in relevant_chunks))
    return answer, used_sources


def main():
    role = input("Role for this session (admin/hse_manager/operations_team/procurement_team/sales_team): ").strip()
    auth.allowed_access_levels(role)  # validate early, raises AuthError if unknown
    print("Connected to local PostgreSQL. Ask a question (type 'quit' to exit).\n")
    while True:
        question = input("You: ").strip()
        if question.lower() in ("quit", "exit"):
            break
        if not question:
            continue

        answer, sources = ask(question, role)
        print(f"\nBot: {answer}")
        print(f"(sources: {', '.join(sources)})\n")


if __name__ == "__main__":
    main()
