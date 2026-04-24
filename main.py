"""CLI om bedrijven zonder website te vinden in een postcode-range/patroon.

Data-bron: overheid.io openKVK (https://overheid.io/documentatie/openkvk).

Voorbeelden:
    # Amsterdam centrum (1011-1019), alleen hoofdvestigingen:
    python main.py --from 1011 --to 1019 --only-main --out centrum.csv

    # Een los wildcard-patroon (overheid.io ondersteunt * aan elke kant):
    python main.py --postcode "*XD" --out xd-bedrijven.csv
    python main.py --postcode "1017*" --out 1017.csv

    # Heel Amsterdam:
    python main.py --from 1000 --to 1109 --only-main --out amsterdam.csv
"""

from __future__ import annotations

import argparse
import csv
import logging
import os
import sys
import time
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv() -> None:
        """Fallback als python-dotenv niet geïnstalleerd is."""
        return None

from kvk_client import KvkClient, Vestiging
from website_checker import WebsiteChecker

log = logging.getLogger("kvk_no_website")

DEFAULT_FROM = 1000
DEFAULT_TO = 1109

# Postcode bovenaan zodat het in Excel/CSV-viewer meteen opvalt.
CSV_FIELDS = [
    "postcode",
    "handelsnaam",
    "type",
    "straatnaam",
    "huisnummer",
    "plaats",
    "kvk_nummer",
    "vestigingsnummer",
    "website_gevonden",
    "website",
    "detectie_methode",
]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=(
            "Vind bedrijven zonder (detecteerbare) website in een postcode-range "
            "of via een wildcard-patroon. Bron: overheid.io openKVK."
        ),
    )
    p.add_argument("--from", dest="pc_from", type=int, default=DEFAULT_FROM,
                   help=f"Eerste 4-cijferige postcode in de range (default {DEFAULT_FROM})")
    p.add_argument("--to", dest="pc_to", type=int, default=DEFAULT_TO,
                   help=f"Laatste 4-cijferige postcode in de range (default {DEFAULT_TO})")
    p.add_argument("--postcode", dest="patronen", action="append", default=[],
                   metavar="PATROON",
                   help="Specifiek postcode-patroon (bv. '1017*' of '*XD'). "
                        "Meerdere keren op te geven. Overschrijft --from/--to.")
    p.add_argument("--out", type=Path, default=Path("kvk-zonder-website.csv"),
                   help="CSV-bestand waarin resultaten worden weggeschreven")
    p.add_argument("--only-main", action="store_true",
                   help="Alleen hoofdvestigingen meenemen")
    p.add_argument("--include-with-website", action="store_true",
                   help="Schrijf ook bedrijven mét website naar de CSV (met vlag)")
    p.add_argument("--sleep", type=float, default=0.2,
                   help="Pauze (sec) tussen website-checks")
    p.add_argument("--max-pages", type=int, default=None,
                   help="Maximum aantal API-pagina's per patroon (safety net)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args()


def setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def bepaal_patronen(args: argparse.Namespace) -> list[str]:
    if args.patronen:
        return args.patronen
    if args.pc_from > args.pc_to:
        raise SystemExit("--from moet kleiner of gelijk aan --to zijn.")
    return [f"{n:04d}*" for n in range(args.pc_from, args.pc_to + 1)]


def process_vestiging(
    vestiging: Vestiging,
    checker: WebsiteChecker,
    writer: csv.DictWriter,
    *,
    include_with_website: bool,
) -> bool:
    """Return True als er een regel in de CSV is geschreven."""
    result = checker.check(vestiging.handelsnaam, vestiging.plaats)
    if result.has_website and not include_with_website:
        return False

    writer.writerow({
        "postcode": vestiging.postcode or "",
        "handelsnaam": vestiging.handelsnaam,
        "type": vestiging.type,
        "straatnaam": vestiging.straatnaam or "",
        "huisnummer": vestiging.huisnummer or "",
        "plaats": vestiging.plaats or "",
        "kvk_nummer": vestiging.kvk_nummer,
        "vestigingsnummer": vestiging.vestigingsnummer or "",
        "website_gevonden": "ja" if result.has_website else "nee",
        "website": result.website or "",
        "detectie_methode": result.method,
    })
    return True


def main() -> int:
    load_dotenv()
    args = parse_args()
    setup_logging(args.verbose)

    api_key = os.getenv("OVERHEID_API_KEY") or os.getenv("OVIO_API_KEY")
    if not api_key:
        print(
            "OVERHEID_API_KEY niet gezet. Vraag er één aan op overheid.io "
            "en zet hem in .env of als env var.",
            file=sys.stderr,
        )
        return 2

    patronen = bepaal_patronen(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)

    total_seen = 0
    total_written = 0
    seen_keys: set[tuple[str, str]] = set()

    with (
        KvkClient(api_key) as kvk,
        WebsiteChecker() as checker,
        args.out.open("w", encoding="utf-8", newline="") as fh,
    ):
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()

        for patroon in patronen:
            log.info("Zoeken met patroon %r ...", patroon)
            count_pat = 0
            try:
                for vestiging in kvk.zoek_op_postcode_patroon(
                    patroon,
                    alleen_hoofdvestigingen=args.only_main,
                    max_pages=args.max_pages,
                ):
                    key = (vestiging.kvk_nummer, vestiging.vestigingsnummer or "")
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)

                    count_pat += 1
                    total_seen += 1

                    if process_vestiging(
                        vestiging, checker, writer,
                        include_with_website=args.include_with_website,
                    ):
                        total_written += 1
                        fh.flush()

                    if args.sleep > 0:
                        time.sleep(args.sleep)
            except Exception as e:
                log.exception("Patroon %r mislukt: %s", patroon, e)
                continue
            log.info("  %s bedrijven verwerkt voor %r", count_pat, patroon)

    log.info(
        "Klaar. %s bedrijven bekeken, %s regels weggeschreven naar %s.",
        total_seen, total_written, args.out,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
