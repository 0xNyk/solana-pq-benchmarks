#!/usr/bin/env python3
"""
Generate publication-grade 2x2 dark-theme chart for SIMD-0781 Witness-Fee & Shredder Stress Test.
Zero em dashes or en dashes anywhere.
"""

import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np

OUT_DIR = Path(__file__).resolve().parent
SHRED_JSON = OUT_DIR / "shred_stress_results.json"
FEE_JSON = OUT_DIR / "fee_curve_results.json"
PNG_OUT = OUT_DIR / "simd0781_witness_stress_chart.png"

with SHRED_JSON.open() as f:
    shred_data = json.load(f)
with FEE_JSON.open() as f:
    fee_data = json.load(f)

# Styling
BG = "#0d1117"
CARD = "#161b22"
GRID = "#28303d"
TEXT = "#e6edf3"
MUTED = "#9aa4b2"
RED = "#ff6b6b"
CYAN = "#38bdf8"
GREEN = "#22c55e"
AMBER = "#f59e0b"
PURPLE = "#a78bfa"
GRAY = "#64748b"

plt.rcParams.update({
    "figure.facecolor": BG,
    "axes.facecolor": CARD,
    "axes.edgecolor": GRID,
    "axes.labelcolor": TEXT,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "text.color": TEXT,
    "font.family": "DejaVu Sans",
    "font.size": 10,
})

fig, axes = plt.subplots(2, 2, figsize=(16.5, 11.2), dpi=180)
fig.subplots_adjust(left=0.115, right=0.955, top=0.895, bottom=0.075, wspace=0.27, hspace=0.34)

fig.suptitle(
    "SIMD-0781 Shredder, FEC, RPC Egress & Byte-Tiered Witness Fee Stress Test",
    fontsize=16, fontweight="bold", color=TEXT, y=0.962
)
fig.text(
    0.5, 0.927,
    "Real 1,000-Tx Mainnet DeFi Dataset | 200ms Slots (5 slots/s) | 963 B Data Shreds | 32:32 FEC | 60M CU Block Limit",
    ha="center", fontsize=10.5, color=MUTED
)

# ------------------------------------------------------------------
# Panel 1: Shreds per 200ms Slot across 0%-100% PQ Mix (1k/3k/5k TPS)
# ------------------------------------------------------------------
ax1 = axes[0, 0]
sims = shred_data["simulations"]
mixes = [0, 10, 25, 50, 75, 100]

def get_series(scheme, tps, field):
    lookup = {(r["scheme"], r["tps"], r["pq_mix_pct"]): r[field] for r in sims}
    return [lookup[(scheme, tps, m)] for m in mixes]

ml_5k = get_series("mldsa44", 5000, "mono_total_shreds_mean")
fn_5k = get_series("fndsa512", 5000, "mono_total_shreds_mean")
ml_3k = get_series("mldsa44", 3000, "mono_total_shreds_mean")
fn_3k = get_series("fndsa512", 3000, "mono_total_shreds_mean")
ml_1k = get_series("mldsa44", 1000, "mono_total_shreds_mean")
fn_1k = get_series("fndsa512", 1000, "mono_total_shreds_mean")

ax1.plot(mixes, ml_5k, "-o", color=RED, lw=2.4, ms=5.5, label="ML-DSA-44 (5,000 TPS)")
ax1.plot(mixes, fn_5k, "--s", color=CYAN, lw=2.4, ms=5.5, label="FN-DSA-512 (5,000 TPS)")
ax1.plot(mixes, ml_3k, "-^", color="#fb923c", lw=1.8, ms=4.5, alpha=0.9, label="ML-DSA-44 (3,000 TPS)")
ax1.plot(mixes, fn_3k, "--^", color="#7dd3fc", lw=1.6, ms=4.5, alpha=0.85, label="FN-DSA-512 (3,000 TPS)")
ax1.plot(mixes, ml_1k, "-.", color="#fca5a5", lw=1.3, alpha=0.75, label="ML-DSA-44 (1,000 TPS)")
ax1.plot(mixes, fn_1k, ":", color="#bae6fd", lw=1.3, alpha=0.75, label="FN-DSA-512 (1,000 TPS)")

