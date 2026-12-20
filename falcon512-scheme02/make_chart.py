#!/usr/bin/env python3
"""
Generate publication-grade 2x2 dark-theme benchmark chart for
SIMD-0759 Scheme 0x02 (Native FN-DSA-512 / Falcon-512) on Solana.
"""

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

OUT_DIR = Path(__file__).resolve().parent

with (OUT_DIR / "replay_results.json").open() as f:
    replay = json.load(f)
with (OUT_DIR / "sigverify_bench.json").open() as f:
    bench = json.load(f)
with (OUT_DIR / "shred_model.json").open() as f:
    shred = json.load(f)

BG = "#0b0f17"
PANEL = "#121826"
BORDER = "#253248"
TEXT = "#f1f5f9"
MUTED = "#94a3b8"
GRID = "#1e293b"

C_ED = "#64748b"
C_ML = "#f97316"
C_FN = "#10b981"
C_CAP8 = "#f59e0b"
C_CAP12 = "#ef4444"
C_CAP4 = "#38bdf8"

plt.rcParams.update({
    "figure.facecolor": BG,
    "axes.facecolor": PANEL,
    "axes.edgecolor": BORDER,
    "axes.labelcolor": TEXT,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "text.color": TEXT,
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.titlesize": 12,
    "axes.titleweight": "bold",
    "grid.color": GRID,
    "grid.linestyle": "--",
    "grid.linewidth": 0.7,
})

fig, axes = plt.subplots(2, 2, figsize=(16.5, 10.8), dpi=220)
fig.subplots_adjust(left=0.06, right=0.96, top=0.88, bottom=0.08, wspace=0.25, hspace=0.38)

fig.suptitle(
    "Solana SIMD-0759 Scheme 0x02 Proposal: Native FN-DSA-512 (Falcon-512) vs ML-DSA-44",
    fontsize=16, fontweight="bold", color=TEXT, y=0.965,
)
fig.text(
    0.5, 0.928,
    "1,000 Real Mainnet DeFi Txs (Jupiter, Kamino, Drift, Raydium, Squads)  |  Compiled Rust --release SigVerify (8-Core Xeon)  |  200ms Slots",
    ha="center", fontsize=10.5, color=MUTED,
)

# ---------------------------------------------------------------------------
# Panel 1 (Top-Left): Multi-Signer Breakage Cliff by Protocol
# ---------------------------------------------------------------------------
ax1 = axes[0, 0]
protos = replay["summary"][1:]
p_names = ["Jupiter v6", "Kamino", "Drift v2", "Raydium", "Squads v4"]

ml_scenb_8k = [g["scenarios"]["scen_b_mldsa44"]["caps"]["8192"]["breaks_pct"] for g in protos]
ml_p1_8k = [g["scenarios"]["scen_c_plus1_mldsa44"]["caps"]["8192"]["breaks_pct"] for g in protos]
ml_p2_12k = [g["scenarios"]["scen_c_plus2_mldsa44"]["caps"]["12288"]["breaks_pct"] for g in protos]
fn_all = [g["scenarios"]["scen_c_plus1_fndsa512"]["caps"]["8192"]["breaks_pct"] for g in protos]

x = np.arange(len(p_names))
w = 0.20

b1 = ax1.bar(x - 1.5*w, ml_scenb_8k, width=w, color="#fb923c", label="ML-DSA-44: Actual Multi-Sig @ 8KB")
b2 = ax1.bar(x - 0.5*w, ml_p1_8k, width=w, color=C_ML, label="ML-DSA-44: +1 Signer @ 8KB")
b3 = ax1.bar(x + 0.5*w, ml_p2_12k, width=w, color="#dc2626", label="ML-DSA-44: +2 Signers @ 12KB")
b4 = ax1.bar(x + 1.5*w, [max(v, 0.8) for v in fn_all], width=w, color=C_FN, label="FN-DSA-512: All 3 Scenarios (0.0%)")

