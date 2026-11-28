import os

import pytest
from fastapi.testclient import TestClient

from gutcheck.app import create_app
from gutcheck.config import load_settings
from gutcheck.store import AnswerRecord, DecisionRecord, FeedbackRecord

URL = os.environ.get("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_POSTGRES_URL is not set")

URGENT = {"urgent": {"type": "noul", "instructions": "Is this urgent?"}}
ME = "a" * 20
OTHER = "b" * 20


@pytest.fixture
def pg():
    from gutcheck.store_pg import PostgresStore

    store = PostgresStore(URL, save_state=False, max_decisions=100)
    yield store
    store.close()


@pytest.fixture
def pg_client(engine):
    def make(**store):
        settings = load_settings(store={"url": URL, "save_state": False, **store})
        return TestClient(create_app(settings, engine=engine))

    with make() as c:
        yield c


@pytest.fixture(autouse=True)
def _truncate():
    from gutcheck.store_pg import PostgresStore

    s = PostgresStore(URL)
    with s._pool.connection() as conn:
        conn.execute("TRUNCATE feedback, answers, decisions, temperatures CASCADE")
    s.close()


def record(trace, session=None, raw=(0.05, 0.95), qid="urgent"):
    return DecisionRecord(
        trace_id=trace,
        endpoint="decide",
        model="m",
        routing_reason=None,
        latency_ms=12.0,
        state="secret text",
        session=session,
        answers=[
            AnswerRecord(
                question_id=qid,
                question={"type": "noul"},
                answer={"type": "noul", "noul": raw[1]},
                answer_probability=max(raw),
                verdict="act",
                calibration_key="k1",
                options=["false", "true"],
                raw=list(raw),
            )
        ],
    )


def test_roundtrip_and_state_is_not_stored(pg):
    pg.record(record("gc_1", ME))
    assert pg.has_decision("gc_1")
    assert pg.answer("gc_1", "urgent")["raw"] == [0.05, 0.95]
    assert pg.decision_session("gc_1") == ME
    assert pg.execute("SELECT state FROM decisions") == [(None,)]


def test_labels_and_temperatures_are_scoped(pg):
    pg.record(record("gc_1", ME))
    pg.record(record("gc_2", OTHER))
    pg.record(record("gc_3"))
    pg.add_feedback([FeedbackRecord(t, "urgent", 1, True) for t in ("gc_1", "gc_2", "gc_3")])
    assert len(pg.labelled(ME)) == 1
    assert len(pg.labelled(OTHER)) == 1
    assert len(pg.labelled()) == 1
    pg.save_temperatures({"k1": (2.0, 5)}, ME)
    pg.save_temperatures({"k1": (3.0, 9)})
    assert pg.temperatures(ME) == {"k1": 2.0}
    assert pg.temperatures() == {"k1": 3.0}
    pg.save_temperatures({"k1": (2.5, 6)}, ME)
    assert pg.temperatures(ME) == {"k1": 2.5}


def test_stats(pg):
    pg.record(record("gc_1", ME))
    pg.add_feedback([FeedbackRecord("gc_1", "urgent", 0, False)])
    pg.flush()
    s = pg.stats("2000-01-01T00:00:00+00:00")
    assert s["per_question"] == [("k1", "act", 1)]
    assert s["labelled"] == [("k1", 1, 0)]
    assert len(s["latencies"]) == 1 and len(s["per_hour"]) == 1


def test_prune_keeps_the_newest(pg):
    for i in range(105):
        pg.record(record(f"gc_{i:03}", ME))
    pg.flush()
    pg.prune()
    assert pg.execute("SELECT COUNT(*) FROM decisions") == [(100,)]
    assert pg.execute("SELECT COUNT(*) FROM answers") == [(100,)]


def decide(c, session=None, **extra):
    body = {"state": "hello", "questions": URGENT, **extra}
    if session:
        body["session"] = session
    r = c.post("/v1/decide", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def label(c, trace, session, correct):
    return c.post(
        "/v1/feedback",
        json={"trace_id": trace, "session": session, "answers": {"urgent": {"correct": correct}}},
    )


def test_session_recalibration_only_changes_that_session(pg_client):
    c = pg_client
    before = decide(c, ME)["answers"]["urgent"]["answer_probability"]
    for correct in (True, True, False, False):
        assert label(c, decide(c, ME)["trace_id"], ME, correct).status_code == 200
    r = c.post("/v1/calibrate", json={"session": ME, "min_samples": 4})
    assert r.status_code == 200, r.text
    fit = r.json()["questions"][0]
    assert fit["temperature"] and fit["n"] == 4

    mine = decide(c, ME)["answers"]["urgent"]
    assert mine["calibration"] == "session"
    assert mine["answer_probability"] != before
    other = decide(c, OTHER)["answers"]["urgent"]
    assert "calibration" not in other
    assert other["answer_probability"] == before
    assert "calibration" not in decide(c)["answers"]["urgent"]


def test_cannot_label_someone_elses_decision(pg_client):
    trace = decide(pg_client, ME)["trace_id"]
    assert label(pg_client, trace, OTHER, True).status_code == 404
    assert (
        pg_client.post(
            "/v1/feedback",
            json={"trace_id": trace, "answers": {"urgent": {"correct": True}}},
        ).status_code
        == 404
    )
    assert label(pg_client, trace, ME, True).status_code == 200


def test_inline_questions_can_be_redacted(engine):
    from gutcheck.store_pg import PostgresStore

    settings = load_settings(
        store={"url": URL, "save_state": False, "redact_inline_questions": True}
    )
    q = {"secret": {"type": "noul", "instructions": "Is Bob a liar?"}}
    with TestClient(create_app(settings, engine=engine)) as c:
        assert c.post("/v1/decide", json={"state": "x", "questions": q}).status_code == 200
    check = PostgresStore(URL)
    rows = check.execute("SELECT question FROM answers")
    check.close()
    assert rows == [('{"type": "noul"}',)]


def test_sessions_need_postgres(make_client):
    with make_client() as c:
        r = c.post("/v1/decide", json={"state": "x", "questions": URGENT, "session": ME})
        assert r.status_code == 409


def test_public_guard_serves_the_loop(engine):
    from space.guard import protect

    settings = load_settings(
        store={"url": URL, "save_state": False, "redact_inline_questions": True}
    )
    with TestClient(protect(create_app(settings, engine=engine), origins=[])) as c:
        trace = decide(c, ME)["trace_id"]
        assert label(c, trace, ME, True).status_code == 200
        assert c.post("/v1/calibrate", json={"session": ME, "min_samples": 2}).status_code == 200
        stats = c.get("/v1/stats?hours=24").json()
    assert stats["decisions"] == 1


def test_unreachable_database_does_not_stop_decisions(engine):
    settings = load_settings(store={"url": "postgresql://u:p@127.0.0.1:1/none?connect_timeout=1"})
    with TestClient(create_app(settings, engine=engine)) as c:
        assert decide(c)["answers"]["urgent"]["verdict"] == "act"
        assert c.get("/v1/stats").status_code == 409
