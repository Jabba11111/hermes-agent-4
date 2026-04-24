"""Detecteert of een bedrijf een website heeft.

Aanpak (in volgorde, stopt zodra er iets gevonden wordt):
1. DNS / HTTP-check op kandidaat-domeinen afgeleid van de handelsnaam
   (slug.nl, slug.com, slug-plaats.nl ...).
2. Fallback: DuckDuckGo HTML-zoekopdracht op "<naam> <plaats>"; als er
   een resultaat is dat niet tot een bekende directory hoort (KVK, LinkedIn,
   Facebook, Google Maps, telefoonboek, etc.) beschouwen we dat als een
   website.

Let op: dit blijft een heuristiek. Verwacht false positives/negatives,
vooral bij generieke bedrijfsnamen.
"""

from __future__ import annotations

import logging
import re
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)

# Domeinen die we negeren als "eigen website" — dit zijn directories/social.
DIRECTORY_DOMAINS = {
    "kvk.nl", "linkedin.com", "facebook.com", "instagram.com", "twitter.com",
    "x.com", "youtube.com", "google.com", "google.nl", "maps.google.com",
    "goudengids.nl", "telefoonboek.nl", "openingstijden.nl", "detelefoongids.nl",
    "bedrijvenpagina.nl", "bedrijf.nl", "companyinfo.nl", "drimble.nl",
    "wikipedia.org", "yelp.com", "tripadvisor.nl", "tripadvisor.com",
    "bol.com", "marktplaats.nl", "funda.nl", "indeed.com", "glassdoor.com",
    "pinterest.com", "tiktok.com",
}

TLDS = (".nl", ".com", ".eu", ".amsterdam")


@dataclass
class WebsiteResult:
    has_website: bool
    website: str | None
    method: str  # "dns", "search", "none"


def _slugify(naam: str) -> str:
    naam = naam.lower()
    # haal juridische vormen weg — die maken de domeinnaam zelden uit
    naam = re.sub(
        r"\b(b\.?v\.?|n\.?v\.?|v\.?o\.?f\.?|c\.?v\.?|stichting|eenmanszaak|holding)\b",
        "",
        naam,
    )
    naam = re.sub(r"[^a-z0-9]+", "", naam)
    return naam


class WebsiteChecker:
    def __init__(self, timeout: float = 5.0, user_agent: str | None = None):
        self._http = httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={
                "User-Agent": user_agent
                or "Mozilla/5.0 (compatible; kvk-website-check/1.0)"
            },
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "WebsiteChecker":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def check(self, handelsnaam: str, plaats: str | None = None) -> WebsiteResult:
        slug = _slugify(handelsnaam)
        if len(slug) < 3:
            # te generiek om een betrouwbare domein-gok te doen
            return self._search_fallback(handelsnaam, plaats)

        for tld in TLDS:
            domain = f"{slug}{tld}"
            url = self._domain_has_site(domain)
            if url:
                return WebsiteResult(True, url, "dns")

        return self._search_fallback(handelsnaam, plaats)

    def _domain_has_site(self, domain: str) -> str | None:
        try:
            socket.gethostbyname(domain)
        except socket.gaierror:
            return None

        for scheme in ("https", "http"):
            url = f"{scheme}://{domain}"
            try:
                r = self._http.get(url)
            except httpx.HTTPError:
                continue
            if r.status_code < 400 and len(r.text) > 200:
                return str(r.url)
        return None

    def _search_fallback(
        self, handelsnaam: str, plaats: str | None
    ) -> WebsiteResult:
        query = handelsnaam if not plaats else f"{handelsnaam} {plaats}"
        try:
            r = self._http.get(
                "https://duckduckgo.com/html/",
                params={"q": query, "kl": "nl-nl"},
            )
            r.raise_for_status()
        except httpx.HTTPError as e:
            log.debug("DuckDuckGo search failed for %r: %s", query, e)
            return WebsiteResult(False, None, "none")

        # DuckDuckGo's HTML-endpoint gebruikt result__url class; we pakken
        # alle externe links en filteren directories eruit.
        links = re.findall(r'href="(https?://[^"]+)"', r.text)
        for link in links:
            host = urlparse(link).hostname or ""
            host = host.lstrip("www.")
            if not host or host.endswith("duckduckgo.com"):
                continue
            # check tegen directory set (zowel exact als subdomein)
            if any(host == d or host.endswith("." + d) for d in DIRECTORY_DOMAINS):
                continue
            return WebsiteResult(True, link, "search")

        return WebsiteResult(False, None, "none")
