"""PostgreSQL storage for passages, scope-aware retrieval and analysis history."""

import os
import re
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner text NOT NULL,
    url text NOT NULL,
    title text NOT NULL,
    indexed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner, url)
);
CREATE TABLE IF NOT EXISTS passages (
    document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    position integer NOT NULL,
    section text NOT NULL,
    fragment text NOT NULL,
    body text NOT NULL,
    terms tsvector GENERATED ALWAYS AS
        (setweight(to_tsvector('english', section), 'A') ||
         setweight(to_tsvector('english', body), 'B')) STORED,
    PRIMARY KEY (document_id, position)
);
CREATE INDEX IF NOT EXISTS passages_terms_idx ON passages USING gin (terms);
CREATE TABLE IF NOT EXISTS analysis_runs (
    id uuid PRIMARY KEY,
    owner text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    payload jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_owner_time_idx ON analysis_runs (owner, created_at DESC, id);
"""

ALIASES = {
    "수익성": "profitability",
    "마진": "margin gross margin",
    "영업이익": "operating income",
    "순이익": "net income",
    "매출": "revenue",
    "유동성": "liquidity",
    "현금흐름": "cash flow",
    "현금": "cash",
    "금리": "interest rate",
    "인플레이션": "inflation",
    "전기차": "electric vehicles",
    "위험": "risk",
    "정책": "monetary policy",
}
QUESTION_WORDS = {
    "tesla", "tsla", "recent", "latest", "summarize", "summary", "filing", "based",
    "paragraph", "short", "explain", "explanation", "report", "what", "about",
}


def search_terms(question):
    expanded = question.casefold()
    for word, equivalent in ALIASES.items():
        if word in question:
            expanded += " " + equivalent
    words = dict.fromkeys(word for word in re.findall(r"[a-z0-9]+|[가-힣]+", expanded)
                         if word not in QUESTION_WORDS)
    return " | ".join(list(words)[:50])


@contextmanager
def connect():
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=3, row_factory=dict_row,
                         options="-c statement_timeout=5000") as connection:
        yield connection


def initialize():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(82951041)")
        db.execute(SCHEMA)


def save_document(owner, title, url, passages):
    with connect() as db:
        document = db.execute("""
            INSERT INTO documents (owner, title, url) VALUES (%s, %s, %s)
            ON CONFLICT (owner, url) DO UPDATE SET title = EXCLUDED.title, indexed_at = now()
            RETURNING id
        """, (owner, title, url)).fetchone()
        db.execute("DELETE FROM passages WHERE document_id = %s", (document["id"],))
        with db.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO passages (document_id, position, section, fragment, body)
                VALUES (%s, %s, %s, %s, %s)
            """, [(document["id"], index, *passage) for index, passage in enumerate(passages)])


def search(owner, question, limit=5):
    terms = search_terms(question)
    if not terms:
        return []
    with connect() as db:
        return db.execute("""
            WITH query AS (SELECT to_tsquery('english', %s) AS terms)
            SELECT d.title, d.url, p.position + 1 AS passage, p.section, p.fragment, p.body
            FROM passages p JOIN documents d ON p.document_id = d.id
            CROSS JOIN query
            WHERE (d.owner = 'public' OR d.owner = %s) AND p.terms @@ query.terms
            ORDER BY ts_rank_cd(p.terms, query.terms) DESC, d.indexed_at DESC, d.id, p.position
            LIMIT %s
        """, (terms, owner, limit)).fetchall()


def save_run(owner, run_id, result):
    from psycopg.types.json import Jsonb

    with connect() as db:
        db.execute("INSERT INTO analysis_runs (id, owner, payload) VALUES (%s, %s, %s)",
                   (run_id, owner, Jsonb(result)))


def get_run(owner, run_id):
    with connect() as db:
        return db.execute("SELECT payload FROM analysis_runs WHERE owner = %s AND id = %s",
                          (owner, run_id)).fetchone()


def list_runs(owner):
    with connect() as db:
        return db.execute("""
            SELECT id, created_at, payload ->> 'status' AS status,
                   payload ->> 'engine' AS engine
            FROM analysis_runs WHERE owner = %s
            ORDER BY created_at DESC, id DESC LIMIT 20
        """, (owner,)).fetchall()
