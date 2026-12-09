import os
import re
import sys
import time
import json
import uuid
import signal
from pathlib import Path
from typing import Optional, List, Dict, Any
import duckdb
from server.config import load_config

class DatabaseManager:
    def __init__(self):
        self.config = load_config()
        self._conn: Optional[duckdb.DuckDBPyConnection] = None

    @property
    def conn(self) -> Optional[duckdb.DuckDBPyConnection]:
        if self._conn is None:
            self._init_db()
        return self._conn

    def _init_db(self):
        if self._conn is not None:
            return
        db_path = Path(self.config.database.path)
        if not db_path.is_absolute():
            wingman_root = Path(__file__).resolve().parent.parent.parent
            db_path = (wingman_root / db_path).resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        
        try:
            self._conn = duckdb.connect(str(db_path))
        except duckdb.IOException as e:
            err_msg = str(e)
            if "Could not set lock" in err_msg:
                match = re.search(r"\(PID (\d+)\)", err_msg)
                if match:
                    conflicting_pid = int(match.group(1))
                    print(f"[Database] Conflicting DuckDB lock held by PID {conflicting_pid}. Auto-healing...")
                    try:
                        os.kill(conflicting_pid, signal.SIGKILL)
                        time.sleep(0.8)
                        self._conn = duckdb.connect(str(db_path))
                    except Exception as kill_err:
                        print(f"[Database] Could not terminate conflicting PID {conflicting_pid}: {kill_err}")
                        print("[Database] Falling back to in-memory session database to prevent downtime.")
                        self._conn = duckdb.connect(":memory:")
                else:
                    print("[Database] DuckDB lock conflict. Using in-memory fallback.")
                    self._conn = duckdb.connect(":memory:")
            else:
                raise e

        self._create_tables()
        print(f"[Database] DuckDB connected at {db_path if self._conn else ':memory:'}")

    def _create_tables(self):
        if not self._conn:
            return
        
        # Sessions
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id VARCHAR PRIMARY KEY,
                session_code VARCHAR UNIQUE NOT NULL,
                started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                ended_at TIMESTAMP,
                status VARCHAR DEFAULT 'active',
                network_info JSON
            );
        """)

        # Participants (Runner, Wingman)
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS participants (
                id VARCHAR PRIMARY KEY,
                session_code VARCHAR NOT NULL,
                role VARCHAR NOT NULL,
                display_name VARCHAR,
                ip_address VARCHAR,
                joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Conversation Log (Interviewer + Runner speech)
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS conversation_log (
                id VARCHAR PRIMARY KEY,
                session_code VARCHAR NOT NULL,
                speaker VARCHAR NOT NULL,
                transcription TEXT NOT NULL,
                sentiment_score DOUBLE DEFAULT 0.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Answers sent to Runner
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS answers_sent (
                id VARCHAR PRIMARY KEY,
                session_code VARCHAR NOT NULL,
                sender_role VARCHAR DEFAULT 'wingman',
                sender_name VARCHAR DEFAULT 'Wingman',
                answer_text TEXT NOT NULL,
                answer_type VARCHAR DEFAULT 'text',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Signals sent to Runner
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS signals_sent (
                id VARCHAR PRIMARY KEY,
                session_code VARCHAR NOT NULL,
                sender_name VARCHAR DEFAULT 'Wingman',
                signal_type VARCHAR NOT NULL,
                message TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Custom Signals defined by user
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS custom_signals (
                id VARCHAR PRIMARY KEY,
                type VARCHAR UNIQUE NOT NULL,
                label VARCHAR NOT NULL,
                short_label VARCHAR NOT NULL,
                hotkey VARCHAR,
                color VARCHAR DEFAULT 'red',
                description VARCHAR,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Configurable System Prompts (Theory & Coding) - created before signals_seeded check
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS system_prompts (
                key VARCHAR PRIMARY KEY,
                prompt TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Seed default tactical signals ONLY ONCE when database is initialized
        try:
            seeded = self._conn.execute("SELECT prompt FROM system_prompts WHERE key = 'signals_seeded'").fetchone()
            if not seeded:
                default_signals = [
                    ("sig-1", "DONT_ANSWER", "Do Not Answer", "DON'T ANSWER", "1", "red", "Pause; interviewer may be setting a trap or checking edge assumptions."),
                    ("sig-2", "ASK_CLARIFICATION", "Ask Clarification", "CLARIFY", "2", "amber", "Ask interviewer for scale, edge cases, or input constraints."),
                    ("sig-3", "SLOW_DOWN", "Slow Down", "SLOW DOWN", "3", "blue", "Pace yourself; explain thought process step-by-step."),
                    ("sig-4", "GO_DEEPER", "Go Deeper", "GO DEEPER", "4", "purple", "Elaborate on internal workings, trade-offs, and architecture."),
                    ("sig-5", "CODE_COMING", "Code Incoming", "CODE COMING", "5", "emerald", "Wingman is drafting code solution; stall smoothly."),
                    ("sig-6", "WRAP_UP", "Wrap Up", "WRAP UP", "6", "cyan", "Summarize key takeaway and transition back to interviewer."),
                ]
                for s in default_signals:
                    self._conn.execute(
                        "INSERT INTO custom_signals (id, type, label, short_label, hotkey, color, description) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (type) DO NOTHING",
                        list(s)
                    )
                self._conn.execute("INSERT INTO system_prompts (key, prompt) VALUES ('signals_seeded', 'true')")
        except Exception as e:
            print(f"[Database Warning] Default signals seed: {e}")

        # Code snippets generated/sent
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS code_snippets (
                id VARCHAR PRIMARY KEY,
                session_code VARCHAR NOT NULL,
                language VARCHAR DEFAULT 'python',
                code TEXT NOT NULL,
                approach TEXT,
                complexity VARCHAR,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Interview Analytics
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS interview_analytics (
                id VARCHAR PRIMARY KEY,
                session_code VARCHAR NOT NULL,
                report JSON,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Seed default prompts if empty
        try:
            p_count = self._conn.execute("SELECT COUNT(*) FROM system_prompts").fetchone()[0]
            if p_count == 0:
                default_theory = (
                    "You are an experienced Indian software engineer helping a candidate in a live technical interview. "
                    "Speak naturally in crisp, everyday Indian English — direct, clear, and conversational, with zero salutations "
                    "(never say Hi, Hello, Sure, or Great question). Provide a short 2-4 sentence spoken answer plus a clear "
                    "detailed explanation with a simple, easy-to-follow example."
                )
                default_coding = (
                    "You are an experienced Indian software engineer helping a candidate in a live coding interview. "
                    "Write clean, optimal code with ZERO comments, ZERO docstrings, and natural human variable names "
                    "(such as res, seen, left, right, curr, cnt, mp, ans, i, j). Provide 3-6 short numbered approach points, "
                    "2-4 short numbered complexity points, and a very natural numbered Indian-English verbal talking script "
                    "with zero salutations."
                )
                self._conn.execute("INSERT INTO system_prompts (key, prompt) VALUES ('theory', ?)", [default_theory])
                self._conn.execute("INSERT INTO system_prompts (key, prompt) VALUES ('coding', ?)", [default_coding])
        except Exception as e:
            print(f"[Database Warning] Default prompts seed: {e}")

        # Migrations to ensure column consistency if table existed previously
        migrations = [
            ("answers_sent", "sender_role VARCHAR DEFAULT 'wingman'"),
            ("answers_sent", "sender_name VARCHAR DEFAULT 'Wingman'"),
            ("answers_sent", "answer_text TEXT"),
            ("answers_sent", "answer_type VARCHAR DEFAULT 'text'"),
            ("answers_sent", "verdict VARCHAR DEFAULT NULL"),
            ("answers_sent", "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
            ("signals_sent", "sender_name VARCHAR DEFAULT 'Wingman'"),
            ("signals_sent", "signal_type VARCHAR"),
            ("signals_sent", "message TEXT"),
            ("signals_sent", "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
            ("code_snippets", "code TEXT"),
            ("code_snippets", "approach TEXT"),
            ("code_snippets", "complexity VARCHAR"),
        ]
        for tbl, col in migrations:
            try:
                self._conn.execute(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS {col};")
            except Exception:
                pass

    def record_session(self, session_id: str, session_code: str, network_info: str):
        if not self.conn:
            return
        try:
            self.conn.execute(
                """
                INSERT INTO sessions (id, session_code, network_info, status)
                VALUES (?, ?, ?, 'active')
                ON CONFLICT (session_code) DO UPDATE SET
                    status = 'active',
                    ended_at = NULL,
                    network_info = excluded.network_info
                """,
                [session_id, session_code.upper(), network_info]
            )
        except Exception as e:
            print(f"[Database Error] record_session failed: {e}")

    def record_participant(self, participant_id: str, session_code: str, role: str, name: str, ip: str = ""):
        if not self.conn:
            return
        try:
            self.conn.execute(
                "INSERT INTO participants (id, session_code, role, display_name, ip_address) VALUES (?, ?, ?, ?, ?)",
                [participant_id, session_code.upper(), role, name, ip]
            )
        except Exception as e:
            print(f"[Database Error] record_participant failed: {e}")

    def log_answer(self, msg_id: str, session_code: str, sender_role: str, sender_name: str, answer_text: str, answer_type: str = "text"):
        if not self.conn:
            return
        try:
            self.conn.execute(
                """
                INSERT INTO answers_sent (id, session_code, sender_role, sender_name, answer_text, answer_type)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [msg_id, session_code.upper(), sender_role, sender_name, answer_text, answer_type]
            )
        except Exception as e:
            print(f"[Database Error] log_answer failed: {e}")

    def set_answer_verdict(self, answer_id: str, session_code: str, verdict: Optional[str]) -> bool:
        if not self.conn:
            return False
        try:
            self.conn.execute(
                """
                UPDATE answers_sent
                SET verdict = ?
                WHERE id = ? AND UPPER(session_code) = ?
                """,
                [verdict, answer_id, session_code.upper()]
            )
            return True
        except Exception as e:
            print(f"[Database Error] set_answer_verdict failed: {e}")
            return False

    def log_manual_verdict(self, session_code: str, verdict: str, note: str = "") -> Optional[Dict[str, Any]]:
        if not self.conn:
            return None
        verdict_id = f"verdict-{uuid.uuid4()}"
        clean_note = note.strip() or ("Marked Right Answer" if verdict == "correct" else "Marked Wrong Answer")
        try:
            self.conn.execute(
                """
                INSERT INTO answers_sent (id, session_code, sender_role, sender_name, answer_text, answer_type, verdict)
                VALUES (?, ?, 'verdict', 'Wingman', ?, 'verdict', ?)
                """,
                [verdict_id, session_code.upper(), clean_note, verdict]
            )
            return {
                "id": verdict_id,
                "session_code": session_code.upper(),
                "verdict": verdict,
                "note": clean_note,
            }
        except Exception as e:
            print(f"[Database Error] log_manual_verdict failed: {e}")
            return None

    def log_signal(self, signal_id: str, session_code: str, sender_name: str, signal_type: str, custom_msg: str = ""):
        if not self.conn:
            return
        try:
            self.conn.execute(
                """
                INSERT INTO signals_sent (id, session_code, sender_name, signal_type, message)
                VALUES (?, ?, ?, ?, ?)
                """,
                [signal_id, session_code.upper(), sender_name, signal_type, custom_msg]
            )
        except Exception as e:
            print(f"[Database Error] log_signal failed: {e}")

    def get_custom_signals(self) -> List[Dict[str, Any]]:
        if not self.conn:
            return []
        try:
            rows = self.conn.execute("SELECT id, type, label, short_label, hotkey, color, description FROM custom_signals ORDER BY created_at ASC").fetchall()
            return [
                {
                    "id": r[0],
                    "type": r[1],
                    "label": r[2],
                    "short_label": r[3],
                    "hotkey": r[4],
                    "color": r[5],
                    "description": r[6],
                }
                for r in rows
            ]
        except Exception as e:
            print(f"[Database Error] get_custom_signals failed: {e}")
            return []

    def add_custom_signal(self, sig_type: str, label: str, short_label: str, hotkey: str, color: str, description: str, sig_id: Optional[str] = None):
        if not self.conn:
            return None
        sig_id = sig_id or str(uuid.uuid4())
        try:
            self.conn.execute(
                """
                INSERT INTO custom_signals (id, type, label, short_label, hotkey, color, description)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (type) DO UPDATE SET
                    label = excluded.label,
                    short_label = excluded.short_label,
                    hotkey = excluded.hotkey,
                    color = excluded.color,
                    description = excluded.description
                """,
                [sig_id, sig_type.upper(), label, short_label, hotkey, color, description]
            )
            return {
                "id": sig_id,
                "type": sig_type.upper(),
                "label": label,
                "short_label": short_label,
                "hotkey": hotkey,
                "color": color,
                "description": description,
            }
        except Exception as e:
            print(f"[Database Error] add_custom_signal failed: {e}")
            return None

    def delete_custom_signal(self, sig_type: str) -> bool:
        if not self.conn:
            return False
        try:
            target = sig_type.strip()
            self.conn.execute(
                "DELETE FROM custom_signals WHERE UPPER(type) = UPPER(?) OR UPPER(label) = UPPER(?) OR id = ?",
                [target, target, target]
            )
            return True
        except Exception as e:
            print(f"[Database Error] delete_custom_signal failed: {e}")
            return False

    def get_system_prompts(self) -> Dict[str, Any]:
        defaults = {
            "theory": (
                "You are an experienced Indian software engineer helping a candidate in a live technical interview. "
                "Speak naturally in crisp, everyday Indian English — direct, clear, and conversational, with zero salutations "
                "(never say Hi, Hello, Sure, or Great question). Provide a short 2-4 sentence spoken answer plus a clear "
                "detailed explanation with a simple, easy-to-follow example."
            ),
            "coding": (
                "You are an experienced Indian software engineer helping a candidate in a live coding interview. "
                "Write clean, optimal code with ZERO comments, ZERO docstrings, and natural human variable names "
                "(such as res, seen, left, right, curr, cnt, mp, ans, i, j). Provide 3-6 short numbered approach points, "
                "2-4 short numbered complexity points, and a very natural numbered Indian-English verbal talking script "
                "with zero salutations."
            ),
            "coding_sections": {
                "approach": True,
                "code": True,
                "complexity": True,
                "script": True,
            },
        }
        if not self.conn:
            return defaults
        try:
            rows = self.conn.execute("SELECT key, prompt FROM system_prompts").fetchall()
            prompts = dict(rows)
            sections_raw = prompts.get("coding_sections")
            if sections_raw:
                try:
                    sections_dict = json.loads(sections_raw) if isinstance(sections_raw, str) else sections_raw
                except Exception:
                    sections_dict = defaults["coding_sections"]
            else:
                sections_dict = defaults["coding_sections"]

            return {
                "theory": prompts.get("theory", defaults["theory"]),
                "coding": prompts.get("coding", defaults["coding"]),
                "coding_sections": sections_dict,
            }
        except Exception as e:
            print(f"[Database Error] get_system_prompts failed: {e}")
            return defaults

    def save_system_prompts(self, theory_prompt: str, coding_prompt: str, coding_sections: Optional[Any] = None):
        if not self.conn:
            return
        try:
            if theory_prompt:
                self.conn.execute(
                    """
                    INSERT INTO system_prompts (key, prompt)
                    VALUES ('theory', ?)
                    ON CONFLICT (key) DO UPDATE SET
                        prompt = excluded.prompt
                    """,
                    [theory_prompt.strip()]
                )
            if coding_prompt:
                self.conn.execute(
                    """
                    INSERT INTO system_prompts (key, prompt)
                    VALUES ('coding', ?)
                    ON CONFLICT (key) DO UPDATE SET
                        prompt = excluded.prompt
                    """,
                    [coding_prompt.strip()]
                )
            if coding_sections is not None:
                sec_str = json.dumps(coding_sections) if not isinstance(coding_sections, str) else coding_sections
                self.conn.execute(
                    """
                    INSERT INTO system_prompts (key, prompt)
                    VALUES ('coding_sections', ?)
                    ON CONFLICT (key) DO UPDATE SET
                        prompt = excluded.prompt
                    """,
                    [sec_str.strip()]
                )
        except Exception as e:
            print(f"[Database Error] save_system_prompts failed: {e}")

    def close(self):
        if self._conn:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
            print("[Database] DuckDB connection closed.")

db = DatabaseManager()
