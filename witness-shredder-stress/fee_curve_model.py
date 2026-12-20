#!/usr/bin/env python3
"""
SIMD-0781 Adversarial Shred-Starvation Spam & Byte-Tiered Witness Fee Curve Model.
Evaluates the 58.3x byte-per-lamport subsidy (3,734 B ML-DSA-44 vs 64 B Ed25519) across 4 fee models:
  1. Current Flat Fee (5,000 lamports / sig)
  2. Linear Byte-Tiered (SIMD-0781 Baseline: L = 20, 50, 78.125 exact parity, SIMD-0781 discrete ceil(W/64)*5000, 100 lamports/B)
  3. Piece-wise Tiered Curve (78 lamports/B <= 2,048 B; 117 lamports/B 2,049-4,096 B; 195 lamports/B > 4,096 B)
  4. Congestion-Aware Convex Witness Market (Base L=50 or 78 lamports/B for U <= 50% witness target,
     plus M(U) = 1 + k * ((U - U_target) / (1 - U_target))^2 for U > U_target, with k=10 and k=20)

All constants match Agave v5.0 / SIMD-0781 (200ms slots, 5 slots/sec, 300 slots/min, 18,000 slots/hr).
"""

import csv
import json
import math
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent
OUT_DIR.mkdir(parents=True, exist_ok=True)

SLOT_MS = 200
SLOTS_PER_SEC = 5
SLOTS_PER_MIN = SLOTS_PER_SEC * 60       # 300
SLOTS_PER_HOUR = SLOTS_PER_SEC * 3600    # 18,000
SLOTS_PER_DAY = SLOTS_PER_SEC * 86400    # 432,000

DATA_SHRED_PAYLOAD_B = 963
MAX_DATA_SHREDS_PER_SLOT = 32768
HALF_DATA_SHREDS_CAP = 16384  # 32,768 total shreds at 32:32 FEC
MAX_SLOT_BYTES_32K = MAX_DATA_SHREDS_PER_SLOT * DATA_SHRED_PAYLOAD_B  # 31,555,584 B
MAX_SLOT_BYTES_16K = HALF_DATA_SHREDS_CAP * DATA_SHRED_PAYLOAD_B      # 15,777,792 B

BLOCK_CU_LIMIT = 60_000_000
BASE_SIG_FEE = 5000
LAMPORTS_PER_SOL = 1_000_000_000
WITNESS_BASELINE_B = 65  # Ed25519 V2 typed sig wire size
SIMD0781_CU_PER_EXCESS_B = 4

SIG_TYPED_B = {
    "ed25519": 65,
    "mldsa44": 3734,
    "fndsa512": 1565,
}

# Attack transaction profiles (exact SIMD-0781 minimal-CU profiles)
ATTACK_PROFILES = {
    "mldsa44_1sig_minimal": {
        "label": "ML-DSA-44 1-sig minimal spam",
        "scheme": "mldsa44",
        "num_sigs": 1,
        "base_msg_b": 120,
        "wire_b": 120 + 3734,      # 3,854 B
        "excess_w_b": 3734 - 65,   # 3,669 B
        "base_cu": 1179,
    },
    "mldsa44_2sig_minimal": {
        "label": "ML-DSA-44 2-sig minimal spam",
        "scheme": "mldsa44",
        "num_sigs": 2,
        "base_msg_b": 152,
        "wire_b": 152 + 2 * 3734,  # 7,620 B
        "excess_w_b": 2 * (3734 - 65),  # 7,338 B
        "base_cu": 1899,
    },
}

# Honest DeFi transaction profiles (from 1,000-tx mainnet dataset mean base body = 1,370 B)
HONEST_PROFILES = {
    "ed25519_1sig_swap": {"label": "1-sig Ed25519 DeFi swap", "scheme": "ed25519", "num_sigs": 1, "excess_w_b": 0},
    "mldsa44_1sig_swap": {"label": "1-sig ML-DSA-44 DeFi swap", "scheme": "mldsa44", "num_sigs": 1, "excess_w_b": 3669},
    "mldsa44_2sig_swap": {"label": "2-sig ML-DSA-44 Jupiter/Raydium swap", "scheme": "mldsa44", "num_sigs": 2, "excess_w_b": 7338},
    "fndsa512_1sig_swap": {"label": "1-sig FN-DSA-512 DeFi swap", "scheme": "fndsa512", "num_sigs": 1, "excess_w_b": 1500},
    "fndsa512_2sig_swap": {"label": "2-sig FN-DSA-512 Jupiter/Raydium swap", "scheme": "fndsa512", "num_sigs": 2, "excess_w_b": 3000},
}


def fee_flat(num_sigs: int, excess_w_b: int) -> int:
    return num_sigs * BASE_SIG_FEE