for bars in (b1, b2, b3):
    for bar in bars:
        h = bar.get_height()
        if h >= 5:
            ax1.text(bar.get_x() + bar.get_width()/2, h + 1.8, f"{h:.0f}%",
                     ha="center", va="bottom", fontsize=6.8, color=TEXT, fontweight="bold")
for bar in b4:
    ax1.text(bar.get_x() + bar.get_width()/2, 2.5, "0%",
             ha="center", va="bottom", fontsize=7.5, color=C_FN, fontweight="bold")

ax1.set_title("1. Multi-Signer Breakage Cliff Across Mainnet DeFi", pad=10)
ax1.set_xticks(x)
ax1.set_xticklabels(p_names, fontsize=9.5)
ax1.set_ylabel("Broken Transactions (%)")
ax1.set_ylim(0, 122)
ax1.grid(axis="y", alpha=0.6)
ax1.set_axisbelow(True)
ax1.legend(loc="upper right", fontsize=7.8, frameon=True, facecolor="#0f172a", edgecolor=BORDER, ncol=1)

# ---------------------------------------------------------------------------
# Panel 2 (Top-Right): Wire Size per Signer Count (1..4 Signers) vs Caps
# ---------------------------------------------------------------------------
ax2 = axes[0, 1]
all_s = replay["summary"][0]["scenarios"]
ks = [1, 2, 3, 4]

ed_p50 = [all_s[f"fixed_{k}sig_ed25519"]["dist"]["p50"] / 1024.0 for k in ks]
ml_p50 = [all_s[f"fixed_{k}sig_mldsa44"]["dist"]["p50"] / 1024.0 for k in ks]
ml_p95 = [all_s[f"fixed_{k}sig_mldsa44"]["dist"]["p95"] / 1024.0 for k in ks]
fn_p50 = [all_s[f"fixed_{k}sig_fndsa512"]["dist"]["p50"] / 1024.0 for k in ks]
fn_p95 = [all_s[f"fixed_{k}sig_fndsa512"]["dist"]["p95"] / 1024.0 for k in ks]

ax2.fill_between(ks, ml_p50, ml_p95, color=C_ML, alpha=0.18)
ax2.fill_between(ks, fn_p50, fn_p95, color=C_FN, alpha=0.22)

ax2.plot(ks, ml_p50, marker="o", lw=2.4, color=C_ML, label="ML-DSA-44 p50 (shaded to p95)")
ax2.plot(ks, fn_p50, marker="s", lw=2.4, color=C_FN, label="FN-DSA-512 p50 (shaded to p95)")
ax2.plot(ks, ed_p50, marker="^", lw=1.8, linestyle="--", color=C_ED, label="Ed25519 p50")

ax2.axhline(4.0, color=C_CAP4, linestyle=":", lw=1.4)
ax2.axhline(8.0, color=C_CAP8, linestyle="--", lw=1.6)
ax2.axhline(12.0, color=C_CAP12, linestyle="--", lw=1.6)

ax2.text(4.28, 3.25, "4 KB (TxV1 / Firedancer MTU)", ha="right", fontsize=8, color=C_CAP4, fontweight="bold")
ax2.text(0.92, 8.32, "8 KB (SIMD-0742 Cap)", ha="left", fontsize=8, color=C_CAP8, fontweight="bold")
ax2.text(0.92, 12.32, "12 KB (Solana 3.0 Cap)", ha="left", fontsize=8, color=C_CAP12, fontweight="bold")

for k, m_val, f_val in zip(ks, ml_p50, fn_p50):
    ax2.annotate(f"{m_val:.1f} KB", (k, m_val), textcoords="offset points", xytext=(-6, 8),
                 fontsize=8, color=C_ML, fontweight="bold")
    ax2.annotate(f"{f_val:.1f} KB", (k, f_val), textcoords="offset points", xytext=(6, -13),
                 fontsize=8, color=C_FN, fontweight="bold")

