import threading
import mysql.connector
from mysql.connector import Error, pooling
from typing import List, Dict, Any, Optional, Sequence, Union

Params = Union[Sequence[Any], Dict[str, Any], None]


class DatabaseError(Exception):
    """Custom exception for database operations"""
    pass


class MysqlConnector:
    """Connettore MySQL.

    Retrocompatibile: `query(text)`, `update(text)`, `insert(text)` si comportano come prima
    (stessi valori di ritorno, stessa eccezione DatabaseError).

    Novita':
      - `params` opzionale su query/update/insert/execute: query parametrizzate (%s / %(nome)s),
        da usare SEMPRE al posto della concatenazione di stringhe.
      - ogni chiamata usa una connessione locale: l'istanza e' thread-safe (prima `self._connection`
        veniva sovrascritta dai thread concorrenti).
      - `pool_size` opzionale: con pool_size > 0 le connessioni vengono riusate (utile su Raspberry).
      - `execute()`: scrittura che restituisce il numero di righe toccate.
    """

    def __init__(self, host: str, database: str, username: str, password: str, pool_size: int = 0,
                 pool_timeout: float = 10.0):
        self._host = host
        self._database = database
        self._username = username
        self._password = password
        self._connection = None          # mantenuto per compatibilita' (non piu' usato internamente)
        self._pool = None
        self._slots = None
        self._pool_timeout = pool_timeout
        if pool_size and pool_size > 0:
            self._slots = threading.BoundedSemaphore(pool_size)   # il pool nativo solleva se esaurito: qui si aspetta
            self._pool = pooling.MySQLConnectionPool(
                pool_name=f"hm_{id(self)}", pool_size=pool_size, host=host, database=database,
                user=username, password=password, autocommit=True)  # autocommit: niente snapshot "vecchi" su connessioni riusate

    def _connect(self):
        """Compatibilita': apre una connessione e la espone anche come self._connection."""
        self._connection = self._new_connection()
        return self._connection

    def _new_connection(self):
        if self._pool is not None:
            if not self._slots.acquire(timeout=self._pool_timeout):
                raise DatabaseError("Connection pool exhausted (timeout)")
            try:
                conn = self._pool.get_connection()
            except Exception:
                self._slots.release()
                raise
            conn._hm_pooled = True
            return conn
        return mysql.connector.connect(host=self._host, database=self._database,
                                       user=self._username, password=self._password)

    def query(self, text: str, params: Params = None) -> Optional[List[Dict[str, Any]]]:
        conn = cursor = None
        try:
            conn = self._new_connection()
            if conn.is_connected():
                cursor = conn.cursor()
                cursor.execute(text, params)
                result = cursor.fetchall()
                names = cursor.column_names
                return [{names[col]: row[col] for col in range(len(names))} for row in result]
        except Error as e:
            raise DatabaseError(f"Query failed: {str(e)}") from e
        finally:
            self._close(conn, cursor)

    def update(self, text: str, params: Params = None):
        return self._write(text, params, "Update failed")

    def insert(self, text: str, params: Params = None):
        return self._write(text, params, "Insert failed")

    def execute(self, text: str, params: Params = None) -> int:
        """Come update() ma ritorna il numero di righe toccate."""
        return self._write(text, params, "Execute failed", want_rowcount=True)

    def _write(self, text, params, err, want_rowcount=False):
        conn = cursor = None
        try:
            conn = self._new_connection()
            if conn.is_connected():
                cursor = conn.cursor()
                cursor.execute(text, params)
                conn.commit()
                if want_rowcount:
                    return cursor.rowcount
                # comportamento storico: lista (vuota) invece di sollevare
                return cursor.fetchall() if cursor.with_rows else []
        except Error as e:
            raise DatabaseError(f"{err}: {str(e)}") from e
        finally:
            self._close(conn, cursor)

    def _close(self, conn, cursor):
        try:
            if cursor is not None:
                cursor.close()
        finally:
            try:
                if conn is not None and conn.is_connected():
                    conn.close()          # con il pool riconsegna la connessione al pool
            finally:
                if conn is not None and getattr(conn, "_hm_pooled", False):
                    self._slots.release()
