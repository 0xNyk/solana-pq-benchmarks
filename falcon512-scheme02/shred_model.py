#!/usr/bin/env python3
"""
Shred-Packing, Turbine Bandwidth, RPC Egress, and Fee-Subsidy Model
for SIMD-0759 Scheme 0x00 (Ed25519) vs 0x01 (ML-DSA-44) vs 0x02 (FN-DSA-512).

Constants match Agave v5.0 / SIMD-0781 work:
  - 200ms Solana slots (5 slots/sec, 432,000 slots/day)
  - Data shred payload: 963 B (32:32 chained Merkle shreds)
  - DEFAULT_MAX_DATA_SHREDS_PER_SLOT = 32,768 (31,555,584 B/slot)
  - FEC coding ratio: 32:32 (1 coding shred per 1 data shred => 2x total shreds)
  - Wire UDP shred packet size: 1,228 B
  - Base signature fee: 5,000 lamports (0.000005 SOL)
"""

import json
import math
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent
REPLAY_PATH = OUT_DIR / "replay_results.json"

SLOT_MS = 200
SLOTS_PER_SEC = 1000 // SLOT_MS  # 5
SLOTS_PER_DAY = SLOTS_PER_SEC * 86400  # 432,000

DATA_SHRED_PAYLOAD_B = 963
MAX_DATA_SHREDS_PER_SLOT = 32768
MAX_SLOT_PAYLOAD_B = MAX_DATA_SHREDS_PER_SLOT * DATA_SHRED_PAYLOAD_B  # 31,555,584 B
FEC_MULTIPLIER = 2  # 32:32 data:coding
UDP_SHRED_PACKET_B = 1228
LAMPORTS_PER_SIG = 5000
LAMPORTS_PER_SOL = 1_000_000_000

SIG_TYPED_B = {"ed25519": 65, "mldsa44": 3734, "fndsa512": 1565}
SIG_RAW_B = {"ed25519": 64, "mldsa44": 3734, "fndsa512": 1565}

TPS_LEVELS = [1000, 3000, 5000]


