"""Real academic paper discovery via arXiv API and live RSS feeds."""

import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple
import urllib.parse

import feedparser
import httpx

from app.config import DEFAULT_RSS_FEEDS

ARXIV_API_URL = "https://export.arxiv.org/api/query"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def _parse_date_cutoff(date_range: str) -> datetime | None:
    now = datetime.now(timezone.utc)
    if date_range == "last_month":
        return now - timedelta(days=30)
    if date_range == "last_year":
        return now - timedelta(days=365)
    if date_range == "last_3_years":
        return now - timedelta(days=365 * 3)
    return None


def _compute_relevance(paper: Dict[str, Any], topic: str, keywords: str) -> float:
    text = f"{paper.get('title', '')} {paper.get('abstract', '')} {paper.get('authors', '')}".lower()
    terms = [
        t.strip().lower()
        for t in re.split(r"[,\s]+", f"{topic} {keywords}")
        if len(t.strip()) > 2
    ]
    if not terms:
        return 0.5
    unique_terms = list(dict.fromkeys(terms))
    hits = sum(1 for t in unique_terms if t in text)
    title_hits = sum(1 for t in unique_terms if t in (paper.get("title", "").lower()))
    score = min(0.99, round(0.25 + 0.55 * (hits / len(unique_terms)) + 0.2 * min(1.0, title_hits / 3), 2))
    return score


