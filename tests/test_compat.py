"""Richiede un MySQL/MariaDB raggiungibile (variabili HM_TEST_DB_*), altrimenti i test vengono saltati."""
import os, threading
import pytest
from HM_db_connector import MysqlConnector, DatabaseError

CFG = (os.getenv("HM_TEST_DB_HOST", "127.0.0.1"), os.getenv("HM_TEST_DB_NAME", "hm"),
       os.getenv("HM_TEST_DB_USER", "hm"), os.getenv("HM_TEST_DB_PASS", "hm"))


@pytest.fixture(params=[0, 3], ids=["senza_pool", "con_pool"])
def db(request):
    d = MysqlConnector(*CFG, pool_size=request.param)
    try:
        d.update("DROP TABLE IF EXISTS t_compat")
    except DatabaseError:
        pytest.skip("database non raggiungibile")
    d.update("CREATE TABLE t_compat (id INT, v VARCHAR(50))")
    yield d
    d.update("DROP TABLE IF EXISTS t_compat")


def test_ritorni_storici(db):
    assert db.update("INSERT INTO t_compat VALUES (1,'a')") == []
    assert db.insert("INSERT INTO t_compat VALUES (2,'b')") == []
    assert db.query("SELECT * FROM t_compat ORDER BY id") == [{"id": 1, "v": "a"}, {"id": 2, "v": "b"}]
    assert db.query("SELECT * FROM t_compat WHERE id=99") == []


def test_params_e_injection(db):
    db.insert("INSERT INTO t_compat VALUES (%s,%s)", (1, "x' OR '1'='1"))
    assert db.query("SELECT v FROM t_compat WHERE id=%(i)s", {"i": 1}) == [{"v": "x' OR '1'='1"}]
    assert db.query("SELECT * FROM t_compat WHERE v=%s", ("zzz' OR '1'='1",)) == []


def test_execute_rowcount(db):
    db.insert("INSERT INTO t_compat VALUES (1,'a'),(2,'a')")
    assert db.execute("UPDATE t_compat SET v=%s WHERE v=%s", ("b", "a")) == 2


def test_errore_incapsulato(db):
    with pytest.raises(DatabaseError):
        db.query("SELECT * FROM tabella_inesistente")


def test_thread_safe(db):
    errs = []
    def w(n):
        try:
            for i in range(15):
                db.insert("INSERT INTO t_compat VALUES (%s,%s)", (n, str(i)))
                assert db.query("SELECT COUNT(*) AS c FROM t_compat WHERE id=%s", (n,))[0]["c"] >= 1
        except Exception as e:
            errs.append(e)
    ts = [threading.Thread(target=w, args=(n,)) for n in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errs
    assert db.query("SELECT COUNT(*) AS c FROM t_compat")[0]["c"] == 90