def main() -> None:
    with REPLAY_PATH.open() as f:
        replay = json.load(f)

    all_g = replay["summary"][0]["scenarios"]
    # Real empirical mean wire sizes across 1,000 mainnet DeFi txs (Scenario B: all signers PQ)
    mean_wire = {
        "ed25519": all_g["scen_b_ed25519"]["dist"]["mean"],
        "mldsa44": all_g["scen_b_mldsa44"]["dist"]["mean"],
        "fndsa512": all_g["scen_b_fndsa512"]["dist"]["mean"],
    }
    p50_wire = {
        "ed25519": all_g["scen_b_ed25519"]["dist"]["p50"],
        "mldsa44": all_g["scen_b_mldsa44"]["dist"]["p50"],
        "fndsa512": all_g["scen_b_fndsa512"]["dist"]["p50"],
    }
    # Base execution payload without witness (for SIMD-0781 witness-pruned RPC/blockstore)
    # Mean Scenario B Ed25519 minus ~1.106 * 65B signatures + 32B witness commitment
    mean_signers = sum(
        1 for _ in range(1)
    )  # exact mean signers computed from (mldsa - ed25519) / (3734 - 65)
    exact_mean_signers = (mean_wire["mldsa44"] - mean_wire["ed25519"]) / (3734 - 65)
    mean_base_msg = mean_wire["ed25519"] - exact_mean_signers * 65.0
    # Under SIMD-0781 witness separation: pruned blockstore/RPC omitSignatures stores base_msg + 32B witness_root_entry
    simd0781_pruned_tx_b = round(mean_base_msg + 32.0, 1)

    tps_models = {}
    for tps in TPS_LEVELS:
        txs_per_slot = tps // SLOTS_PER_SEC
        row = {}
        for scheme in ("ed25519", "mldsa44", "fndsa512"):
            w = mean_wire[scheme]
            slot_payload_b = txs_per_slot * w
            data_shreds = math.ceil(slot_payload_b / DATA_SHRED_PAYLOAD_B)
            total_shreds = data_shreds * FEC_MULTIPLIER
            slot_shred_pct = round(100.0 * data_shreds / MAX_DATA_SHREDS_PER_SLOT, 2)
            # Single-stream Turbine ingress/egress bandwidth (Mbps)
            turbine_stream_mbps = round((total_shreds * UDP_SHRED_PACKET_B * 8) / (SLOT_MS / 1000.0) / 1e6, 2)
            # Daily raw blockstore growth (TB/day, decimal 1e12 bytes)
            raw_tb_per_day = round((slot_payload_b * SLOTS_PER_DAY) / 1e12, 3)
            # RPC getBlock JSON Base64 egress per slot (MB/slot) & Gbps at 100 concurrent readers
            rpc_b64_mb_per_slot = round((slot_payload_b * (4.0 / 3.0)) / 1e6, 3)
            rpc_b64_mbps_per_reader = round((slot_payload_b * (4.0 / 3.0) * 8) / (SLOT_MS / 1000.0) / 1e6, 2)
            # Combined with SIMD-0781 (wire propagation still carries witness, but pruned storage & omitSignatures RPC drop it)
            pruned_slot_b = txs_per_slot * simd0781_pruned_tx_b
            pruned_tb_per_day = round((pruned_slot_b * SLOTS_PER_DAY) / 1e12, 3)
            pruned_rpc_mbps = round((pruned_slot_b * (4.0 / 3.0) * 8) / (SLOT_MS / 1000.0) / 1e6, 2)

            row[scheme] = {
                "txs_per_200ms_slot": txs_per_slot,
                "mean_tx_bytes": w,
                "shreds_per_tx_data": round(w / DATA_SHRED_PAYLOAD_B, 2),
                "slot_payload_mb": round(slot_payload_b / 1e6, 3),
                "data_shreds_per_slot": data_shreds,
                "total_shreds_with_fec": total_shreds,
                "pct_of_32768_shred_cap": slot_shred_pct,
                "turbine_1x_stream_mbps": turbine_stream_mbps,
                "raw_blockstore_tb_per_day": raw_tb_per_day,
                "rpc_getblock_b64_mb_per_slot": rpc_b64_mb_per_slot,
                "rpc_getblock_b64_mbps_per_reader": rpc_b64_mbps_per_reader,
                "with_simd0781_pruned_tb_per_day": pruned_tb_per_day,
                "with_simd0781_rpc_omit_mbps_per_reader": pruned_rpc_mbps,
            }
        # Savings of FN-DSA-512 vs ML-DSA-44
        m = row["mldsa44"]
        f = row["fndsa512"]
        row["fndsa512_vs_mldsa44_reduction_pct"] = round(
            100.0 * (m["data_shreds_per_slot"] - f["data_shreds_per_slot"]) / m["data_shreds_per_slot"], 2
        )
        tps_models[str(tps)] = row

    # Fee subsidy & SIMD-0781 byte-weighted witness fee comparison
    fee_model = {}
    for scheme in ("ed25519", "mldsa44", "fndsa512"):
        typed_b = SIG_TYPED_B[scheme]
        excess_1 = max(0, typed_b - 65)
        excess_2 = 2 * excess_1
        # Flat fee (current SIMD-0759)
        subsidy_vs_ed_typed = round(typed_b / 65.0, 2)
        subsidy_vs_ed_raw64 = round(typed_b / 64.0, 2)
        lamports_per_byte_flat = round(LAMPORTS_PER_SIG / typed_b, 2)
        # SIMD-0781 byte-weighted witness fee: (num_sigs + ceil(excess_bytes / 64)) * 5,000
        fee_1sig_0781 = (1 + math.ceil(excess_1 / 64)) * LAMPORTS_PER_SIG
        fee_2sig_0781 = (2 + math.ceil(excess_2 / 64)) * LAMPORTS_PER_SIG
        # Minimal 2-signer shred-starvation attack (156 B base tx + 2 typed sigs, 1,899 CUs)
        min_2sig_tx_b = 156 + 2 * typed_b
        txs_to_fill_slot = math.floor(MAX_SLOT_PAYLOAD_B / min_2sig_tx_b)
        cu_pct_60m = round(100.0 * (txs_to_fill_slot * 1899) / 60_000_000, 2)
        attack_cost_flat_sol_slot = round((txs_to_fill_slot * 2 * LAMPORTS_PER_SIG) / LAMPORTS_PER_SOL, 4)
        attack_cost_0781_sol_slot = round((txs_to_fill_slot * fee_2sig_0781) / LAMPORTS_PER_SOL, 4)
        raw_sol_per_tb_flat = round((attack_cost_flat_sol_slot / (MAX_SLOT_PAYLOAD_B / 1e12)), 1)
        raw_sol_per_tb_0781 = round((attack_cost_0781_sol_slot / (MAX_SLOT_PAYLOAD_B / 1e12)), 1)

        fee_model[scheme] = {
            "typed_signer_bytes": typed_b,
            "excess_bytes_per_signer": excess_1,
            "flat_fee_lamports_per_sig": LAMPORTS_PER_SIG,
            "lamports_per_byte_flat": lamports_per_byte_flat,
            "subsidy_ratio_vs_ed25519_typed65": subsidy_vs_ed_typed,
            "subsidy_ratio_vs_ed25519_raw64": subsidy_vs_ed_raw64,
            "simd0781_fee_1sig_lamports": fee_1sig_0781,
            "simd0781_fee_2sig_lamports": fee_2sig_0781,
            "min_2sig_tx_bytes": min_2sig_tx_b,
            "txs_to_saturate_32768_shreds": txs_to_fill_slot,
            "shred_saturation_cu_pct_of_60m": cu_pct_60m,
            "shred_saturation_cost_flat_sol_slot": attack_cost_flat_sol_slot,
            "shred_saturation_cost_0781_sol_slot": attack_cost_0781_sol_slot,
            "raw_flood_cost_flat_sol_per_tb": raw_sol_per_tb_flat,
            "raw_flood_cost_0781_sol_per_tb": raw_sol_per_tb_0781,
        }

    out = {
        "constants": {
            "slot_ms": SLOT_MS,
            "slots_per_sec": SLOTS_PER_SEC,
            "data_shred_payload_bytes": DATA_SHRED_PAYLOAD_B,
            "max_data_shreds_per_slot": MAX_DATA_SHREDS_PER_SLOT,
            "max_slot_payload_bytes": MAX_SLOT_PAYLOAD_B,
            "fec_ratio": "32:32 (2x total shreds)",
            "udp_shred_packet_bytes": UDP_SHRED_PACKET_B,
            "exact_mean_signers_mainnet_1000": round(exact_mean_signers, 3),
            "mean_wire_bytes_scen_b": mean_wire,
            "p50_wire_bytes_scen_b": p50_wire,
            "simd0781_pruned_mean_tx_bytes": simd0781_pruned_tx_b,
        },
        "tps_models": tps_models,
        "fee_subsidy_model": fee_model,
    }

    with (OUT_DIR / "shred_model.json").open("w") as f:
        json.dump(out, f, indent=2)

    print("=== SHRED-PACKING & TURBINE BANDWIDTH (200ms SLOTS, MEAN SCENARIO B) ===")
    print(f"Mean signers={exact_mean_signers:.3f} | Mean wire: Ed={mean_wire['ed25519']}B, ML-DSA={mean_wire['mldsa44']}B, FN-DSA={mean_wire['fndsa512']}B")
    for tps in TPS_LEVELS:
        r = tps_models[str(tps)]
        print(f"\n--- {tps} TPS ({tps//5} tx / 200ms slot) | FN-DSA vs ML-DSA reduction: -{r['fndsa512_vs_mldsa44_reduction_pct']}% ---")
        for s in ("ed25519", "mldsa44", "fndsa512"):
            d = r[s]
            print(
                f"  {s:8s}: {d['data_shreds_per_slot']:5d} data ({d['total_shreds_with_fec']:5d} w/FEC, {d['pct_of_32768_shred_cap']:5.2f}% cap) | "
                f"Turbine 1x={d['turbine_1x_stream_mbps']:6.1f} Mbps | "
                f"Blockstore={d['raw_blockstore_tb_per_day']:5.2f} TB/d (w/0781: {d['with_simd0781_pruned_tb_per_day']:.2f} TB/d) | "
                f"RPC b64={d['rpc_getblock_b64_mbps_per_reader']:6.1f} Mbps/reader"
            )

    print("\n=== FEE SUBSIDY & SHRED-STARVATION MODEL ===")
    for s in ("ed25519", "mldsa44", "fndsa512"):
        fm = fee_model[s]
        print(
            f"  {s:8s}: {fm['typed_signer_bytes']:4d}B | subsidy={fm['subsidy_ratio_vs_ed25519_raw64']:5.2f}x (raw64) / {fm['subsidy_ratio_vs_ed25519_typed65']:5.2f}x (typed65) | "
            f"0781 fee 1sig={fm['simd0781_fee_1sig_lamports']:6d}L 2sig={fm['simd0781_fee_2sig_lamports']:6d}L | "
            f"2-sig flood={fm['raw_flood_cost_flat_sol_per_tb']:7.1f} SOL/TB flat -> {fm['raw_flood_cost_0781_sol_per_tb']:7.1f} SOL/TB w/0781 | "
            f"shred sat={fm['shred_saturation_cu_pct_of_60m']:5.2f}% of 60M CUs"
        )


if __name__ == "__main__":
    main()
