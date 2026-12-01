# Experimental Climate-to-Hydrology Situational Awareness Dashboard

[Open the dashboard](https://andreworrison-cloud.github.io/wpc-climate-to-hydrology-dashboard/)

Observed climate drivers, ocean conditions, source forecast guidance and historical precipitation/FFW/LSR research for forecaster situational awareness and evaluation. The on-screen heading remains **Climate → Hydrology**, with **Experimental Situational Awareness Dashboard** as its subtitle.

Regional model guidance remains inactive pending scientific qualification. This is an experimental tool, not an official NWS/WPC forecast product. See [presentation and science boundaries](docs/PRESENTATION_REVIEW.md).

## Archived implementation note

### Phase 2B.3.2 — ECMWF MJO RMMS discovery hotfix

The first 2B.3.2 run confirmed:
- structured GEFS PNA/NAO: live
- ECMWF Pacific/PNA-context metadata: live
- ECMWF Euro-Atlantic regime metadata: live
- ECMWF RMMS MJO: discovery failure only

Cause:
The newer OpenECPDS authenticated web listing did not expose ECMF filenames in the HTML shape assumed by the first parser.

Fix:
- Use ECMWF's documented authenticated FTP `RMMS` directory first.
- Recursively inspect up to two directory levels.
- Select the newest real-time ECMF/ECMWF RMM file.
- Retrieve the source file directly over FTP.
- Retain authenticated web listing as fallback.
- If no ECMF file is found, diagnostics now include a sample of actual listed filenames.

Replace only:
- `scripts/update_climate_data.py`

Then rerun `Actions -> Update climate data`.

## Coastal storm history and research

The [East Coast Storm History atlas](https://andreworrison-cloud.github.io/wpc-climate-to-hydrology-dashboard/coastal-history/) shows source-linked tracks and impacts across the 45 winters from 1979–80 through 2023–24. Its coverage table identifies which counts come from the November 22 audit. [Coastal climate research qualification](docs/COASTAL_RESEARCH.md) describes the separate work on climate relationships and forecast verification.
