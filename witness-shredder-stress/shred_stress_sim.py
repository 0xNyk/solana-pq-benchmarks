import os
#!/usr/bin/env python3
"""
SIMD-0781 Block-Level Shredder, FEC Packing, Turbine, Blockstore & RPC Egress Stress Simulation.
Uses the real 1,000-tx mainnet DeFi dataset (mainnet_defi_1000tx_replay.json).
All constants match Agave v5.0 / SIMD-0781 / SIMD-0759 Scheme 0x02 benchmarks:
  - 200ms Solana slots (5 slots/sec, 432,000 slots/day, 12,960,000 slots/30-day month)
  - 963 B Merkle data shred payload
  - 32:32 FEC coding sets (32 data shreds per FEC set -> 32 coding shreds per set)
  - 1,228 B UDP shred packet size
  - 32,768 DEFAULT_MAX_DATA_SHREDS_PER_SLOT (31,555,584 B/slot)
  - 60,000,000 CU block limit
"""

import csv
import json
import math
import random
import statistics
from pathlib import Path

REPLAY_PATH = Path(os.environ.get("SOLANA_PQ_REPLAY_JSON", "mainnet_defi_1000tx_replay.json"))
OUT_DIR = Path(__file__).resolve().parent
OUT_DIR.mkdir(parents=True, exist_ok=True)

SLOT_MS = 200
SLOTS_PER_SEC = 1000 // SLOT_MS  # 5
SLOTS_PER_DAY = SLOTS_PER_SEC * 86400  # 432,000
SLOTS_PER_MONTH = SLOTS_PER_DAY * 30  # 12,960,000

DATA_SHRED_PAYLOAD_B = 963
FEC_SET_SIZE = 32
UDP_SHRED_PACKET_B = 1228
MAX_DATA_SHREDS_PER_SLOT = 32768
HALF_DATA_SHREDS_CAP = 16384  # 32,768 total shreds with 32:32 FEC
BLOCK_CU_LIMIT = 60_000_000

ENTRY_BATCH_TXS = 64
ENTRY_HEADER_B = 48        # 8 B num_hashes + 32 B PoH hash + 8 B vec len
WITNESS_ROOT_B = 32        # 32 B SHA-256 Merkle witness root per PrunedEntry
WITNESS_BUNDLE_HDR_B = 8   # 8 B vec len per EntryWitnessBundle

SIG_BYTES = {
    "ed25519": 65,
    "mldsa44": 3734,
    "fndsa512": 1565,
}

PQ_MIXES = [0, 10, 25, 50, 75, 100]
SCHEMES = ["mldsa44", "fndsa512", "hybrid_50_50"]
TPS_LEVELS = [1000, 3000, 5000]
SIM_SLOTS = 200
SEED = 42


def load_dataset():
    with REPLAY_PATH.open() as f:
        data = json.load(f)
    txs = []
    for t in data["transactions"]:
        ns = int(t["num_signers"])
        ml_wire = int(t["wire_b"])
        body_b = ml_wire - ns * SIG_BYTES["mldsa44"]
        txs.append({
            "protocol": t["protocol"],
            "num_signers": ns,
            "body_b": body_b,
            "cu": int(t["compute_units_consumed"]),
            "ed25519_sig_b": ns * SIG_BYTES["ed25519"],
            "mldsa44_sig_b": ns * SIG_BYTES["mldsa44"],
            "fndsa512_sig_b": ns * SIG_BYTES["fndsa512"],
        })
    return txs


def pack_shreds(payload_bytes: int, coding_per_set: int = 32):
    data_shreds = math.ceil(payload_bytes / DATA_SHRED_PAYLOAD_B) if payload_bytes > 0 else 0
    fec_sets = math.ceil(data_shreds / FEC_SET_SIZE) if data_shreds > 0 else 0
    coding_shreds = fec_sets * coding_per_set
    total_shreds = data_shreds + coding_shreds
    tail_pad_coding = coding_shreds - data_shreds if coding_per_set == 32 else max(0, coding_shreds - math.ceil(data_shreds * coding_per_set / FEC_SET_SIZE))
    return data_shreds, fec_sets, coding_shreds, total_shreds, tail_pad_coding


