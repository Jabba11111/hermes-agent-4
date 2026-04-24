# kvk-zonder-website

CLI-tool die via de **KVK Handelsregister API** bedrijven in een opgegeven
postcode-range ophaalt en per bedrijf detecteert of er (waarschijnlijk) een
website is. Bedrijven zonder detecteerbare website worden naar een CSV
geschreven — handig als leadslijst voor bijvoorbeeld webdesign-uitreach in
de regio Amsterdam.

## Wat je moet weten voordat je begint

1. **De KVK API geeft geen website-veld terug.** Het Handelsregister
   registreert adres-, vestigings- en eigendomsinformatie, maar geen URLs.
   Deze tool leidt daarom zelf af of er een website is, via:
   - een DNS + HTTP check op gokdomeinen (`bedrijfsnaam.nl`, `.com`,
     `.eu`, `.amsterdam`);
   - een fallback-zoekopdracht op DuckDuckGo, waarbij bekende directories
     (KVK, LinkedIn, Facebook, Goudengids, etc.) worden uitgefilterd.
2. **Dit is een heuristiek, geen waarheid.** Generieke bedrijfsnamen geven
   onvermijdelijk false positives/negatives. Gebruik de output als
   *indicatie*, niet als feit.
3. **Je hebt een KVK API key nodig.** Vraag er één aan op
   [developers.kvk.nl](https://developers.kvk.nl/). De test-omgeving is
   gratis en geschikt om het script mee uit te proberen; voor echte data
   heb je de live-key nodig (abonnement).
4. **Respecteer rate limits.** De KVK API heeft strikte limieten (test:
   enkele honderden requests/dag). Grote ranges kunnen dagen duren — zie
   tip onderaan.

## Installatie

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# vul KVK_API_KEY in .env
```

## Gebruik

```bash
# Heel Amsterdam (1000–1109), alleen hoofdvestigingen:
python main.py --from 1000 --to 1109 --only-main --out amsterdam.csv

# Alleen Amsterdam-centrum (1011–1019):
python main.py --from 1011 --to 1019 --out centrum.csv

# Inclusief bedrijven die wél een website hebben (met vlag in CSV):
python main.py --from 1011 --to 1013 --include-with-website --out centrum-full.csv

# Live KVK-omgeving (vereist productie-key):
python main.py --from 1011 --to 1012 --env live --out centrum-live.csv
```

### Alle vlaggen

| Vlag | Default | Omschrijving |
|---|---|---|
| `--from` | `1000` | Eerste 4-cijferige postcode in de range |
| `--to` | `1109` | Laatste 4-cijferige postcode in de range |
| `--out` | `kvk-zonder-website.csv` | Output-CSV |
| `--only-main` | off | Alleen hoofdvestigingen (geen neven, geen losse rechtspersonen) |
| `--include-with-website` | off | Ook bedrijven mét website wegschrijven (met `website_gevonden=ja`) |
| `--sleep` | `0.2` | Pauze (sec) tussen website-checks |
| `--env` | `test` | KVK-omgeving: `test` of `live` |
| `-v` | off | Debug-logging |

## Output

CSV met de volgende kolommen:

```
kvk_nummer, vestigingsnummer, handelsnaam, type,
straatnaam, huisnummer, postcode, plaats,
website_gevonden, website, detectie_methode
```

`detectie_methode` is één van:
- `dns` — een kandidaat-domein (bedrijfsnaam.nl etc.) bestaat én serveert HTML
- `search` — DuckDuckGo gaf een niet-directory resultaat terug
- `none` — niks gevonden → waarschijnlijk geen website

## Postcode-ranges voor Amsterdam

| Gebied | Range |
|---|---|
| Centrum | 1011–1019 |
| West | 1051–1059 |
| Oud-Zuid | 1071–1083 |
| Oost | 1091–1099 |
| Noord | 1021–1039 |
| Zuidoost | 1101–1108 |
| Nieuw-West | 1060–1069 |
| *Heel Amsterdam (grofweg)* | 1000–1109 |

## Tips voor grote runs

- Begin altijd klein (1 postcode) om zeker te zijn dat je KVK-key werkt.
- Draai de tool in batches per deelgebied — bij een crash/rate-limit hoef
  je dan alleen de mislukte batch opnieuw te doen.
- Het script `flush()`t na elke schrijfregel, dus de CSV is tussentijds
  bruikbaar bij een harde afbreking.
- Voor serieuze leadslijsten: sanity-check een steekproef handmatig voordat
  je de hele lijst in gebruik neemt.

## Juridisch

KVK-data gebruiken voor direct marketing is aan regels gebonden. Check
[de KVK-voorwaarden](https://www.kvk.nl/voorwaarden/) en houd je aan de
AVG/telecomwet voor ongevraagde benadering (Bel-me-niet, opt-in e-mail,
etc.). Deze tool is een hulpmiddel; de juridische verantwoordelijkheid
voor wat je met de output doet ligt bij jou.
