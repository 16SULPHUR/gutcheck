import json
import logging
import queue
import threading
import time
from datetime import datetime, timezone
from typing import Any

from gutcheck.store import DecisionRecord, FeedbackRecord, _json

log = logging.getLogger("gutcheck")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    trace_id       TEXT PRIMARY KEY,
    created_at     TIMESTAMPTZ NOT NULL,
    endpoint       TEXT NOT NULL,
    model          TEXT,
    routing_reason TEXT,
    latency_ms     DOUBLE PRECISION NOT NULL,
    state          TEXT,
    session        TEXT
);
CREATE INDEX IF NOT EXISTS decisions_created ON decisions (created_at);
CREATE INDEX IF NOT EXISTS decisions_session ON decisions (session);
CREATE TABLE IF NOT EXISTS answers (
    trace_id           TEXT NOT NULL REFERENCES decisions (trace_id) ON DELETE CASCADE,
    question_id        TEXT NOT NULL,
    type               TEXT NOT NULL,
    question           TEXT NOT NULL,
    answer             TEXT NOT NULL,
    answer_probability DOUBLE PRECISION NOT NULL,
    verdict            TEXT,
    calibration_key    TEXT,
    options            TEXT,
    raw                TEXT,
    temperature        DOUBLE PRECISION,
    PRIMARY KEY (trace_id, question_id)
);
CREATE INDEX IF NOT EXISTS answers_key ON answers (calibration_key);
CREATE TABLE IF NOT EXISTS feedback (
    id          BIGSERIAL PRIMARY KEY,
    trace_id    TEXT NOT NULL REFERENCES decisions (trace_id) ON DELETE CASCADE,
    question_id TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL,
    label       INTEGER,
    correct     BOOLEAN NOT NULL,
    source      TEXT,
    note        TEXT
);
CREATE INDEX IF NOT EXISTS feedback_answer ON feedback (trace_id, question_id);
CREATE TABLE IF NOT EXISTS temperatures (
    scope           TEXT NOT NULL DEFAULT '',
    calibration_key TEXT NOT NULL,
    temperature     DOUBLE PRECISION NOT NULL,
    n               INTEGER NOT NULL,
    fitted_at       TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (scope, calibration_key)
);
"""

_PRUNE_EVERY = 200
_SESSION_TEMPERATURE_DAYS = 30
_SETTLE_TIMEOUT = 10.0


class PostgresStore:
    """Decision log on Postgres (for example Neon), shared by every server process.

    Decisions are written by a background thread so a slow or waking database never delays
    an answer. Reads wait for a decision that is still queued.
    """

    supports_sessions = True

    def __init__(self, url: str, save_state: bool = True, max_decisions: int = 50_000):
        from psycopg_pool import ConnectionPool

        self._save_state = save_state
        self._max_decisions = max_decisions
        self._pool = ConnectionPool(
            url,
            min_size=0,
            max_size=4,
            max_idle=60,
            check=ConnectionPool.check_connection,
            open=True,
            timeout=15,
        )
        with self._pool.connection() as conn:
            conn.execute(_SCHEMA)
        self._queue: queue.Queue[DecisionRecord | None] = queue.Queue(maxsize=1000)
        self._pending: set[str] = set()
        self._settled = threading.Condition()
        self._written = 0
        self._writer = threading.Thread(target=self._drain, name="gutcheck-store", daemon=True)
        self._writer.start()

    def record(self, rec: DecisionRecord) -> None:
        with self._settled:
            self._pending.add(rec.trace_id)
        try:
            self._queue.put_nowait(rec)
        except queue.Full:
            self._done(rec.trace_id)
            log.warning("decision log queue is full, dropping %s", rec.trace_id)

    def _drain(self) -> None:
        while True:
            rec = self._queue.get()
            if rec is None:
                return
            try:
                for attempt in range(4):
                    try:
                        self._write(rec)
                        break
                    except Exception:
                        if attempt == 3:
                            log.exception("could not log decision %s", rec.trace_id)
                        else:
                            time.sleep(1 + attempt)
            finally:
                self._done(rec.trace_id)

    def _done(self, trace_id: str) -> None:
        with self._settled:
            self._pending.discard(trace_id)
            self._settled.notify_all()

    def _settle(self, trace_id: str) -> None:
        deadline = time.monotonic() + _SETTLE_TIMEOUT
        with self._settled:
            while trace_id in self._pending and time.monotonic() < deadline:
                self._settled.wait(0.2)

    def _write(self, rec: DecisionRecord) -> None:
        now = datetime.now(timezone.utc)
        state = _json(rec.state) if self._save_state else None
        rows = [
            (
                rec.trace_id,
                a.question_id,
                a.answer["type"],
                _json(a.question),
                _json(a.answer[a.answer["type"]]),
                a.answer_probability,
                a.verdict,
                a.calibration_key,
                _json(a.options) if a.options is not None else None,
                _json(a.raw) if a.raw is not None else None,
                a.temperature,
            )
            for a in rec.answers
        ]
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO decisions (trace_id, created_at, endpoint, model, routing_reason,"
                " latency_ms, state, session) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    rec.trace_id,
                    now,
                    rec.endpoint,
                    rec.model,
                    rec.routing_reason,
                    rec.latency_ms,
                    state,
                    rec.session,
                ),
            )
            cur.executemany(
                "INSERT INTO answers (trace_id, question_id, type, question, answer,"
                " answer_probability, verdict, calibration_key, options, raw, temperature)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                rows,
            )
        self._written += 1
        if self._written % _PRUNE_EVERY == 0:
            try:
                self.prune()
            except Exception:
                log.exception("could not prune the decision log")

    def prune(self) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "DELETE FROM decisions WHERE trace_id IN (SELECT trace_id FROM decisions"
                " ORDER BY created_at DESC OFFSET %s)",
                (self._max_decisions,),
            )
            conn.execute(
                "DELETE FROM temperatures WHERE scope <> '' AND fitted_at < now() - %s * interval"
                " '1 day'",
                (_SESSION_TEMPERATURE_DAYS,),
            )

    def flush(self) -> None:
        """Block until every queued decision is written."""
        with self._settled:
            while self._pending:
                self._settled.wait(0.2)

    def answer(self, trace_id: str, question_id: str) -> dict[str, Any] | None:
        self._settle(trace_id)
        rows = self.execute(
            "SELECT type, options, raw, calibration_key FROM answers"
            " WHERE trace_id = %s AND question_id = %s",
            (trace_id, question_id),
        )
        if not rows:
            return None
        kind, options, raw, key = rows[0]
        return {
            "type": kind,
            "options": json.loads(options) if options else None,
            "raw": json.loads(raw) if raw else None,
            "calibration_key": key,
        }

    def has_decision(self, trace_id: str) -> bool:
        self._settle(trace_id)
        return bool(self.execute("SELECT 1 FROM decisions WHERE trace_id = %s", (trace_id,)))

    def decision_session(self, trace_id: str) -> str | None:
        self._settle(trace_id)
        rows = self.execute("SELECT session FROM decisions WHERE trace_id = %s", (trace_id,))
        return rows[0][0] if rows else None

    def add_feedback(self, records: list[FeedbackRecord]) -> None:
        for trace_id in {r.trace_id for r in records}:
            self._settle(trace_id)
        now = datetime.now(timezone.utc)
        rows = [
            (r.trace_id, r.question_id, now, r.label, r.correct, r.source, r.note) for r in records
        ]
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO feedback (trace_id, question_id, created_at, label, correct,"
                " source, note) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                rows,
            )

    def labelled(self, session: str | None = None) -> list[tuple[str, list[float], int]]:
        """Like the SQLite store's, limited to one session's decisions, or to none for None."""
        rows = self.execute(
            "SELECT a.calibration_key, a.raw, f.label FROM answers a"
            " JOIN decisions d USING (trace_id)"
            " JOIN feedback f ON f.id = (SELECT MAX(id) FROM feedback"
            "   WHERE trace_id = a.trace_id AND question_id = a.question_id)"
            " WHERE a.calibration_key IS NOT NULL AND a.raw IS NOT NULL"
            " AND f.label IS NOT NULL AND d.session IS NOT DISTINCT FROM %s::text",
            (session,),
        )
        return [(key, json.loads(raw), label) for key, raw, label in rows]

    def questions(self) -> dict[str, dict[str, Any]]:
        rows = self.execute(
            "SELECT DISTINCT ON (a.calibration_key) a.calibration_key, a.question_id, a.question"
            " FROM answers a JOIN decisions d USING (trace_id)"
            " WHERE a.calibration_key IS NOT NULL"
            " ORDER BY a.calibration_key, d.created_at DESC"
        )
        return {key: {"question_id": qid, **json.loads(q)} for key, qid, q in rows}

    def stats(self, since: str) -> dict[str, Any]:
        per_hour = self.execute(
            "SELECT to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24'), COUNT(*)"
            " FROM decisions WHERE created_at >= %s::timestamptz GROUP BY 1 ORDER BY 1",
            (since,),
        )
        latencies = [
            float(r[0])
            for r in self.execute(
                "SELECT latency_ms FROM decisions WHERE created_at >= %s::timestamptz"
                " ORDER BY latency_ms",
                (since,),
            )
        ]
        per_question = self.execute(
            "SELECT a.calibration_key, a.verdict, COUNT(*) FROM answers a"
            " JOIN decisions d USING (trace_id)"
            " WHERE d.created_at >= %s::timestamptz AND a.calibration_key IS NOT NULL"
            " GROUP BY 1, 2",
            (since,),
        )
        labelled = self.execute(
            "SELECT a.calibration_key, COUNT(*), SUM(f.correct::int) FROM answers a"
            " JOIN decisions d USING (trace_id)"
            " JOIN feedback f ON f.id = (SELECT MAX(id) FROM feedback"
            "   WHERE trace_id = a.trace_id AND question_id = a.question_id)"
            " WHERE d.created_at >= %s::timestamptz GROUP BY 1",
            (since,),
        )
        return {
            "per_hour": [(h, int(n)) for h, n in per_hour],
            "latencies": latencies,
            "per_question": [(k, v, int(n)) for k, v, n in per_question],
            "labelled": [(k, int(n), int(c)) for k, n, c in labelled],
        }

    def temperatures(self, session: str | None = None) -> dict[str, float]:
        rows = self.execute(
            "SELECT calibration_key, temperature FROM temperatures WHERE scope = %s",
            (session or "",),
        )
        return {key: float(t) for key, t in rows}

    def save_temperatures(
        self, fitted: dict[str, tuple[float, int]], session: str | None = None
    ) -> None:
        now = datetime.now(timezone.utc)
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO temperatures (scope, calibration_key, temperature, n, fitted_at)"
                " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (scope, calibration_key)"
                " DO UPDATE SET temperature = EXCLUDED.temperature, n = EXCLUDED.n,"
                " fitted_at = EXCLUDED.fitted_at",
                [(session or "", key, t, n, now) for key, (t, n) in fitted.items()],
            )

    def execute(self, sql: str, params: tuple = ()) -> list[tuple]:
        with self._pool.connection() as conn:
            return conn.execute(sql, params).fetchall()

    def close(self) -> None:
        self._queue.put(None)
        self._writer.join(timeout=15)
        self._pool.close()