def simulate_config(txs, scheme: str, pq_mix_pct: int, tps: int, rng: random.Random):
    txs_per_slot = tps // SLOTS_PER_SEC
    n_txs = len(txs)
    num_entries = math.ceil(txs_per_slot / ENTRY_BATCH_TXS)

    mono_data_list = []
    mono_total_list = []
    mono_bytes_list = []
    mono_tail_list = []
    mono_json_hex_bytes_list = []

    sep_body_data_list = []
    sep_wit_data_list = []
    sep_total_data_list = []
    sep_total_shreds_32_32_list = []
    sep_total_shreds_32_16_list = []
    sep_body_bytes_list = []
    sep_wit_bytes_list = []
    sep_tail_list = []
    slot_cu_list = []

    pq_prob = pq_mix_pct / 100.0

    for _ in range(SIM_SLOTS):
        mono_bytes = num_entries * ENTRY_HEADER_B
        body_bytes = num_entries * (ENTRY_HEADER_B + WITNESS_ROOT_B)
        wit_bytes = num_entries * WITNESS_BUNDLE_HDR_B
        json_hex_bytes = num_entries * ENTRY_HEADER_B
        slot_cu = 0

        for _ in range(txs_per_slot):
            t = txs[rng.randrange(n_txs)]
            b = t["body_b"]
            slot_cu += t["cu"]
            is_pq = (pq_prob > 0.0) and (pq_prob >= 1.0 or rng.random() < pq_prob)
            if not is_pq:
                w = t["ed25519_sig_b"]
                # Ed25519 base58/base64 JSON overhead ~1.37x
                json_hex_bytes += int(round((b + w) * (4.0 / 3.0)))
            else:
                if scheme == "mldsa44":
                    w = t["mldsa44_sig_b"]
                elif scheme == "fndsa512":
                    w = t["fndsa512_sig_b"]
                else:
                    w = t["mldsa44_sig_b"] if rng.random() < 0.5 else t["fndsa512_sig_b"]
                # SIMD-0781 measured UiSignature hex amplification: 2.02x for PQ sigs, 4/3x for base64 body
                json_hex_bytes += int(round(b * (4.0 / 3.0) + w * 2.02))

            mono_bytes += b + w
            body_bytes += b
            wit_bytes += w

        m_data, m_sets, m_code, m_tot, m_tail = pack_shreds(mono_bytes, 32)
        b_data, b_sets, b_code, b_tot, b_tail = pack_shreds(body_bytes, 32)
        w_data, w_sets, w_code_32, w_tot_32, w_tail_32 = pack_shreds(wit_bytes, 32)
        _, _, w_code_16, w_tot_16, _ = pack_shreds(wit_bytes, 16)

        mono_data_list.append(m_data)
        mono_total_list.append(m_tot)
        mono_bytes_list.append(mono_bytes)
        mono_tail_list.append(m_tail)
        mono_json_hex_bytes_list.append(json_hex_bytes)

        sep_body_data_list.append(b_data)
        sep_wit_data_list.append(w_data)
        sep_total_data_list.append(b_data + w_data)
        sep_total_shreds_32_32_list.append(b_tot + w_tot_32)
        sep_total_shreds_32_16_list.append(b_tot + w_tot_16)
        sep_body_bytes_list.append(body_bytes)
        sep_wit_bytes_list.append(wit_bytes)
        sep_tail_list.append(b_tail + w_tail_32)
        slot_cu_list.append(slot_cu)

    # Analytical mean-byte division comparison
    mean_body = statistics.mean(t["body_b"] for t in txs)
    mean_ed = statistics.mean(t["ed25519_sig_b"] for t in txs)
    if scheme == "mldsa44":
        mean_pq = statistics.mean(t["mldsa44_sig_b"] for t in txs)
    elif scheme == "fndsa512":
        mean_pq = statistics.mean(t["fndsa512_sig_b"] for t in txs)
    else:
        mean_pq = 0.5 * (
            statistics.mean(t["mldsa44_sig_b"] for t in txs)
            + statistics.mean(t["fndsa512_sig_b"] for t in txs)
        )
    analytical_mono_bytes = txs_per_slot * (mean_body + (1 - pq_prob) * mean_ed + pq_prob * mean_pq)
    analytical_data_shreds = math.ceil(analytical_mono_bytes / DATA_SHRED_PAYLOAD_B)

    def pct(vals, p):
        s = sorted(vals)
        idx = min(len(s) - 1, int(math.floor(p * len(s))))
        return s[idx]

    m_data_mean = statistics.mean(mono_data_list)
    m_tot_mean = statistics.mean(mono_total_list)
    m_bytes_mean = statistics.mean(mono_bytes_list)
    m_json_mean = statistics.mean(mono_json_hex_bytes_list)

    s_b_data_mean = statistics.mean(sep_body_data_list)
    s_w_data_mean = statistics.mean(sep_wit_data_list)
    s_tot_data_mean = statistics.mean(sep_total_data_list)
    s_tot_32_32_mean = statistics.mean(sep_total_shreds_32_32_list)
    s_tot_32_16_mean = statistics.mean(sep_total_shreds_32_16_list)
    s_b_bytes_mean = statistics.mean(sep_body_bytes_list)
    s_w_bytes_mean = statistics.mean(sep_wit_bytes_list)

    slot_sec = SLOT_MS / 1000.0
    mono_turbine_1x_mbps = (m_tot_mean * UDP_SHRED_PACKET_B * 8.0) / slot_sec / 1e6
    sep_turbine_1x_32_32_mbps = (s_tot_32_32_mean * UDP_SHRED_PACKET_B * 8.0) / slot_sec / 1e6
    sep_turbine_1x_32_16_mbps = (s_tot_32_16_mean * UDP_SHRED_PACKET_B * 8.0) / slot_sec / 1e6

    # 2-hop Turbine fanout load: 1x ingress + 2x retransmit (L0->L1->L2) per active relay validator = 3x 1x stream
    mono_turbine_2hop_relay_mbps = mono_turbine_1x_mbps * 3.0
    sep_turbine_2hop_relay_mbps = sep_turbine_1x_32_32_mbps * 3.0

    mono_tb_day = (m_bytes_mean * SLOTS_PER_DAY) / 1e12
    mono_tb_month = (m_bytes_mean * SLOTS_PER_MONTH) / 1e12
    pruned_tb_day = (s_b_bytes_mean * SLOTS_PER_DAY) / 1e12
    pruned_tb_month = (s_b_bytes_mean * SLOTS_PER_MONTH) / 1e12
    blockstore_savings_pct = 100.0 * (mono_tb_day - pruned_tb_day) / mono_tb_day

    mono_rpc_b64_mbps = (m_bytes_mean * (4.0 / 3.0) * 8.0) / slot_sec / 1e6
    mono_rpc_b64_tb_day_100 = (m_bytes_mean * (4.0 / 3.0) * SLOTS_PER_DAY * 100.0) / 1e12
    mono_rpc_hex_mbps = (m_json_mean * 8.0) / slot_sec / 1e6
    mono_rpc_hex_tb_day_100 = (m_json_mean * SLOTS_PER_DAY * 100.0) / 1e12

    pruned_rpc_b64_mbps = (s_b_bytes_mean * (4.0 / 3.0) * 8.0) / slot_sec / 1e6
    pruned_rpc_b64_tb_day_100 = (s_b_bytes_mean * (4.0 / 3.0) * SLOTS_PER_DAY * 100.0) / 1e12
    rpc_b64_savings_pct = 100.0 * (mono_rpc_b64_mbps - pruned_rpc_b64_mbps) / mono_rpc_b64_mbps
    rpc_hex_savings_pct = 100.0 * (mono_rpc_hex_mbps - pruned_rpc_b64_mbps) / mono_rpc_hex_mbps

    return {
        "scheme": scheme,
        "pq_mix_pct": pq_mix_pct,
        "tps": tps,
        "txs_per_slot": txs_per_slot,
        "entries_per_slot": num_entries,
        "analytical_data_shreds": analytical_data_shreds,
        "mono_data_shreds_mean": round(m_data_mean, 1),
        "mono_data_shreds_p95": pct(mono_data_list, 0.95),
        "mono_data_shreds_max": max(mono_data_list),
        "mono_total_shreds_mean": round(m_tot_mean, 1),
        "mono_fec_tail_shreds_mean": round(statistics.mean(mono_tail_list), 1),
        "mono_fec_tail_overhead_pct": round(100.0 * statistics.mean(mono_tail_list) / m_tot_mean, 3),
        "mono_pct_of_32768_data_cap": round(100.0 * m_data_mean / MAX_DATA_SHREDS_PER_SLOT, 2),
        "mono_pct_of_32768_total_cap": round(100.0 * m_tot_mean / MAX_DATA_SHREDS_PER_SLOT, 2),
        "sep_body_data_shreds_mean": round(s_b_data_mean, 1),
        "sep_witness_data_shreds_mean": round(s_w_data_mean, 1),
        "sep_total_data_shreds_mean": round(s_tot_data_mean, 1),
        "sep_total_shreds_32_32_mean": round(s_tot_32_32_mean, 1),
        "sep_total_shreds_32_16_mean": round(s_tot_32_16_mean, 1),
        "sep_fec_tail_shreds_mean": round(statistics.mean(sep_tail_list), 1),
        "sep_overhead_vs_mono_shreds": round(s_tot_32_32_mean - m_tot_mean, 1),
        "sep_32_16_vs_32_32_savings_pct": round(100.0 * (s_tot_32_32_mean - s_tot_32_16_mean) / s_tot_32_32_mean, 2),
        "mono_turbine_1x_mbps": round(mono_turbine_1x_mbps, 2),
        "mono_turbine_2hop_relay_mbps": round(mono_turbine_2hop_relay_mbps, 2),
        "sep_turbine_1x_32_32_mbps": round(sep_turbine_1x_32_32_mbps, 2),
        "sep_turbine_1x_32_16_mbps": round(sep_turbine_1x_32_16_mbps, 2),
        "sep_turbine_2hop_relay_mbps": round(sep_turbine_2hop_relay_mbps, 2),
        "mono_blockstore_tb_day": round(mono_tb_day, 3),
        "mono_blockstore_tb_month": round(mono_tb_month, 2),
        "pruned_blockstore_tb_day": round(pruned_tb_day, 3),
        "pruned_blockstore_tb_month": round(pruned_tb_month, 2),
        "blockstore_savings_pct": round(blockstore_savings_pct, 2),
        "mono_rpc_b64_mbps_per_reader": round(mono_rpc_b64_mbps, 2),
        "mono_rpc_b64_tb_day_100_readers": round(mono_rpc_b64_tb_day_100, 2),
        "mono_rpc_hex_mbps_per_reader": round(mono_rpc_hex_mbps, 2),
        "mono_rpc_hex_tb_day_100_readers": round(mono_rpc_hex_tb_day_100, 2),
        "pruned_rpc_b64_mbps_per_reader": round(pruned_rpc_b64_mbps, 2),
        "pruned_rpc_b64_tb_day_100_readers": round(pruned_rpc_b64_tb_day_100, 2),
        "rpc_b64_savings_pct": round(rpc_b64_savings_pct, 2),
        "rpc_hex_savings_pct": round(rpc_hex_savings_pct, 2),
        "slot_witness_mb_mean": round(s_w_bytes_mean / 1e6, 3),
        "slot_body_mb_mean": round(s_b_bytes_mean / 1e6, 3),
        "slot_mean_cu_millions": round(statistics.mean(slot_cu_list) / 1e6, 2),
    }