ax1.axhline(32768, color=AMBER, ls="--", lw=1.6, alpha=0.95)
ax1.text(2, 33300, "32,768 Shred Cliff (16,384 Data + 16,384 FEC | Agave Data Cap = 32,768 Data)",
         color=AMBER, fontsize=8.3, fontweight="bold")

# Clean direct right-edge labels at 100% PQ (zero line overlap)
ax1.text(102, ml_5k[-1], f"{ml_5k[-1]:,.0f}", color=RED, fontsize=8.8, fontweight="bold", va="center", ha="left")
ax1.text(102, fn_5k[-1] - 350, f"{fn_5k[-1]:,.0f}\n(-43.9%)", color=CYAN, fontsize=8.4, fontweight="bold", va="center", ha="left")

# TPS ceiling callout box
ceil_txt = (
    "100% PQ Shred Ceiling (32k Data Shreds):\n"
    "  ML-DSA-44:  28,070 TPS (14,035 @ 32k total)\n"
    "  FN-DSA-512: 50,055 TPS (25,025 @ 32k total)"
)
ax1.text(0.025, 0.72, ceil_txt, transform=ax1.transAxes, fontsize=8.0, color=TEXT,
         bbox=dict(boxstyle="round,pad=0.45", facecolor="#0f172a", edgecolor=GRID, alpha=0.92))

ax1.set_title("1. Total Shreds per 200ms Slot (Data + 32:32 FEC)", fontsize=11.5, fontweight="bold", pad=10)
ax1.set_xlabel("PQ Transaction Mix (%)")
ax1.set_ylabel("Total Shreds / 200ms Slot")
ax1.set_xlim(-3, 118)
ax1.set_ylim(0, 36500)
ax1.set_xticks(mixes)
ax1.yaxis.set_major_formatter(ticker.StrMethodFormatter("{x:,.0f}"))
ax1.grid(True, color=GRID, ls=":", lw=0.8)
ax1.legend(loc="upper left", bbox_to_anchor=(0.01, 0.67), fontsize=7.6, frameon=True,
           facecolor="#0f172a", edgecolor=GRID, ncol=2)

# ------------------------------------------------------------------
# Panel 2: Blockstore (TB/day) & RPC getBlock Egress (Mbps/reader) at 5k TPS
# ------------------------------------------------------------------
ax2 = axes[0, 1]
lookup5k = {(r["scheme"], r["pq_mix_pct"]): r for r in sims if r["tps"] == 5000}
r_ml100 = lookup5k[("mldsa44", 100)]
r_fn100 = lookup5k[("fndsa512", 100)]

cats = ["ML-DSA-44\n(Monolithic)", "FN-DSA-512\n(Monolithic)", "SIMD-0781\nWitness-Pruned"]
disk_vals = [r_ml100["mono_blockstore_tb_day"], r_fn100["mono_blockstore_tb_day"], r_ml100["pruned_blockstore_tb_day"]]
rpc_b64_vals = [r_ml100["mono_rpc_b64_mbps_per_reader"], r_fn100["mono_rpc_b64_mbps_per_reader"], r_ml100["pruned_rpc_b64_mbps_per_reader"]]
rpc_hex_vals = [r_ml100["mono_rpc_hex_mbps_per_reader"], r_fn100["mono_rpc_hex_mbps_per_reader"], r_ml100["pruned_rpc_b64_mbps_per_reader"]]

x = np.arange(len(cats))
w = 0.25

ax2_r = ax2.twinx()
b1 = ax2.bar(x - w, disk_vals, width=w, color=[RED, CYAN, GREEN], edgecolor="#0d1117", label="Blockstore (TB/day)")
b2 = ax2_r.bar(x, rpc_b64_vals, width=w, color="#f59e0b", alpha=0.88, edgecolor="#0d1117", label="RPC getBlock Base64 (Mbps/reader)")
b3 = ax2_r.bar(x + w, rpc_hex_vals, width=w, color="#a78bfa", alpha=0.88, edgecolor="#0d1117", label="RPC JSON Hex PQ (Mbps/reader)")

for rect, v in zip(b1, disk_vals):
    ax2.text(rect.get_x() + rect.get_width() / 2, v + 0.06, f"{v:.2f}\nTB/d", ha="center", va="bottom", fontsize=8.0, fontweight="bold", color=TEXT)