async def fetch_arxiv_papers(
    topic: str,
    keywords: str = "",
    category: str = "",
    max_results: int = 10,
) -> List[Dict[str, Any]]:
    query_parts = []
    combined = " ".join([topic.strip(), keywords.replace(",", " ").strip()]).strip()
    if combined:
        tokens = [t for t in combined.split() if len(t) > 1][:8]
        term_expr = " AND ".join(f"all:{t}" for t in tokens) if len(tokens) <= 3 else " OR ".join(f"all:{t}" for t in tokens)
        query_parts.append(f"({term_expr})")
    if category:
        query_parts.append(f"cat:{category.strip()}")

    search_query = " AND ".join(query_parts) if query_parts else "all:artificial intelligence"
    params = {
        "search_query": search_query,
        "start": 0,
        "max_results": min(max_results * 2, 40),
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    url = f"{ARXIV_API_URL}?{urllib.parse.urlencode(params)}"

    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        resp = await client.get(url, headers={"User-Agent": "StudyPilotAI/1.0"})
        resp.raise_for_status()

    root = ET.fromstring(resp.text)
    papers: List[Dict[str, Any]] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        title_el = entry.find("atom:title", ATOM_NS)
        summary_el = entry.find("atom:summary", ATOM_NS)
        pub_el = entry.find("atom:published", ATOM_NS)
        id_el = entry.find("atom:id", ATOM_NS)

        title = re.sub(r"\s+", " ", (title_el.text or "")).strip() if title_el is not None else ""
        if not title:
            continue
        abstract = re.sub(r"\s+", " ", (summary_el.text or "")).strip() if summary_el is not None else ""
        published = (pub_el.text or "")[:10] if pub_el is not None else ""
        entry_url = (id_el.text or "").strip() if id_el is not None else ""

        authors = []
        for a in entry.findall("atom:author", ATOM_NS):
            name_el = a.find("atom:name", ATOM_NS)
            if name_el is not None and name_el.text:
                authors.append(name_el.text.strip())

        pdf_url = ""
        for link in entry.findall("atom:link", ATOM_NS):
            if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
                pdf_url = link.attrib.get("href", "")
                break
        if not pdf_url and "arxiv.org/abs/" in entry_url:
            pdf_url = entry_url.replace("/abs/", "/pdf/") + ".pdf"

        cats = [
            c.attrib.get("term", "")
            for c in entry.findall("atom:category", ATOM_NS)
            if c.attrib.get("term")
        ]

        papers.append({
            "title": title,
            "authors": ", ".join(authors),
            "abstract": abstract,
            "published_date": published,
            "source": "arXiv",
            "url": entry_url,
            "pdf_url": pdf_url,
            "tags": cats[:5],
        })
    return papers


async def fetch_rss_papers(
    topic: str,
    keywords: str = "",
    feed_urls: List[str] | None = None,
) -> List[Dict[str, Any]]:
    urls = feed_urls or DEFAULT_RSS_FEEDS
    papers: List[Dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        for feed_url in urls[:4]:
            try:
                resp = await client.get(feed_url, headers={"User-Agent": "StudyPilotAI/1.0"})
                if resp.status_code != 200:
                    continue
                parsed = feedparser.parse(resp.text)
                feed_title = parsed.feed.get("title", "Academic RSS")
                for item in parsed.entries[:20]:
                    title = re.sub(r"\s+", " ", item.get("title", "")).strip()
                    summary = re.sub(r"<[^>]+>", " ", item.get("summary", item.get("description", "")))
                    summary = re.sub(r"\s+", " ", summary).strip()
                    if not title:
                        continue
                    link = item.get("link", "")
                    published = ""
                    if item.get("published_parsed"):
                        dt = datetime(*item.published_parsed[:6])
                        published = dt.strftime("%Y-%m-%d")
                    else:
                        published = datetime.now(timezone.utc).strftime("%Y-%m-%d")

                    pdf_url = link.replace("/abs/", "/pdf/") + ".pdf" if "arxiv.org/abs/" in link else ""
                    author = item.get("author", "")
                    papers.append({
                        "title": title,
                        "authors": author or "See source publication",
                        "abstract": summary,
                        "published_date": published,
                        "source": f"RSS ({feed_title[:24]})",
                        "url": link,
                        "pdf_url": pdf_url,
                        "tags": [w.strip() for w in topic.split()[:3] if len(w) > 2],
                    })
            except Exception:
                continue
    return papers


async def discover_research(
    topic: str,
    keywords: str = "",
    category: str = "",
    date_range: str = "last_year",
    max_results: int = 8,
    source: str = "both",
    feed_urls: List[str] | None = None,
) -> Dict[str, Any]:
    plan = [
        f"Understand research intent for topic: '{topic}'",
        f"Construct structured query with keywords: '{keywords or 'none'}' and category: '{category or 'all'}'",
    ]
    raw_papers: List[Dict[str, Any]] = []
    sources_queried: List[str] = []
    errors: List[str] = []

    if source in ("both", "arxiv"):
        plan.append("Query live arXiv Atom API for matching preprints")
        try:
            arxiv_items = await fetch_arxiv_papers(topic, keywords, category, max_results=max_results)
            raw_papers.extend(arxiv_items)
            sources_queried.append("arXiv API")
        except Exception as exc:
            errors.append(f"arXiv API error: {exc}")

    if source in ("both", "rss"):
        plan.append("Scan configured academic RSS publication feeds")
        try:
            rss_items = await fetch_rss_papers(topic, keywords, feed_urls=feed_urls)
            raw_papers.extend(rss_items)
            sources_queried.append("Academic RSS")
        except Exception as exc:
            errors.append(f"RSS feed error: {exc}")

    plan.append("Deduplicate papers by normalized title and canonical URL")
    seen_titles = set()
    seen_urls = set()
    deduped: List[Dict[str, Any]] = []
    for p in raw_papers:
        nt = normalize_title(p["title"])
        u = (p.get("url") or "").strip().lower()
        if nt in seen_titles or (u and u in seen_urls):
            continue
        seen_titles.add(nt)
        if u:
            seen_urls.add(u)
        deduped.append(p)

    duplicates_removed = len(raw_papers) - len(deduped)

    cutoff = _parse_date_cutoff(date_range)
    if cutoff:
        filtered = []
        for p in deduped:
            pub = p.get("published_date", "")
            try:
                dt = datetime.strptime(pub[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
                if dt >= cutoff:
                    filtered.append(p)
            except Exception:
                filtered.append(p)
        if filtered:
            deduped = filtered

    plan.append("Score and rank papers by topic & keyword relevance")
    for p in deduped:
        p["relevance_score"] = _compute_relevance(p, topic, keywords)

    deduped.sort(key=lambda x: x["relevance_score"], reverse=True)
    final_papers = deduped[:max_results]

    return {
        "search_plan": plan,
        "papers": final_papers,
        "total_raw": len(raw_papers),
        "duplicates_removed": duplicates_removed,
        "sources_queried": sources_queried,
        "errors": errors,
    }
