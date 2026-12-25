"""AI Study Schedule generator returning 3 personalized daily timetable options."""

from __future__ import annotations

import json
import re
from typing import Any

from services.gemini_service import GeminiService

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_ALLOWED_TYPES = {"study", "college", "break", "revision", "other"}


def _parse_hhmm(value: Any, default_minutes: int) -> int:
    text = str(value or "").strip()
    m = _TIME_RE.match(text)
    if not m:
        return default_minutes
    return int(m.group(1)) * 60 + int(m.group(2))


def _fmt_hhmm(minutes: int) -> str:
    wrapped = max(0, int(minutes)) % (24 * 60)
    return f"{wrapped // 60:02d}:{wrapped % 60:02d}"


def normalize_profile(raw: dict[str, Any]) -> dict[str, Any]:
    """Sanitize user timing inputs for schedule generation."""
    subjects_raw = raw.get("subjects") or ""
    if isinstance(subjects_raw, list):
        subjects = [str(s).strip()[:40] for s in subjects_raw if str(s).strip()]
    else:
        subjects = [s.strip()[:40] for s in re.split(r"[,;\n]+", str(subjects_raw)) if s.strip()]
    if not subjects:
        subjects = ["Core Subject", "Practice & Problem Solving", "Revision"]

    try:
        study_hours = float(raw.get("study_hours", 4))
    except (TypeError, ValueError):
        study_hours = 4.0
    study_hours = max(1.0, min(12.0, study_hours))

    return {
        "wake_time": _fmt_hhmm(_parse_hhmm(raw.get("wake_time"), 6 * 60 + 30)),
        "sleep_time": _fmt_hhmm(_parse_hhmm(raw.get("sleep_time"), 23 * 60)),
        "college_start": _fmt_hhmm(_parse_hhmm(raw.get("college_start"), 9 * 60)),
        "college_end": _fmt_hhmm(_parse_hhmm(raw.get("college_end"), 15 * 60)),
        "has_college": bool(raw.get("has_college", True)),
        "study_hours": round(study_hours, 1),
        "preferred_time": str(raw.get("preferred_time") or "Balanced").strip()[:24],
        "goal": str(raw.get("goal") or "Exam Preparation").strip()[:120],
        "other_commitments": str(raw.get("other_commitments") or "").strip()[:240],
        "subjects": subjects[:8],
    }


