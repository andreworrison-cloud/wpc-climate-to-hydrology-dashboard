"""Live climate-data ingestion for the WPC Climate-to-Hydrology Dashboard.

Phase 1D activates four observed climate indicators:
  * NOAA/CPC ERSSTv6 Relative Oceanic Nino Index (RONI)
  * Bureau of Meteorology Wheeler-Hendon Realtime Multivariate MJO (RMM)
  * NOAA/CPC daily Pacific-North American (PNA) teleconnection index
  * NOAA/CPC daily North Atlantic Oscillation (NAO) teleconnection index

No precipitation or flash-flood prediction is inferred here.
"""
from __future__ import annotations

from datetime import date, datetime, timezone, timedelta
import csv
import io
import json
import math
import statistics
import re
import base64
import gzip
import ftplib
from pathlib import Path
import time
import urllib.request
import urllib.error
import urllib.parse

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CLIMATE = DATA / "climate_current.json"
STATUS = DATA / "data_status.json"
RONI_HISTORY = DATA / "roni_history.json"
MJO_HISTORY = DATA / "mjo_history.json"
PNA_HISTORY = DATA / "pna_history.json"
NAO_HISTORY = DATA / "nao_history.json"
FORECAST_DIR = DATA / "forecasts"
FORECAST_STATUS = DATA / "forecast_status.json"

RONI_URL = "https://www.cpc.ncep.noaa.gov/data/indices/RONI.ascii.txt"
RONI_PAGE = "https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/enso/roni/"
MJO_URL = "https://www.bom.gov.au/clim_data/IDCKGEM000/rmm.74toRealtime.txt"
MJO_FALLBACK_URL = "https://www.bom.gov.au/climate/mjo/graphics/rmm.74toRealtime.txt"
MJO_PAGE = "https://www.bom.gov.au/climate/mjo/"
PNA_URL = "https://ftp.cpc.ncep.noaa.gov/cwlinks/norm.daily.pna.cdas.z500.19500101_current.csv"
PNA_FALLBACK_URL = "https://ftp.cpc.ncep.noaa.gov/cwlinks/norm.daily.pna.index.b500101.current.ascii"
PNA_PAGE = "https://www.cpc.ncep.noaa.gov/products/precip/CWlink/pna/pna.shtml"
NAO_URL = "https://ftp.cpc.ncep.noaa.gov/cwlinks/norm.daily.nao.cdas.z500.19500101_current.csv"
NAO_FALLBACK_URL = "https://ftp.cpc.ncep.noaa.gov/cwlinks/norm.daily.nao.index.b500101.current.ascii"
NAO_PAGE = "https://www.cpc.ncep.noaa.gov/products/precip/CWlink/pna/nao.shtml"
ENSO_FORECAST_PAGE = "https://www.cpc.ncep.noaa.gov/products/analysis_monitoring/enso_advisory/ensodisc.shtml"
MJO_FORECAST_URL = "https://www.cpc.ncep.noaa.gov/products/precip/mjo/img/GEFS_BC.png"
MJO_FORECAST_PAGE = "https://www.cpc.ncep.noaa.gov/products/precip/CWlink/MJO/foregfs.shtml"
PNA_FORECAST_URL = "https://www.cpc.ncep.noaa.gov/products/precip/CWlink/pna/pna.gefs.sprd2.png"
PNA_FORECAST_PAGE = "https://www.cpc.ncep.noaa.gov/products/precip/CWlink/pna/pna_index_ensm.shtml"
NAO_FORECAST_URL = "https://www.cpc.ncep.noaa.gov/products/precip/CWlink/pna/nao.gefs.sprd2.png"
NAO_FORECAST_PAGE = "https://www.cpc.ncep.noaa.gov/products/precip/CWlink/pna/nao_index_ensm.shtml"
GEFS_PNA_STRUCTURED_URL = "https://ftp.cpc.ncep.noaa.gov/cwlinks/norm.daily.pna.gefs.z500.120days.csv"
GEFS_NAO_STRUCTURED_URL = "https://ftp.cpc.ncep.noaa.gov/cwlinks/norm.daily.nao.gefs.z500.120days.csv"
GEFS_TELECONNECTIONS = DATA / "gefs_teleconnections.json"
ECMWF_MJO_API = "https://charts.ecmwf.int/opencharts-api/v1/products/mofc_multi_mjo_family_index/"
ECMWF_MJO_PAGE = "https://charts.ecmwf.int/products/mofc_multi_mjo_family_index"
ECMWF_PNA_CONTEXT_API = "https://charts.ecmwf.int/opencharts-api/v1/products/extended-anomaly-z500/?projection=opencharts_pacific"
ECMWF_PNA_CONTEXT_PAGE = "https://charts.ecmwf.int/products/extended-anomaly-z500?projection=opencharts_pacific"
ECMWF_NAO_REGIME_API = "https://charts.ecmwf.int/opencharts-api/v1/products/extended-regime-probabilities/"
ECMWF_NAO_REGIME_PAGE = "https://charts.ecmwf.int/products/extended-regime-probabilities"
ECMWF_STRUCTURED_INPUTS = DATA / "ecmwf_consensus_inputs.json"
ECMWF_S2S_RMMS_LIST = "https://aux.ecmwf.int/ecpds/data/list/RMMS"
ECMWF_S2S_USER = "s2sidx"
ECMWF_S2S_PASSWORD = "s2sidx"
ECMWF_S2S_FTP_HOST = "aux.ecmwf.int"
ECMWF_S2S_FTP_DIR = "RMMS"

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def fetch_text(url: str, attempts: int = 3, referer: str | None = None) -> str:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/plain,text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control": "no-cache",
    }
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(url, headers=headers)
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=35) as response:
                return response.read().decode("utf-8", errors="replace")
        except Exception as exc:
            last_error = exc
            if attempt < attempts:
                time.sleep(5 * attempt)
    assert last_error is not None
    raise last_error



def fetch_binary(url: str, attempts: int = 3, referer: str | None = None) -> tuple[bytes, dict]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control": "no-cache",
    }
    if referer:
        headers["Referer"] = referer
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=45) as response:
                payload = response.read()
                meta = {k.lower(): v for k, v in response.headers.items()}
            if len(payload) < 5000:
                raise ValueError(f"Image response unexpectedly small ({len(payload)} bytes)")
            if not (payload.startswith(b"\x89PNG") or payload.startswith(b"GIF8") or payload.startswith(b"\xff\xd8")):
                raise ValueError("Response is not a recognized PNG/GIF/JPEG image")
            return payload, meta
        except Exception as exc:
            last_error = exc
            if attempt < attempts:
                time.sleep(4 * attempt)
    assert last_error is not None
    raise last_error


def fetch_json(url: str, attempts: int = 3, referer: str | None = None) -> tuple[dict, dict]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json,text/plain;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control": "no-cache",
    }
    if referer:
        headers["Referer"] = referer
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=45) as response:
                payload = response.read().decode("utf-8", errors="replace")
                meta = {k.lower(): v for k, v in response.headers.items()}
            obj = json.loads(payload)
            if not isinstance(obj, dict):
                raise ValueError("JSON response is not an object")
            return obj, meta
        except Exception as exc:
            last_error = exc
            if attempt < attempts:
                time.sleep(4 * attempt)
    assert last_error is not None
    raise last_error



def fetch_text_basic_auth(
    url: str,
    username: str,
    password: str,
    attempts: int = 3,
    referer: str | None = None,
) -> str:
    token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/plain,text/html,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Authorization": f"Basic {token}",
        "Cache-Control": "no-cache",
    }
    if referer:
        headers["Referer"] = referer
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=45) as response:
                payload = response.read()
                encoding = response.headers.get("Content-Encoding", "").lower()
                if encoding == "gzip" or url.lower().endswith(".gz"):
                    payload = gzip.decompress(payload)
                return payload.decode("utf-8", errors="replace")
        except Exception as exc:
            last_error = exc
            if attempt < attempts:
                time.sleep(4 * attempt)
    raise last_error


