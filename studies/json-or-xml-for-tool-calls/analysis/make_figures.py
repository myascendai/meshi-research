"""Three-model figures for v3.1. No model or network calls.

Usage (from blog-drafts/json-vs-xml-tool-calling/):
    python3 -I draft/v3/arxiv/figures/make_figures.py data/tables draft/v3/analysis/recompute_output.txt draft/v3/arxiv/figures

Inputs: stored aggregate and contrast tables (success, estimates, 95% intervals) and the asserted
recompute output (Bonferroni intervals, format-error workflows per condition). Writes fig{1,2,3}.{pdf,png}.
"""
import csv, re, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

TABLES, RECOMPUTE, OUT = sys.argv[1:4]
MODELS = {"luna": "GPT-6 Luna", "glm": "GLM-5.3", "muse": "Muse Spark 1.3 Contributor"}
SHORT = {"luna": "GPT-6 Luna", "glm": "GLM-5.3", "muse": "Muse"}
CONDS = ("jj", "xj", "jx", "xx", "sj")
CONTRASTS = {"xml_minus_json": "XML minus JSON", "output_environment_interaction": "Output x environment",
             "schema_minus_jj": "Schema minus raw JSON"}
COL = {"luna": "#2a78d6", "glm": "#eb6834", "muse": "#1baf7a"}  # categorical slots 1-3, validated all-pairs (light)
SURF, INK, INK2, GRID, BASE = "#fcfcfb", "#0b0b0b", "#52514e", "#e1e0d9", "#c3c2b7"

rows = lambda p: list(csv.DictReader(open(f"{TABLES}/{p}")))
agg = {(r["model"], r["condition"]): r for p in ("original", "muse") for r in rows(f"{p}/aggregate.csv") if r["phase"] == "heldout"}
con = {(r["model"], r["contrast"]): r for p in ("original", "muse") for r in rows(f"{p}/contrasts.csv") if r["estimate"]}
text = open(RECOMPUTE).read()
num = r"([+-]\d+\.\d)"
bonf = {(m, k): (float(lo), float(hi)) for m, k, _, _, _, lo, hi in
        re.findall(rf"^  (\w+)\s+(\w+)\s+{num} \| \[{num}, {num}\] \| \[{num}, {num}\]$", text, re.M)}
fmt = {}
for m in MODELS:
    block = text.split(f"## failure modes / {m}\n", 1)[1].split("\n##", 1)[0]
    fmt[m] = {c: int(re.search(rf"wf_any_format_error_{c}: (\d+)", block).group(1)) for c in CONDS}
assert len(bonf) == 9 and [sum(fmt[m].values()) for m in MODELS] == [9, 27, 432]

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "axes.edgecolor": BASE, "axes.labelcolor": INK2,
                     "xtick.color": INK2, "ytick.color": INK, "figure.facecolor": SURF, "axes.facecolor": SURF,
                     "savefig.facecolor": SURF, "pdf.fonttype": 42})
legend = [Line2D([], [], color=COL[m], marker="o", linestyle="", markersize=5.5, label=n) for m, n in MODELS.items()]


def frame(ax):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def save(fig, name):
    for ext in ("pdf", "png"):
        fig.savefig(f"{OUT}/{name}.{ext}", dpi=300)
    plt.close(fig)


def rows_y(i, j):  # condition i from the top, model j offset within the row
    return len(CONDS) - 1 - i + 0.24 * (1 - j)


# Figure 1: success over known outcomes.
fig, ax = plt.subplots(figsize=(6.5, 2.5))
frame(ax)
for j, m in enumerate(MODELS):
    for i, c in enumerate(CONDS):
        r = agg[(m, c)]
        ax.scatter(100 * int(r["success"]) / int(r["known"]), rows_y(i, j), s=30, color=COL[m],
                   edgecolor=SURF, linewidth=1.1, zorder=3)
ax.set_yticks(range(len(CONDS)), list(reversed(CONDS)), family="DejaVu Sans Mono")
ax.set_xlim(0, 100)
ax.set_xlabel("Task success over known outcomes (%)")
ax.legend(handles=legend, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, frameon=False,
          handletextpad=0.2, columnspacing=1.4)
fig.tight_layout()
save(fig, "fig1-success")

# Figure 2: contrasts, 95% interval (thick) and Bonferroni interval (thin).
fig, axs = plt.subplots(1, 3, figsize=(6.5, 2.1), sharex=True, sharey=True)
for ax, (k, title) in zip(axs, CONTRASTS.items()):
    frame(ax)
    ax.axvline(0, color=BASE, linewidth=1.0, zorder=1)
    for j, m in enumerate(MODELS):
        r = con[(m, k)]
        e, lo, hi = (100 * float(r[c]) for c in ("estimate", "stability_low", "stability_high"))
        ax.plot(bonf[(m, k)], [-j, -j], color=COL[m], linewidth=0.9, alpha=0.6, solid_capstyle="round", zorder=2)
        ax.plot([lo, hi], [-j, -j], color=COL[m], linewidth=2.6, solid_capstyle="round", zorder=3)
        ax.scatter([e], [-j], s=30, color=COL[m], edgecolor=SURF, linewidth=1.1, zorder=4)
    ax.set_title(title, fontsize=8, color=INK, loc="left")
    ax.set_xlim(-28, 26)
    ax.set_xticks((-20, -10, 0, 10, 20))
axs[0].set_yticks((0, -1, -2), [SHORT[m] for m in MODELS])
axs[0].set_ylim(-2.6, 0.6)
axs[1].set_xlabel("Contrast in task success (pp)")
fig.tight_layout(w_pad=0.6)
save(fig, "fig2-contrasts")

# Figure 3: workflows with at least one format error, by condition.
fig, ax = plt.subplots(figsize=(6.5, 2.6))
frame(ax)
for j, m in enumerate(MODELS):
    for i, c in enumerate(CONDS):
        v, y = fmt[m][c], rows_y(i, j)
        ax.barh(y, v, height=0.2, color=COL[m], zorder=3)
        ax.text(v + 1, y, str(v), va="center", ha="left", fontsize=6.5, color=INK2)
ax.set_yticks(range(len(CONDS)), list(reversed(CONDS)), family="DejaVu Sans Mono")
ax.set_xlim(0, 100)
ax.set_xlabel("Main-panel workflows with at least one format error (95 or 96 known per condition)")
ax.legend(handles=legend, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, frameon=False,
          handletextpad=0.2, columnspacing=1.4)
fig.tight_layout()
save(fig, "fig3-format-errors")
print("wrote fig1-success, fig2-contrasts, fig3-format-errors (.pdf, .png)")
