import numpy as np


def status_color(s):
    return {"OK": "#2ca02c", "WARNING": "#ff9900", "REJECT": "#d62728"}[s]


def draw_lj(fig, title, level, pts):
    fig.clear()
    ax = fig.add_subplot(111)
    mean, sd = level["mean"], level["sd"]
    for k, c in [(1, "#2ca02c"), (2, "#ff9900"), (3, "#d62728")]:
        for s in (1, -1):
            ax.axhline(mean + s * k * sd, color=c, ls="--", lw=0.8)
            ax.text(1.005, mean + s * k * sd, f"{'+' if s > 0 else '-'}{k}SD",
                    transform=ax.get_yaxis_transform(), va="center", fontsize=7, color=c)
    ax.axhline(mean, color="k", lw=1)
    if pts:
        x = np.arange(1, len(pts) + 1)
        y = [p["value"] for p in pts]
        ax.plot(x, y, "-", color="gray", lw=0.8)
        ax.scatter(x, y, c=[status_color(p["status"]) for p in pts], zorder=3, s=36)
        step = max(1, len(pts) // 10)
        idx = list(range(0, len(pts), step))
        ax.set_xticks([x[i] for i in idx])
        ax.set_xticklabels([pts[i]["run_dt"][5:16].replace("T", "\n") for i in idx], fontsize=7)
    ax.set_ylim(mean - 3.8 * sd, mean + 3.8 * sd)
    ax.set_title(title, fontsize=10)
    ax.set_ylabel("Value")
    ax.grid(alpha=0.2)
    fig.subplots_adjust(left=0.08, right=0.92, bottom=0.17, top=0.9)


def draw_nmedx(fig, items, title="Normalized method decision chart (NMEDx)"):
    """items: list of (label, metrics dict). Axes are % of TEa. Sigma line s: nbias + s*ncv = 100."""
    fig.clear()
    ax = fig.add_subplot(111)
    x = np.linspace(0, 100, 200)
    ax.set_xlim(0, 100); ax.set_ylim(0, 50)
    lower = np.zeros_like(x)
    for s, c in [(6, "#2ca02c"), (5, "#8bc34a"), (4, "#ffd54f"), (3, "#ff9800"), (2, "#d62728")]:
        upper = (100 - x) / s
        ax.fill_between(x, lower, upper, color=c, alpha=0.25)
        ax.plot(x, upper, color=c, lw=1)
        yy = (100 - 2) / s
        ax.text(2, min(yy, 49) - 1.5 if s > 2 else 47, f"{s}σ", fontsize=8, color=c)
        lower = upper
    ax.fill_between(x, lower, 50, color="#b71c1c", alpha=0.12)
    for label, m in items:
        if m is None:
            continue
        ax.scatter([min(m["nbias"], 100)], [min(m["ncv"], 50)], s=60, c="k", zorder=4)
        ax.annotate(f"{label} ({m['sigma']:.1f}σ)", (min(m["nbias"], 100), min(m["ncv"], 50)),
                    textcoords="offset points", xytext=(6, 6), fontsize=8)
    ax.set_xlabel("Normalized bias (% of TEa)")
    ax.set_ylabel("Normalized CV (% of TEa)")
    ax.set_title(title, fontsize=10)
    fig.subplots_adjust(left=0.1, right=0.96, bottom=0.14, top=0.92)