def fee_linear(num_sigs: int, excess_w_b: int, rate_lam_per_b: float) -> int:
    return int(round(num_sigs * BASE_SIG_FEE + excess_w_b * rate_lam_per_b))


def fee_simd0781_discrete(num_sigs: int, excess_w_b: int) -> int:
    # Exact SIMD-0781 Rust formula: excess.div_ceil(64) * 5000 + base
    units = math.ceil(excess_w_b / 64) if excess_w_b > 0 else 0
    return num_sigs * BASE_SIG_FEE + units * BASE_SIG_FEE


def fee_piecewise(num_sigs: int, excess_w_b: int) -> int:
    # Tier 1: <= 2,048 B @ 78 lam/B; Tier 2: 2,049..4,096 B @ 117 lam/B (1.5x); Tier 3: > 4,096 B @ 195 lam/B (2.5x)
    t1 = min(excess_w_b, 2048)
    t2 = min(max(0, excess_w_b - 2048), 2048)
    t3 = max(0, excess_w_b - 4096)
    wit_fee = t1 * 78 + t2 * 117 + t3 * 195
    return num_sigs * BASE_SIG_FEE + wit_fee


def convex_multiplier(utilization: float, u_target: float = 0.50, k: float = 20.0) -> float:
    if utilization <= u_target:
        return 1.0
    excess_u = (utilization - u_target) / (1.0 - u_target)
    return 1.0 + k * (excess_u ** 2)


def fee_convex(num_sigs: int, excess_w_b: int, base_rate: float, utilization: float, u_target: float = 0.50, k: float = 20.0) -> int:
    mult = convex_multiplier(utilization, u_target, k)
    return int(round(num_sigs * BASE_SIG_FEE + excess_w_b * base_rate * mult))


def avg_ramp_multiplier(u_target: float = 0.50, k: float = 20.0) -> float:
    # Exact analytical average of M(U) over U in [0, 1]:
    # Integral_0^u_t 1 dU + Integral_{u_t}^1 (1 + k * ((U-u_t)/(1-u_t))^2) dU = 1 + k * (1 - u_t) / 3
    return 1.0 + k * (1.0 - u_target) / 3.0