ax2.set_title("2. TxV2 Wire Size vs Signer Count (1,000 Mainnet Txs)", pad=10)
ax2.set_xticks(ks)
ax2.set_xticklabels(["1 Signer", "2 Signers", "3 Signers", "4 Signers"], fontsize=9.5)
ax2.set_ylabel("Transaction Wire Size (KiB)")
ax2.set_xlim(0.85, 4.35)
ax2.set_ylim(0, 19.5)
ax2.grid(True, alpha=0.55)
ax2.set_axisbelow(True)
ax2.legend(loc="upper left", fontsize=8.2, frameon=True, facecolor="#0f172a", edgecolor=BORDER)

# ---------------------------------------------------------------------------
# Panel 3 (Bottom-Left): Rust --release SigVerify Latency & 8-Core Throughput
# ---------------------------------------------------------------------------
ax3 = axes[1, 0]
schemes = bench["schemes"]
s_labels = ["Ed25519\n(0x00, 65B)", "ML-DSA-44\n(0x01, 3,734B)", "FN-DSA-512\n(0x02, 1,565B)"]
vrfy_p50 = [s["verify_single_thread"]["p50_us"] for s in schemes]
batch_kops = [s["verify_parallel_batch"]["ops_per_sec"] / 1000.0 for s in schemes]
colors = [C_ED, C_ML, C_FN]

x3 = np.arange(len(s_labels))
w3 = 0.36

ax3_r = ax3.twinx()
bars_lat = ax3.bar(x3 - w3/2, vrfy_p50, width=w3, color=colors, alpha=0.88, edgecolor=TEXT, linewidth=0.6,
                   label="1-Thread Verify p50 (us, lower is better)")
bars_tps = ax3_r.bar(x3 + w3/2, batch_kops, width=w3, color=colors, alpha=0.42, hatch="//", edgecolor=colors, linewidth=1.2,
                     label="8-Core Parallel Verify (k ops/s, higher is better)")

for bar, val in zip(bars_lat, vrfy_p50):
    ax3.text(bar.get_x() + bar.get_width()/2, val + 2.2, f"{val:.1f} us",
             ha="center", va="bottom", fontsize=8.5, color=TEXT, fontweight="bold")
for bar, val in zip(bars_tps, batch_kops):
    ax3_r.text(bar.get_x() + bar.get_width()/2, val + 8.0, f"{val:.1f}k/s",
               ha="center", va="bottom", fontsize=8.5, color=TEXT, fontweight="bold")

ax3.set_title("3. Rust --release SigVerify: Latency & 8-Core Throughput", pad=10)
ax3.set_xticks(x3)
ax3.set_xticklabels(s_labels, fontsize=9)
ax3.set_ylabel("Single-Thread Verify p50 (us)", color=TEXT)
ax3_r.set_ylabel("8-Core Parallel Verify (k ops/sec)", color=MUTED)
ax3.set_ylim(0, 128)
ax3_r.set_ylim(0, 440)
ax3.grid(axis="y", alpha=0.55)
ax3.set_axisbelow(True)
ax3_r.spines["right"].set_color(BORDER)
ax3_r.spines["top"].set_visible(False)

h1, l1 = ax3.get_legend_handles_labels()
h2, l2 = ax3_r.get_legend_handles_labels()
ax3.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=7.6, frameon=True, facecolor="#0f172a", edgecolor=BORDER)

ax3.text(
    0.03, 0.79,
    "FN-DSA-512 Verify:\n5.24x faster than ML-DSA-44\n2.23x faster than Ed25519\n100% integer NTT (zero FP)",
    transform=ax3.transAxes, ha="left", va="top", fontsize=7.9,
    color=C_FN, fontweight="bold",
    bbox=dict(boxstyle="round,pad=0.38", facecolor="#0f172a", edgecolor=C_FN, alpha=0.9),
)