def _ecmwf_attributes(api_obj: dict) -> dict:
    data = api_obj.get("data", {}) if isinstance(api_obj, dict) else {}
    attrs = data.get("attributes", {}) if isinstance(data, dict) else {}
    return attrs if isinstance(attrs, dict) else {}


def _parse_opencharts_description(description: str) -> dict:
    """Extract only explicit timing/area text from OpenCharts metadata."""
    out = {"description": description or ""}
    s = description or ""
    m = re.search(r"Base time:\s*(.*?)(?:Valid time:|Area\s*:|$)", s, re.I)
    if m:
        out["base_time_text"] = " ".join(m.group(1).split())
    m = re.search(r"Valid time:\s*(.*?)(?:Area\s*:|$)", s, re.I)
    if m:
        out["valid_time_text"] = " ".join(m.group(1).split())
    m = re.search(r"Area\s*:\s*(.*)$", s, re.I)
    if m:
        out["area_text"] = " ".join(m.group(1).split())
    return out



def _ftp_collect_files(ftp: ftplib.FTP, path: str, depth: int = 0, max_depth: int = 2) -> list[str]:
    """Collect files recursively from the public S2S FTP area, conservatively."""
    results = []
    try:
        names = ftp.nlst(path)
    except Exception:
        return results
    for item in names:
        name = item.rstrip("/")
        if not name or name in (".", ".."):
            continue
        # Test whether this is a directory by attempting cwd and restoring location.
        is_dir = False
        if depth < max_depth:
            try:
                current = ftp.pwd()
                ftp.cwd(name)
                is_dir = True
                ftp.cwd(current)
            except Exception:
                try:
                    ftp.cwd(current)
                except Exception:
                    pass
        if is_dir:
            results.extend(_ftp_collect_files(ftp, name, depth + 1, max_depth))
        else:
            results.append(name)
    return results


def discover_latest_ecmwf_rmm_ftp() -> tuple[str, str]:
    """Use ECMWF's documented authenticated FTP RMMS directory."""
    ftp = ftplib.FTP(ECMWF_S2S_FTP_HOST, timeout=45)
    try:
        ftp.login(ECMWF_S2S_USER, ECMWF_S2S_PASSWORD)
        files = _ftp_collect_files(ftp, ECMWF_S2S_FTP_DIR, max_depth=2)
        if not files:
            raise ValueError("RMMS FTP listing returned no files")

        # ECMWF origin may appear as ECMF in filenames or a parent path.
        candidates = []
        for full in files:
            name = full.split("/")[-1]
            low = full.lower()
            if "ecmf" not in low and "ecmwf" not in low:
                continue
            if any(tag in low for tag in ("refc", "reforecast", "hindcast", "hcst")):
                continue
            date_hits = re.findall(r"(20\d{6})(?:\d{2})?", full)
            candidates.append((max(date_hits) if date_hits else "00000000", full))

        if not candidates:
            sample = [x.split("/")[-1] for x in files[-30:]]
            raise ValueError(
                "RMMS FTP listing contained files but none matched ECMWF/ECMF; "
                f"sample={sample}"
            )

        _, full = sorted(candidates)[-1]
        return full.split("/")[-1], full
    finally:
        try:
            ftp.quit()
        except Exception:
            try:
                ftp.close()
            except Exception:
                pass


def fetch_ecmwf_rmm_ftp(remote_path: str) -> str:
    """Retrieve one RMMS index file through the documented FTP service."""
    ftp = ftplib.FTP(ECMWF_S2S_FTP_HOST, timeout=45)
    chunks = []
    try:
        ftp.login(ECMWF_S2S_USER, ECMWF_S2S_PASSWORD)
        ftp.retrbinary(f"RETR {remote_path}", chunks.append)
    finally:
        try:
            ftp.quit()
        except Exception:
            try:
                ftp.close()
            except Exception:
                pass
    payload = b"".join(chunks)
    if remote_path.lower().endswith(".gz"):
        payload = gzip.decompress(payload)
    return payload.decode("utf-8", errors="replace")


def discover_latest_ecmwf_rmm_file(listing_html: str) -> tuple[str, str]:
    """Discover the newest ECMF real-time RMMS file from the public S2S index listing."""
    hrefs = re.findall(r'href=["\\\']([^"\\\']+)["\\\']', listing_html, flags=re.I)
    candidates = []
    for href in hrefs:
        name = urllib.parse.unquote(href.rstrip("/").split("/")[-1])
        low = name.lower()
        if not name or "ecmf" not in low:
            continue
        if any(tag in low for tag in ("refc", "reforecast", "hindcast")):
            continue
        # RMM index files are expected to be text-ish; allow gzipped text too.
        if not any(low.endswith(ext) for ext in (".txt", ".dat", ".csv", ".asc", ".gz")):
            continue
        date_hits = re.findall(r"(20\d{6})(?:\d{2})?", name)
        sort_date = max(date_hits) if date_hits else "00000000"
        candidates.append((sort_date, name, href))
    if not candidates:
        # Some ECPDS listings expose filenames as plain text rather than anchor names.
        names = re.findall(r"([A-Za-z0-9_.-]*ECMF[A-Za-z0-9_.-]*(?:\.txt|\.dat|\.csv|\.asc|\.gz))", listing_html, flags=re.I)
        for name in names:
            date_hits = re.findall(r"(20\d{6})(?:\d{2})?", name)
            candidates.append((max(date_hits) if date_hits else "00000000", name, name))
    if not candidates:
        raise ValueError("No ECMF real-time RMMS file discovered in S2S listing")
    _, name, href = sorted(candidates)[-1]
    if href.startswith("http://") or href.startswith("https://"):
        return name, href
    # ECPDS data-list links may be relative; urljoin preserves whatever path the server publishes.
    return name, urllib.parse.urljoin(ECMWF_S2S_RMMS_LIST + "/", href)


def parse_ecmwf_rmm_text(raw: str, source_name: str) -> dict:
    """Parse an ECMWF/S2S RMM text product using header aliases and conservative heuristics."""
    clean_lines = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.lstrip().startswith(("#", "!", "%"))]
    if not clean_lines:
        raise ValueError("ECMWF RMMS file is empty")

    # Try CSV/header-aware parsing first.
    sniff = clean_lines[0]
    delimiter = "," if "," in sniff else None
    if delimiter:
        reader = csv.DictReader(io.StringIO("\n".join(clean_lines)))
        if reader.fieldnames:
            rows = [dict(r) for r in reader]
            parsed = _parse_ecmwf_rmm_records(rows)
            if parsed:
                return _summarize_ecmwf_rmm(parsed, source_name)

    # Whitespace header.
    first_tokens = re.split(r"\s+", clean_lines[0])
    if any(re.search(r"[A-Za-z]", tok) for tok in first_tokens):
        header = [_norm_key(x) for x in first_tokens]
        rows = []
        for ln in clean_lines[1:]:
            toks = re.split(r"\s+", ln)
            if len(toks) == len(header):
                rows.append(dict(zip(header, toks)))
        parsed = _parse_ecmwf_rmm_records(rows)
        if parsed:
            return _summarize_ecmwf_rmm(parsed, source_name)

    raise ValueError(
        "ECMWF RMMS text schema not recognized safely; "
        f"first line={clean_lines[0][:180]!r}"
    )


def _parse_ecmwf_rmm_records(rows: list[dict]) -> list[dict]:
    aliases = {
        "init": ("init", "init_date", "initial_date", "start", "start_date", "s", "date"),
        "lead": ("lead", "lead_day", "forecast_day", "fcst_day", "l", "step"),
        "member": ("member", "ensemble_member", "ens", "m", "number", "perturbation"),
        "rmm1": ("rmm1", "rmm_1"),
        "rmm2": ("rmm2", "rmm_2"),
    }
    out = []
    for raw in rows:
        rec = {_norm_key(k): v for k, v in raw.items() if k is not None}
        init = _parse_date_like(_first_present(rec, aliases["init"]))
        lead = _float_or_none(_first_present(rec, aliases["lead"]))
        member = _first_present(rec, aliases["member"])
        r1 = _float_or_none(_first_present(rec, aliases["rmm1"]))
        r2 = _float_or_none(_first_present(rec, aliases["rmm2"]))
        if init is None or lead is None or r1 is None or r2 is None:
            continue
        out.append({
            "init": init,
            "lead_day": float(lead),
            "member": str(member) if member is not None else "unknown",
            "rmm1": r1,
            "rmm2": r2,
        })
    return out


