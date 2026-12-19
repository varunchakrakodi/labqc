import numpy as np
from westgard import FULL

MIN_N = 10


def sigma_metrics(level, values, tea):
    """Sigma = (TEa% - |bias%|) / CV%. Bias is measured against the level's reference mean
    (peer/EQA/assigned value) if set, otherwise against the baseline target mean."""
    if not tea or tea <= 0:
        return None
    ref = level.get("ref_mean") or level["mean"]
    n = len(values)
    if n >= MIN_N:
        obs, sd = float(np.mean(values)), float(np.std(values, ddof=1))
        source = f"run data (n={n})"
    else:
        obs, sd = level["mean"], level["sd"]
        source = f"baseline (only {n} runs; need {MIN_N})"
    if not obs or not ref or sd <= 0:
        return None
    cv = sd / obs * 100
    bias = abs(obs - ref) / ref * 100
    sigma = (tea - bias) / cv
    return dict(n=n, obs_mean=obs, ref=ref, cv=cv, bias=bias, tea=tea, sigma=sigma,
                nbias=bias / tea * 100, ncv=cv / tea * 100, source=source,
                has_ref=bool(level.get("ref_mean")))


def classify(s):
    if s >= 6: return "World class"
    if s >= 5: return "Excellent"
    if s >= 4: return "Good"
    if s >= 3: return "Marginal"
    return "Unacceptable"


def recommend(sigma):
    """Sigma-based QC design (modelled on the Westgard Sigma Rules). N = controls per run,
    R = number of runs the rules are applied across."""
    if sigma is None:
        return dict(rules=set(FULL), n=2, r=1, text="Standard multirule (no sigma available).")
    if sigma >= 6:
        return dict(rules={"1-3s"}, n=2, r=1, text="Single rule 1-3s is enough.")
    if sigma >= 5:
        return dict(rules={"1-3s", "2-2s", "R-4s"}, n=2, r=1, text="1-3s / 2-2s / R-4s multirule.")
    if sigma >= 4:
        return dict(rules={"1-3s", "2-2s", "R-4s", "4-1s"}, n=4, r=1,
                    text="1-3s / 2-2s / R-4s / 4-1s with 4 controls per run (or 2 controls over 2 runs).")
    if sigma >= 3:
        return dict(rules={"1-3s", "2-2s", "R-4s", "4-1s", "8x"}, n=4, r=2,
                    text="Full multirule with 8x; 4 controls per run over 2 runs.")
    return dict(rules={"1-3s", "2-2s", "R-4s", "4-1s", "8x"}, n=6, r=2,
                text="Maximum QC (more controls, more frequent runs). The method itself needs "
                     "improvement: reduce bias/imprecision before relying on QC rules.")


def sigma_lines(m, rec):
    if m is None:
        return ["Sigma not available: set the lot's TEa (%) and make sure the level has a valid mean/SD."]
    out = [f"Sigma = {m['sigma']:.2f} ({classify(m['sigma'])}); TEa {m['tea']:.2f}%, "
           f"bias {m['bias']:.2f}%, CV {m['cv']:.2f}% (from {m['source']}).",
           f"Recommended QC design: {rec['text']} N={rec['n']}, R={rec['r']}."]
    if not m["has_ref"]:
        out.append("No peer/EQA reference mean set for this level, so bias is measured against the "
                   "baseline mean and understates true bias. Set a reference mean for a realistic sigma.")
    return out
