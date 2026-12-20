import os
#!/usr/bin/env python3
"""
SIMD-0759 Scheme 0x02 (Native FN-DSA-512 / Falcon-512) 1,000-Tx Mainnet DeFi Replay.

Reads the exact 1,000 real confirmed Solana mainnet transactions from
mainnet_defi_1000tx_replay.json (200 each from Jupiter v6,
Kamino Lending, Drift v2, Raydium AMM/CLMM, and Squads v4) and compares
wire sizes, breakage rates, and remaining payload headroom across:
  - Scheme 0x00: Ed25519 (65 B typed signer)
  - Scheme 0x01: ML-DSA-44 / FIPS 204 (3,734 B typed signer)
  - Scheme 0x02: FN-DSA-512 / Falcon-512 padded (1,565 B typed signer)
"""

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

INPUT_PATH = Path(os.environ.get("SOLANA_PQ_REPLAY_JSON", "mainnet_defi_1000tx_replay.json"))
OUT_DIR = Path(__file__).resolve().parent

# Exact SIMD-0759 TxV2 typed-signer wire sizes
# Scheme 0x00 (Ed25519):    [0x00 || 64 B sig] = 65 B
# Scheme 0x01 (ML-DSA-44):  [0x01 || 1 B bump || 1,312 B pk || 2,420 B sig] = 3,734 B
# Scheme 0x02 (FN-DSA-512): [0x02 || 1 B bump ||   897 B pk ||   666 B padded sig] = 1,565 B
SIG_BYTES = {
    "ed25519": 65,
    "mldsa44": 3734,
    "fndsa512": 1565,
}
STATIC_ACCOUNT_BYTES = 32
CAPS = [4096, 8192, 12288]

PROTOCOL_ORDER = [
    ("jupiter_v6", "Jupiter v6"),
    ("kamino_lending", "Kamino Lending"),
    ("drift_v2", "Drift v2"),
    ("raydium", "Raydium AMM/CLMM"),
    ("squads_v4", "Squads v4"),
]


def dist_stats(values: List[int]) -> Dict[str, Any]:
    arr = np.array(values, dtype=np.int64)
    return {
        "min": int(np.min(arr)),
        "p50": int(np.percentile(arr, 50)),
        "mean": round(float(np.mean(arr)), 1),
        "p95": int(np.percentile(arr, 95)),
        "p99": int(np.percentile(arr, 99)),
        "max": int(np.max(arr)),
    }


def cap_metrics(values: List[int], cap: int) -> Dict[str, Any]:
    n = len(values)
    breaks = sum(1 for v in values if v > cap)
    headrooms = [cap - v for v in values]
    arr_h = np.array(headrooms, dtype=np.int64)
    return {
        "cap": cap,
        "breaks_count": breaks,
        "breaks_pct": round(100.0 * breaks / n, 2),
        "headroom_p50": int(np.percentile(arr_h, 50)),
        "headroom_min": int(np.min(arr_h)),
        "headroom_mean": round(float(np.mean(arr_h)), 1),
    }


def analyze_group(txs: List[Dict[str, Any]], group_name: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "group": group_name,
        "count": len(txs),
        "multi_signer_count": sum(1 for t in txs if t["num_signers"] > 1),
        "multi_signer_pct": round(100.0 * sum(1 for t in txs if t["num_signers"] > 1) / len(txs), 2),
        "max_signers": max(t["num_signers"] for t in txs),
        "scenarios": {},
    }

    scenario_keys = [
        # Scenario A: 1 PQ signer (fee payer), remaining signers Ed25519, ALTs stripped
        "scen_a_ed25519",
        "scen_a_mldsa44",
        "scen_a_fndsa512",
        # Scenario B: All actual signers PQ, ALTs stripped
        "scen_b_ed25519",
        "scen_b_mldsa44",
        "scen_b_fndsa512",
        # Scenario C1: Stress test +1 PQ signer added (relayer/ephemeral keypair, +32B static key + 1 PQ sig)
        "scen_c_plus1_ed25519",
        "scen_c_plus1_mldsa44",
        "scen_c_plus1_fndsa512",
        # Scenario C2: Stress test +2 PQ signers added (multi-party atomic DeFi, +64B static keys + 2 PQ sigs)
        "scen_c_plus2_ed25519",
        "scen_c_plus2_mldsa44",
        "scen_c_plus2_fndsa512",
        # Fixed k-signer sweep (exact k total signers for every tx: k = 1, 2, 3, 4)
        "fixed_1sig_ed25519", "fixed_1sig_mldsa44", "fixed_1sig_fndsa512",
        "fixed_2sig_ed25519", "fixed_2sig_mldsa44", "fixed_2sig_fndsa512",
        "fixed_3sig_ed25519", "fixed_3sig_mldsa44", "fixed_3sig_fndsa512",
        "fixed_4sig_ed25519", "fixed_4sig_mldsa44", "fixed_4sig_fndsa512",
    ]

    for key in scenario_keys:
        vals = [t[key] for t in txs]
        out["scenarios"][key] = {
            "dist": dist_stats(vals),
            "caps": {str(c): cap_metrics(vals, c) for c in CAPS},
        }
    return out