for rect, v in zip(b2, rpc_b64_vals):
    ax2_r.text(rect.get_x() + rect.get_width() / 2, v + 8, f"{v:.0f}", ha="center", va="bottom", fontsize=8.0, fontweight="bold", color=AMBER)
for rect, v in zip(b3, rpc_hex_vals):
    ax2_r.text(rect.get_x() + rect.get_width() / 2, v + 8, f"{v:.0f}", ha="center", va="bottom", fontsize=8.0, fontweight="bold", color=PURPLE)

ax2.set_title("2. Blockstore & RPC getBlock Egress (5,000 TPS, 100% PQ)", fontsize=11.5, fontweight="bold", pad=10)
ax2.set_xticks(x)
ax2.set_xticklabels(cats, fontsize=9.2, color=TEXT)
ax2.set_ylabel("Validator Blockstore Growth (TB/day)", color=TEXT)
ax2_r.set_ylabel("RPC Egress per Reader (Mbps)", color=AMBER)
ax2.set_ylim(0, 3.55)
ax2_r.set_ylim(0, 600)
ax2.grid(True, axis="y", color=GRID, ls=":", lw=0.8)
ax2_r.spines["top"].set_visible(False)
ax2_r.spines["right"].set_color(GRID)
ax2_r.tick_params(axis="y", colors=AMBER)

# Savings badge
ax2.text(0.50, 0.86,
         "SIMD-0781 Pruned vs Monolithic ML-DSA-44:\n"
         "  Blockstore: -75.6% (2.43 -> 0.59 TB/day)\n"
         "  RPC JSON Hex: -82.4% (416 -> 73 Mbps/reader)",
         transform=ax2.transAxes, fontsize=8.2, color=GREEN, ha="left", va="top",
         bbox=dict(boxstyle="round,pad=0.45", facecolor="#0f172a", edgecolor=GREEN, alpha=0.92))

# Combined legend
h1, l1 = ax2.get_legend_handles_labels()
h2, l2 = ax2_r.get_legend_handles_labels()
ax2.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=7.6, frameon=True, facecolor="#0f172a", edgecolor=GRID)

# ------------------------------------------------------------------
# Panel 3: Adversarial Shred-Starvation Attack Cost (SOL/hr, log scale)
# ------------------------------------------------------------------
ax3 = axes[1, 0]
models_by_id = {m["model_id"]: m for m in fee_data["models"]}
order = [
    ("flat_5000", "Flat 5,000 lam/sig\n(Current)", RED),
    ("linear_50", "Linear 50 lam/B\n(0.64x parity)", "#fb923c"),
    ("linear_78_parity", "Linear Parity 78 lam/B\n(SIMD-0781)", AMBER),
    ("piecewise_tiered", "Piece-wise Tiered\n(78/117/195 lam/B)", PURPLE),
    ("convex_50_k20", "Convex 50 lam/B, k=20\n(Recommended)", GREEN),
    ("convex_78_k20", "Convex 78 lam/B, k=20\n(Parity + 21x)", CYAN),
]

y_pos = np.arange(len(order))
hr_vals = [models_by_id[k]["atk_32k_sol_per_hr"] for k, _, _ in order]
min_vals = [models_by_id[k]["atk_32k_sol_per_min"] for k, _, _ in order]
labels = [lbl for _, lbl, _ in order]
colors = [c for _, _, c in order]

bars3 = ax3.barh(y_pos, hr_vals, color=colors, edgecolor="#0d1117", height=0.62)
ax3.set_xscale("log")
ax3.set_yticks(y_pos)
ax3.set_yticklabels(labels, fontsize=8.7, color=TEXT)
ax3.invert_yaxis()
ax3.set_xlim(200, 3.5e8)
ax3.set_xlabel("Sustained Attack Cost to Saturate 32,768 Data Shreds/Slot (SOL / hour, log scale)")
ax3.set_title("3. Adversarial Shred-Starvation Cost (2-Sig ML-DSA-44 Spam)", fontsize=11.5, fontweight="bold", pad=10)
ax3.grid(True, axis="x", color=GRID, ls=":", lw=0.8)

