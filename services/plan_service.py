"""Free vs. Pro plan definitions and daily per-workspace quota enforcement.

Protects server-side AI API costs on the free tier and prepares SDA: Study & Discovery AI
for Razorpay/UPI and Google Play Billing monetization.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from database.db import DatabaseManager

FEATURES: tuple[str, ...] = (
    "summaries",
    "quizzes",
    "tutor",
    "discover",
    "uploads",
    "schedules",
)

FEATURE_LABELS: dict[str, str] = {
    "summaries": "AI Summaries",
    "quizzes": "AI Quizzes",
    "tutor": "AI Tutor Q&As",
    "discover": "Discover Searches",
    "uploads": "Document Uploads",
    "schedules": "AI Schedules",
}

PLANS: dict[str, dict[str, Any]] = {
    "free": {
        "id": "free",
        "name": "Free Student",
        "price_label": "₹0 / forever",
        "price_inr": 0,
        "badge": "Current",
        "limits": {
            "summaries": 5,
            "quizzes": 5,
            "tutor": 20,
            "discover": 15,
            "uploads": 5,
            "schedules": 3,
        },
        "highlights": [
            "5 AI Summaries & branded PDFs / day",
            "5 Adaptive Quizzes / day",
            "20 AI Tutor questions / day",
            "15 Discover searches / day",
            "5 Study note uploads / day",
            "3 AI Study Schedules / day + Reminders",
        ],
    },
    "exam_pass": {
        "id": "exam_pass",
        "name": "Exam Week Pass",
        "price_label": "₹49 / 7 days",
        "price_inr": 49,
        "duration_days": 7,
        "badge": "Popular",
        "limits": {
            "summaries": 30,
            "quizzes": 30,
            "tutor": 120,
            "discover": 80,
            "uploads": 25,
            "schedules": 15,
        },
        "highlights": [
            "6× higher daily limits for 7 days",
            "One-time payment — no auto-renewal",
            "Unlimited-feel exam prep & branded PDFs",
            "Priority AI speed & ad-free experience",
        ],
    },
    "pro": {
        "id": "pro",
        "name": "Pro Student",
        "price_label": "₹99 / month",
        "annual_label": "₹799 / year (Save 33%)",
        "price_inr": 99,
        "duration_days": 30,
        "badge": "Best Value",
        "limits": {
            "summaries": 200,
            "quizzes": 200,
            "tutor": 600,
            "discover": 400,
            "uploads": 100,
            "schedules": 60,
        },
        "highlights": [
            "High fair-use limits across every AI tool",
            "Unlimited* Gujarati, Hindi & English PDF exports",
            "Priority AI speed & ad-free study mode",
            "All 5 study themes & AI Memories",
            "Background Android study reminders",
        ],
    },
}


def quotas_enabled() -> bool:
    raw = str(os.getenv("ENABLE_FREE_QUOTAS", "1")).strip().lower()
    return raw not in ("0", "false", "off", "no")


def today_utc_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def get_active_plan_id(db: DatabaseManager) -> tuple[str, str]:
    """Return (plan_id, expires_at_iso), auto-downgrading expired passes to 'free'."""
    plan = str(db.get_setting("plan_tier", "free") or "free").strip().lower()
    expires_at = str(db.get_setting("plan_expires_at", "") or "").strip()
    if plan not in PLANS:
        return "free", ""
    if plan != "free" and expires_at:
        try:
            exp_dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) >= exp_dt:
                db.set_setting("plan_tier", "free")
                db.set_setting("plan_expires_at", "")
                return "free", ""
        except Exception:
            pass
    return plan, expires_at


def set_workspace_plan(db: DatabaseManager, plan_id: str, duration_days: int | None = None) -> dict[str, Any]:
    """Activate a plan tier for the current workspace (admin/payment callback helper)."""
    clean = str(plan_id or "free").strip().lower()
    if clean not in PLANS:
        raise ValueError(f"Unknown plan: {plan_id}")
    db.set_setting("plan_tier", clean)
    if clean == "free":
        db.set_setting("plan_expires_at", "")
    else:
        days = int(duration_days if duration_days is not None else PLANS[clean].get("duration_days", 30))
        days = max(1, min(366, days))
        exp = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
        db.set_setting("plan_expires_at", exp)
    return get_plan_status(db)


def get_plan_status(db: DatabaseManager) -> dict[str, Any]:
    """Return current plan, today's usage, remaining counts, and catalog."""
    plan_id, expires_at = get_active_plan_id(db)
    meta = PLANS[plan_id]
    date_str = today_utc_str()
    usage_raw = db.get_daily_usage_map(date_str)
    limits = dict(meta["limits"])
    usage = {f: int(usage_raw.get(f, 0)) for f in FEATURES}
    remaining = {f: max(0, limits[f] - usage[f]) for f in FEATURES}
    return {
        "plan": plan_id,
        "plan_name": meta["name"],
        "price_label": meta["price_label"],
        "expires_at": expires_at,
        "usage_date": date_str,
        "quotas_enabled": quotas_enabled(),
        "limits": limits,
        "usage": usage,
        "remaining": remaining,
        "feature_labels": FEATURE_LABELS,
        "plans_catalog": [PLANS["free"], PLANS["exam_pass"], PLANS["pro"]],
    }


def check_and_consume_quota(db: DatabaseManager, feature: str) -> tuple[bool, dict[str, Any]]:
    """Atomically check daily quota for a feature and increment when allowed."""
    if feature not in FEATURES:
        return True, {}
    if not quotas_enabled():
        return True, {"feature": feature, "quotas_enabled": False}

    plan_id, _ = get_active_plan_id(db)
    limit = int(PLANS[plan_id]["limits"][feature])
    date_str = today_utc_str()
    allowed, used = db.consume_daily_usage(date_str, feature, limit)
    label = FEATURE_LABELS.get(feature, feature)
    if not allowed:
        return False, {
            "error": f"Daily limit reached for {label} ({used}/{limit} on {PLANS[plan_id]['name']}). Upgrade to Exam Pass (₹49) or Pro Student (₹99/mo) for more daily usage!",
            "upgrade_required": True,
            "feature": feature,
            "feature_label": label,
            "used": used,
            "limit": limit,
            "plan": plan_id,
        }
    return True, {"feature": feature, "used": used, "limit": limit, "plan": plan_id}