def _rmm_phase(r1: float, r2: float) -> int:
    # Wheeler-Hendon convention used by the dashboard: determine nearest octant
    # in standard RMM1/RMM2 phase space. This is descriptive geometry only.
    angle = (math.degrees(math.atan2(r2, r1)) + 360.0) % 360.0
    # Standard phase-space octants, with Phase 1 centered near +RMM1/-RMM2.
    return int(((angle + 22.5) // 45 + 7) % 8 + 1)


def _summarize_ecmwf_rmm(rows: list[dict], source_name: str) -> dict:
    cycles = {}
    for row in rows:
        key = row["init"].date().isoformat()
        cycles.setdefault(key, []).append(row)
    latest_cycle = sorted(cycles)[-1]
    cycle = cycles[latest_cycle]
    available = sorted({round(r["lead_day"], 6) for r in cycle})
    targets = []
    for target in (5, 10, 15, 20):
        nearest = min(available, key=lambda x: abs(x - target))
        pts = [r for r in cycle if abs(r["lead_day"] - nearest) < 1e-6]
        if not pts:
            continue
        mean1 = statistics.fmean(r["rmm1"] for r in pts)
        mean2 = statistics.fmean(r["rmm2"] for r in pts)
        amps = [math.hypot(r["rmm1"], r["rmm2"]) for r in pts]
        phases = [_rmm_phase(r["rmm1"], r["rmm2"]) for r in pts]
        counts = {p: phases.count(p) for p in range(1, 9)}
        dominant_phase = max(counts, key=counts.get)
        targets.append({
            "target_day": target,
            "actual_lead_day": round(nearest, 3),
            "members": len(pts),
            "mean_rmm1": round(mean1, 3),
            "mean_rmm2": round(mean2, 3),
            "mean_amplitude": round(math.hypot(mean1, mean2), 3),
            "member_mean_amplitude": round(statistics.fmean(amps), 3),
            "active_member_fraction": round(sum(a >= 1 for a in amps) / len(amps), 3),
            "ensemble_mean_phase": _rmm_phase(mean1, mean2),
            "dominant_member_phase": dominant_phase,
            "dominant_phase_fraction": round(counts[dominant_phase] / len(phases), 3),
            "phase_counts": {str(k): v for k, v in counts.items()},
        })
    if len(targets) < 3:
        raise ValueError(f"ECMWF RMMS file did not provide enough target leads; available={available[:25]}")
    return {
        "status": "live",
        "source_file": source_name,
        "latest_cycle": latest_cycle,
        "unique_members": len({r["member"] for r in cycle}),
        "target_summaries": targets,
    }


def update_structured_ecmwf_evidence(retrieved_at: str) -> list[str]:
    """Create explicit structured ECMWF consensus inputs without reading chart pixels."""
    failures = []
    evidence = {
        "schema_version": "1.0",
        "phase": "2B.3.2",
        "generated_at": retrieved_at,
        "science_guardrail": (
            "No chart-pixel interpretation. MJO uses the public S2S RMMS index feed. "
            "OpenCharts PNA/NAO products contribute structured metadata only unless "
            "their public API exposes numerical evidence."
        ),
        "mjo": {},
        "pna_context": {},
        "nao_regimes": {},
    }

    # MJO: public ECMWF S2S RMM index feed.
    try:
        discovery_method = None
        source_ref = None
        try:
            filename, remote_path = discover_latest_ecmwf_rmm_ftp()
            raw = fetch_ecmwf_rmm_ftp(remote_path)
            discovery_method = "documented_authenticated_ftp"
            source_ref = f"ftp://{ECMWF_S2S_FTP_HOST}/{remote_path}"
        except Exception as ftp_exc:
            print(f"STRUCTURED ECMWF MJO: FTP discovery fallback — {type(ftp_exc).__name__}: {ftp_exc}")
            listing = fetch_text_basic_auth(
                ECMWF_S2S_RMMS_LIST, ECMWF_S2S_USER, ECMWF_S2S_PASSWORD
            )
            filename, file_url = discover_latest_ecmwf_rmm_file(listing)
            raw = fetch_text_basic_auth(
                file_url, ECMWF_S2S_USER, ECMWF_S2S_PASSWORD, referer=ECMWF_S2S_RMMS_LIST
            )
            discovery_method = "authenticated_web_listing"
            source_ref = file_url

        mjo = parse_ecmwf_rmm_text(raw, filename)
        mjo.update({
            "evidence_type": "structured_rmm_ensemble",
            "source_name": "ECMWF S2S MJO RMM indices",
            "source_listing": ECMWF_S2S_RMMS_LIST,
            "source_url": source_ref,
            "discovery_method": discovery_method,
            "retrieved_at": retrieved_at,
            "consensus_readiness": "numeric_ready",
        })
        evidence["mjo"] = mjo
        print(
            f"STRUCTURED ECMWF MJO: cycle {mjo['latest_cycle']} "
            f"members {mjo['unique_members']} "
            f"target leads {[x['target_day'] for x in mjo['target_summaries']]}"
        )
    except Exception as exc:
        evidence["mjo"] = {
            "status": "parse_or_fetch_error",
            "evidence_type": "structured_rmm_ensemble",
            "source_listing": ECMWF_S2S_RMMS_LIST,
            "retrieved_at": retrieved_at,
            "consensus_readiness": "not_ready",
            "error": f"{type(exc).__name__}: {exc}",
        }
        failures.append(f"Structured ECMWF MJO: {type(exc).__name__}: {exc}")
        print(f"STRUCTURED ECMWF MJO: ERROR — {type(exc).__name__}: {exc}")

    # PNA context: preserve structured OpenCharts product metadata but do not
    # pretend the graphical Pacific Z500 anomaly is a numeric PNA index.
    try:
        api, _ = fetch_json(ECMWF_PNA_CONTEXT_API, referer=ECMWF_PNA_CONTEXT_PAGE)
        attrs = _ecmwf_attributes(api)
        evidence["pna_context"] = {
            "status": "metadata_live",
            "evidence_type": "pacific_z500_context",
            "source_name": "ECMWF OpenCharts",
            "source_url": ECMWF_PNA_CONTEXT_PAGE,
            "retrieved_at": retrieved_at,
            "product_attributes": attrs,
            "parsed_metadata": _parse_opencharts_description(str(attrs.get("description", ""))),
            "numerical_evidence_status": "not_exposed_by_public_opencharts_graphical_api",
            "consensus_readiness": "context_only",
            "note": (
                "This remains Pacific/North-American circulation context. "
                "It is not an ECMWF standardized PNA forecast."
            ),
        }
        print("STRUCTURED ECMWF PNA CONTEXT: metadata live; numeric PNA-equivalent intentionally unavailable")
    except Exception as exc:
        evidence["pna_context"] = {
            "status": "metadata_error",
            "retrieved_at": retrieved_at,
            "consensus_readiness": "not_ready",
            "error": f"{type(exc).__name__}: {exc}",
        }
        failures.append(f"Structured ECMWF PNA context: {type(exc).__name__}: {exc}")
        print(f"STRUCTURED ECMWF PNA CONTEXT: ERROR — {type(exc).__name__}: {exc}")

    # NAO regimes: same guardrail. The public OpenCharts API documents the
    # graphical product and regime categories, but does not expose the daily
    # bar probabilities as machine-readable values through this endpoint.
    try:
        api, _ = fetch_json(ECMWF_NAO_REGIME_API, referer=ECMWF_NAO_REGIME_PAGE)
        attrs = _ecmwf_attributes(api)
        evidence["nao_regimes"] = {
            "status": "metadata_live",
            "evidence_type": "euro_atlantic_regime_probabilities",
            "source_name": "ECMWF OpenCharts",
            "source_url": ECMWF_NAO_REGIME_PAGE,
            "retrieved_at": retrieved_at,
            "product_attributes": attrs,
            "parsed_metadata": _parse_opencharts_description(str(attrs.get("description", ""))),
            "regime_categories": [
                "NAO+", "NAO-", "Scandinavian Blocking", "Atlantic Ridge", "No regime"
            ],
            "ensemble_members_documented": 101,
            "numerical_probability_status": "not_exposed_by_public_opencharts_graphical_api",
            "consensus_readiness": "metadata_only",
            "note": (
                "Regime probabilities are not the same as a standardized NAO index. "
                "No probability values are inferred from the rendered bars."
            ),
        }
        print("STRUCTURED ECMWF NAO REGIMES: metadata live; daily probabilities remain guarded")
    except Exception as exc:
        evidence["nao_regimes"] = {
            "status": "metadata_error",
            "retrieved_at": retrieved_at,
            "consensus_readiness": "not_ready",
            "error": f"{type(exc).__name__}: {exc}",
        }
        failures.append(f"Structured ECMWF NAO regimes: {type(exc).__name__}: {exc}")
        print(f"STRUCTURED ECMWF NAO REGIMES: ERROR — {type(exc).__name__}: {exc}")

    ECMWF_STRUCTURED_INPUTS.write_text(
        json.dumps(evidence, indent=2) + "\n", encoding="utf-8"
    )
    return failures


def month_candidates(now: datetime, count: int = 3) -> list[tuple[int, int]]:
    out = []
    y, m = now.year, now.month
    for _ in range(count):
        out.append((y, m))
        m -= 1
        if m == 0:
            m, y = 12, y - 1
    return out


def update_forward_guidance(retrieved_at: str) -> list[str]:
    """Cache authoritative climate-driver forecast graphics for Phase 2B.

    These are source guidance products only. The dashboard does not translate
    them into precipitation or flash-flood impacts in Phase 2B.
    """
    FORECAST_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    products: list[dict] = []
    failures: list[str] = []

    # Official NOAA/CPC RONI-based ENSO probability graphic. CPC archives these
    # by issue month; try the current month, then recent months so the workflow
    # remains healthy before a new monthly outlook is posted.
    enso_ok = False
    for year, month in month_candidates(now, 3):
        url = f"https://www.cpc.ncep.noaa.gov/archives/enso/roni/images/{year}/enso-probs-{month:02d}{year}.png"
        try:
            payload, meta = fetch_binary(url, referer=ENSO_FORECAST_PAGE)
            (FORECAST_DIR / "enso_probabilities.png").write_bytes(payload)
            products.append({
                "id": "enso_probabilities", "name": "ENSO / RONI probabilities",
                "status": "live", "horizon": "Seasonal", "model": "Official NOAA/CPC consensus",
                "source_name": "NOAA Climate Prediction Center", "source_page": ENSO_FORECAST_PAGE,
                "image_path": "data/forecasts/enso_probabilities.png", "image_source": url,
                "issue_hint": f"{year}-{month:02d}", "retrieved_at": retrieved_at,
                "last_modified": meta.get("last-modified"),
                "note": "Official CPC ENSO probabilities based on ERSSTv6 RONI thresholds."
            })
            enso_ok = True
            break
        except Exception as exc:
            last_enso_exc = exc
    if not enso_ok:
        failures.append(f"ENSO forecast: {type(last_enso_exc).__name__}: {last_enso_exc}")
        products.append({"id":"enso_probabilities","name":"ENSO / RONI probabilities","status":"fetch_error","retrieved_at":retrieved_at})

    fixed = [
        ("mjo_gefs", "MJO / RMM GEFS forecast", "15 days", "NOAA/NCEP GEFSv12 (bias corrected)", MJO_FORECAST_URL, MJO_FORECAST_PAGE, "mjo_gefs.png", "CPC Wheeler-Hendon RMM ensemble forecast."),
        ("pna_gefs", "PNA GEFS outlook", "7 / 10 / 14 days", "NOAA/NCEP GEFS", PNA_FORECAST_URL, PNA_FORECAST_PAGE, "pna_gefs.png", "CPC standardized PNA ensemble outlook with 3-day running mean."),
        ("nao_gefs", "NAO GEFS outlook", "7 / 10 / 14 days", "NOAA/NCEP GEFS", NAO_FORECAST_URL, NAO_FORECAST_PAGE, "nao_gefs.png", "CPC standardized NAO ensemble outlook with 3-day running mean."),
    ]
    for pid, name, horizon, model, url, page, filename, note in fixed:
        try:
            payload, meta = fetch_binary(url, referer=page)
            (FORECAST_DIR / filename).write_bytes(payload)
            products.append({
                "id": pid, "name": name, "status": "live", "horizon": horizon, "model": model,
                "source_name": "NOAA Climate Prediction Center", "source_page": page,
                "image_path": f"data/forecasts/{filename}", "image_source": url,
                "retrieved_at": retrieved_at, "last_modified": meta.get("last-modified"), "note": note,
            })
        except Exception as exc:
            failures.append(f"{name}: {type(exc).__name__}: {exc}")
            products.append({"id":pid,"name":name,"status":"fetch_error","retrieved_at":retrieved_at})

    # Phase 2B.1: ECMWF IFS sub-seasonal ensemble MJO guidance.
    # ECMWF OpenCharts exposes a JSON API whose data.link.href points to the
    # latest rendered MJO phase-space PNG.  This is ensemble guidance: 100
    # perturbed members plus one unperturbed control member.  It is not the
    # standalone IFS Control Forecast (ex-HRES).
    try:
        api_data, api_meta = fetch_json(ECMWF_MJO_API, referer=ECMWF_MJO_PAGE)
        data_obj = api_data.get("data", {})
        image_url = data_obj.get("link", {}).get("href")
        attrs = data_obj.get("attributes", {})
        if not image_url or not str(image_url).startswith("https://"):
            raise ValueError("ECMWF OpenCharts API did not return an image link")
        payload, img_meta = fetch_binary(str(image_url), referer=ECMWF_MJO_PAGE)
        (FORECAST_DIR / "mjo_ecmwf_ifs_subseasonal_ens.png").write_bytes(payload)
        description = str(attrs.get("description") or "").strip()
        products.append({
            "id": "mjo_ecmwf_ifs_subseasonal_ens",
            "name": "MJO / RMM ECMWF ensemble forecast",
            "status": "live",
            "horizon": "Sub-seasonal; ensemble mean shown through Day 46",
            "model": "ECMWF IFS Sub-seasonal Ensemble — 100 perturbed + 1 control",
            "source_name": "ECMWF OpenCharts",
            "source_page": ECMWF_MJO_PAGE,
            "image_path": "data/forecasts/mjo_ecmwf_ifs_subseasonal_ens.png",
            "image_source": str(image_url),
            "retrieved_at": retrieved_at,
            "last_modified": img_meta.get("last-modified") or api_meta.get("last-modified"),
            "issue_hint": description if description else None,
            "note": "ECMWF Wheeler–Hendon MJO guidance from the IFS sub-seasonal ensemble. This is probabilistic ensemble guidance, not the standalone IFS Control Forecast.",
        })
    except Exception as exc:
        failures.append(f"ECMWF MJO ensemble forecast: {type(exc).__name__}: {exc}")
        products.append({
            "id": "mjo_ecmwf_ifs_subseasonal_ens",
            "name": "MJO / RMM ECMWF ensemble forecast",
            "status": "fetch_error",
            "model": "ECMWF IFS Sub-seasonal Ensemble — 100 perturbed + 1 control",
            "source_name": "ECMWF OpenCharts",
            "source_page": ECMWF_MJO_PAGE,
            "retrieved_at": retrieved_at,
            "note": "Latest ECMWF ensemble MJO graphic could not be cached; observed climate ingestion remains active.",
        })

    # Phase 2B.2: ECMWF circulation context for the Pacific-North American sector.
    # This is deliberately NOT labeled as an ECMWF PNA index forecast. It is a
    # weekly-mean 500-hPa height-anomaly chart from the 101-member IFS
    # sub-seasonal ensemble over the Pacific sector, used as physically relevant
    # circulation context for the GEFS standardized PNA-index outlook.
    try:
        api_data, api_meta = fetch_json(ECMWF_PNA_CONTEXT_API, referer=ECMWF_PNA_CONTEXT_PAGE)
        data_obj = api_data.get("data", {})
        image_url = data_obj.get("link", {}).get("href")
        attrs = data_obj.get("attributes", {})
        if not image_url or not str(image_url).startswith("https://"):
            raise ValueError("ECMWF OpenCharts API did not return a Pacific Z500 image link")
        payload, img_meta = fetch_binary(str(image_url), referer=ECMWF_PNA_CONTEXT_PAGE)
        (FORECAST_DIR / "pna_context_ecmwf_z500_pacific.png").write_bytes(payload)
        products.append({
            "id": "pna_context_ecmwf_z500_pacific",
            "name": "Pacific–North American circulation context",
            "status": "live",
            "horizon": "Weekly mean; sub-seasonal",
            "model": "ECMWF IFS Sub-seasonal Ensemble — 100 perturbed + 1 control",
            "source_name": "ECMWF OpenCharts",
            "source_page": ECMWF_PNA_CONTEXT_PAGE,
            "image_path": "data/forecasts/pna_context_ecmwf_z500_pacific.png",
            "image_source": str(image_url),
            "retrieved_at": retrieved_at,
            "last_modified": img_meta.get("last-modified") or api_meta.get("last-modified"),
            "issue_hint": str(attrs.get("description") or "").strip() or None,
            "note": "ECMWF weekly-mean 500-hPa height anomalies over the Pacific sector. This provides circulation context for PNA evolution; it is not a standardized ECMWF PNA-index forecast.",
        })
    except Exception as exc:
        failures.append(f"ECMWF Pacific circulation context: {type(exc).__name__}: {exc}")
        products.append({
            "id": "pna_context_ecmwf_z500_pacific",
            "name": "Pacific–North American circulation context",
            "status": "fetch_error",
            "model": "ECMWF IFS Sub-seasonal Ensemble — 100 perturbed + 1 control",
            "source_name": "ECMWF OpenCharts",
            "source_page": ECMWF_PNA_CONTEXT_PAGE,
            "retrieved_at": retrieved_at,
            "note": "Latest ECMWF Pacific 500-hPa anomaly graphic could not be cached. This is a context product, not an ECMWF PNA index.",
        })

    # Phase 2B.2: ECMWF Euro-Atlantic weather-regime probabilities. These are
    # derived from the 101-member IFS sub-seasonal ensemble and provide an
    # independent probabilistic view of NAO+/NAO- and related regimes.
    try:
        api_data, api_meta = fetch_json(ECMWF_NAO_REGIME_API, referer=ECMWF_NAO_REGIME_PAGE)
        data_obj = api_data.get("data", {})
        image_url = data_obj.get("link", {}).get("href")
        attrs = data_obj.get("attributes", {})
        if not image_url or not str(image_url).startswith("https://"):
            raise ValueError("ECMWF OpenCharts API did not return a regime-probability image link")
        payload, img_meta = fetch_binary(str(image_url), referer=ECMWF_NAO_REGIME_PAGE)
        (FORECAST_DIR / "nao_context_ecmwf_regime_probabilities.png").write_bytes(payload)
        products.append({
            "id": "nao_context_ecmwf_regimes",
            "name": "Euro-Atlantic regime probabilities",
            "status": "live",
            "horizon": "Approximately 6 weeks",
            "model": "ECMWF IFS Sub-seasonal Ensemble — 100 perturbed + 1 control",
            "source_name": "ECMWF OpenCharts",
            "source_page": ECMWF_NAO_REGIME_PAGE,
            "image_path": "data/forecasts/nao_context_ecmwf_regime_probabilities.png",
            "image_source": str(image_url),
            "retrieved_at": retrieved_at,
            "last_modified": img_meta.get("last-modified") or api_meta.get("last-modified"),
            "issue_hint": str(attrs.get("description") or "").strip() or None,
            "note": "ECMWF ensemble probabilities for NAO+, NAO−, Scandinavian Blocking, Atlantic Ridge, and no clear regime. This is regime guidance, not a standardized ECMWF NAO-index forecast.",
        })
    except Exception as exc:
        failures.append(f"ECMWF Euro-Atlantic regimes: {type(exc).__name__}: {exc}")
        products.append({
            "id": "nao_context_ecmwf_regimes",
            "name": "Euro-Atlantic regime probabilities",
            "status": "fetch_error",
            "model": "ECMWF IFS Sub-seasonal Ensemble — 100 perturbed + 1 control",
            "source_name": "ECMWF OpenCharts",
            "source_page": ECMWF_NAO_REGIME_PAGE,
            "retrieved_at": retrieved_at,
            "note": "Latest ECMWF regime-probability graphic could not be cached; the GEFS NAO outlook remains available.",
        })

    FORECAST_STATUS.write_text(json.dumps({
        "schema_version": "1.0", "phase": "2B.2", "generated_at": retrieved_at,
        "overall_status": "current" if not failures else "degraded",
        "science_guardrail": "Authoritative climate-driver forecasts only; no precipitation or flash-flood inference is enabled.",
        "products": products,
    }, indent=2) + "\n", encoding="utf-8")
    for p in products:
        print(f'FORECAST {p["id"]}: {p["status"]}')
    return failures


def _norm_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(key).strip().lower()).strip("_")


def _parse_date_like(value: object) -> datetime | None:
    if value in (None, ""):
        return None
    s = str(value).strip()
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 8:
        try:
            return datetime(int(digits[:4]), int(digits[4:6]), int(digits[6:8]), tzinfo=timezone.utc)
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _float_or_none(value: object) -> float | None:
    try:
        x = float(str(value).strip())
        return x if math.isfinite(x) else None
    except Exception:
        return None


def _first_present(rec: dict, names: tuple[str, ...]) -> object | None:
    for name in names:
        if name in rec and rec[name] not in (None, ""):
            return rec[name]
    return None


def parse_gefs_teleconnection_csv(text: str, driver: str) -> dict:
    """Parse CPC's rotating GEFS teleconnection CSV into the latest ensemble cycle."""
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("GEFS teleconnection CSV has no header")
    original_fields = [f for f in reader.fieldnames if f]
    field_map = {orig: _norm_key(orig) for orig in original_fields}
    fields = list(field_map.values())

    raw_rows = []
    for raw in reader:
        rec = {field_map[k]: (v.strip() if isinstance(v, str) else v) for k, v in raw.items() if k in field_map}
        raw_rows.append(rec)
    if not raw_rows:
        raise ValueError("GEFS teleconnection CSV contains no rows")

    drv = driver.lower()
    value_candidates = (
        drv, f"{drv}_index", f"normalized_{drv}", f"norm_{drv}",
        "index", "value", "normalized_index", "teleconnection_index"
    )
    member_candidates = ("member", "ensemble_member", "ens_member", "ensemble", "ens", "perturbation", "mem")
    lead_candidates = ("lead", "lead_day", "forecast_day", "fcst_day", "day_ahead",
                       "forecast_hour", "fcst_hour", "fhour", "fhr", "tau")
    init_candidates = ("init", "init_date", "initial_date", "initial_time", "base_date",
                       "base_time", "cycle", "run_date", "forecast_initial_time")
    valid_candidates = ("valid", "valid_date", "valid_time", "verification_date", "target_date")
    wide_member_keys = [k for k in fields if re.search(r"(?:^|_)(?:ens|member|mem|pert|ge|p)\d{1,3}$", k)]

    parsed = []
    for rec in raw_rows:
        y = _float_or_none(_first_present(rec, ("year", "yyyy", "yr")))
        m = _float_or_none(_first_present(rec, ("month", "mm", "mon")))
        d = _float_or_none(_first_present(rec, ("day", "dd")))
        component_date = None
        if y and m and d:
            try:
                component_date = datetime(int(y), int(m), int(d), tzinfo=timezone.utc)
            except ValueError:
                pass

        init_dt = _parse_date_like(_first_present(rec, init_candidates))
        valid_dt = _parse_date_like(_first_present(rec, valid_candidates))
        generic_date = _parse_date_like(_first_present(rec, ("date", "time", "datetime")))
        lead_raw = _float_or_none(_first_present(rec, lead_candidates))
        if init_dt is None and lead_raw is not None:
            init_dt = component_date or generic_date
        if valid_dt is None and lead_raw is None:
            valid_dt = component_date or generic_date

        value = None
        for key in value_candidates:
            value = _float_or_none(rec.get(key))
            if value is not None:
                break
        member = _first_present(rec, member_candidates)

        if value is not None:
            parsed.append({"init": init_dt, "valid": valid_dt, "lead_raw": lead_raw,
                           "member": str(member) if member is not None else "unknown", "value": value})
            continue

        for key in wide_member_keys:
            v = _float_or_none(rec.get(key))
            if v is not None:
                parsed.append({"init": init_dt, "valid": valid_dt, "lead_raw": lead_raw,
                               "member": key, "value": v})

    if not parsed:
        raise ValueError(f"Could not identify {driver.upper()} values; fields={original_fields}")

    lead_vals = [p["lead_raw"] for p in parsed if p["lead_raw"] is not None]
    lead_is_hours = bool(lead_vals and max(abs(v) for v in lead_vals) > 60)
    for p in parsed:
        if p["lead_raw"] is not None:
            p["lead_day"] = p["lead_raw"] / 24.0 if lead_is_hours else p["lead_raw"]
            if p["valid"] is None and p["init"] is not None:
                p["valid"] = p["init"] + timedelta(days=p["lead_day"])
        elif p["init"] is not None and p["valid"] is not None:
            p["lead_day"] = (p["valid"] - p["init"]).total_seconds() / 86400.0
        else:
            p["lead_day"] = None

    cycles = {}
    for p in parsed:
        if p["init"] is None or p["lead_day"] is None:
            continue
        key = p["init"].date().isoformat()
        cycles.setdefault(key, []).append(p)
    if not cycles:
        raise ValueError(f"Could not identify forecast initialization/lead fields; fields={original_fields}")

    latest_cycle = sorted(cycles)[-1]
    cycle_rows = cycles[latest_cycle]
    if len(cycle_rows) < 8:
        raise ValueError(f"Latest GEFS cycle unexpectedly sparse ({len(cycle_rows)} rows)")

    summaries = []
    available_leads = sorted({round(float(r["lead_day"]), 6) for r in cycle_rows})
    for target in (5, 7, 10, 14):
        nearest = min(available_leads, key=lambda x: abs(x-target))
        vals = [r["value"] for r in cycle_rows if abs(float(r["lead_day"])-nearest) < 1e-6]
        if not vals:
            continue
        summaries.append({
            "target_day": target, "actual_lead_day": round(nearest, 3),
            "valid_date": (datetime.fromisoformat(latest_cycle).replace(tzinfo=timezone.utc) + timedelta(days=nearest)).date().isoformat(),
            "members": len(vals), "mean": round(statistics.fmean(vals), 3),
            "median": round(statistics.median(vals), 3),
            "stdev": round(statistics.pstdev(vals) if len(vals) > 1 else 0.0, 3),
            "min": round(min(vals), 3), "max": round(max(vals), 3),
            "prob_positive": round(sum(v > 0 for v in vals)/len(vals), 3),
            "prob_negative": round(sum(v < 0 for v in vals)/len(vals), 3),
            "prob_abs_ge_1": round(sum(abs(v) >= 1 for v in vals)/len(vals), 3),
        })

    if len(summaries) < 3:
        raise ValueError(f"Too few matched GEFS lead summaries; available leads sample={available_leads[:20]}")

    return {
        "driver": driver.lower(), "status": "live", "latest_cycle": latest_cycle,
        "lead_unit_detected": "hours" if lead_is_hours else "days",
        "source_fields": original_fields, "parsed_rows_latest_cycle": len(cycle_rows),
        "unique_members_latest_cycle": len({r["member"] for r in cycle_rows}),
        "lead_summaries": summaries,
    }


def update_structured_gefs_teleconnections(retrieved_at: str) -> list[str]:
    outputs = {}
    failures = []
    for driver, url, page in (
        ("pna", GEFS_PNA_STRUCTURED_URL, PNA_FORECAST_PAGE),
        ("nao", GEFS_NAO_STRUCTURED_URL, NAO_FORECAST_PAGE),
    ):
        try:
            src = fetch_text(url, referer=page)
            parsed = parse_gefs_teleconnection_csv(src, driver)
            # Reuse the fetched CSV; the display does not request the source twice.
            from build_presentation_review import trajectory
            try:
                parsed['presentation_trajectory'] = dict(trajectory(src, driver), status='available', retrieved_at=retrieved_at)
            except Exception as exc:
                parsed['presentation_trajectory'] = {'status': 'unavailable', 'error': f'{type(exc).__name__}: {exc}'}
            parsed.update({
                "source_name": "NOAA Climate Prediction Center / NCEP GEFS",
                "source_url": url, "retrieved_at": retrieved_at,
                "science_role": "Structured GEFS ensemble teleconnection input for Phase 2B.3 consensus; no precipitation or flash-flood inference."
            })
            outputs[driver] = parsed
            print(f"STRUCTURED GEFS {driver.upper()}: cycle {parsed['latest_cycle']} "
                  f"members {parsed['unique_members_latest_cycle']} "
                  f"target leads {[x['target_day'] for x in parsed['lead_summaries']]}")
        except Exception as exc:
            outputs[driver] = {"driver": driver, "status": "parse_or_fetch_error",
                               "source_url": url, "retrieved_at": retrieved_at,
                               "error": f"{type(exc).__name__}: {exc}"}
            failures.append(f"Structured GEFS {driver.upper()}: {type(exc).__name__}: {exc}")
            print(f"STRUCTURED GEFS {driver.upper()}: ERROR — {type(exc).__name__}: {exc}")

    GEFS_TELECONNECTIONS.write_text(json.dumps({
        "schema_version": "1.0", "phase": "2B.3.1", "generated_at": retrieved_at,
        "science_guardrail": "Machine-readable GEFS teleconnection forecasts only. Consensus score remains guarded until ECMWF structured evidence is added.",
        "drivers": outputs,
    }, indent=2) + "\n", encoding="utf-8")
    return failures


def parse_roni(text: str) -> list[dict]:
    rows: list[dict] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 3 or parts[0].upper() == "SEAS":
            continue
        season, year_text, value_text = parts
        try:
            year = int(year_text)
            value = float(value_text)
        except ValueError:
            continue
        if len(season) != 3:
            continue
        rows.append({"season": season.upper(), "year": year, "value": value})
    if not rows:
        raise ValueError("NOAA/CPC RONI response contained no parseable data rows")
    return rows


def parse_mjo(text: str) -> list[dict]:
    rows: list[dict] = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 7:
            continue
        try:
            year, month, day = map(int, parts[:3])
            observation_date = date(year, month, day)
            rmm1 = float(parts[3])
            rmm2 = float(parts[4])
            phase = int(parts[5])
            amplitude = float(parts[6])
        except (ValueError, OverflowError):
            continue
        if year < 1974 or not 1 <= phase <= 8:
            continue
        if any(abs(v) > 1e20 or not math.isfinite(v) for v in (rmm1, rmm2, amplitude)):
            continue
        rows.append({
            "date": observation_date.isoformat(),
            "year": year,
            "month": month,
            "day": day,
            "rmm1": rmm1,
            "rmm2": rmm2,
            "phase": phase,
            "amplitude": amplitude,
        })
    if not rows:
        raise ValueError("BoM RMM response contained no parseable data rows")
    return sorted(rows, key=lambda row: row["date"])



def parse_pna(text: str) -> list[dict]:
    """Parse either CPC's current CSV PNA feed or the legacy ASCII feed.

    CPC changed the operational daily teleconnection products to CSV in 2023.
    The parser is intentionally tolerant of header naming so a minor CPC label
    change does not break the dashboard.
    """
    rows: list[dict] = []

    # Preferred path: comma-separated CPC CDAS file.
    if "," in text[:2000]:
        reader = csv.DictReader(io.StringIO(text))
        if reader.fieldnames:
            norm = {name: name.strip().lower().replace(" ", "_") for name in reader.fieldnames if name}
            for raw in reader:
                rec = {norm.get(k, k): (v.strip() if isinstance(v, str) else v) for k, v in raw.items() if k}
                try:
                    if rec.get("date"):
                        date_text = str(rec["date"]).strip()
                        digits = "".join(ch for ch in date_text if ch.isdigit())
                        if len(digits) >= 8:
                            year, month, day = int(digits[:4]), int(digits[4:6]), int(digits[6:8])
                        else:
                            dt = datetime.fromisoformat(date_text[:10])
                            year, month, day = dt.year, dt.month, dt.day
                    else:
                        year = int(float(rec.get("year", rec.get("yyyy", "nan"))))
                        month = int(float(rec.get("month", rec.get("mm", "nan"))))
                        day = int(float(rec.get("day", rec.get("dd", "nan"))))

                    value = None
                    for key in ("pna", "pna_index", "index", "value", "normalized_pna"):
                        if rec.get(key) not in (None, ""):
                            value = float(rec[key])
                            break
                    if value is None:
                        # Final tolerant fallback: choose the last finite numeric
                        # field that is not a date component.
                        for key, val in reversed(list(rec.items())):
                            if key in {"date", "year", "yyyy", "month", "mm", "day", "dd"} or val in (None, ""):
                                continue
                            try:
                                candidate = float(val)
                            except (TypeError, ValueError):
                                continue
                            if math.isfinite(candidate):
                                value = candidate
                                break
                    if value is None or not math.isfinite(value):
                        continue
                    rows.append({"date": f"{year:04d}-{month:02d}-{day:02d}", "value": value})
                except (ValueError, TypeError, OverflowError):
                    continue

    # Legacy CPC ASCII fallback: YYYY MM DD VALUE (whitespace separated).
    if not rows:
        for line in text.splitlines():
            parts = line.replace(",", " ").split()
            if len(parts) < 4:
                continue
            try:
                year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
                value = float(parts[-1])
            except (ValueError, OverflowError):
                continue
            if year < 1950 or not (1 <= month <= 12 and 1 <= day <= 31) or not math.isfinite(value):
                continue
            rows.append({"date": f"{year:04d}-{month:02d}-{day:02d}", "value": value})

    if not rows:
        raise ValueError("NOAA/CPC PNA response contained no parseable daily values")

    # Deduplicate and sort in case a source contains repeated dates.
    by_date = {row["date"]: row for row in rows}
    return [by_date[d] for d in sorted(by_date)]


def pna_state(value: float) -> str:
    if value > 0.10:
        return "Positive PNA index"
    if value < -0.10:
        return "Negative PNA index"
    return "Near-zero PNA index"


def nao_state(value: float) -> str:
    if value > 0.10:
        return "Positive NAO index"
    if value < -0.10:
        return "Negative NAO index"
    return "Near-zero NAO index"


def roni_state(value: float) -> str:
    if value >= 0.5:
        return "Positive RONI anomaly"
    if value <= -0.5:
        return "Negative RONI anomaly"
    return "Near-neutral RONI anomaly"


def mjo_region(phase: int) -> str:
    return {
        1: "Western Hemisphere / Africa",
        2: "Indian Ocean",
        3: "Indian Ocean",
        4: "Maritime Continent",
        5: "Maritime Continent",
        6: "Western Pacific",
        7: "Western Pacific",
        8: "Western Hemisphere / Africa",
    }[phase]


def mjo_strength(amplitude: float) -> str:
    # Standard RMM interpretation: inside the unit circle is weak/incoherent.
    if amplitude < 1.0:
        return "Weak / incoherent RMM signal"
    if amplitude < 1.5:
        return "Active RMM signal"
    if amplitude < 2.5:
        return "Strong RMM signal"
    return "Very strong RMM signal"


def indicator(climate: dict, indicator_id: str) -> dict:
    result = next((x for x in climate["indicators"] if x.get("id") == indicator_id), None)
    if result is None:
        raise KeyError(f"climate_current.json is missing indicator id={indicator_id!r}")
    return result


def dataset(status: dict, name: str) -> dict:
    result = next((x for x in status["datasets"] if x.get("name") == name), None)
    if result is None:
        raise KeyError(f"data_status.json is missing dataset name={name!r}")
    return result


def observed_unchanged(path, rows, source_url, status, name):
    if not path.exists() or dataset(status, name).get("status") != "live":
        return False
    old = json.loads(path.read_text())
    unchanged = old.get("values") == rows and old.get("data_url") == source_url
    if unchanged:
        print(name + ": unchanged observations (including historical revisions)")
    return unchanged


def update_roni(climate: dict, status: dict, retrieved_at: str) -> None:
    rows = parse_roni(fetch_text(RONI_URL))
    if observed_unchanged(RONI_HISTORY, rows, RONI_URL, status, 'RONI / ENSO'):
        return
    latest = rows[-1]
    indicator(climate, "roni").update({
        "value": latest["value"],
        "units": "°C",
        "state": roni_state(latest["value"]),
        "valid_time": f'{latest["season"]} {latest["year"]}',
        "source_name": "NOAA Climate Prediction Center — RONI (ERSSTv6)",
        "source_url": RONI_PAGE,
        "data_url": RONI_URL,
        "retrieved_at": retrieved_at,
        "freshness_hours": None,
        "provisional": True,
        "note": "Latest RONI values are estimates and may be revised by NOAA/CPC for up to two months."
    })
    RONI_HISTORY.write_text(json.dumps({
        "schema_version": "1.0",
        "indicator": "roni",
        "source_name": "NOAA Climate Prediction Center — RONI (ERSSTv6)",
        "source_url": RONI_PAGE,
        "data_url": RONI_URL,
        "retrieved_at": retrieved_at,
        "provisional_latest": True,
        "values": rows,
    }, indent=2) + "\n", encoding="utf-8")
    dataset(status, "RONI / ENSO").update({
        "status": "live", "checked_at": retrieved_at,
        "message": f'Live — latest {latest["season"]} {latest["year"]}: {latest["value"]:+.2f} °C',
        "source": "NOAA/CPC RONI (ERSSTv6)"
    })
    print(f'RONI: {latest["season"]} {latest["year"]} {latest["value"]:+.2f} °C')


def update_mjo(climate: dict, status: dict, retrieved_at: str) -> None:
    current = indicator(climate, "mjo_rmm")
    published_date = current.get("valid_time") or ""
    if MJO_HISTORY.exists():
        saved = json.loads(MJO_HISTORY.read_text(encoding="utf-8"))
        history_date = max((row["date"] for row in saved["values"]), default="")
        published_date = max(published_date, history_date)
    checked_date = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00")).astimezone(timezone.utc).date()
    for source_url in (MJO_URL, MJO_FALLBACK_URL):
        try:
            rows = parse_mjo(fetch_text(source_url, referer=MJO_PAGE))
            latest_date = date.fromisoformat(rows[-1]["date"])
            if latest_date > checked_date:
                raise ValueError(f"BoM RMM observation {latest_date} is after UTC check date {checked_date}")
            if latest_date.isoformat() < published_date:
                raise ValueError(f"BoM RMM ends {latest_date}, before the published observation {published_date}")
            if source_url == MJO_FALLBACK_URL and (checked_date - latest_date).days > 3:
                raise ValueError(f"BoM RMM fallback ends {latest_date}, outside the 72-hour freshness window")
            break
        except Exception as exc:
            if source_url == MJO_FALLBACK_URL:
                raise
            print(f"MJO primary endpoint failed ({type(exc).__name__}: {exc}); trying fallback...")
    if observed_unchanged(MJO_HISTORY, rows, source_url, status, 'MJO / RMM'):
        return
    latest = rows[-1]
    current.update({
        "value": round(latest["amplitude"], 2),
        "units": None,
        "state": f'Phase {latest["phase"]} — {mjo_region(latest["phase"])}',
        "valid_time": latest["date"],
        "source_name": "Australian Bureau of Meteorology — Wheeler-Hendon RMM",
        "source_url": MJO_PAGE,
        "data_url": source_url,
        "retrieved_at": retrieved_at,
        "freshness_hours": 72,
        "phase": latest["phase"],
        "amplitude": round(latest["amplitude"], 3),
        "rmm1": round(latest["rmm1"], 4),
        "rmm2": round(latest["rmm2"], 4),
        "phase_region": mjo_region(latest["phase"]),
        "signal_strength": mjo_strength(latest["amplitude"]),
        "provisional": False,
        "note": "Observed Wheeler-Hendon RMM state only; no precipitation or flash-flood implication is inferred."
    })
    MJO_HISTORY.write_text(json.dumps({
        "schema_version": "1.0",
        "indicator": "mjo_rmm",
        "source_name": "Australian Bureau of Meteorology — Wheeler-Hendon RMM",
        "source_url": MJO_PAGE,
        "data_url": source_url,
        "retrieved_at": retrieved_at,
        "values": rows,
    }, indent=2) + "\n", encoding="utf-8")
    dataset(status, "MJO / RMM").update({
        "status": "live", "checked_at": retrieved_at,
        "message": f'Live — {latest["date"]}: phase {latest["phase"]}, amplitude {latest["amplitude"]:.2f}',
        "source": "Australian Bureau of Meteorology Wheeler-Hendon RMM"
    })
    print(f'MJO/RMM: {latest["date"]} phase {latest["phase"]}, amplitude {latest["amplitude"]:.2f}')



def update_pna(climate: dict, status: dict, retrieved_at: str) -> None:
    source_url = PNA_URL
    try:
        text = fetch_text(PNA_URL, referer=PNA_PAGE)
    except Exception as primary_exc:
        print(f"PNA primary endpoint failed ({type(primary_exc).__name__}: {primary_exc}); trying legacy fallback...")
        source_url = PNA_FALLBACK_URL
        text = fetch_text(PNA_FALLBACK_URL, referer=PNA_PAGE)

    rows = parse_pna(text)
    if observed_unchanged(PNA_HISTORY, rows, source_url, status, 'PNA'):
        return
    latest = rows[-1]
    value = latest["value"]
    indicator(climate, "pna").update({
        "value": round(value, 3),
        "units": "σ",
        "state": pna_state(value),
        "valid_time": latest["date"],
        "source_name": "NOAA Climate Prediction Center — Daily PNA Index (CDAS 500-hPa)",
        "source_url": PNA_PAGE,
        "data_url": source_url,
        "retrieved_at": retrieved_at,
        "freshness_hours": 72,
        "provisional": False,
        "note": "Observed standardized daily PNA index only; no precipitation or flash-flood implication is inferred."
    })
    PNA_HISTORY.write_text(json.dumps({
        "schema_version": "1.0",
        "indicator": "pna",
        "source_name": "NOAA Climate Prediction Center — Daily PNA Index (CDAS 500-hPa)",
        "source_url": PNA_PAGE,
        "data_url": source_url,
        "retrieved_at": retrieved_at,
        "values": rows,
    }, indent=2) + "\n", encoding="utf-8")
    dataset(status, "PNA").update({
        "status": "live", "checked_at": retrieved_at,
        "message": f'Live — {latest["date"]}: {value:+.3f} σ',
        "source": "NOAA/CPC daily PNA index"
    })
    print(f'PNA: {latest["date"]} {value:+.3f} σ')


def update_nao(climate: dict, status: dict, retrieved_at: str) -> None:
    source_url = NAO_URL
    try:
        text = fetch_text(NAO_URL, referer=NAO_PAGE)
    except Exception as primary_exc:
        print(f"NAO primary endpoint failed ({type(primary_exc).__name__}: {primary_exc}); trying legacy fallback...")
        source_url = NAO_FALLBACK_URL
        text = fetch_text(NAO_FALLBACK_URL, referer=NAO_PAGE)

    # CPC's NAO and PNA daily files use the same current/legacy layout.
    rows = parse_pna(text)
    if observed_unchanged(NAO_HISTORY, rows, source_url, status, 'NAO'):
        return
    latest = rows[-1]
    value = latest["value"]
    indicator(climate, "nao").update({
        "value": round(value, 3),
        "units": "σ",
        "state": nao_state(value),
        "valid_time": latest["date"],
        "source_name": "NOAA Climate Prediction Center — Daily NAO Index (CDAS 500-hPa)",
        "source_url": NAO_PAGE,
        "data_url": source_url,
        "retrieved_at": retrieved_at,
        "freshness_hours": 72,
        "provisional": False,
        "note": "Observed standardized daily NAO index only; no precipitation or flash-flood implication is inferred."
    })
    NAO_HISTORY.write_text(json.dumps({
        "schema_version": "1.0",
        "indicator": "nao",
        "source_name": "NOAA Climate Prediction Center — Daily NAO Index (CDAS 500-hPa)",
        "source_url": NAO_PAGE,
        "data_url": source_url,
        "retrieved_at": retrieved_at,
        "values": rows,
    }, indent=2) + "\n", encoding="utf-8")
    dataset(status, "NAO").update({
        "status": "live", "checked_at": retrieved_at,
        "message": f'Live — {latest["date"]}: {value:+.3f} σ',
        "source": "NOAA/CPC daily NAO index"
    })
    print(f'NAO: {latest["date"]} {value:+.3f} σ')


def record_error(status: dict, dataset_name: str, retrieved_at: str, exc: Exception) -> None:
    dataset(status, dataset_name).update({
        "status": "fetch_error",
        "checked_at": retrieved_at,
        "message": f"Fetch failed: {type(exc).__name__}: {exc}",
    })


def main() -> None:
    retrieved_at = utc_now()
    climate = json.loads(CLIMATE.read_text(encoding="utf-8"))
    status = json.loads(STATUS.read_text(encoding="utf-8"))
    failures: list[str] = []

    for name, fn in (("RONI / ENSO", update_roni), ("MJO / RMM", update_mjo), ("PNA", update_pna), ("NAO", update_nao)):
        try:
            fn(climate, status, retrieved_at)
        except Exception as exc:
            record_error(status, name, retrieved_at, exc)
            failures.append(f"{name}: {type(exc).__name__}: {exc}")

    # Phase 2B: cache authoritative forward climate-driver guidance. Forecast
    # retrieval failures degrade the forecast panel but do not erase observed data.
    forecast_failures = update_forward_guidance(retrieved_at)
    if forecast_failures:
        print("Forward-guidance warnings: " + " | ".join(forecast_failures))

    structured_failures = update_structured_gefs_teleconnections(retrieved_at)
    if structured_failures:
        print("Structured-GEFS warnings: " + " | ".join(structured_failures))

    ecmwf_structured_failures = update_structured_ecmwf_evidence(retrieved_at)
    if ecmwf_structured_failures:
        print("Structured-ECMWF warnings: " + " | ".join(ecmwf_structured_failures))

    climate["generated_at"] = retrieved_at
    status["generated_at"] = retrieved_at
    status["overall_status"] = "current" if not failures else "degraded"
    CLIMATE.write_text(json.dumps(climate, indent=2) + "\n", encoding="utf-8")
    STATUS.write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")

    if failures:
        raise SystemExit("\n".join(failures))
    print("Phase 2B.3.2 structured ECMWF evidence update complete.")


if __name__ == "__main__":
    main()