for bar, hr, mn in zip(bars3, hr_vals, min_vals):
    mult = hr / hr_vals[0]
    mult_str = "1x (Vulnerable)" if mult < 1.1 else f"{mult:,.0f}x"
    ax3.text(hr * 1.18, bar.get_y() + bar.get_height() / 2,
             f"{hr:,.0f} SOL/hr ({mn:,.0f}/min) [{mult_str}]",
             va="center", ha="left", fontsize=8.2, fontweight="bold", color=TEXT)

# ------------------------------------------------------------------
# Panel 4: Honest User Fee vs Slot Witness Utilization (0%-100%)
# ------------------------------------------------------------------
ax4 = axes[1, 1]
sweep = fee_data["utilization_sweep"]
u_vals = [s["utilization_pct"] for s in sweep]
ml1_sol = [s["mldsa44_1sig_convex50_k20_lam"] / 1e9 for s in sweep]
ml2_sol = [s["mldsa44_2sig_convex50_k20_lam"] / 1e9 for s in sweep]
fn1_sol = [s["fndsa512_1sig_convex50_k20_lam"] / 1e9 for s in sweep]
fn2_sol = [s["fndsa512_2sig_convex50_k20_lam"] / 1e9 for s in sweep]
lin_ml1_sol = [s["mldsa44_1sig_linear78_lam"] / 1e9 for s in sweep]

ax4.axvspan(0, 50, color=GREEN, alpha=0.08)
ax4.axvspan(50, 100, color=RED, alpha=0.08)
ax4.axvline(50, color=AMBER, ls="--", lw=1.4)

ax4.plot(u_vals, ml2_sol, "-o", color=RED, lw=2.3, ms=4, label="2-sig ML-DSA-44 (Convex 50, k=20)")
ax4.plot(u_vals, ml1_sol, "-s", color="#fb923c", lw=2.2, ms=4, label="1-sig ML-DSA-44 (Convex 50, k=20)")
ax4.plot(u_vals, fn2_sol, "--^", color=CYAN, lw=2.0, ms=4, label="2-sig FN-DSA-512 (Convex 50, k=20)")
ax4.plot(u_vals, fn1_sol, "--d", color=GREEN, lw=2.2, ms=4, label="1-sig FN-DSA-512 (Convex 50, k=20)")
ax4.plot(u_vals, lin_ml1_sol, ":", color=MUTED, lw=1.6, label="1-sig ML-DSA-44 (Static 78 lam/B Parity)")

ax4.set_yscale("log")
ax4.set_ylim(5e-5, 2e-2)
ax4.set_xlim(0, 100)
ax4.set_title("4. Honest User Fee vs Slot Witness Utilization (Recommended Curve)", fontsize=11.5, fontweight="bold", pad=10)
ax4.set_xlabel("Slot Witness Budget Utilization (%)")
ax4.set_ylabel("Transaction Fee (SOL, log scale)")
ax4.yaxis.set_major_formatter(ticker.FuncFormatter(lambda y, _: f"{y:.4f}" if y >= 1e-4 else f"{y:.5f}"))
ax4.grid(True, color=GRID, ls=":", lw=0.8)

ax4.text(25, 1.35e-2, "Normal DeFi Zone (U <= 50%)\n1x Base Rate (50 lam/B)\n35% cheaper than static parity",
         ha="center", va="top", fontsize=8.0, color=GREEN, fontweight="bold",
         bbox=dict(boxstyle="round,pad=0.35", facecolor="#0f172a", edgecolor=GREEN, alpha=0.9))
ax4.text(75, 1.35e-2, "Spam Defense Zone (U > 50%)\nQuadratic Surge up to 21x\nBlocks shred starvation",
         ha="center", va="top", fontsize=8.0, color=RED, fontweight="bold",
         bbox=dict(boxstyle="round,pad=0.35", facecolor="#0f172a", edgecolor=RED, alpha=0.9))

ax4.legend(loc="lower right", fontsize=7.6, frameon=True, facecolor="#0f172a", edgecolor=GRID)

fig.text(
    0.5, 0.015,
    "Source: Local Agave v5.0 / SIMD-0781 stress simulation on 1,000 mainnet DeFi txs (Jupiter v6, Kamino, Drift, Raydium, Squads).",
    ha="center", fontsize=8.5, color=MUTED
)

fig.savefig(PNG_OUT, dpi=180)
print(f"Saved chart to {PNG_OUT}")
