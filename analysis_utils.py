"""Analysis functions: differential expression (LFC, p-value, FDR)."""
import numpy as np
import pandas as pd
from scipy import stats


def bh_fdr(p):
    """Benjamini-Hochberg correction (adjusted p-value / FDR)."""
    p = np.asarray(p, float)
    out = np.full_like(p, np.nan)
    ok = ~np.isnan(p)
    pv = p[ok]
    n = len(pv)
    if n == 0:
        return out
    order = np.argsort(pv)
    ranked = pv[order] * n / (np.arange(n) + 1)
    ranked = np.minimum.accumulate(ranked[::-1])[::-1]
    tmp = np.empty(n)
    tmp[order] = np.minimum(ranked, 1)
    out[ok] = tmp
    return out


def differential_expression(expr, control, case):
    """Compare Diabetic (case) vs Control for every gene.

    logFC = mean(case) - mean(control)   (data is already log2)
    positive logFC -> higher in diabetes, negative -> lower in diabetes
    """
    a = expr[control].values
    b = expr[case].values
    t, p = stats.ttest_ind(b, a, axis=1, equal_var=False, nan_policy="omit")
    res = pd.DataFrame({
        "gene": expr.index,
        "mean_control": np.nanmean(a, axis=1),
        "mean_diabetic": np.nanmean(b, axis=1),
        "logFC": np.nanmean(b, axis=1) - np.nanmean(a, axis=1),
        "t_stat": t,
        "pvalue": p,
    })
    res["padj"] = bh_fdr(res["pvalue"].values)
    res = res.dropna(subset=["logFC", "pvalue"])
    return res.sort_values("pvalue").reset_index(drop=True)