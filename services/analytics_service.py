"""Learning analytics and weak-topic detection service."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from config import PASS_SCORE_PERCENTAGE
from database.db import DatabaseManager


class AnalyticsService:
    """Computes quiz metrics, history, subject breakdown, and weak-topic insights."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def get_dashboard_summary(self) -> dict[str, Any]:
        """Compute high-level student learning KPIs for the dashboard and analytics page."""
        docs = self.db.list_documents()
        results = self.db.list_quiz_results()

        total_docs = len(docs)
        total_quizzes = len(results)

        if total_quizzes == 0:
            return {
                "total_documents": total_docs,
                "total_quizzes": 0,
                "average_score": 0.0,
                "highest_score": 0.0,
                "overall_accuracy": 0.0,
                "learning_progress": min(100, total_docs * 10),
                "recent_documents": docs[:5],
                "recent_quizzes": [],
            }

        scores = [float(r["score_percentage"]) for r in results]
        total_q = sum(int(r["total_questions"]) for r in results)
        total_correct = sum(int(r["correct_answers"]) for r in results)

        avg_score = round(sum(scores) / len(scores), 1)
        high_score = round(max(scores), 1)
        accuracy = round((total_correct / total_q) * 100.0, 1) if total_q > 0 else 0.0

        # Composite progress indicator (0-100) combining activity & mastery
        activity_factor = min(30.0, total_docs * 6.0 + total_quizzes * 4.0)
        mastery_factor = avg_score * 0.7
        learning_progress = round(min(100.0, activity_factor + mastery_factor), 1)

        return {
            "total_documents": total_docs,
            "total_quizzes": total_quizzes,
            "average_score": avg_score,
            "highest_score": high_score,
            "overall_accuracy": accuracy,
            "learning_progress": learning_progress,
            "recent_documents": docs[:5],
            "recent_quizzes": results[:5],
        }

    def get_performance_analytics(self) -> dict[str, Any]:
        """Compute detailed analytics: history, document-wise stats, difficulty breakdown, weak topics."""
        results = self.db.list_quiz_results()
        if not results:
            return {
                "summary": self.get_dashboard_summary(),
                "history": [],
                "by_document": [],
                "by_difficulty": [],
                "weak_topics": [],
            }

        # Chronological order for trend charts
        history = list(reversed(results))

        doc_stats: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"document_name": "", "attempts": 0, "scores": [], "correct": 0, "total": 0}
        )
        diff_stats: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"difficulty": "", "attempts": 0, "scores": []}
        )

        for r in results:
            dname = r["document_name"]
            doc_stats[dname]["document_name"] = dname
            doc_stats[dname]["attempts"] += 1
            doc_stats[dname]["scores"].append(float(r["score_percentage"]))
            doc_stats[dname]["correct"] += int(r["correct_answers"])
            doc_stats[dname]["total"] += int(r["total_questions"])

            diff = r["difficulty"]
            diff_stats[diff]["difficulty"] = diff
            diff_stats[diff]["attempts"] += 1
            diff_stats[diff]["scores"].append(float(r["score_percentage"]))

        by_document: list[dict[str, Any]] = []
        weak_topics: list[dict[str, Any]] = []
        for dname, data in doc_stats.items():
            avg = round(sum(data["scores"]) / len(data["scores"]), 1)
            acc = round((data["correct"] / data["total"]) * 100.0, 1) if data["total"] else 0.0
            entry = {
                "document_name": dname,
                "attempts": data["attempts"],
                "average_score": avg,
                "accuracy": acc,
            }
            by_document.append(entry)
            if avg < PASS_SCORE_PERCENTAGE:
                weak_topics.append(
                    {
                        "topic": dname,
                        "average_score": avg,
                        "attempts": data["attempts"],
                        "recommendation": (
                            f"Review your '{dname}' notes with an Exam-Oriented Summary "
                            "and retry incorrect quiz questions."
                        ),
                    }
                )

        by_document.sort(key=lambda x: x["average_score"], reverse=True)
        weak_topics.sort(key=lambda x: x["average_score"])

        by_difficulty: list[dict[str, Any]] = []
        for diff, data in diff_stats.items():
            avg = round(sum(data["scores"]) / len(data["scores"]), 1)
            by_difficulty.append(
                {
                    "difficulty": diff,
                    "attempts": data["attempts"],
                    "average_score": avg,
                }
            )

        return {
            "summary": self.get_dashboard_summary(),
            "history": history,
            "by_document": by_document,
            "by_difficulty": by_difficulty,
            "weak_topics": weak_topics,
        }
