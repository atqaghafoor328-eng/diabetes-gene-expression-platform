"""Data functions: load GEO, build expression matrix, sample info, gene mapping."""
import os
import re

import gzip
import requests
import GEOparse
import numpy as np
import pandas as pd

CACHE_DIR = "geo_cache"


def _soft_url(accession):
    """NCBI folder rule: GSE25724 -> GSE25nnn"""
    stub = accession[:-3] + "nnn"
    return (f"https://ftp.ncbi.nlm.nih.gov/geo/series/{stub}/{accession}"
            f"/soft/{accession}_family.soft.gz")


def _gzip_ok(path):
    """Check that the downloaded .gz file is complete and not broken."""
    try:
        with gzip.open(path, "rb") as f:
            while f.read(1024 * 1024):
                pass
        return True
    except Exception:
        return False


def load_geo(accession):
    """Download the GEO series over HTTPS (cached in geo_cache) and parse it."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, f"{accession}_family.soft.gz")

    # remove a broken file from an earlier failed download
    if os.path.exists(path) and not _gzip_ok(path):
        os.remove(path)

    if not os.path.exists(path):
        tmp = path + ".part"
        last_error = None
        for attempt in range(3):  # try up to 3 times
            try:
                with requests.get(_soft_url(accession), stream=True, timeout=60) as r:
                    r.raise_for_status()
                    with open(tmp, "wb") as f:
                        for chunk in r.iter_content(1024 * 1024):
                            f.write(chunk)
                if _gzip_ok(tmp):
                    os.replace(tmp, path)
                    break
                last_error = "Downloaded file was incomplete"
            except Exception as e:
                last_error = e
        else:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise RuntimeError(f"Download failed after 3 tries: {last_error}")

    return GEOparse.get_GEO(filepath=path, silent=True)


def samples_of_platform(gse, gpl_name):
    return [
        n for n, g in gse.gsms.items()
        if g.metadata.get("platform_id", [""])[0] == gpl_name
    ]


def build_expression(gse, samples):
    """Probe x sample table from the VALUE column of every sample."""
    cols = {}
    for n in samples:
        t = gse.gsms[n].table
        if t is None or t.empty or "VALUE" not in t.columns:
            continue
        s = pd.to_numeric(t.set_index("ID_REF")["VALUE"], errors="coerce")
        cols[n] = s[~s.index.duplicated()]
    return pd.DataFrame(cols)


def build_phenotype(gse, samples):
    """Sample information (title, source, characteristics) as a table."""
    rows = []
    for n in samples:
        g = gse.gsms[n]
        r = {
            "sample": n,
            "title": g.metadata.get("title", [""])[0],
            "source": g.metadata.get("source_name_ch1", [""])[0],
        }
        for i, c in enumerate(g.metadata.get("characteristics_ch1", [])):
            if ":" in c:
                k, v = c.split(":", 1)
                r[k.strip()] = v.strip()
            else:
                r[f"characteristic_{i}"] = c.strip()
        rows.append(r)
    return pd.DataFrame(rows).set_index("sample")


def guess_symbol_column(cols):
    """Find the platform column that contains gene symbols."""
    for c in cols:
        if "symbol" in c.lower():
            return c
    for c in cols:
        if "gene_assignment" in c.lower():
            return c
    for c in cols:
        if "gene" in c.lower():
            return c
    return cols[0]


def clean_symbol(x):
    x = str(x).strip()
    if x in ("", "nan", "---", "NA", "None"):
        return np.nan
    x = x.split("///")[0]
    if "//" in x:
        parts = [p.strip() for p in x.split("//")]
        x = parts[1] if len(parts) > 1 else parts[0]
    else:
        x = re.split(r"[;,|]", x)[0]
    x = x.strip()
    return x if x else np.nan


def probes_to_genes(expr, gpl_table, symbol_col):
    """Convert probe IDs to gene symbols (many probes per gene -> average)."""
    sym = gpl_table.set_index("ID")[symbol_col].map(clean_symbol)
    sym = sym[~sym.index.duplicated()].reindex(expr.index)
    ok = sym.notna()
    out = expr[ok].copy()
    out.index = sym[ok].values
    return out.groupby(level=0).mean()


def needs_log2(df):
    """Large values mean the data is not log-transformed yet (same idea as GEO2R)."""
    q = np.nanquantile(df.values, [0, 0.25, 0.99, 1.0])
    return bool(q[2] > 100 or (q[3] - q[0] > 50 and q[1] > 0))