def evaluate_models():
    models = [
        {"id": "flat_5000", "name": "1. Current Flat Fee (5,000 lam/sig)", "kind": "flat"},
        {"id": "linear_20", "name": "2a. Linear Byte-Tiered (20 lam/B)", "kind": "linear", "rate": 20.0},
        {"id": "linear_50", "name": "2b. Linear Byte-Tiered (50 lam/B)", "kind": "linear", "rate": 50.0},
        {"id": "linear_78_parity", "name": "2c. Linear Ed25519 Parity (78.125 lam/B)", "kind": "linear", "rate": 5000.0 / 64.0},
        {"id": "simd0781_discrete", "name": "2d. SIMD-0781 Discrete (ceil(W/64)*5000)", "kind": "simd0781"},
        {"id": "linear_100", "name": "2e. Linear Byte-Tiered (100 lam/B)", "kind": "linear", "rate": 100.0},
        {"id": "piecewise_tiered", "name": "3. Piece-wise Tiered (78 / 117 / 195 lam/B)", "kind": "piecewise"},
        {"id": "convex_50_k10", "name": "4a. Convex Witness Market (50 lam/B, k=10, 11x cap)", "kind": "convex", "rate": 50.0, "u_target": 0.50, "k": 10.0},
        {"id": "convex_50_k20", "name": "4b. Convex Witness Market (50 lam/B, k=20, 21x cap) [Recommended]", "kind": "convex", "rate": 50.0, "u_target": 0.50, "k": 20.0},
        {"id": "convex_78_k20", "name": "4c. Convex Witness Market (78.125 lam/B, k=20, 21x cap)", "kind": "convex", "rate": 5000.0 / 64.0, "u_target": 0.50, "k": 20.0},
    ]

    # Primary attack profile: 2-signer minimal ML-DSA-44 spam (7,620 B/tx, 1,899 CU)
    atk = ATTACK_PROFILES["mldsa44_2sig_minimal"]
    txs_to_fill_32k = math.ceil(MAX_SLOT_BYTES_32K / atk["wire_b"])   # 4,142 txs (or 4,138 with entry headers)
    # Include exact 64-tx entry header overhead (48 B per 64 txs = 0.75 B/tx)
    eff_atk_wire = atk["wire_b"] + 48.0 / 64.0
    txs_32k = int(MAX_SLOT_BYTES_32K // eff_atk_wire)
    txs_16k = int(MAX_SLOT_BYTES_16K // eff_atk_wire)

    # CU block utilization floor under worst-case shred-starvation spam
    cu_floor_no_fix = {
        "attack_profile": atk["label"],
        "txs_to_fill_32768_data_shreds": txs_32k,
        "cu_per_tx_before": atk["base_cu"],
        "total_cu_used_before": txs_32k * atk["base_cu"],
        "pct_of_60m_cu_block_before": round(100.0 * (txs_32k * atk["base_cu"]) / BLOCK_CU_LIMIT, 2),
        "cu_capacity_starved_pct_before": round(100.0 - 100.0 * (txs_32k * atk["base_cu"]) / BLOCK_CU_LIMIT, 2),
        "cu_per_tx_with_simd0781_4cu_per_b": atk["base_cu"] + atk["excess_w_b"] * SIMD0781_CU_PER_EXCESS_B,
        "max_spam_txs_in_60m_cu_after": BLOCK_CU_LIMIT // (atk["base_cu"] + atk["excess_w_b"] * SIMD0781_CU_PER_EXCESS_B),
        "max_shreds_used_after": math.ceil((BLOCK_CU_LIMIT // (atk["base_cu"] + atk["excess_w_b"] * SIMD0781_CU_PER_EXCESS_B)) * eff_atk_wire / DATA_SHRED_PAYLOAD_B),
        "pct_of_32768_shreds_after": round(
            100.0 * math.ceil((BLOCK_CU_LIMIT // (atk["base_cu"] + atk["excess_w_b"] * SIMD0781_CU_PER_EXCESS_B)) * eff_atk_wire / DATA_SHRED_PAYLOAD_B) / MAX_DATA_SHREDS_PER_SLOT,
            2,
        ),
    }

    summary_rows = []
    for m in models:
        def tx_fee(ns, ex_w, u=0.50):
            if m["kind"] == "flat":
                return fee_flat(ns, ex_w)
            if m["kind"] == "linear":
                return fee_linear(ns, ex_w, m["rate"])
            if m["kind"] == "simd0781":
                return fee_simd0781_discrete(ns, ex_w)
            if m["kind"] == "piecewise":
                return fee_piecewise(ns, ex_w)
            if m["kind"] == "convex":
                return fee_convex(ns, ex_w, m["rate"], u, m["u_target"], m["k"])
            raise ValueError(m["kind"])

        # Honest user fees at normal load (U <= 50% witness budget)
        honest = {}
        for hkey, hp in HONEST_PROFILES.items():
            fl = tx_fee(hp["num_sigs"], hp["excess_w_b"], u=0.40)
            honest[hkey] = {
                "lamports": fl,
                "sol": round(fl / LAMPORTS_PER_SOL, 8),
            }

        # Attack cost to saturate 100% of 32,768 data shreds/slot (sustained steady-state U=1.0)
        # For convex model, also compute slot-1 ramp cost (integrating U from 0->1)
        atk_fee_steady = tx_fee(atk["num_sigs"], atk["excess_w_b"], u=1.0)
        if m["kind"] == "convex":
            ramp_mult = avg_ramp_multiplier(m["u_target"], m["k"])
            atk_fee_slot1 = int(round(atk["num_sigs"] * BASE_SIG_FEE + atk["excess_w_b"] * m["rate"] * ramp_mult))
        else:
            atk_fee_slot1 = atk_fee_steady

        slot_sol_32k_steady = (txs_32k * atk_fee_steady) / LAMPORTS_PER_SOL
        slot_sol_32k_ramp = (txs_32k * atk_fee_slot1) / LAMPORTS_PER_SOL
        min_sol_32k = slot_sol_32k_ramp + (SLOTS_PER_MIN - 1) * slot_sol_32k_steady
        hr_sol_32k = slot_sol_32k_ramp + (SLOTS_PER_HOUR - 1) * slot_sol_32k_steady

        slot_sol_16k_steady = (txs_16k * atk_fee_steady) / LAMPORTS_PER_SOL
        min_sol_16k = slot_sol_16k_steady * SLOTS_PER_MIN
        hr_sol_16k = slot_sol_16k_steady * SLOTS_PER_HOUR

        # SOL per TB of raw blockstore flood (steady-state)
        sol_per_tb = (atk_fee_steady / LAMPORTS_PER_SOL) * (1e12 / atk["wire_b"])

        row = {
            "model_id": m["id"],
            "model_name": m["name"],
            "atk_32k_sol_per_slot_steady": round(slot_sol_32k_steady, 4),
            "atk_32k_sol_per_slot_ramp1": round(slot_sol_32k_ramp, 4),
            "atk_32k_sol_per_min": round(min_sol_32k, 2),
            "atk_32k_sol_per_hr": round(hr_sol_32k, 1),
            "atk_16k_sol_per_slot_steady": round(slot_sol_16k_steady, 4),
            "atk_16k_sol_per_min": round(min_sol_16k, 2),
            "atk_16k_sol_per_hr": round(hr_sol_16k, 1),
            "blockstore_flood_sol_per_tb": round(sol_per_tb, 1),
            "honest_ed25519_1sig_lam": honest["ed25519_1sig_swap"]["lamports"],
            "honest_mldsa44_1sig_lam": honest["mldsa44_1sig_swap"]["lamports"],
            "honest_mldsa44_2sig_lam": honest["mldsa44_2sig_swap"]["lamports"],
            "honest_fndsa512_1sig_lam": honest["fndsa512_1sig_swap"]["lamports"],
            "honest_fndsa512_2sig_lam": honest["fndsa512_2sig_swap"]["lamports"],
            "honest_mldsa44_1sig_sol": honest["mldsa44_1sig_swap"]["sol"],
            "honest_mldsa44_2sig_sol": honest["mldsa44_2sig_swap"]["sol"],
            "honest_fndsa512_1sig_sol": honest["fndsa512_1sig_swap"]["sol"],
            "honest_fndsa512_2sig_sol": honest["fndsa512_2sig_swap"]["sol"],
        }
        summary_rows.append(row)

    # Utilization sweep (0% to 100% in 5% steps) for Panel 4 chart
    util_sweep = []
    for u_pct in range(0, 101, 5):
        u = u_pct / 100.0
        util_sweep.append({
            "utilization_pct": u_pct,
            "multiplier_k10": round(convex_multiplier(u, 0.50, 10.0), 3),
            "multiplier_k20": round(convex_multiplier(u, 0.50, 20.0), 3),
            "mldsa44_1sig_convex50_k20_lam": fee_convex(1, 3669, 50.0, u, 0.50, 20.0),
            "mldsa44_2sig_convex50_k20_lam": fee_convex(2, 7338, 50.0, u, 0.50, 20.0),
            "fndsa512_1sig_convex50_k20_lam": fee_convex(1, 1500, 50.0, u, 0.50, 20.0),
            "fndsa512_2sig_convex50_k20_lam": fee_convex(2, 3000, 50.0, u, 0.50, 20.0),
            "mldsa44_1sig_linear78_lam": fee_linear(1, 3669, 5000.0 / 64.0),
            "fndsa512_1sig_linear78_lam": fee_linear(1, 1500, 5000.0 / 64.0),
            "ed25519_1sig_lam": BASE_SIG_FEE,
        })

    out = {
        "metadata": {
            "slot_ms": SLOT_MS,
            "slots_per_sec": SLOTS_PER_SEC,
            "slots_per_min": SLOTS_PER_MIN,
            "slots_per_hour": SLOTS_PER_HOUR,
            "max_data_shreds_per_slot": MAX_DATA_SHREDS_PER_SLOT,
            "max_slot_bytes_32k": MAX_SLOT_BYTES_32K,
            "max_slot_bytes_16k": MAX_SLOT_BYTES_16K,
            "txs_to_fill_32k_data_shreds_2sig_mldsa": txs_32k,
            "txs_to_fill_16k_data_shreds_2sig_mldsa": txs_16k,
            "witness_subsidy_ratio_mldsa44_vs_ed25519_raw64": round(3734 / 64.0, 2),
            "witness_subsidy_ratio_fndsa512_vs_ed25519_raw64": round(1565 / 64.0, 2),
        },
        "cu_starvation_analysis": cu_floor_no_fix,
        "models": summary_rows,
        "utilization_sweep": util_sweep,
    }

    json_path = OUT_DIR / "fee_curve_results.json"
    with json_path.open("w") as f:
        json.dump(out, f, indent=2)

    csv_path = OUT_DIR / "fee_curve_summary.csv"
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
        writer.writeheader()
        writer.writerows(summary_rows)

    print(f"Wrote {json_path} and {csv_path}")
    print("\n=== CU STARVATION FLOOR ===")
    print(json.dumps(cu_floor_no_fix, indent=2))
    print("\n=== FEE MODEL COMPARISON (32,768 data shreds saturation) ===")
    for r in summary_rows:
        print(
            f"{r['model_id']:18s} | "
            f"Atk: {r['atk_32k_sol_per_slot_steady']:7.4f} SOL/slot | "
            f"{r['atk_32k_sol_per_min']:8.2f} SOL/min | "
            f"{r['atk_32k_sol_per_hr']:10.1f} SOL/hr | "
            f"ML1={r['honest_mldsa44_1sig_lam']:7d} ML2={r['honest_mldsa44_2sig_lam']:7d} "
            f"FN1={r['honest_fndsa512_1sig_lam']:6d} FN2={r['honest_fndsa512_2sig_lam']:6d}"
        )


if __name__ == "__main__":
    evaluate_models()
