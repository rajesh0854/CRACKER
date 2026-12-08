import json
import uuid
from typing import Dict, Any, List
from server.db.database import db
from server.ai.gemini_client import ai_assistant

class AnalyticsEngine:
    def __init__(self):
        pass

    async def generate_session_report(self, session_code: str) -> Dict[str, Any]:
        """Analyzes all transcriptions, answers, and signals to generate post-interview analytics."""
        clean_code = session_code.strip().upper()
        if not db.conn:
            return {"error": "Database not initialized"}

        # 1. Fetch conversation log
        conv_rows = db.conn.execute(
            "SELECT speaker, transcription, created_at FROM conversation_log WHERE session_code = ? ORDER BY created_at ASC",
            [clean_code]
        ).fetchall()

        # 2. Fetch answers & verdicts sent
        ans_rows = db.conn.execute(
            "SELECT id, sender_role, sender_name, answer_text, answer_type, created_at, verdict FROM answers_sent WHERE session_code = ? ORDER BY created_at ASC",
            [clean_code]
        ).fetchall()

        # 3. Fetch signals
        sig_rows = db.conn.execute(
            "SELECT signal_type, message, created_at FROM signals_sent WHERE session_code = ? ORDER BY created_at ASC",
            [clean_code]
        ).fetchall()

        total_questions = len([r for r in conv_rows if "interviewer" in r[0].lower()])
        delivered_rows = [r for r in ans_rows if (r[4] or "text") != "verdict"]
        total_answers = len(delivered_rows)
        total_signals = len(sig_rows)

        right_answers_count = sum(1 for r in ans_rows if r[6] == "correct")
        wrong_answers_count = sum(1 for r in ans_rows if r[6] == "wrong")
        unrated_answers_count = sum(1 for r in delivered_rows if r[6] is None)
        total_rated = right_answers_count + wrong_answers_count
        accuracy_percentage = round((right_answers_count / total_rated) * 100, 1) if total_rated > 0 else None

        # Keyword-based quick sentiment scan
        positive_keywords = ["great", "good", "perfect", "exactly", "nice", "awesome", "correct", "makes sense", "well done"]
        negative_keywords = ["wrong", "incorrect", "slow", "fail", "issue", "bug", "are you sure", "not optimal", "doubt"]

        sentiment_stats = {"positive": 0, "neutral": 0, "critical": 0}
        for _, text, _ in conv_rows:
            lower = text.lower()
            if any(k in lower for k in positive_keywords):
                sentiment_stats["positive"] += 1
            elif any(k in lower for k in negative_keywords):
                sentiment_stats["critical"] += 1
            else:
                sentiment_stats["neutral"] += 1

        # AI-powered high-level summary if Gemini is configured
        ai_summary = "Session completed successfully."
        if ai_assistant.is_configured() and (conv_rows or ans_rows):
            transcript_sample = "\n".join([f"{r[0]}: {r[1]}" for r in conv_rows[:20]])
            answers_sample = "\n".join([
                f"[{(r[6] or 'unrated').upper()}] {r[2]}: {r[3][:240]}"
                for r in ans_rows[:20]
            ])
            prompt = f"""
You are a senior hiring bar raiser evaluating an interview session.
Answer Accuracy Summary: Right={right_answers_count}, Wrong={wrong_answers_count}, Unrated={unrated_answers_count}.

Conversation Sample:
{transcript_sample if transcript_sample else "No audio transcription available"}

Candidate Answers & Verdicts Sample:
{answers_sample if answers_sample else "No answers recorded"}

Provide a structured post-interview executive report:
1. Candidate Strengths
2. Areas of Improvement / Wrong or Weak Answers
3. Overall Assessment (Strong Hire / Hire / Leaning Hire / No Hire)
Keep it concise and actionable.
"""
            try:
                ai_summary = await ai_assistant.generate_executive_report(prompt)
            except Exception as e:
                ai_summary = f"Summary generation: {e}"

        report = {
            "session_code": clean_code,
            "total_questions_detected": total_questions,
            "total_answers_transmitted": total_answers,
            "total_signals_fired": total_signals,
            "right_answers_count": right_answers_count,
            "wrong_answers_count": wrong_answers_count,
            "unrated_answers_count": unrated_answers_count,
            "accuracy_percentage": accuracy_percentage,
            "sentiment_stats": sentiment_stats,
            "signals_breakdown": [r[0] for r in sig_rows],
            "ai_executive_summary": ai_summary,
            "answers_log": [
                {
                    "id": r[0],
                    "sender": r[2],
                    "text": r[3],
                    "type": r[4],
                    "timestamp": str(r[5]),
                    "verdict": r[6],
                }
                for r in ans_rows
            ]
        }

        # Save to DB
        report_id = str(uuid.uuid4())
        try:
            db.conn.execute("""
                CREATE TABLE IF NOT EXISTS interview_analytics (
                    id VARCHAR PRIMARY KEY,
                    session_code VARCHAR NOT NULL,
                    report JSON,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            db.conn.execute(
                "INSERT INTO interview_analytics (id, session_code, report) VALUES (?, ?, ?)",
                [report_id, clean_code, json.dumps(report)]
            )
        except Exception as e:
            print(f"[Analytics Save Error] {e}")

        return report

analytics_engine = AnalyticsEngine()
