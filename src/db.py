# src/db.py
from __future__ import annotations

import hashlib
import os
import sqlite3
from contextlib import contextmanager
from typing import Dict, List, Optional

import pandas as pd


class DB:
    """
    Lightweight SQLite helper for Budget Buddy Lite.
    """

    def __init__(self, db_path: str = "data/finance.db"):
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self.db_path = db_path
        self._ensure_conn()

    def _ensure_conn(self) -> None:
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.execute("PRAGMA foreign_keys = ON;")

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass

    @contextmanager
    def cursor(self):
        cur = self.conn.cursor()
        try:
            yield cur
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        finally:
            cur.close()

    def init_schema(self) -> None:
        """
        Create tables if they don't already exist.
        """
        with self.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS transactions (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  date TEXT NOT NULL, -- YYYY-MM-DD
                  description TEXT NOT NULL,
                  merchant TEXT DEFAULT '',
                  amount REAL NOT NULL, -- negative = spend, positive = income
                  account TEXT DEFAULT '',
                  category TEXT DEFAULT 'Uncategorized',
                  hash TEXT UNIQUE, -- for de-dup
                  created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS rules (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  pattern TEXT NOT NULL,
                  category TEXT NOT NULL,
                  is_regex INTEGER NOT NULL DEFAULT 0,
                  priority INTEGER NOT NULL DEFAULT 100,
                  created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS budgets (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  category TEXT NOT NULL,
                  month TEXT NOT NULL, -- YYYY-MM
                  amount REAL NOT NULL,
                  UNIQUE (category, month)
                );
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_txn_month ON transactions(substr(date,1,7));"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_txn_category ON transactions(category);"
            )

    def _row_hash(self, r: pd.Series) -> str:
        desc = str(r.get("description", "")).strip().upper()
        merch = str(r.get("merchant", "")).strip().upper()
        acct = str(r.get("account", "")).strip().upper()
        date = str(r.get("date", "")).strip()
        amount = float(r.get("amount", 0.0))
        raw = f"{date}|{amount:.2f}|{desc}|{merch}|{acct}".encode("utf-8")
        return hashlib.sha1(raw).hexdigest()

    def upsert_transactions(self, df: pd.DataFrame) -> int:
        """
        Insert unique transactions (de-dup via hash).
        Required columns: date, description, amount.
        Optional: merchant, account, category.
        Returns count of newly inserted rows.
        """
        required = {"date", "description", "amount"}
        if not required.issubset(df.columns):
            missing = required - set(df.columns)
            raise ValueError(f"Missing required columns: {missing}")

        df = df.copy()
        for col in ["merchant", "account", "category"]:
            if col not in df.columns:
                df[col] = "" if col != "category" else "Uncategorized"

        df["hash"] = df.apply(self._row_hash, axis=1)

        inserted = 0
        with self.cursor() as cur:
            for _, r in df.iterrows():
                cur.execute(
                    """
                    INSERT OR IGNORE INTO transactions
                    (date, description, merchant, amount, account, category, hash)
                    VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        r["date"],
                        r["description"],
                        r["merchant"],
                        float(r["amount"]),
                        r["account"],
                        r["category"],
                        r["hash"],
                    ),
                )
                if cur.rowcount == 1:
                    inserted += 1
        return inserted
    def fetch_transactions(
        self, month: Optional[str] = None, category: Optional[str] = None
    ) -> pd.DataFrame:
        params: List[str] = []
        where: List[str] = []
        if month:
            where.append("substr(date, 1, 7) = ?")
            params.append(month)
        if category:
            where.append("category = ?")
            params.append(category)
        where_sql = " WHERE " + " AND ".join(where) if where else ""
        sql = f"SELECT * FROM transactions{where_sql} ORDER BY date DESC, id DESC"
        return pd.read_sql_query(sql, self.conn, params=params)

    def update_categories(self, id_to_category: Dict[int, str]) -> int:
        if not id_to_category:
            return 0
        with self.cursor() as cur:
            for tid, cat in id_to_category.items():
                cur.execute(
                    "UPDATE transactions SET category = ? WHERE id = ?;",
                    (str(cat), int(tid)),
                )
        return len(id_to_category)

    def distinct_months(self) -> List[str]:
        sql = "SELECT DISTINCT substr(date,1,7) AS month FROM transactions ORDER BY month DESC"
        return [r[0] for r in self.conn.execute(sql).fetchall()]

    def distinct_categories(self) -> List[str]:
        sql = "SELECT DISTINCT category FROM transactions ORDER BY category"
        return [r[0] for r in self.conn.execute(sql).fetchall() if r[0]]

    # ---------- Rules ----------
    def list_rules(self) -> pd.DataFrame:
        return pd.read_sql_query(
            "SELECT * FROM rules ORDER BY priority ASC, id ASC", self.conn
        )

    def add_rule(
        self, pattern: str, category: str, is_regex: bool = False, priority: int = 100
    ) -> None:
        with self.cursor() as cur:
            cur.execute(
                "INSERT INTO rules(pattern, category, is_regex, priority) VALUES (?, ?, ?, ?)",
                (pattern, category, 1 if is_regex else 0, int(priority)),
            )

    def delete_rule(self, rule_id: int) -> None:
        with self.cursor() as cur:
            cur.execute("DELETE FROM rules WHERE id = ?", (int(rule_id),))

    # ---------- Budgets ----------
    def get_budget_map(self, month: str) -> Dict[str, float]:
        sql = "SELECT category, amount FROM budgets WHERE month = ?"
        return {
            r[0]: float(r[1]) for r in self.conn.execute(sql, (month,)).fetchall()
        }

    def upsert_budget(self, category: str, month: str, amount: float) -> None:
        with self.cursor() as cur:
            cur.execute(
                """
                INSERT INTO budgets(category, month, amount) VALUES (?, ?, ?)
                ON CONFLICT(category, month) DO UPDATE SET amount = excluded.amount
                """,
                (category, month, float(amount)),
            )
            