def main() -> None:
    with INPUT_PATH.open() as f:
        src = json.load(f)

    raw_txs = src["transactions"]
    assert len(raw_txs) == 1000, f"Expected 1000 txs, got {len(raw_txs)}"

    enriched = []
    for t in raw_txs:
        n_sig = int(t["num_signers"])
        assert n_sig >= 1
        wire_a_mldsa = int(t["wire_a"])
        wire_b_mldsa = int(t["wire_b"])

        # Exact byte-level verification of base TxV2 message (ALTs stripped, native CB config)
        sigs_a_mldsa = SIG_BYTES["mldsa44"] + (n_sig - 1) * SIG_BYTES["ed25519"]
        sigs_b_mldsa = n_sig * SIG_BYTES["mldsa44"]
        base_msg = wire_a_mldsa - sigs_a_mldsa
        assert wire_b_mldsa - base_msg == sigs_b_mldsa, (
            f"Mismatch on {t['signature']}: {wire_b_mldsa - base_msg} != {sigs_b_mldsa}"
        )

        rec = {
            "protocol_key": t["protocol_key"],
            "protocol": t["protocol"],
            "signature": t["signature"],
            "slot": t["slot"],
            "tx_version": t["tx_version"],
            "original_wire_bytes": t["original_wire_bytes"],
            "num_signers": n_sig,
            "total_accounts_stripped": t["total_accounts_stripped"],
            "base_msg_bytes": base_msg,
        }

        # Scenario A: 1 signer of scheme, remaining signers Ed25519
        for scheme, sbytes in SIG_BYTES.items():
            rec[f"scen_a_{scheme}"] = base_msg + sbytes + (n_sig - 1) * SIG_BYTES["ed25519"]

        # Scenario B: all actual signers of scheme
        for scheme, sbytes in SIG_BYTES.items():
            rec[f"scen_b_{scheme}"] = base_msg + n_sig * sbytes

        # Scenario C (+1 and +2 extra signers added to every tx, each adding 32B static key + 1 sig)
        for add_k, tag in [(1, "plus1"), (2, "plus2")]:
            for scheme, sbytes in SIG_BYTES.items():
                rec[f"scen_c_{tag}_{scheme}"] = (
                    base_msg
                    + add_k * STATIC_ACCOUNT_BYTES
                    + (n_sig + add_k) * sbytes
                )

        # Fixed k-signer sweep (k = 1, 2, 3, 4 total signers; adjust static account keys by delta * 32B)
        for k in (1, 2, 3, 4):
            delta_accts = k - n_sig
            for scheme, sbytes in SIG_BYTES.items():
                rec[f"fixed_{k}sig_{scheme}"] = (
                    base_msg
                    + delta_accts * STATIC_ACCOUNT_BYTES
                    + k * sbytes
                )

        enriched.append(rec)

    # Summarize overall + per protocol
    groups = [analyze_group(enriched, "ALL (1,000 txs)")]
    for pkey, pname in PROTOCOL_ORDER:
        sub = [r for r in enriched if r["protocol_key"] == pkey]
        assert len(sub) == 200, f"Expected 200 for {pkey}, got {len(sub)}"
        groups.append(analyze_group(sub, pname))

    # Build shred-packing & fee-subsidy model inputs from real median Scenario A & B sizes
    result_doc = {
        "metadata": {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_dataset": str(INPUT_PATH),
            "source_slot_range": src["metadata"]["slot_range"],
            "total_transactions": len(enriched),
            "wire_constants": {
                "txv2_fixed_header_bytes": 42,
                "static_account_bytes": 32,
                "ed25519_typed_signer_bytes": 65,
                "mldsa44_typed_signer_bytes": 3734,
                "mldsa44_breakdown": "1B scheme (0x01) + 1B bump + 1,312B pk + 2,420B sig",
                "fndsa512_typed_signer_bytes": 1565,
                "fndsa512_raw_crypto_bytes": 1563,
                "fndsa512_breakdown": "1B scheme (0x02) + 1B bump + 897B pk + 666B padded sig",
                "fndsa512_savings_vs_mldsa44_bytes": 3734 - 1565,
                "fndsa512_savings_vs_mldsa44_pct": round(100.0 * (3734 - 1565) / 3734, 2),
            },
        },
        "summary": groups,
    }

    with (OUT_DIR / "replay_results.json").open("w") as f:
        json.dump(result_doc, f, indent=2)

    # Write flat CSV summary for easy inspection
    csv_rows = []
    for g in groups:
        for scen_key, sdata in g["scenarios"].items():
            d = sdata["dist"]
            c4 = sdata["caps"]["4096"]
            c8 = sdata["caps"]["8192"]
            c12 = sdata["caps"]["12288"]
            csv_rows.append({
                "group": g["group"],
                "count": g["count"],
                "scenario": scen_key,
                "min_bytes": d["min"],
                "p50_bytes": d["p50"],
                "mean_bytes": d["mean"],
                "p95_bytes": d["p95"],
                "p99_bytes": d["p99"],
                "max_bytes": d["max"],
                "breaks_4kb_cnt": c4["breaks_count"],
                "breaks_4kb_pct": c4["breaks_pct"],
                "breaks_8kb_cnt": c8["breaks_count"],
                "breaks_8kb_pct": c8["breaks_pct"],
                "headroom_8kb_p50": c8["headroom_p50"],
                "headroom_8kb_min": c8["headroom_min"],
                "breaks_12kb_cnt": c12["breaks_count"],
                "breaks_12kb_pct": c12["breaks_pct"],
                "headroom_12kb_p50": c12["headroom_p50"],
                "headroom_12kb_min": c12["headroom_min"],
            })

    with (OUT_DIR / "replay_summary.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
        writer.writeheader()
        writer.writerows(csv_rows)

    # Print concise report table
    all_g = groups[0]
    print("=== OVERALL (1,000 REAL MAINNET DEFI TXS) ===")
    for k in [
        "scen_a_ed25519", "scen_a_mldsa44", "scen_a_fndsa512",
        "scen_b_ed25519", "scen_b_mldsa44", "scen_b_fndsa512",
        "scen_c_plus1_mldsa44", "scen_c_plus1_fndsa512",
        "scen_c_plus2_mldsa44", "scen_c_plus2_fndsa512",
        "fixed_2sig_mldsa44", "fixed_2sig_fndsa512",
        "fixed_3sig_mldsa44", "fixed_3sig_fndsa512",
        "fixed_4sig_mldsa44", "fixed_4sig_fndsa512",
    ]:
        s = all_g["scenarios"][k]
        d = s["dist"]
        b4 = s["caps"]["4096"]
        b8 = s["caps"]["8192"]
        b12 = s["caps"]["12288"]
        print(
            f"{k:24s} | p50={d['p50']:5d} p95={d['p95']:5d} max={d['max']:5d} | "
            f"4KB:{b4['breaks_pct']:6.2f}% ({b4['breaks_count']:4d}) | "
            f"8KB:{b8['breaks_pct']:6.2f}% ({b8['breaks_count']:4d}) hr50={b8['headroom_p50']:6d} | "
            f"12KB:{b12['breaks_pct']:6.2f}% ({b12['breaks_count']:4d}) hr50={b12['headroom_p50']:6d}"
        )

    print("\n=== PER-PROTOCOL BREAKAGE AT 8 KB & 12 KB (SCENARIO B, +1, +2) ===")
    for g in groups[1:]:
        sb_m = g["scenarios"]["scen_b_mldsa44"]["caps"]
        sb_f = g["scenarios"]["scen_b_fndsa512"]["caps"]
        p1_m = g["scenarios"]["scen_c_plus1_mldsa44"]["caps"]
        p1_f = g["scenarios"]["scen_c_plus1_fndsa512"]["caps"]
        p2_m = g["scenarios"]["scen_c_plus2_mldsa44"]["caps"]
        p2_f = g["scenarios"]["scen_c_plus2_fndsa512"]["caps"]
        print(
            f"{g['group']:18s} | ScenB 8KB: ML={sb_m['8192']['breaks_pct']:5.1f}% FN={sb_f['8192']['breaks_pct']:4.1f}% | "
            f"+1sig 8KB: ML={p1_m['8192']['breaks_pct']:5.1f}% FN={p1_f['8192']['breaks_pct']:4.1f}% | "
            f"+2sig 12KB: ML={p2_m['12288']['breaks_pct']:5.1f}% FN={p2_f['12288']['breaks_pct']:4.1f}%"
        )


if __name__ == "__main__":
    main()
