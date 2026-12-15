"""Custom CSS theming for Study Buddy (Light & Dark modes)."""

from __future__ import annotations


def get_theme_css(theme: str = "Light") -> str:
    """Return custom CSS inspired by Notion, Linear, Duolingo, and ChatGPT."""
    is_dark = theme.lower() == "dark"

    bg = "#0F172A" if is_dark else "#F8FAFC"
    card_bg = "#1E293B" if is_dark else "#FFFFFF"
    sidebar_bg = "#111827" if is_dark else "#FFFFFF"
    text = "#F1F5F9" if is_dark else "#1E293B"
    muted = "#94A3B8" if is_dark else "#64748B"
    border = "#334155" if is_dark else "#E2E8F0"
    primary = "#6366F1"
    secondary = "#8B5CF6"
    success = "#22C55E"
    soft_tint = "rgba(99, 102, 241, 0.14)" if is_dark else "rgba(99, 102, 241, 0.08)"

    return f"""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

    html, body, [class*="css"] {{
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    }}

    .stApp {{
        background-color: {bg};
        color: {text};
    }}

    section[data-testid="stSidebar"] {{
        background-color: {sidebar_bg};
        border-right: 1px solid {border};
    }}

    section[data-testid="stSidebar"] * {{
        color: {text};
    }}

    .sb-header-card {{
        background: linear-gradient(135deg, {primary} 0%, {secondary} 100%);
        padding: 1.5rem 1.75rem;
        border-radius: 16px;
        color: #FFFFFF !important;
        margin-bottom: 1.25rem;
        box-shadow: 0 10px 25px -5px rgba(99, 102, 241, 0.28);
    }}
    .sb-header-card h1, .sb-header-card h2, .sb-header-card p {{
        color: #FFFFFF !important;
        margin: 0;
    }}
    .sb-header-card p {{
        opacity: 0.92;
        margin-top: 0.35rem;
        font-size: 0.95rem;
    }}

    .sb-card {{
        background-color: {card_bg};
        border: 1px solid {border};
        border-radius: 14px;
        padding: 1.2rem 1.3rem;
        box-shadow: 0 4px 14px rgba(15, 23, 42, 0.05);
        margin-bottom: 1rem;
    }}

    .sb-metric-card {{
        background-color: {card_bg};
        border: 1px solid {border};
        border-radius: 14px;
        padding: 1.1rem 1.25rem;
        box-shadow: 0 4px 12px rgba(15, 23, 42, 0.04);
        transition: transform 0.15s ease, box-shadow 0.15s ease;
    }}
    .sb-metric-card:hover {{
        transform: translateY(-2px);
        box-shadow: 0 8px 20px rgba(99, 102, 241, 0.12);
    }}
    .sb-metric-label {{
        font-size: 0.82rem;
        font-weight: 600;
        color: {muted};
        text-transform: uppercase;
        letter-spacing: 0.04em;
    }}
    .sb-metric-value {{
        font-size: 1.75rem;
        font-weight: 700;
        color: {text};
        margin-top: 0.25rem;
    }}
    .sb-metric-sub {{
        font-size: 0.82rem;
        color: {primary};
        margin-top: 0.2rem;
        font-weight: 500;
    }}

    .sb-badge {{
        display: inline-block;
        padding: 0.2rem 0.6rem;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        background-color: {soft_tint};
        color: {primary};
        border: 1px solid rgba(99, 102, 241, 0.25);
    }}
    .sb-badge-success {{
        background-color: rgba(34, 197, 94, 0.14);
        color: {success};
        border: 1px solid rgba(34, 197, 94, 0.3);
    }}

    .sb-source-chip {{
        display: inline-block;
        padding: 0.25rem 0.65rem;
        margin: 0.2rem 0.35rem 0.2rem 0;
        border-radius: 8px;
        font-size: 0.8rem;
        background-color: {soft_tint};
        color: {text};
        border: 1px solid {border};
    }}

    div.stButton > button {{
        border-radius: 10px;
        font-weight: 600;
        transition: all 0.15s ease;
    }}
    div.stButton > button[kind="primary"] {{
        background: linear-gradient(135deg, {primary} 0%, {secondary} 100%);
        border: none;
        color: #FFFFFF;
    }}

    div[data-testid="stExpander"] {{
        background-color: {card_bg};
        border: 1px solid {border};
        border-radius: 12px;
    }}

    .stProgress > div > div > div > div {{
        background: linear-gradient(90deg, {primary}, {secondary});
    }}

    @media (max-width: 768px) {{
        .sb-header-card {{
            padding: 1.1rem;
        }}
        .sb-metric-value {{
            font-size: 1.4rem;
        }}
    }}
    </style>
    """
