"""Client voor de KVK Handelsregister Zoeken API.

Documentatie: https://developers.kvk.nl/documentation/zoeken-api
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Iterator

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

log = logging.getLogger(__name__)

BASE_URLS = {
    "test": "https://api.kvk.nl/test/api/v2",
    "live": "https://api.kvk.nl/api/v2",
}

PAGE_SIZE = 100  # maximum toegestaan door de KVK API


@dataclass
class Vestiging:
    kvk_nummer: str
    vestigingsnummer: str | None
    handelsnaam: str
    type: str  # "hoofdvestiging" / "nevenvestiging" / "rechtspersoon"
    straatnaam: str | None
    huisnummer: str | None
    postcode: str | None
    plaats: str | None

    @classmethod
    def from_resultaat(cls, item: dict) -> "Vestiging":
        adres = (item.get("adres") or {}).get("binnenlandsAdres") or {}
        return cls(
            kvk_nummer=item.get("kvkNummer", ""),
            vestigingsnummer=item.get("vestigingsnummer"),
            handelsnaam=item.get("naam", ""),
            type=item.get("type", ""),
            straatnaam=adres.get("straatnaam"),
            huisnummer=str(adres.get("huisnummer") or ""),
            postcode=adres.get("postcode"),
            plaats=adres.get("plaats"),
        )


class KvkClient:
    def __init__(self, api_key: str, env: str = "test", timeout: float = 30.0):
        if env not in BASE_URLS:
            raise ValueError(f"Onbekende KVK omgeving: {env}")
        self._base_url = BASE_URLS[env]
        self._client = httpx.Client(
            headers={"apikey": api_key, "Accept": "application/json"},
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
    def _get(self, path: str, params: dict) -> dict:
        resp = self._client.get(f"{self._base_url}{path}", params=params)
        # 429 en 5xx triggeren retry; andere fouten gooien we direct door
        if resp.status_code == 429 or resp.status_code >= 500:
            resp.raise_for_status()
        resp.raise_for_status()
        return resp.json()

    def zoek_op_postcode(
        self,
        postcode: str,
        *,
        alleen_hoofdvestigingen: bool = False,
    ) -> Iterator[Vestiging]:
        """Itereer over alle vestigingen in een postcode (4 cijfers of 6-tekens)."""
        pagina = 1
        while True:
            params = {
                "postcode": postcode,
                "pagina": pagina,
                "resultatenPerPagina": PAGE_SIZE,
            }
            if alleen_hoofdvestigingen:
                params["type"] = "hoofdvestiging"

            try:
                data = self._get("/zoeken", params=params)
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 404:
                    return  # geen resultaten voor deze postcode
                raise

            resultaten = data.get("resultaten") or []
            if not resultaten:
                return

            for item in resultaten:
                yield Vestiging.from_resultaat(item)

            totaal = data.get("totaal", 0)
            if pagina * PAGE_SIZE >= totaal:
                return
            pagina += 1
