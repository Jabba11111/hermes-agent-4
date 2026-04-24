"""CLI om KVK-bedrijven zonder website te vinden in een postcode range.

Voorbeeld:
    python main.py --from 1011 --to 1019 --out amsterdam-centrum.csv
    python main.py --from 1000 --to 1099 --only-main --out amsterdam.csv

Vereist: KVK_API_KEY in .env of als env var.
"""

from __future__ import annotations

import argparse
import csv
import logging
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from kvk_client import KvkClient, Vestiging
from website_checker import WebsiteChecker

log = logging.getLogger("kvk_no_website")

# Amsterdam postcodes liggen (grofweg) in 1000-1109.
DEFAULT_FROM = 1000
DEFAULT_TO = 1109

CSV_FIELDS = [
    "kvk_nummer",
    "vestigingsnummer",
    "handelsnaam",
    "type",
    "straatnaam",
    "huisnummer",
    "postcode",
    "plaats",
    "website_gevonden",
    "website",
    "detectie_methode",
]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Vind KVK-bedrijven zonder (detecteerbare) website in een postcode range.",
    )
    p.add_argument("--from", dest="pc_from", type=int, default=DEFAULT_FROM,
                   help=f"Eerste postcode (4 cijfers), standaard {DEFAULT_FROM}")
    p.add_argument("--to", dest="pc_to", type=int, default=DEFAULT_TO,
                   help=f"Laatste postcode (4 cijfers), standaard {DEFAULT_TO}")
    p.add_argument("--out", type=Path, default=Path("kvk-zonder-website.csv"),
                   help="CSV-bestand waarin resultaten worden weggeschreven")
    p.add_argument("--only-main", action="store_true",
                   help="Alleen hoofdvestigingen meenemen")
    p.add_argument("--include-with-website", action="store_true",
                   help="Schrijf ook bedrijven mét website naar de CSV (met vlag)")
    p.add_argument("--sleep", type=float, default=0.2,
                   help="Pauze (sec) tussen website-checks, tegen rate limits")
    p.add_argument("--env", choices=["test", "live"], default=None,
                   help="Override KVK_ENV uit .env")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args()


def setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def format_postcode(n: int) -> str:
    return f"{n:04d}"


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
        "kvk_nummer": vestiging.kvk_nummer,
        "vestigingsnummer": vestiging.vestigingsnummer or "",
        "handelsnaam": vestiging.handelsnaam,
        "type": vestiging.type,
        "straatnaam": vestiging.straatnaam or "",
        "huisnummer": vestiging.huisnummer or "",
        "postcode": vestiging.postcode or "",
        "plaats": vestiging.plaats or "",
        "website_gevonden": "ja" if result.has_website else "nee",
        "website": result.website or "",
        "detectie_methode": result.method,
    })
    return True


def main() -> int:
    load_dotenv()
    args = parse_args()
    setup_logging(args.verbose)

    api_key = os.getenv("KVK_API_KEY")
    if not api_key:
        print("KVK_API_KEY niet gezet. Zet hem in .env of als env var.", file=sys.stderr)
        return 2

    env = args.env or os.getenv("KVK_ENV", "test")

    if args.pc_from > args.pc_to:
        print("--from moet kleiner of gelijk aan --to zijn.", file=sys.stderr)
        return 2

    args.out.parent.mkdir(parents=True, exist_ok=True)

    total_seen = 0
    total_written = 0
    seen_keys: set[tuple[str, str]] = set()  # de KVK-API geeft soms duplicates

    with (
        KvkClient(api_key, env=env) as kvk,
        WebsiteChecker() as checker,
        args.out.open("w", encoding="utf-8", newline="") as fh,
    ):
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()

        for pc in range(args.pc_from, args.pc_to + 1):
            postcode = format_postcode(pc)
            log.info("Zoeken in postcode %s ...", postcode)
            count_pc = 0
            try:
                for vestiging in kvk.zoek_op_postcode(
                    postcode, alleen_hoofdvestigingen=args.only_main,
                ):
                    key = (vestiging.kvk_nummer, vestiging.vestigingsnummer or "")
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)

                    count_pc += 1
                    total_seen += 1

                    if process_vestiging(
                        vestiging, checker, writer,
                        include_with_website=args.include_with_website,
                    ):
                        total_written += 1
                        fh.flush()  # tussentijds persisteren bij lange runs

                    if args.sleep > 0:
                        time.sleep(args.sleep)
            except Exception as e:
                log.exception("Postcode %s mislukt: %s", postcode, e)
                continue
            log.info("  %s vestigingen verwerkt in %s", count_pc, postcode)

    log.info(
        "Klaar. %s bedrijven bekeken, %s regels weggeschreven naar %s.",
        total_seen, total_written, args.out,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
