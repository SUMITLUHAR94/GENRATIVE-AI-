"""Branded Legal, Policy, and About/Contact HTML pages for SDA: Study & Discovery AI.

Serves /privacy, /terms, /refund, and /contact with responsive Ember Compass styling
suitable for Google Play Console, Google/Microsoft startup applications, AdSense,
and payment gateway (Razorpay) reviews.
"""

from __future__ import annotations

import html
import os

_EFFECTIVE_DATE = "December 25, 2026"
_APP_NAME = "SDA: Study & Discovery AI"
_DEFAULT_SITE_URL = "https://sda-kd.cloud.run"
_DEFAULT_SUPPORT_EMAIL = "support@sda-kd.cloud.run"


def _support_email() -> str:
    return (os.getenv("SUPPORT_EMAIL", _DEFAULT_SUPPORT_EMAIL) or _DEFAULT_SUPPORT_EMAIL).strip()


def _site_url() -> str:
    return (os.getenv("PUBLIC_SITE_URL", _DEFAULT_SITE_URL) or _DEFAULT_SITE_URL).rstrip("/")


def _render_shell(active_slug: str, title: str, subtitle: str, body_html: str) -> str:
    safe_title = html.escape(title)
    safe_sub = html.escape(subtitle)
    nav_items = [
        ("pricing", "/pricing", "Plans & Pricing"),
        ("privacy", "/privacy", "Privacy Policy"),
        ("terms", "/terms", "Terms of Service"),
        ("refund", "/refund", "Refund Policy"),
        ("contact", "/contact", "About & Contact"),
    ]
    nav_html = "".join(
        f'<a class="nav-pill{" active" if slug == active_slug else ""}" href="{href}">{html.escape(label)}</a>'
        for slug, href, label in nav_items
    )
    email = html.escape(_support_email())
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <title>{safe_title} · {_APP_NAME}</title>
  <meta name="description" content="{safe_sub}" />
  <meta name="robots" content="index, follow" />
  <link rel="icon" type="image/png" href="/static/icon-192.png" />
  <style>
    :root {{
      --bg: #fdf8f2;
      --card: #ffffff;
      --ink: #1f1918;
      --muted: #6b5b55;
      --border: #e9dfd7;
      --brand: #991b1b;
      --brand-dark: #7b1e24;
      --gold: #d97706;
      --pill-bg: #f6ede4;
    }}
    [data-theme="dark"] {{
      --bg: #160c0e;
      --card: #211215;
      --ink: #f7ece4;
      --muted: #c6b2a6;
      --border: rgba(251, 191, 36, 0.2);
      --brand: #dc2626;
      --brand-dark: #450a0a;
      --gold: #fbbf24;
      --pill-bg: #2e191d;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif;
      line-height: 1.65;
      overflow-x: hidden;
    }}
    .wrap {{
      max-width: 860px;
      margin: 0 auto;
      padding: calc(16px + env(safe-area-inset-top)) 16px calc(36px + env(safe-area-inset-bottom));
    }}
    .topbar {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 18px;
    }}
    .brand {{
      display: inline-flex;
      align-items: center;
      gap: 10px;
      text-decoration: none;
      color: var(--ink);
      font-weight: 800;
      font-size: 1rem;
    }}
    .brand img {{
      width: 36px;
      height: 36px;
      border-radius: 10px;
      border: 1px solid var(--border);
    }}
    .back-btn {{
      text-decoration: none;
      background: var(--brand);
      color: #fff;
      font-weight: 600;
      font-size: 0.86rem;
      padding: 8px 16px;
      border-radius: 999px;
    }}
    .hero {{
      background: linear-gradient(135deg, #8f171f 0%, #b91c1c 68%, #c2410c 100%);
      color: #fff;
      border-radius: 18px;
      padding: 24px 22px;
      margin-bottom: 16px;
      border-bottom: 4px solid #f59e0b;
    }}
    .hero h1 {{
      margin: 0 0 6px;
      font-size: clamp(1.45rem, 3.6vw, 2rem);
      line-height: 1.2;
    }}
    .hero p {{
      margin: 0;
      color: rgba(254, 243, 199, 0.95);
      font-size: 0.95rem;
    }}
    .nav-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 18px;
    }}
    .nav-pill {{
      text-decoration: none;
      background: var(--pill-bg);
      color: var(--ink);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 6px 14px;
      font-size: 0.85rem;
      font-weight: 600;
    }}
    .nav-pill.active {{
      background: var(--brand);
      color: #fff;
      border-color: var(--brand);
    }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 22px;
      box-shadow: 0 8px 24px -16px rgba(0, 0, 0, 0.25);
      overflow-wrap: anywhere;
      word-break: break-word;
    }}
    .card h2 {{
      margin: 22px 0 8px;
      font-size: 1.12rem;
      color: var(--brand);
      border-left: 4px solid var(--gold);
      padding-left: 10px;
    }}
    .card h2:first-child {{ margin-top: 0; }}
    .card p, .card li {{
      font-size: 0.95rem;
      color: var(--ink);
    }}
    .card ul {{
      padding-left: 20px;
      margin: 6px 0 12px;
    }}
    .meta {{
      font-size: 0.82rem;
      color: var(--muted);
      margin-bottom: 14px;
    }}
    .grid-2 {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 12px;
      margin: 14px 0;
    }}
    .mini {{
      background: var(--pill-bg);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px;
    }}
    .mini strong {{ display: block; margin-bottom: 4px; color: var(--brand); }}
    footer {{
      margin-top: 22px;
      padding-top: 14px;
      border-top: 1px solid var(--border);
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
      font-size: 0.82rem;
      color: var(--muted);
    }}
    a.link {{ color: var(--brand); font-weight: 600; }}
  </style>
  <script>
    try {{
      var t = (localStorage.getItem("sb_theme") || "").toLowerCase();
      if (t === "dark") document.documentElement.setAttribute("data-theme", "dark");
    }} catch (e) {{}}
  </script>
