import requests
from bs4 import BeautifulSoup


def scrape_url(url: str) -> dict:
    """Fetch a webpage and extract its title, main text, and publication date."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
    }
    response = requests.get(url, headers=headers, timeout=15)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    # Remove non-content elements
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()

    title = soup.title.string.strip() if soup.title and soup.title.string else "Untitled"

    # Try common meta tags for publication date
    pub_date = None
    date_meta_selectors = [
        ("meta", {"property": "article:published_time"}),
        ("meta", {"name": "pubdate"}),
        ("meta", {"name": "publishdate"}),
        ("meta", {"name": "date"}),
        ("time", {}),
    ]
    for tag_name, attrs in date_meta_selectors:
        found = soup.find(tag_name, attrs=attrs)
        if found:
            pub_date = found.get("content") or found.get("datetime") or found.get_text(strip=True)
            if pub_date:
                break

    paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
    article_text = "\n".join(p for p in paragraphs if len(p) > 20)

    return {
        "title": title,
        "published_date": pub_date or "Unknown",
        "text": article_text,
    }