def compute_tps_ceilings(txs):
    mean_body = statistics.mean(t["body_b"] for t in txs)
    mean_ed = statistics.mean(t["ed25519_sig_b"] for t in txs)
    mean_ml = statistics.mean(t["mldsa44_sig_b"] for t in txs)
    mean_fn = statistics.mean(t["fndsa512_sig_b"] for t in txs)
    mean_cu = statistics.mean(t["cu"] for t in txs)

    max_data_bytes = MAX_DATA_SHREDS_PER_SLOT * DATA_SHRED_PAYLOAD_B
    half_data_bytes = HALF_DATA_SHREDS_CAP * DATA_SHRED_PAYLOAD_B

    ceilings = []
    for scheme in SCHEMES:
        mean_pq = mean_ml if scheme == "mldsa44" else (mean_fn if scheme == "fndsa512" else 0.5 * (mean_ml + mean_fn))
        for mix in PQ_MIXES:
            p = mix / 100.0
            avg_tx_b = mean_body + (1.0 - p) * mean_ed + p * mean_pq
            # Include amortized entry header overhead (48 B / 64 txs = 0.75 B/tx)
            eff_mono_b = avg_tx_b + ENTRY_HEADER_B / ENTRY_BATCH_TXS
            eff_sep_b = avg_tx_b + (ENTRY_HEADER_B + WITNESS_ROOT_B + WITNESS_BUNDLE_HDR_B) / ENTRY_BATCH_TXS

            tx_slot_32k_data = int(max_data_bytes // eff_mono_b)
            tps_32k_data = tx_slot_32k_data * SLOTS_PER_SEC

            tx_slot_16k_data = int(half_data_bytes // eff_mono_b)
            tps_16k_data = tx_slot_16k_data * SLOTS_PER_SEC

            tx_slot_sep_32k_data = int(max_data_bytes // eff_sep_b)
            tps_sep_32k_data = tx_slot_sep_32k_data * SLOTS_PER_SEC

            cu_ceiling_tps = int((BLOCK_CU_LIMIT // mean_cu) * SLOTS_PER_SEC)

            ceilings.append({
                "scheme": scheme,
                "pq_mix_pct": mix,
                "mean_tx_wire_bytes": round(avg_tx_b, 1),
                "mono_tps_at_32768_data_shreds": tps_32k_data,
                "mono_tx_slot_at_32768_data_shreds": tx_slot_32k_data,
                "mono_tps_at_32768_total_shreds_16384_data": tps_16k_data,
                "sep_tps_at_32768_data_shreds": tps_sep_32k_data,
                "defi_60m_cu_ceiling_tps": cu_ceiling_tps,
            })
    return ceilings


def main():
    txs = load_dataset()
    rng = random.Random(SEED)

    rows = []
    for scheme in SCHEMES:
        for mix in PQ_MIXES:
            for tps in TPS_LEVELS:
                rows.append(simulate_config(txs, scheme, mix, tps, rng))

    ceilings = compute_tps_ceilings(txs)

    output = {
        "metadata": {
            "dataset": str(REPLAY_PATH),
            "dataset_tx_count": len(txs),
            "sim_slots_per_config": SIM_SLOTS,
            "seed": SEED,
            "slot_ms": SLOT_MS,
            "slots_per_sec": SLOTS_PER_SEC,
            "slots_per_day": SLOTS_PER_DAY,
            "data_shred_payload_bytes": DATA_SHRED_PAYLOAD_B,
            "fec_set_size": FEC_SET_SIZE,
            "udp_shred_packet_bytes": UDP_SHRED_PACKET_B,
            "max_data_shreds_per_slot": MAX_DATA_SHREDS_PER_SLOT,
            "block_cu_limit": BLOCK_CU_LIMIT,
            "entry_batch_txs": ENTRY_BATCH_TXS,
        },
        "tps_ceilings": ceilings,
        "simulations": rows,
    }

    json_path = OUT_DIR / "shred_stress_results.json"
    with json_path.open("w") as f:
        json.dump(output, f, indent=2)

    csv_path = OUT_DIR / "shred_stress_summary.csv"
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {json_path} ({len(rows)} configs) and {csv_path}")
    print("\n=== KEY 5,000 TPS SNAPSHOT (1,000 tx / 200ms slot) ===")
    for r in rows:
        if r["tps"] == 5000 and r["pq_mix_pct"] in (0, 10, 50, 100) and r["scheme"] in ("mldsa44", "fndsa512"):
            print(
                f"{r['scheme']:8s} mix={r['pq_mix_pct']:3d}% | "
                f"mono_data={r['mono_data_shreds_mean']:6.1f} tot={r['mono_total_shreds_mean']:7.1f} "
                f"({r['mono_pct_of_32768_data_cap']:5.2f}% of 32k data) | "
                f"sep_body={r['sep_body_data_shreds_mean']:6.1f} wit={r['sep_witness_data_shreds_mean']:6.1f} "
                f"tot32:32={r['sep_total_shreds_32_32_mean']:7.1f} | "
                f"Turbine1x={r['mono_turbine_1x_mbps']:6.1f}Mbps | "
                f"Disk={r['mono_blockstore_tb_day']:.3f}->{r['pruned_blockstore_tb_day']:.3f} TB/d (-{r['blockstore_savings_pct']:.1f}%) | "
                f"RPC_B64={r['mono_rpc_b64_mbps_per_reader']:5.1f}->{r['pruned_rpc_b64_mbps_per_reader']:5.1f}Mbps "
                f"(HEX={r['mono_rpc_hex_mbps_per_reader']:5.1f}Mbps)"
            )

    print("\n=== TPS CEILINGS (32,768 data shreds/slot | 32,768 total shreds = 16,384 data) ===")
    for c in ceilings:
        if c["pq_mix_pct"] in (0, 10, 50, 100):
            print(
                f"{c['scheme']:12s} mix={c['pq_mix_pct']:3d}% | mean_tx={c['mean_tx_wire_bytes']:6.1f}B | "
                f"32k_data_TPS={c['mono_tps_at_32768_data_shreds']:6d} | "
                f"32k_total_TPS={c['mono_tps_at_32768_total_shreds_16384_data']:6d}"
            )


if __name__ == "__main__":
    main()
