# gimages.py

import time
import requests

from .logger import log
from .utils import get_net_settings


def _get_google_creds():
    try:
        from aqt import mw
        cfg = mw.addonManager.getConfig(__name__) or {}
    except Exception:
        cfg = {}
    return (cfg.get("google_api_key") or "").strip(), (cfg.get("google_cx") or "").strip()


def getgimages(query: str):
    """
    Returns a deduplicated list of direct image URLs using Google Custom Search JSON API.
    If credentials are missing, query is empty, or a request fails, returns [].
    """
    query = (query or "").strip()
    if not query:
        return []

    api_key, cx = _get_google_creds()
    if not api_key or not cx:
        log.info("gimages: missing credentials (have_key=%s, have_cx=%s); returning []", bool(api_key), bool(cx))
        return []

    timeout_s, max_retries, backoff_base_s = get_net_settings()
    base = "https://www.googleapis.com/customsearch/v1"
    params = {
        "key": api_key,
        "cx": cx,
        "q": query,
        "searchType": "image",
        "safe": "active",
        "num": 10,  # API limit per request
    }
    log.debug("gimages: request query=%r timeout=%.1fs retries=%d", query, timeout_s, max_retries)

    for attempt in range(max_retries + 1):
        try:
            r = requests.get(base, params=params, timeout=timeout_s)
            r.raise_for_status()
            data = r.json()
            if not isinstance(data, dict):
                return []
            items = data.get("items") or []
            if not isinstance(items, list):
                return []
            urls = []
            seen = set()
            for it in items:
                if not isinstance(it, dict):
                    continue
                link = it.get("link")
                if isinstance(link, str) and link.strip() and link.strip() not in seen:
                    clean_link = link.strip()
                    seen.add(clean_link)
                    urls.append(clean_link)
            log.info("gimages: ok query=%r count=%d", query, len(urls))
            return urls
        except requests.exceptions.Timeout:
            log.warning("gimages: timeout query=%r attempt=%d/%d", query, attempt, max_retries)
            if attempt < max_retries:
                time.sleep(backoff_base_s * (2 ** attempt))
                continue
            return []
        except Exception as exc:
            log.warning("gimages: giving up query=%r err=%r", query, exc)
            return []
    return []