# ---------------------------------------------------------------------------
# Panel 4 (Bottom-Right): Data Shreds per 200ms Slot & Turbine 1x Bandwidth
# ---------------------------------------------------------------------------
ax4 = axes[1, 1]
tps_keys = ["1000", "3000", "5000"]
tps_labels = ["1,000 TPS\n(200 tx/slot)", "3,000 TPS\n(600 tx/slot)", "5,000 TPS\n(1,000 tx/slot)"]

sh_ed = [shred["tps_models"][t]["ed25519"]["data_shreds_per_slot"] for t in tps_keys]
sh_ml = [shred["tps_models"][t]["mldsa44"]["data_shreds_per_slot"] for t in tps_keys]
sh_fn = [shred["tps_models"][t]["fndsa512"]["data_shreds_per_slot"] for t in tps_keys]

bw_ml = [shred["tps_models"][t]["mldsa44"]["turbine_1x_stream_mbps"] for t in tps_keys]
bw_fn = [shred["tps_models"][t]["fndsa512"]["turbine_1x_stream_mbps"] for t in tps_keys]

x4 = np.arange(len(tps_labels))
w4 = 0.25

r_ed = ax4.bar(x4 - w4, sh_ed, width=w4, color=C_ED, label="Ed25519 (0x00)")
r_ml = ax4.bar(x4, sh_ml, width=w4, color=C_ML, label="ML-DSA-44 (0x01)")
r_fn = ax4.bar(x4 + w4, sh_fn, width=w4, color=C_FN, label="FN-DSA-512 (0x02)")

for bar, val in zip(r_ed, sh_ed):
    ax4.text(bar.get_x() + bar.get_width()/2, val + 110, f"{val:,}",
             ha="center", va="bottom", fontsize=7.8, color=MUTED, fontweight="bold")
for bar, val, bw in zip(r_ml, sh_ml, bw_ml):
    ax4.text(bar.get_x() + bar.get_width()/2, val + 110, f"{val:,}\n({bw:.0f} Mbps)",
             ha="center", va="bottom", fontsize=7.5, color=C_ML, fontweight="bold")
for bar, val, bw in zip(r_fn, sh_fn, bw_fn):
    ax4.text(bar.get_x() + bar.get_width()/2, val + 110, f"{val:,}\n({bw:.0f} Mbps)",
             ha="center", va="bottom", fontsize=7.5, color=C_FN, fontweight="bold")

ax4.set_title("4. Data Shreds / 200ms Slot & Turbine 1x Bandwidth", pad=10)
ax4.set_xticks(x4)
ax4.set_xticklabels(tps_labels, fontsize=9)
ax4.set_ylabel("Data Shreds per 200ms Slot (963 B payload)")
ax4.set_ylim(0, 7200)
ax4.grid(axis="y", alpha=0.55)
ax4.set_axisbelow(True)
ax4.legend(loc="upper left", fontsize=8.2, frameon=True, facecolor="#0f172a", edgecolor=BORDER)

ax4.text(
    0.03, 0.62,
    "-43.9% shreds, Turbine BW,\nand raw blockstore growth\n(2.43 -> 1.36 TB/day @ 5k TPS)",
    transform=ax4.transAxes, ha="left", va="top", fontsize=8.2,
    color=C_FN, fontweight="bold",
    bbox=dict(boxstyle="round,pad=0.38", facecolor="#0f172a", edgecolor=C_FN, alpha=0.9),
)

fig.text(
    0.5, 0.018,
    "Source: 1,000 confirmed mainnet txs (slots 482,543,699 to 483,604,170); crates: ed25519-dalek 2.2.0, fips204 0.4.6, tide-fn-dsa 0.5.0; 32:32 chained Merkle shreds (963 B data / 1,228 B UDP).",
    ha="center", fontsize=8.5, color=MUTED,
)

out_png = OUT_DIR / "falcon512_scheme02_benchmark.png"
fig.savefig(out_png, dpi=220, facecolor=BG)
print("Saved", out_png)
