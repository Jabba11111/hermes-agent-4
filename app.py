"""Streamlit GUI voor KVK bedrijven zonder website.

Start met:
    streamlit run app.py
"""

from __future__ import annotations

import os
import time

import pandas as pd
import streamlit as st

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # python-dotenv is optioneel; API key kan ook in de sidebar.

from kvk_client import KvkClient
from website_checker import WebsiteChecker

st.set_page_config(
    page_title="KVK bedrijven zonder website",
    page_icon="🏢",
    layout="wide",
)

st.title("KVK bedrijven zonder website")
st.caption(
    "Bron: overheid.io openKVK — website-detectie via DNS-probe + DuckDuckGo fallback. "
    "Output is een heuristiek, niet de waarheid."
)

# ------------------------------------------------------------------ Sidebar

with st.sidebar:
    st.header("Instellingen")

    env_key = os.getenv("OVERHEID_API_KEY") or os.getenv("OVIO_API_KEY") or ""
    api_key = st.text_input(
        "overheid.io API key",
        value=env_key,
        type="password",
        help="Vraag aan op https://overheid.io/ (heeft gratis tier).",
    )
    if env_key:
        st.caption("Key geladen uit `.env`.")

    st.divider()
    mode = st.radio(
        "Zoekmodus",
        ["Postcode-range", "Wildcard-patroon"],
        horizontal=True,
    )

    if mode == "Postcode-range":
        col_a, col_b = st.columns(2)
        with col_a:
            pc_from = st.number_input("Van", 1000, 9999, 1011, step=1)
        with col_b:
            pc_to = st.number_input("Tot", 1000, 9999, 1019, step=1)
        if pc_from > pc_to:
            st.error("'Van' moet ≤ 'Tot' zijn.")
            patterns: list[str] = []
        else:
            patterns = [f"{n:04d}*" for n in range(int(pc_from), int(pc_to) + 1)]
        with st.expander("Voorbeelden Amsterdam"):
            st.markdown(
                "- Centrum: **1011–1019**\n"
                "- Noord: **1021–1039**\n"
                "- West: **1051–1059**\n"
                "- Nieuw-West: **1060–1069**\n"
                "- Oud-Zuid: **1071–1083**\n"
                "- Oost: **1091–1099**\n"
                "- Zuidoost: **1101–1108**\n"
                "- Heel Amsterdam: **1000–1109**"
            )
    else:
        pattern_input = st.text_area(
            "Patroon(en), één per regel",
            value="1017*",
            help="Wildcards mogen aan elke kant: `1017*`, `*XD`, `10*XD`.",
        )
        patterns = [p.strip() for p in pattern_input.splitlines() if p.strip()]

    st.divider()
    only_main = st.checkbox("Alleen hoofdvestigingen", value=True)
    include_with_website = st.checkbox(
        "Ook bedrijven mét website tonen", value=False,
        help="Handig om te zien wat er wél gedetecteerd wordt.",
    )
    sleep = st.slider(
        "Pauze tussen website-checks (sec)",
        0.0, 1.0, 0.2, 0.05,
        help="Lager = sneller, maar grotere kans op IP-blokkades door DuckDuckGo.",
    )
    max_per_pattern = st.number_input(
        "Max bedrijven per patroon (0 = geen limiet)",
        0, 100000, 500, step=50,
        help="Veiligheidsnet bij heel brede patronen.",
    )

# ------------------------------------------------------------------ Hoofdpaneel

col1, col2 = st.columns([1, 3])
with col1:
    start = st.button("🔍 Zoek bedrijven", type="primary", use_container_width=True)
with col2:
    if patterns:
        st.write(f"**{len(patterns)}** patroon(en) actief: `{', '.join(patterns[:8])}`"
                 f"{' …' if len(patterns) > 8 else ''}")

status_box = st.empty()
progress = st.progress(0.0, text="Wachten op start ...")
metrics_box = st.empty()
table_box = st.empty()
download_box = st.empty()


def run_scan(
    api_key: str,
    patterns: list[str],
    *,
    only_main: bool,
    include_with_website: bool,
    sleep: float,
    max_per_pattern: int,
) -> list[dict]:
    rows: list[dict] = []
    seen: set[tuple[str, str]] = set()
    total_scanned = 0

    def push_metrics():
        c1, c2, c3 = metrics_box.columns(3)
        c1.metric("Bekeken", total_scanned)
        c2.metric("Zonder website", sum(1 for r in rows if r["website_gevonden"] == "nee"))
        c3.metric("Met website", sum(1 for r in rows if r["website_gevonden"] == "ja"))

    with KvkClient(api_key) as kvk, WebsiteChecker() as checker:
        for i, patroon in enumerate(patterns):
            status_box.info(f"Zoeken met patroon `{patroon}` ({i + 1}/{len(patterns)}) ...")
            count = 0
            try:
                for vestiging in kvk.zoek_op_postcode_patroon(
                    patroon, alleen_hoofdvestigingen=only_main,
                ):
                    key = (vestiging.kvk_nummer, vestiging.vestigingsnummer or "")
                    if key in seen:
                        continue
                    seen.add(key)
                    total_scanned += 1

                    result = checker.check(vestiging.handelsnaam, vestiging.plaats)
                    if result.has_website and not include_with_website:
                        count += 1
                        push_metrics()
                    else:
                        rows.append({
                            "postcode": vestiging.postcode or "",
                            "handelsnaam": vestiging.handelsnaam,
                            "type": vestiging.type,
                            "straat": vestiging.straatnaam or "",
                            "huisnr": vestiging.huisnummer or "",
                            "plaats": vestiging.plaats or "",
                            "kvk": vestiging.kvk_nummer,
                            "vestigingsnr": vestiging.vestigingsnummer or "",
                            "website_gevonden": "ja" if result.has_website else "nee",
                            "website": result.website or "",
                            "methode": result.method,
                        })
                        table_box.dataframe(
                            pd.DataFrame(rows),
                            use_container_width=True,
                            hide_index=True,
                        )
                        count += 1
                        push_metrics()

                    if max_per_pattern and count >= max_per_pattern:
                        break
                    if sleep > 0:
                        time.sleep(sleep)
            except Exception as e:
                st.warning(f"Patroon `{patroon}` mislukt: {e}")
                continue

            progress.progress(
                (i + 1) / len(patterns),
                text=f"Patroon {i + 1}/{len(patterns)} klaar",
            )

    return rows


if start:
    if not api_key:
        st.error("Voer eerst een overheid.io API key in (sidebar).")
        st.stop()
    if not patterns:
        st.error("Geen geldige patronen — controleer je range of patroon-invoer.")
        st.stop()

    rows = run_scan(
        api_key,
        patterns,
        only_main=only_main,
        include_with_website=include_with_website,
        sleep=sleep,
        max_per_pattern=int(max_per_pattern),
    )

    zonder = sum(1 for r in rows if r["website_gevonden"] == "nee")
    status_box.success(
        f"Klaar. {len(rows)} regels, waarvan **{zonder}** zonder detecteerbare website."
    )

    if rows:
        csv_bytes = pd.DataFrame(rows).to_csv(index=False).encode("utf-8")
        download_box.download_button(
            "📥 Download CSV",
            csv_bytes,
            file_name="kvk-zonder-website.csv",
            mime="text/csv",
            use_container_width=True,
        )
