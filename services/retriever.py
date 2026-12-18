import os
import uuid
import requests
import chromadb
from sentence_transformers import SentenceTransformer

# Load embedding model once at module import
_embedder = None


def _get_embedder():
    global _embedder
    if _embedder is None:
        _embedder = SentenceTransformer("all-MiniLM-L6-v2")
    return _embedder


def _search_wikipedia(query: str, limit: int = 3) -> list[dict]:
    """Query the free Wikipedia API for relevant article summaries."""
    results = []
    try:
        resp = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": limit,
                "format": "json",
            },
            headers={"User-Agent": "InfoVerify/1.0 (Academic Research Project)"},
            timeout=10,
        )
        resp.raise_for_status()
        search_hits = resp.json().get("query", {}).get("search", [])

        for hit in search_hits:
            title = hit.get("title", "")
            page_url = f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}"
            # Fetch summary extract for the page
            sum_resp = requests.get(
                f"https://en.wikipedia.org/api/rest_v1/page/summary/{title.replace(' ', '_')}",
                headers={"User-Agent": "InfoVerify/1.0 (Academic Research Project)"},
                timeout=10,
            )
            if sum_resp.status_code == 200:
                data = sum_resp.json()
                extract = data.get("extract", "").strip()
                if extract:
                    results.append(
                        {
                            "source_name": f"Wikipedia: {title}",
                            "source_url": page_url,
                            "snippet": extract[:600],
                            "published_date": data.get("timestamp", "Unknown"),
                        }
                    )
    except Exception:
        pass
    return results


def _search_duckduckgo(query: str, limit: int = 4) -> list[dict]:
    """Query DuckDuckGo for web snippets (free, no API key required)."""
    results = []
    try:
        from duckduckgo_search import DDGS

        with DDGS() as ddgs:
            for item in ddgs.text(query, max_results=limit):
                body = (item.get("body") or "").strip()
                href = (item.get("href") or "").strip()
                title = (item.get("title") or "Web Source").strip()
                if body and href:
                    results.append(
                        {
                            "source_name": title[:200],
                            "source_url": href,
                            "snippet": body[:600],
                            "published_date": "Unknown",
                        }
                    )
    except Exception:
        pass
    return results


def _search_google_fact_check(query: str, limit: int = 3) -> list[dict]:
    """Query Google Fact Check Tools API if an API key is configured."""
    api_key = os.getenv("GOOGLE_FACT_CHECK_API_KEY", "").strip()
    if not api_key:
        return []

    results = []
    try:
        resp = requests.get(
            "https://factchecktools.googleapis.com/v1alpha1/claims:search",
            params={"query": query, "key": api_key, "pageSize": limit},
            timeout=10,
        )
        resp.raise_for_status()
        for claim_obj in resp.json().get("claims", []):
            for review in claim_obj.get("claimReview", []):
                url = review.get("url", "")
                publisher = review.get("publisher", {}).get("name", "Fact Checker")
                rating = review.get("textualRating", "")
                title = review.get("title", "")
                snippet = f"{title} — Rating: {rating}".strip(" —")
                if url and snippet:
                    results.append(
                        {
                            "source_name": publisher,
                            "source_url": url,
                            "snippet": snippet[:600],
                            "published_date": review.get("reviewDate", "Unknown"),
                        }
                    )
    except Exception:
        pass
    return results


def retrieve_evidence(claim_text: str, top_k: int = 4) -> list[dict]:
    """
    Gather candidate evidence from external sources, rank them semantically
    against the claim using SentenceTransformers + ChromaDB, and return top_k.
    """
    candidates = []
    candidates.extend(_search_wikipedia(claim_text, limit=3))
    candidates.extend(_search_duckduckgo(claim_text, limit=4))
    candidates.extend(_search_google_fact_check(claim_text, limit=2))

    if not candidates:
        return []

    # Deduplicate by source_url
    seen_urls = set()
    unique_candidates = []
    for c in candidates:
        if c["source_url"] not in seen_urls:
            seen_urls.add(c["source_url"])
            unique_candidates.append(c)

    embedder = _get_embedder()
    client = chromadb.Client()
    collection = client.create_collection(name=f"ev_{uuid.uuid4().hex[:12]}")

    docs = [c["snippet"] for c in unique_candidates]
    embeddings = embedder.encode(docs).tolist()
    ids = [str(i) for i in range(len(unique_candidates))]

    collection.add(documents=docs, embeddings=embeddings, ids=ids)

    query_embedding = embedder.encode([claim_text]).tolist()
    n_results = min(top_k, len(unique_candidates))
    ranked = collection.query(query_embeddings=query_embedding, n_results=n_results)

    top_evidence = []
    for idx_str in ranked.get("ids", [[]])[0]:
        top_evidence.append(unique_candidates[int(idx_str)])

    return top_evidence
