"""Client voor de overheid.io openKVK API.

Docs: https://overheid.io/documentatie/openkvk

Authenticatie via de header `ovio-api-key`. Queries ondersteunen wildcards
(`1011*`, `*XD`) en kunnen beperkt worden op specifieke velden via
`queryfields[]`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Iterator

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

log = logging.getLogger(__name__)

BASE_URL = "https://api.overheid.io/v3/openkvk"
PAGE_SIZE = 100  # maximum toegestaan door overheid.io

# Overheid.io geeft zonder expliciete fields[] slechts een minimale payload
# (kvknummer + _links). Elk veld / sub-veld dat we willen gebruiken moeten
# we hier aanvragen.
DEFAULT_FIELDS = [
    "naam",
    "handelsnaam",
    "subdossiernummer",
    "bezoeklocatie.straat",
    "bezoeklocatie.huisnummer",
    "bezoeklocatie.huisnummertoevoeging",
    "bezoeklocatie.postcode",
    "bezoeklocatie.plaats",
]


@dataclass
class Vestiging:
    kvk_nummer: str
    vestigingsnummer: str | None   # subdossiernummer bij overheid.io
    handelsnaam: str
    type: str  # "hoofdvestiging" / "nevenvestiging" / "rechtspersoon"
    straatnaam: str | None
    huisnummer: str | None
    postcode: str | None
    plaats: str | None

    @classmethod
    def from_overheid(cls, item: dict) -> "Vestiging":
        bezoek = item.get("bezoeklocatie") or {}
        # Type staat niet als los veld maar is af te leiden uit _links.self.href:
        #   /v3/openkvk/hoofdvestiging-<kvk>-<slug>
        #   /v3/openkvk/nevenvestiging-<kvk>-<slug>
        #   /v3/openkvk/rechtspersoon-<kvk>-<slug>
        href = ((item.get("_links") or {}).get("self") or {}).get("href", "")
        vtype = ""
        for kind in ("hoofdvestiging", "nevenvestiging", "rechtspersoon"):
            if f"/{kind}-" in href:
                vtype = kind
                break

        huisnr = bezoek.get("huisnummer")
        toev = bezoek.get("huisnummertoevoeging")
        huisnr_str = ""
        if huisnr is not None:
            huisnr_str = str(huisnr)
            if toev:
                huisnr_str = f"{huisnr_str} {toev}".strip()

        return cls(
            kvk_nummer=str(item.get("kvknummer", "")),
            vestigingsnummer=item.get("subdossiernummer"),
            handelsnaam=item.get("naam") or item.get("handelsnaam") or "",
            type=vtype,
            straatnaam=bezoek.get("straat") or bezoek.get("straatnaam"),
            huisnummer=huisnr_str or None,
            postcode=bezoek.get("postcode"),
            plaats=bezoek.get("plaats") or bezoek.get("vestigingsplaats"),
        )


class KvkClient:
    """Overheid.io openKVK client. Naam 'KvkClient' behouden voor compat."""

    def __init__(self, api_key: str, timeout: float = 30.0):
        if not api_key:
            raise ValueError("overheid.io API key is verplicht")
        self._client = httpx.Client(
            headers={
                "ovio-api-key": api_key,
                "Accept": "application/hal+json, application/json",
            },
            timeout=timeout,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "KvkClient":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    @retry(
        reraise=True,
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=2, max=16),
        retry=retry_if_exception_type((httpx.TransportError, httpx.HTTPStatusError)),
    )
    def _get(self, url: str, params: dict | None = None) -> dict:
        resp = self._client.get(url, params=params)
        if resp.status_code == 429 or resp.status_code >= 500:
            resp.raise_for_status()
        resp.raise_for_status()
        return resp.json()

    def zoek_op_postcode_patroon(
        self,
        patroon: str,
        *,
        alleen_hoofdvestigingen: bool = False,
        max_pages: int | None = None,
    ) -> Iterator[Vestiging]:
        """Itereer over alle bedrijven met een postcode die matcht op het patroon.

        Ondersteunt wildcards: '1011*', '*XD', '10*XD'.
        """
        url = BASE_URL
        params: dict | None = {
            "query": patroon,
            "queryfields[]": "bezoeklocatie.postcode",
            "fields[]": list(DEFAULT_FIELDS),
            "size": PAGE_SIZE,
        }
        page_num = 0

        while url:
            page_num += 1
            if max_pages is not None and page_num > max_pages:
                log.info("max_pages %s bereikt, stoppen", max_pages)
                return

            data = self._get(url, params=params)
            resultaten = (data.get("_embedded") or {}).get("bedrijf") or []
            if not resultaten:
                return

            if page_num == 1 and resultaten:
                log.debug("Eerste raw item voor patroon %r: %s", patroon, resultaten[0])

            for item in resultaten:
                vestiging = Vestiging.from_overheid(item)
                if alleen_hoofdvestigingen and vestiging.type != "hoofdvestiging":
                    continue
                yield vestiging

            next_link = ((data.get("_links") or {}).get("next") or {}).get("href")
            if not next_link:
                return

            # next_link is een path (bv. "/v3/openkvk?...&page=2"); maak absoluut.
            if next_link.startswith("/"):
                url = f"https://api.overheid.io{next_link}"
            else:
                url = next_link
            params = None  # volgende URL bevat al alle querystring-parameters