</head>
<body>
  <div class="wrap">
    <header class="topbar">
      <a class="brand" href="/">
        <img src="/static/icon-192.png" alt="SDA logo" />
        <span>{_APP_NAME}</span>
      </a>
      <a class="back-btn" href="/">← Back to App</a>
    </header>
    <section class="hero">
      <h1>{safe_title}</h1>
      <p>{safe_sub}</p>
    </section>
    <nav class="nav-row" aria-label="Legal and support navigation">{nav_html}</nav>
    <main class="card">{body_html}</main>
    <footer>
      <span>© 2026 {_APP_NAME} · Version 1.0.0</span>
      <span>Support: <a class="link" href="mailto:{email}">{email}</a></span>
    </footer>
  </div>
</body>
</html>"""


def render_privacy_page() -> str:
    email = html.escape(_support_email())
    body = f"""
      <div class="meta">Effective Date: {_EFFECTIVE_DATE} · Applies to Web App ({html.escape(_site_url())}) and Android App (<code>run.cloud.sda_kd.app</code>)</div>
      <h2>1. Information We Collect</h2>
      <ul>
        <li><strong>Account Information:</strong> When you sign in with Google (via Firebase Authentication), we receive your name, email address, profile photo, and unique user identifier to create your isolated study workspace.</li>
        <li><strong>Study Content:</strong> Documents (PDF, DOCX, TXT) you upload, generated summaries, quiz attempts, AI Tutor chats, Discover search threads, AI Memories you save or enable, and study schedules you create.</li>
        <li><strong>Device &amp; Technical Data:</strong> Basic request logs (status code, response time, and anonymous workspace cookie) used strictly to keep the service secure, fast, and reliable.</li>
      </ul>
      <h2>2. How We Use Your Information</h2>
      <ul>
        <li>Provide personalized AI summaries, quizzes, grounded RAG Q&amp;A, Discover search, multilingual voice playback, and study schedules.</li>
        <li>Keep every user's documents, chat history, memories, and schedules strictly separated inside their own workspace.</li>
        <li>Deliver study schedule notifications on devices where you explicitly grant notification permission.</li>
        <li>Protect the service against abuse, spam, and unauthorized access.</li>
      </ul>
      <h2>3. Third-Party Services</h2>
      <p>SDA relies on trusted infrastructure to operate: Google Cloud Run (hosting), Firebase Authentication (Google Sign-In), and AI language/speech providers to process the study requests you submit. We do <strong>not</strong> sell your personal information to third parties or data brokers.</p>
      <h2>4. Cookies &amp; Local Storage</h2>
      <p>We use a secure <code>HttpOnly</code>, <code>SameSite=Lax</code> workspace cookie to isolate guest sessions and local browser storage for UI preferences (theme, palette, language, and splash state).</p>
      <h2>5. Data Retention &amp; Deletion</h2>
      <p>You can delete your uploaded documents, AI Memories, chat history, Discover threads, and study schedules anytime inside the app. To request full account and data deletion, email <a class="link" href="mailto:{email}">{email}</a> from your registered Google account.</p>
      <h2>6. Children's Privacy</h2>
      <p>SDA is designed as an educational study assistant. If you believe a child under the applicable minimum age in your jurisdiction has provided personal information without guardian consent, contact us so we can remove it promptly.</p>
      <h2>7. Updates &amp; Contact</h2>
      <p>We may update this Privacy Policy as features evolve. Questions or privacy requests can be sent to <a class="link" href="mailto:{email}">{email}</a>.</p>
    """
    return _render_shell(
        "privacy",
        "Privacy Policy",
        "How SDA: Study & Discovery AI collects, protects, and lets you control your study data.",
        body,
    )


def render_terms_page() -> str:
    email = html.escape(_support_email())
    body = f"""
      <div class="meta">Effective Date: {_EFFECTIVE_DATE}</div>
      <h2>1. Acceptance of Terms</h2>
      <p>By accessing or using {_APP_NAME} (website or Android application), you agree to these Terms of Service. If you do not agree, please discontinue use of the service.</p>
      <h2>2. Educational Use &amp; AI Disclaimer</h2>
      <p>SDA provides AI-generated summaries, quizzes, explanations, search overviews, and study schedules for educational support. While we strive for high accuracy and strict grounding in your notes, AI output can occasionally contain errors. Always verify critical facts, formulas, and exam syllabus details against your official textbooks and instructors.</p>
      <h2>3. User Accounts &amp; Uploaded Content</h2>
      <ul>
        <li>You are responsible for maintaining the security of your Google account used to sign in.</li>
        <li>You retain ownership of the notes and documents you upload. You confirm that you have the right to upload and process them.</li>
        <li>You must not upload unlawful, abusive, infringing, or malicious files.</li>
      </ul>
      <h2>4. Acceptable Use &amp; Fair Limits</h2>
      <p>You agree not to attempt to bypass rate limits, disrupt server availability, reverse-engineer private APIs, or use automated scraping against SDA. We may apply fair daily usage limits on free plans to keep the service fast and reliable for all students.</p>
      <h2>5. Paid Plans &amp; Future Features</h2>
      <p>If paid subscriptions or exam passes are offered, pricing and billing terms will be shown clearly before checkout and governed by our <a class="link" href="/refund">Refund &amp; Cancellation Policy</a>.</p>
      <h2>6. Availability &amp; Liability</h2>
      <p>SDA is provided on an &ldquo;as is&rdquo; and &ldquo;as available&rdquo; basis. To the maximum extent permitted by applicable law in India, {_APP_NAME} shall not be liable for indirect or consequential damages arising from reliance on AI-generated outputs or temporary service interruptions.</p>
      <h2>7. Contact</h2>
      <p>For questions about these Terms, reach us at <a class="link" href="mailto:{email}">{email}</a>.</p>
    """
    return _render_shell(
        "terms",
        "Terms of Service",
        "Usage guidelines, content ownership, and service terms for SDA: Study & Discovery AI.",
        body,
    )


def render_refund_page() -> str:
    email = html.escape(_support_email())
    body = f"""
      <div class="meta">Effective Date: {_EFFECTIVE_DATE}</div>
      <h2>1. Free Tier</h2>
      <p>{_APP_NAME} offers free study features at no charge. No payment information is required to use the free experience.</p>
      <h2>2. Subscriptions &amp; Cancellations</h2>
      <p>When paid Pro plans or recurring subscriptions are enabled, you may cancel anytime before the next billing cycle to avoid future charges. Your access remains active through the end of the already-paid period.</p>
      <ul>
        <li><strong>Google Play Store purchases:</strong> Managed and cancelled directly through Google Play &rarr; Payments &amp; subscriptions.</li>
        <li><strong>Website / UPI / Razorpay purchases:</strong> Email <a class="link" href="mailto:{email}">{email}</a> with your registered email and payment ID to cancel or request assistance.</li>
      </ul>
      <h2>3. Refund Eligibility</h2>
      <ul>
        <li><strong>Duplicate or failed charges:</strong> 100% refunded automatically or within 5–7 business days after verification.</li>
        <li><strong>First-time Pro subscription:</strong> Eligible for a refund request within <strong>7 days</strong> of purchase if the service did not function as described and support cannot resolve the issue.</li>
        <li><strong>Short-term Exam Passes:</strong> Generally non-refundable once unlocked and actively used, except for verified billing errors or prolonged technical outages.</li>
      </ul>
      <h2>4. Processing Time</h2>
      <p>Approved refunds are returned to the original payment method (UPI, card, bank, or Google Play balance) within <strong>5–7 business days</strong>, subject to bank/gateway processing times.</p>
      <h2>5. Contact for Billing Support</h2>
      <p>Send your registered account email, transaction/order ID, and a brief description to <a class="link" href="mailto:{email}">{email}</a>.</p>
    """
    return _render_shell(
        "refund",
        "Refund & Cancellation Policy",
        "Clear cancellation and refund rules for digital plans and exam passes on SDA.",
        body,
    )


def render_contact_page() -> str:
    email = html.escape(_support_email())
    site = html.escape(_site_url())
    body = f"""
      <h2>About {_APP_NAME}</h2>
      <p><strong>{_APP_NAME}</strong> is an AI-powered multilingual study assistant built for students in India and worldwide. It transforms dense PDFs, DOCX, and TXT notes—including Gujarati, Hindi, and scanned regional-language documents—into accurate summaries, interactive MCQ quizzes, grounded AI Tutor conversations, branded Unicode PDF exports, web &amp; scholar discovery, and personalized AI study schedules with reminders.</p>
      <div class="grid-2">
        <div class="mini">
          <strong>Email Support</strong>
          <a class="link" href="mailto:{email}">{email}</a><br />
          Typical response: within 24–48 business hours.
        </div>
        <div class="mini">
          <strong>Platform &amp; Release</strong>
          Web: <a class="link" href="{site}">{site}</a><br />
          Android App: <a class="link" href="/download/apk">Download APK v1.0.0</a>
        </div>
        <div class="mini">
          <strong>Core Features</strong>
          Smart Summaries · Branded Gujarati/Hindi/English PDFs · Adaptive Quizzes · AI Tutor · Discover · AI Memories · Study Schedule &amp; Reminders.
        </div>
        <div class="mini">
          <strong>Partnerships &amp; Schools</strong>
          Interested in coaching-class licensing, campus pilots, or startup collaborations? Email <a class="link" href="mailto:{email}">{email}</a> with subject <em>&ldquo;SDA Partnership&rdquo;</em>.
        </div>
      </div>
      <h2>Privacy, Deletion &amp; Feedback</h2>
      <p>For account deletion requests, bug reports, billing help, or feature suggestions, please include your signed-in Google email and (if relevant) your Android app version (<code>v1.0.0</code>) so we can assist quickly.</p>
    """
    return _render_shell(
        "contact",
        "About & Contact Us",
        "Learn about SDA: Study & Discovery AI and reach our team for support, feedback, or partnerships.",
        body,
    )


def render_pricing_page() -> str:
    email = html.escape(_support_email())
    body = f"""
      <div class="meta">Transparent Student Pricing · Prices in INR (₹) · Free forever tier available</div>
      <div class="grid-2" style="grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));">
        <div class="mini">
          <strong>Free Student · ₹0</strong>
          <p style="margin:6px 0 8px;">Perfect for everyday revision.</p>
          <ul style="padding-left:18px;margin:0;">
            <li>5 AI Summaries &amp; PDFs / day</li>
            <li>5 Adaptive Quizzes / day</li>
            <li>20 AI Tutor Q&amp;As / day</li>
            <li>15 Discover searches / day</li>
            <li>5 Note Uploads / day</li>
            <li>3 AI Schedules / day + Reminders</li>
          </ul>
        </div>
        <div class="mini" style="border:2px solid var(--gold);">
          <strong>Exam Week Pass · ₹49 / 7 days</strong>
          <p style="margin:6px 0 8px;">One-time pass — no auto-renewal.</p>
          <ul style="padding-left:18px;margin:0;">
            <li>30 AI Summaries &amp; PDFs / day</li>
            <li>30 Adaptive Quizzes / day</li>
            <li>120 AI Tutor Q&amp;As / day</li>
            <li>80 Discover searches / day</li>
            <li>25 Note Uploads / day</li>
            <li>Priority speed &amp; ad-free mode</li>
          </ul>
        </div>
        <div class="mini" style="border:2px solid var(--brand);">
          <strong>Pro Student · ₹99 / month</strong>
          <p style="margin:6px 0 8px;">Or <strong>₹799 / year</strong> (Save 33%).</p>
          <ul style="padding-left:18px;margin:0;">
            <li>200 Summaries &amp; PDFs / day</li>
            <li>200 Adaptive Quizzes / day</li>
            <li>600 AI Tutor Q&amp;As / day</li>
            <li>400 Discover searches / day</li>
            <li>100 Note Uploads / day</li>
            <li>All themes, Memories &amp; priority AI</li>
          </ul>
        </div>
      </div>
      <h2>How to Upgrade</h2>
      <p>Automated UPI / Razorpay &amp; Google Play Billing checkout is launching soon. For early Pro or Coaching Class / School group access, email <a class="link" href="mailto:{email}">{email}</a> with your signed-in Google email and chosen plan.</p>
      <h2>Refunds &amp; Cancellations</h2>
      <p>All purchases are protected by our clear <a class="link" href="/refund">Refund &amp; Cancellation Policy</a>.</p>
    """
    return _render_shell(
        "pricing",
        "Plans & Pricing",
        "Choose the plan that fits your exam prep — start free forever or unlock higher daily limits.",
        body,
    )

