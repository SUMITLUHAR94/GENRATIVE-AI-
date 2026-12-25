"""Google-style web, scholar, note discovery & AI overview service for SDA: Study & Discovery AI.

Uses zero-key public discovery endpoints (Wikipedia, DuckDuckGo Instant Answer, OpenAlex)
protected by per-source circuit breakers and strict timeouts, optionally enriched with
workspace RAG note excerpts and synthesized by the caller's configured AI provider.
"""

from __future__ import annotations

import html
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlparse

import httpx

from services.gemini_service import (
    GeminiConfigurationError,
    GeminiService,
    _request_ai_config_var,
)
from services.rag_service import RAGService
from services.reliability import CircuitBreaker

_USER_AGENT = "SDA-Study-Discovery-AI/1.0 (+https://sda-kd.cloud.run)"
_HTTP_TIMEOUT = 4.5
_TAG_RE = re.compile(r"<[^>]+>")
_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    cleaned = _TAG_RE.sub("", raw)
    return re.sub(r"\s+", " ", html.unescape(cleaned)).strip()


def _safe_http_url(url: str) -> str:
    candidate = str(url or "").strip()
    if not candidate:
        return ""
    try:
        parsed = urlparse(candidate)
    except Exception:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return candidate


def _domain_of(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


class DiscoveryService:
    """Combines live web/scholar discovery, workspace notes search, and AI chat synthesis."""

    def __init__(
        self,
        gemini_service: GeminiService,
        rag_service: RAGService | None = None,
    ) -> None:
        self.gemini_service = gemini_service
        self.rag_service = rag_service
        self._breakers: dict[str, CircuitBreaker] = {
            "wikipedia": CircuitBreaker(name="discover:wikipedia", failure_threshold=4, recovery_seconds=30.0),
            "duckduckgo": CircuitBreaker(name="discover:duckduckgo", failure_threshold=4, recovery_seconds=30.0),
            "arxiv": CircuitBreaker(name="discover:arxiv", failure_threshold=4, recovery_seconds=30.0),
            "crossref": CircuitBreaker(name="discover:crossref", failure_threshold=4, recovery_seconds=30.0),
        }

    def _get_json(self, source: str, url: str, params: dict[str, Any]) -> Any | None:
        breaker = self._breakers[source]
        if not breaker.allow_request():
            return None
        try:
            with httpx.Client(timeout=_HTTP_TIMEOUT, follow_redirects=True, headers={"User-Agent": _USER_AGENT}) as client:
                resp = client.get(url, params=params)
                resp.raise_for_status()
                breaker.record_success()
                return resp.json()
        except Exception:
            breaker.record_failure()
            return None

    def _get_text(self, source: str, url: str, params: dict[str, Any]) -> str | None:
        breaker = self._breakers[source]
        if not breaker.allow_request():
            return None
        try:
            with httpx.Client(timeout=_HTTP_TIMEOUT, follow_redirects=True, headers={"User-Agent": _USER_AGENT}) as client:
                resp = client.get(url, params=params)
                resp.raise_for_status()
                breaker.record_success()
                return resp.text
        except Exception:
            breaker.record_failure()
            return None

    def search_wikipedia(self, query: str, limit: int = 5) -> list[dict[str, str]]:
        data = self._get_json(
            "wikipedia",
            "https://en.wikipedia.org/w/api.php",
            {
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": max(1, min(8, limit)),
                "format": "json",
                "utf8": 1,
            },
        )
        if not isinstance(data, dict):
            return []
        items = ((data.get("query") or {}).get("search")) or []
        results: list[dict[str, str]] = []
        for item in items:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            page_url = f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}"
            snippet = _strip_html(str(item.get("snippet") or ""))
            results.append(
                {
                    "title": title,
                    "url": page_url,
                    "domain": "en.wikipedia.org",
                    "snippet": snippet or f"Wikipedia encyclopedia article on {title}.",
                    "source": "Wikipedia",
                }
            )
        return results

    def search_duckduckgo(self, query: str, limit: int = 4) -> list[dict[str, str]]:
        data = self._get_json(
            "duckduckgo",
            "https://api.duckduckgo.com/",
            {
                "q": query,
                "format": "json",
                "no_html": 1,
                "skip_disambig": 1,
                "no_redirect": 1,
            },
        )
        if not isinstance(data, dict):
            return []
        results: list[dict[str, str]] = []
        abstract_text = _strip_html(str(data.get("AbstractText") or ""))
        abstract_url = _safe_http_url(str(data.get("AbstractURL") or ""))
        heading = str(data.get("Heading") or "").strip()
        if abstract_text and abstract_url:
            results.append(
                {
                    "title": heading or query,
                    "url": abstract_url,
                    "domain": _domain_of(abstract_url),
                    "snippet": abstract_text[:340],
                    "source": str(data.get("AbstractSource") or "Instant Answer"),
                }
            )

        related = data.get("RelatedTopics") or []
        for entry in related:
            if len(results) >= limit:
                break
            if not isinstance(entry, dict):
                continue
            url = _safe_http_url(str(entry.get("FirstURL") or ""))
            text = _strip_html(str(entry.get("Text") or ""))
            if not url or not text:
                continue
            title = text.split(" - ", 1)[0][:90].strip() or query
            results.append(
                {
                    "title": title,
                    "url": url,
                    "domain": _domain_of(url),
                    "snippet": text[:280],
                    "source": "Web",
                }
            )
        return results

    def search_arxiv(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        xml_text = self._get_text(
            "arxiv",
            "https://export.arxiv.org/api/query",
            {
                "search_query": f"all:{query}",
                "start": 0,
                "max_results": max(1, min(8, limit)),
                "sortBy": "relevance",
            },
        )
        if not xml_text:
            return []
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return []
        results: list[dict[str, Any]] = []
        for entry in root.findall("atom:entry", _ATOM_NS):
            title_el = entry.find("atom:title", _ATOM_NS)
            id_el = entry.find("atom:id", _ATOM_NS)
            pub_el = entry.find("atom:published", _ATOM_NS)
            title = re.sub(r"\s+", " ", (title_el.text or "")).strip() if title_el is not None else ""
            url = _safe_http_url((id_el.text or "").strip()) if id_el is not None else ""
            if not title or not url:
                continue
            authors = [
                (a.findtext("atom:name", default="", namespaces=_ATOM_NS) or "").strip()
                for a in entry.findall("atom:author", _ATOM_NS)[:3]
            ]
            authors = [a for a in authors if a]
            year_raw = (pub_el.text or "").strip() if pub_el is not None else ""
            year = int(year_raw[:4]) if len(year_raw) >= 4 and year_raw[:4].isdigit() else None
            results.append(
                {
                    "title": title,
                    "url": url,
                    "domain": "arxiv.org",
                    "authors": authors,
                    "venue": "arXiv Preprint",
                    "year": year,
                    "cited_by_count": 0,
                    "is_open_access": True,
                }
            )
        return results

    def search_crossref(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        data = self._get_json(
            "crossref",
            "https://api.crossref.org/works",
            {"query": query, "rows": max(1, min(8, limit))},
        )
        if not isinstance(data, dict):
            return []
        items = ((data.get("message") or {}).get("items")) or []
        results: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            titles = item.get("title") or []
            title = _strip_html(str(titles[0] if titles else ""))
            url = _safe_http_url(str(item.get("URL") or ""))
            if not title or not url:
                continue
            authors: list[str] = []
            for a in (item.get("author") or [])[:3]:
                if isinstance(a, dict):
                    full = f"{a.get('given', '')} {a.get('family', '')}".strip()
                    if full:
                        authors.append(full)
            containers = item.get("container-title") or []
            venue = _strip_html(str(containers[0] if containers else ""))
            date_parts = ((item.get("issued") or {}).get("date-parts")) or []
            year = date_parts[0][0] if date_parts and date_parts[0] else None
            cited_by = int(item.get("is-referenced-by-count") or 0)
            results.append(
                {
                    "title": title,
                    "url": url,
                    "domain": _domain_of(url),
                    "authors": authors,
                    "venue": venue,
                    "year": year,
                    "cited_by_count": cited_by,
                    "is_open_access": False,
                }
            )
        return results

    def search_scholar(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        # arXiv is fastest (~0.7s) and open-access on shared cloud IPs; fall back to Crossref.
        arxiv_results = self.search_arxiv(query, limit=limit)
        if arxiv_results:
            return arxiv_results
        return self.search_crossref(query, limit=limit)

    def search_notes(self, query: str, limit: int = 4) -> list[dict[str, Any]]:
        if self.rag_service is None:
            return []
        try:
            total = self.rag_service.chroma_service.count_chunks()
            if total <= 0:
                return []
            chunks = self.rag_service.retrieve_context(question=query, top_k=limit, total_chunks=total)
        except Exception:
            return []
        out: list[dict[str, Any]] = []
        for ch in chunks:
            meta = ch.get("metadata") or {}
            out.append(
                {
                    "filename": str(meta.get("filename") or "Study Note"),
                    "page_number": int(meta.get("page_number") or 1),
                    "similarity": round(float(ch.get("similarity") or 0.0), 3),
                    "excerpt": str(ch.get("text") or "").strip()[:320],
                }
            )
        return out

    def suggest(self, query: str, limit: int = 6) -> list[str]:
        q = query.strip()
        if len(q) < 2:
            return []
        data = self._get_json(
            "wikipedia",
            "https://en.wikipedia.org/w/api.php",
            {
                "action": "opensearch",
                "search": q,
                "limit": max(1, min(10, limit)),
                "namespace": 0,
                "format": "json",
            },
        )
        if isinstance(data, list) and len(data) >= 2 and isinstance(data[1], list):
            return [str(s).strip() for s in data[1] if str(s).strip()][:limit]
        return []

    def _build_default_follow_ups(self, query: str) -> list[str]:
        clean = query.strip().rstrip("?.!")
        if not clean:
            return []
        return [
            f"Explain {clean} like I'm a beginner",
            f"Key exam questions about {clean}",
            f"Real-world examples of {clean}",
        ]

    def _synthesize_ai_answer(
        self,
        *,
        query: str,
        mode: str,
        history: list[dict[str, str]],
        web_results: list[dict[str, str]],
        scholar_results: list[dict[str, Any]],
        note_results: list[dict[str, Any]],
        memory_context: str = "",
    ) -> tuple[str, str, str]:
        """Return (ai_markdown, provider_label, error_message)."""
        cfg = _request_ai_config_var.get()
        provider_label = cfg.provider or "auto"
        if not self.gemini_service.is_configured():
            return (
                "",
                provider_label,
                "No AI engine connected yet. Showing live discovery results below — connect a free AI key in Study Hub to unlock AI Overview & Chat.",
            )

        context_lines: list[str] = []
        for idx, r in enumerate(note_results[:4], start=1):
            context_lines.append(f"[Note {idx}: {r['filename']} p.{r['page_number']}] {r['excerpt']}")
        for idx, r in enumerate(web_results[:6], start=1):
            context_lines.append(f"[Web {idx}: {r['title']} ({r['domain']})] {r['snippet']}")
        for idx, r in enumerate(scholar_results[:4], start=1):
            auth = ", ".join(r.get("authors") or [])
            context_lines.append(f"[Paper {idx}: {r['title']} ({r.get('year') or 'n.d.'}) {auth}]")

        history_lines: list[str] = []
        for turn in history[-6:]:
            role = str(turn.get("role") or "user").strip().lower()
            content = str(turn.get("content") or "").strip()[:1200]
            if content:
                label = "User" if role == "user" else "Assistant"
                history_lines.append(f"{label}: {content}")

        mode_instruction = {
            "chat": "Respond like a helpful, knowledgeable, conversational AI tutor (similar to Gemini or ChatGPT). Be direct, structured, and accurate.",
            "scholar": "Focus on academic rigor, core mechanisms, research findings, and cite relevant papers from the context.",
            "notes": "Prioritize the user's uploaded Study Notes excerpts and clearly cite filenames and page numbers.",
        }.get(
            mode,
            "Provide a crisp Google 'AI Overview' style answer: start with a 2-sentence direct answer, then use concise bullet points, key takeaways, and inline citations like [Web 1] or [Note 1] when grounded in the context.",
        )

        prompt_parts = [
            "You are SDA (Study & Discovery AI), an expert study assistant and web discovery copilot.",
            mode_instruction,
            "Match the language of the user's query accurately (English, Hindi, Gujarati, Marathi, Tamil, Telugu, Bengali, Spanish, French, Arabic, Hinglish, etc.). Use clean Markdown (headings, bullets, code blocks if useful). Do not invent URLs.",
        ]
        if memory_context.strip():
            prompt_parts.append(memory_context.strip())
        if history_lines:
            prompt_parts.append("Recent conversation:\n" + "\n".join(history_lines))
        if context_lines:
            prompt_parts.append("Retrieved discovery context:\n" + "\n".join(context_lines))
        prompt_parts.append(f"User query: {query}")

        try:
            answer = self.gemini_service.generate_text("\n\n".join(prompt_parts), temperature=0.35)
            return answer.strip(), provider_label, ""
        except GeminiConfigurationError as exc:
            return "", provider_label, str(exc)
        except Exception as exc:
            return "", provider_label, f"AI overview unavailable right now: {exc}"

    def discover(
        self,
        *,
        query: str,
        mode: str = "all",
        history: list[dict[str, str]] | None = None,
        memory_context: str = "",
    ) -> dict[str, Any]:
        started = time.perf_counter()
        clean_query = query.strip()[:500]
        clean_mode = mode.lower().strip()
        if clean_mode not in ("all", "web", "chat", "notes", "scholar"):
            clean_mode = "all"
        safe_history = history if isinstance(history, list) else []

        web_results: list[dict[str, str]] = []
        scholar_results: list[dict[str, Any]] = []
        note_results: list[dict[str, Any]] = []

        fetch_web = clean_mode in ("all", "web")
        fetch_scholar = clean_mode in ("all", "scholar")
        fetch_notes = clean_mode in ("all", "notes", "chat")

        with ThreadPoolExecutor(max_workers=4) as pool:
            f_wiki = pool.submit(self.search_wikipedia, clean_query, 5) if fetch_web else None
            f_ddg = pool.submit(self.search_duckduckgo, clean_query, 4) if fetch_web else None
            f_scholar = pool.submit(self.search_scholar, clean_query, 5) if fetch_scholar else None
            f_notes = pool.submit(self.search_notes, clean_query, 4) if fetch_notes else None

            seen_urls: set[str] = set()
            if f_ddg:
                for item in f_ddg.result():
                    if item["url"] not in seen_urls:
                        seen_urls.add(item["url"])
                        web_results.append(item)
            if f_wiki:
                for item in f_wiki.result():
                    if item["url"] not in seen_urls:
                        seen_urls.add(item["url"])
                        web_results.append(item)
            if f_scholar:
                scholar_results = f_scholar.result()
            if f_notes:
                note_results = f_notes.result()

        ai_overview, ai_provider, ai_error = self._synthesize_ai_answer(
            query=clean_query,
            mode=clean_mode,
            history=safe_history,
            web_results=web_results,
            scholar_results=scholar_results,
            note_results=note_results,
            memory_context=memory_context,
        )

        return {
            "query": clean_query,
            "mode": clean_mode,
            "ai_overview": ai_overview,
            "ai_provider": ai_provider,
            "ai_error": ai_error,
            "web_results": web_results,
            "scholar_results": scholar_results,
            "note_results": note_results,
            "follow_ups": self._build_default_follow_ups(clean_query),
            "total_sources": len(web_results) + len(scholar_results) + len(note_results),
            "latency_ms": round((time.perf_counter() - started) * 1000.0, 1),
        }