def _clean_blocks(raw_blocks: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_blocks, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw_blocks[:18]:
        if not isinstance(item, dict):
            continue
        start = _fmt_hhmm(_parse_hhmm(item.get("start"), 8 * 60))
        end = _fmt_hhmm(_parse_hhmm(item.get("end"), 9 * 60))
        label = str(item.get("label") or item.get("title") or "Study Block").strip()[:90]
        btype = str(item.get("type") or "study").strip().lower()
        if btype not in _ALLOWED_TYPES:
            btype = "study"
        out.append(
            {
                "start": start,
                "end": end,
                "label": label,
                "subject": str(item.get("subject") or "").strip()[:40],
                "type": btype,
                "reminder": bool(item.get("reminder", btype in ("study", "revision"))),
            }
        )
    out.sort(key=lambda b: _parse_hhmm(b["start"], 0))
    return out


def _extract_json_array(text: str) -> list[dict[str, Any]]:
    cleaned = str(text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict) and isinstance(parsed.get("schedules"), list):
            return parsed["schedules"]
        if isinstance(parsed, list):
            return parsed
    except Exception:
        pass
    match = re.search(r"\[.*\]", cleaned, re.S)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
    return []


def build_fallback_schedules(profile: dict[str, Any]) -> list[dict[str, Any]]:
    """Build 3 guaranteed conflict-free schedules when AI is offline or slow."""
    wake = _parse_hhmm(profile["wake_time"], 390)
    sleep = _parse_hhmm(profile["sleep_time"], 1380)
    if sleep <= wake:
        sleep = wake + 16 * 60
    c_start = _parse_hhmm(profile["college_start"], 540)
    c_end = _parse_hhmm(profile["college_end"], 900)
    has_college = bool(profile.get("has_college", True)) and c_end > c_start
    subjects: list[str] = list(profile.get("subjects") or ["Core Subject"])
    total_study_min = int(round(float(profile.get("study_hours", 4.0)) * 60))
    other_note = profile.get("other_commitments") or ""

    def _make_option(title: str, strategy: str, morning_share: float, block_len: int, break_len: int) -> dict[str, Any]:
        blocks: list[dict[str, Any]] = []
        if has_college:
            blocks.append(
                {
                    "start": _fmt_hhmm(c_start),
                    "end": _fmt_hhmm(c_end),
                    "label": "College / School Classes",
                    "subject": "Classes",
                    "type": "college",
                    "reminder": False,
                }
            )
        if other_note:
            o_start = c_end + 30 if has_college else wake + 180
            if o_start + 45 < sleep:
                blocks.append(
                    {
                        "start": _fmt_hhmm(o_start),
                        "end": _fmt_hhmm(o_start + 45),
                        "label": other_note[:80],
                        "subject": "Routine",
                        "type": "other",
                        "reminder": True,
                    }
                )

        # Available morning window (after 30m freshen-up)
        m_start = wake + 30
        m_end = (c_start - 30) if has_college and c_start - 30 > m_start else m_start
        # Available evening window (after college/other)
        e_start = (c_end + (90 if other_note else 45)) if has_college else max(m_end + 60, wake + 240)
        e_end = sleep - 30

        morning_target = min(max(0, m_end - m_start), int(total_study_min * morning_share))
        evening_target = max(0, total_study_min - morning_target)

        sub_idx = 0

        def _fill(win_start: int, win_end: int, budget: int, revision_last: bool = False) -> None:
            nonlocal sub_idx
            cur = win_start
            rem = budget
            while rem >= 25 and cur + 25 <= win_end:
                dur = min(block_len, rem, win_end - cur)
                is_rev = revision_last and rem - dur < 25
                subj = subjects[sub_idx % len(subjects)]
                sub_idx += 1
                blocks.append(
                    {
                        "start": _fmt_hhmm(cur),
                        "end": _fmt_hhmm(cur + dur),
                        "label": f"Quick Recall & Revision ({subj})" if is_rev else f"Study: {subj}",
                        "subject": subj,
                        "type": "revision" if is_rev else "study",
                        "reminder": True,
                    }
                )
                cur += dur
                rem -= dur
                if rem >= 25 and cur + break_len + 25 <= win_end:
                    blocks.append(
                        {
                            "start": _fmt_hhmm(cur),
                            "end": _fmt_hhmm(cur + break_len),
                            "label": "Short Break & Hydration",
                            "subject": "",
                            "type": "break",
                            "reminder": False,
                        }
                    )
                    cur += break_len

        _fill(m_start, m_end, morning_target, revision_last=False)
        _fill(e_start, e_end, evening_target, revision_last=True)

        blocks.sort(key=lambda b: _parse_hhmm(b["start"], 0))
        return {
            "id": re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-"),
            "title": title,
            "strategy": strategy,
            "total_study_hours": round(total_study_min / 60.0, 1),
            "blocks": blocks,
        }

    return [
        _make_option(
            "Balanced Flow",
            "Steady morning warm-up + structured evening blocks with refreshing breaks.",
            morning_share=0.35,
            block_len=50,
            break_len=10,
        ),
        _make_option(
            "Deep Focus",
            "Longer uninterrupted 75-min mastery blocks for tough subjects and mock practice.",
            morning_share=0.45,
            block_len=75,
            break_len=15,
        ),
        _make_option(
            "Light & Consistent",
            "Easy Pomodoro-style 35-min sprints to build streaks without burnout.",
            morning_share=0.25,
            block_len=35,
            break_len=10,
        ),
    ]


def generate_three_schedules(gemini_service: GeminiService, raw_profile: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """Generate 3 distinct AI study schedules tailored to the student's day.

    Returns (normalized_profile, options_list, source) where source is 'ai' or 'smart_template'.
    """
    profile = normalize_profile(raw_profile)
    prompt = (
        "You are an expert student study planner. Create EXACTLY 3 genuinely distinct daily study schedule options "
        "tailored strictly around this student's timing and commitments. Do NOT overlap college/school or sleep.\n\n"
        f"Student Profile:\n"
        f"- Wake up: {profile['wake_time']}, Sleep: {profile['sleep_time']}\n"
        f"- College/School: {'None' if not profile['has_college'] else profile['college_start'] + ' to ' + profile['college_end']}\n"
        f"- Daily self-study goal: {profile['study_hours']} hours\n"
        f"- Preferred focus time: {profile['preferred_time']}\n"
        f"- Exam/Study goal: {profile['goal']}\n"
        f"- Subjects: {', '.join(profile['subjects'])}\n"
        f"- Other commitments: {profile['other_commitments'] or 'None'}\n\n"
        "Respond ONLY with a valid JSON array of 3 objects in this exact schema (no markdown fences):\n"
        '[{"title":"Balanced Flow","strategy":"one short sentence","total_study_hours":4.0,'
        '"blocks":[{"start":"07:00","end":"08:00","label":"Study: Physics","subject":"Physics","type":"study","reminder":true}]}]\n'
        'Allowed block "type" values: "study", "college", "break", "revision", "other".\n'
        "Make the 3 options clearly different:\n"
        "1. Balanced Flow (steady mix + breaks)\n"
        "2. Deep Focus (longer uninterrupted blocks for hard topics)\n"
        "3. Light & Consistent (short Pomodoro sprints + evening recall)"
    )

    try:
        if gemini_service is not None and gemini_service.is_configured():
            raw = gemini_service.generate_text(prompt, temperature=0.45)
            parsed = _extract_json_array(raw)
            valid: list[dict[str, Any]] = []
            for idx, item in enumerate(parsed[:3]):
                if not isinstance(item, dict):
                    continue
                blocks = _clean_blocks(item.get("blocks"))
                if len(blocks) < 2:
                    continue
                title = str(item.get("title") or f"Option {idx + 1}").strip()[:60]
                valid.append(
                    {
                        "id": re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or f"option-{idx + 1}",
                        "title": title,
                        "strategy": str(item.get("strategy") or "AI-tailored daily plan.").strip()[:160],
                        "total_study_hours": round(float(item.get("total_study_hours") or profile["study_hours"]), 1),
                        "blocks": blocks,
                    }
                )
            if len(valid) == 3:
                return profile, valid, "ai"
    except Exception:
        pass

    return profile, build_fallback_schedules(profile), "smart_template"
