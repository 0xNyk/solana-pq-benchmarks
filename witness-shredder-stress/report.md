# SIMD-0781 Witness-Separated Shredder, FEC, RPC Egress & Byte-Tiered Fee Curve Stress Test

**Date:** 2026-12-20 (CET / UTC+1)
**Dataset:** 1,000 real mainnet DeFi transactions (`mainnet_defi_1000tx_replay.json`: Jupiter v6, Kamino, Drift, Raydium, Squads; mean signers = `1.138`, mean base body = `1,370.1 B`, mean CU = `111,532.8`)
**Chart:** `witness-shredder-stress/simd0781_witness_stress_chart.png`

## 1. Executive Summary

- **Shred-Starvation Vulnerability (Flat 5,000 lamports/sig):** Under current flat signature fees, an attacker needs only **4,140** minimal 2-signer ML-DSA-44 transactions (`7,620 B`, `1,899 CU` each) to saturate 100% of Agave's `32,768` data shreds/slot (`31.56 MB`), consuming just **7.86M CU (13.10% of a 60M CU block)** and starving **86.90%** of block compute capacity for **0.0414 SOL/slot (12.42 SOL/min, 745.2 SOL/hr)**.
- **Cost Model Fix (`SIGNATURE_WITNESS_BYTE_COST = 4 CU/B`):** Charging `4 CU` per excess witness byte raises a 2-signer ML-DSA-44 spam tx to `31,251 CU`, capping a 60M CU block at `1,919` spam txs (`15,187` data shreds = **46.35%** of the 32,768 cap), eliminating shred starvation.
- **Shred Packing & TPS Ceilings (200ms slots, 963 B data shreds, 32:32 FEC):** At 5,000 TPS and 100% PQ mix, ML-DSA-44 consumes **11,684.0** total shreds/slot (`573.9 Mbps` 1x Turbine) vs FN-DSA-512 at **6,557.9** total shreds/slot (`322.1 Mbps`, **-43.9%**). Hard 100% PQ shred ceilings are **28,070 TPS** (ML-DSA-44) vs **50,055 TPS** (FN-DSA-512) at 32,768 data shreds/slot (`14,035` vs `25,025 TPS` at 32,768 total shreds).
- **Blockstore & RPC Egress Savings (SIMD-0781 Witness Pruning):** At 5,000 TPS / 100% ML-DSA-44, post-finality witness pruning cuts validator blockstore growth by **75.6%** (**2.427 -> 0.593 TB/day**, `72.8 -> 17.8 TB/month`) and slashes RPC `getBlock` egress by **75.6%** Base64 (`299.6 -> 73.2 Mbps/reader`) and **82.4%** vs JSON-hex PQ encoding (`416.2 -> 73.2 Mbps/reader`).
- **Recommended Fee Curve (Congestion-Aware Convex Witness Market: 50 lamports/B base, `U_target = 50%`, `k = 20`, 21x cap):** Keeps normal honest DeFi **35.4% cheaper** than static Ed25519 parity (`188,450 lamports` / `0.00018845 SOL` for 1-sig ML-DSA-44; `80,000 lamports` / `0.00008000 SOL` for 1-sig FN-DSA-512) while raising sustained shred-starvation attack cost **771x** over flat fees to **31.9397 SOL/slot (9,556.59 SOL/min, 574,889.0 SOL/hr)**.

## 2. Simulation Constants & Methodology

- **Slot cadence:** `200ms` Solana slots (`5 slots/sec`, `300 slots/min`, `18,000 slots/hr`, `432,000 slots/day`, `12,960,000 slots/30-day month`).
- **Agave Merkle Shredder:** `963 B` data shred payload, `32:32` FEC coding sets (`ceil(data_shreds / 32) * 32` coding shreds, capturing real tail-set rounding overhead), `1,228 B` UDP shred packet, `DEFAULT_MAX_DATA_SHREDS_PER_SLOT = 32,768` (`31,555,584 B/slot` data payload; `65,536` total shreds with 32:32 FEC).
- **PoH Entry Batching:** `64` transactions per entry (`48 B` entry header; SIMD-0781 `PrunedEntry` adds `32 B` SHA-256 `witness_root` per entry; `EntryWitnessBundle` adds `8 B` vec length per entry). Each `(scheme, pq_mix, tps)` configuration runs `200` seeded Monte Carlo slots (`seed = 42`) sampling real transactions from the 1,000-tx mainnet dataset.
- **Typed Signature Wire Sizes:** Ed25519 (`0x00`) = `65 B` (`0` excess B), ML-DSA-44 (`0x01`) = `3,734 B` (`3,669` excess B), FN-DSA-512 (`0x02`) = `1,565 B` (`1,500` excess B).

## 3. Block-Level Shredder, FEC, Turbine, Blockstore & RPC Stress Results (5,000 TPS)

| Scheme | PQ Mix | Mono Data Shreds | Mono Total (32:32) | Sep Body / Wit Data | Sep Total (32:32) | Sep Total (32:16 Wit) | Turbine 1x (Mbps) | 2-Hop Relay (Mbps) | Disk Mono -> Pruned (TB/day) | Disk Savings | RPC B64 / Hex -> Pruned (Mbps/reader) | RPC 100-Reader Hex -> Pruned (TB/day) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| mldsa44 | 0% | 1,498.9 | 3,014.2 | 1,422.6 / 77.5 | 3,034.3 | 2,986.3 (-1.6%) | 148.1 | 444.2 | 0.623 -> 0.592 | -5.1% | 77.0 / 77.0 -> 73.0 | 83.1 -> 78.9 |
| mldsa44 | 10% | 1,931.8 | 3,879.5 | 1,426.7 / 506.3 | 3,896.8 | 3,636.0 (-6.7%) | 190.6 | 571.7 | 0.803 -> 0.593 | -26.2% | 99.2 / 110.7 -> 73.3 | 119.6 -> 79.1 |
| mldsa44 | 25% | 2,570.8 | 5,156.9 | 1,423.1 / 1,149.0 | 5,175.7 | 4,593.6 (-11.3%) | 253.3 | 759.9 | 1.069 -> 0.592 | -44.7% | 132.0 / 160.8 -> 73.1 | 173.7 -> 78.9 |
| mldsa44 | 50% | 3,666.9 | 7,350.0 | 1,424.0 / 2,244.2 | 7,367.2 | 6,237.0 (-15.3%) | 361.0 | 1083.1 | 1.525 -> 0.592 | -61.2% | 188.3 / 246.6 -> 73.1 | 266.4 -> 79.0 |
| mldsa44 | 75% | 4,756.1 | 9,527.1 | 1,424.9 / 3,332.4 | 9,545.1 | 7,871.3 (-17.5%) | 468.0 | 1403.9 | 1.978 -> 0.593 | -70.0% | 244.3 / 331.9 -> 73.2 | 358.4 -> 79.0 |
| mldsa44 | 100% | 5,834.3 | 11,684.0 | 1,426.2 / 4,409.3 | 11,701.5 | 9,489.5 (-18.9%) | 573.9 | 1721.8 | 2.427 -> 0.593 | -75.6% | 299.6 / 416.2 -> 73.2 | 449.5 -> 79.1 |
| fndsa512 | 10% | 1,680.6 | 3,378.2 | 1,426.1 / 255.7 | 3,394.4 | 3,258.6 (-4.0%) | 165.9 | 497.8 | 0.699 -> 0.593 | -15.2% | 86.3 / 91.2 -> 73.2 | 98.5 -> 79.1 |
| fndsa512 | 25% | 1,944.8 | 3,904.8 | 1,426.3 / 519.6 | 3,921.5 | 3,654.3 (-6.8%) | 191.8 | 575.4 | 0.809 -> 0.593 | -26.7% | 99.9 / 112.0 -> 73.2 | 121.0 -> 79.1 |
| fndsa512 | 50% | 2,385.1 | 4,786.7 | 1,424.9 / 961.3 | 4,803.7 | 4,314.9 (-10.2%) | 235.1 | 705.4 | 0.992 -> 0.593 | -40.3% | 122.5 / 146.8 -> 73.2 | 158.6 -> 79.0 |
| fndsa512 | 75% | 2,834.2 | 5,684.1 | 1,426.0 / 1,409.4 | 5,701.6 | 4,989.2 (-12.5%) | 279.2 | 837.6 | 1.179 -> 0.593 | -49.7% | 145.5 / 182.3 -> 73.2 | 196.9 -> 79.1 |
| fndsa512 | 100% | 3,271.5 | 6,557.9 | 1,423.1 / 1,849.7 | 6,576.5 | 5,643.7 (-14.2%) | 322.1 | 966.4 | 1.361 -> 0.592 | -56.5% | 168.0 / 216.9 -> 73.1 | 234.3 -> 78.9 |
| hybrid_50_50 | 10% | 1,807.7 | 3,630.1 | 1,423.4 / 385.5 | 3,648.4 | 3,447.8 (-5.5%) | 178.3 | 534.9 | 0.752 -> 0.592 | -21.3% | 92.8 / 101.2 -> 73.1 | 109.3 -> 78.9 |
| hybrid_50_50 | 25% | 2,260.3 | 4,537.4 | 1,421.8 / 839.6 | 4,552.0 | 4,125.2 (-9.4%) | 222.9 | 668.6 | 0.940 -> 0.591 | -37.1% | 116.1 / 136.7 -> 73.0 | 147.7 -> 78.8 |
| hybrid_50_50 | 50% | 3,031.8 | 6,078.0 | 1,424.4 / 1,608.6 | 6,097.0 | 5,284.8 (-13.3%) | 298.6 | 895.7 | 1.261 -> 0.592 | -53.0% | 155.7 / 197.2 -> 73.1 | 213.0 -> 79.0 |
| hybrid_50_50 | 75% | 3,796.1 | 7,607.4 | 1,424.9 / 2,372.4 | 7,624.8 | 6,430.9 (-15.7%) | 373.7 | 1121.0 | 1.579 -> 0.593 | -62.5% | 194.9 / 257.2 -> 73.2 | 277.7 -> 79.0 |
| hybrid_50_50 | 100% | 4,558.9 | 9,133.3 | 1,425.3 / 3,134.8 | 9,150.9 | 7,575.5 (-17.2%) | 448.6 | 1345.9 | 1.896 -> 0.593 | -68.7% | 234.1 / 317.0 -> 73.2 | 342.4 -> 79.0 |

**Key Packing Observations:**
- **Separating Body & Witness Shreds Adds Little Modeled Wire Overhead:** Across 5,000 TPS configs, splitting into two independent 32-shred FEC streams adds only **~16 to 20 shreds/slot (+0.15% to +0.65%)** from dual FEC-set tail rounding + 32 B `witness_root` per entry.
- **Optional 32:16 Witness FEC:** Reducing witness-plane FEC from `32:32` to `32:16` cuts modeled total shreds at 5,000 TPS / 100% ML-DSA-44 from `11,701.5` to `9,489.5` (**-18.9%** modeled Turbine bandwidth, saving `108.7 Mbps` on the 1x stream).

### 3.1 Multi-Throughput Snapshot (1,000 / 3,000 / 5,000 TPS at 10% / 50% / 100% PQ)

| TPS | Scheme | PQ Mix | Mono Data Shreds | Mono Total (32:32) | % of 32,768 Data Cap | Turbine 1x (Mbps) | Blockstore Mono -> Pruned (TB/mo) |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1,000 | mldsa44 | 10% | 386.9 | 789.2 | 1.18% | 38.8 | 4.82 -> 3.55 |
| 1,000 | mldsa44 | 50% | 735.5 | 1,486.9 | 2.24% | 73.0 | 9.17 -> 3.56 |
| 1,000 | mldsa44 | 100% | 1,166.9 | 2,349.1 | 3.56% | 115.4 | 14.56 -> 3.57 |
| 1,000 | fndsa512 | 10% | 336.3 | 688.0 | 1.03% | 33.8 | 4.19 -> 3.56 |
| 1,000 | fndsa512 | 50% | 477.4 | 971.3 | 1.46% | 47.7 | 5.95 -> 3.55 |
| 1,000 | fndsa512 | 100% | 655.2 | 1,325.8 | 2.00% | 65.1 | 8.17 -> 3.57 |
| 3,000 | mldsa44 | 10% | 1,161.3 | 2,337.5 | 3.54% | 114.8 | 14.49 -> 10.68 |
| 3,000 | mldsa44 | 50% | 2,202.7 | 4,419.8 | 6.72% | 217.1 | 27.48 -> 10.68 |
| 3,000 | mldsa44 | 100% | 3,504.7 | 7,024.6 | 10.70% | 345.1 | 43.73 -> 10.69 |
| 3,000 | fndsa512 | 10% | 1,007.9 | 2,031.6 | 3.08% | 99.8 | 12.57 -> 10.68 |
| 3,000 | fndsa512 | 50% | 1,435.2 | 2,886.5 | 4.38% | 141.8 | 17.91 -> 10.66 |
| 3,000 | fndsa512 | 100% | 1,964.9 | 3,944.1 | 6.00% | 193.7 | 24.52 -> 10.67 |
| 5,000 | mldsa44 | 10% | 1,931.8 | 3,879.5 | 5.90% | 190.6 | 24.10 -> 17.80 |
| 5,000 | mldsa44 | 50% | 3,666.9 | 7,350.0 | 11.19% | 361.0 | 45.76 -> 17.77 |
| 5,000 | mldsa44 | 100% | 5,834.3 | 11,684.0 | 17.80% | 573.9 | 72.81 -> 17.79 |
| 5,000 | fndsa512 | 10% | 1,680.6 | 3,378.2 | 5.13% | 165.9 | 20.97 -> 17.79 |
| 5,000 | fndsa512 | 50% | 2,385.1 | 4,786.7 | 7.28% | 235.1 | 29.76 -> 17.78 |
| 5,000 | fndsa512 | 100% | 3,271.5 | 6,557.9 | 9.98% | 322.1 | 40.82 -> 17.75 |

### 3.2 Exact Shred-Starvation TPS Ceilings

| Scheme | PQ Mix | Mean Tx Wire (B) | Ceiling @ 32,768 Data Shreds (TPS) | Ceiling @ 32,768 Total Shreds / 16,384 Data (TPS) | DeFi 60M CU Ceiling (TPS) |
|---|---:|---:|---:|---:|---:|
| mldsa44 | 0% | 1,444.1 | 109,195 | 54,595 | 2,685 |
| mldsa44 | 10% | 1,861.6 | 84,715 | 42,355 | 2,685 |
| mldsa44 | 50% | 3,531.8 | 44,660 | 22,330 | 2,685 |
| mldsa44 | 100% | 5,619.4 | 28,070 | 14,035 | 2,685 |
| fndsa512 | 10% | 1,614.8 | 97,660 | 48,830 | 2,685 |
| fndsa512 | 50% | 2,297.6 | 68,645 | 34,320 | 2,685 |
| fndsa512 | 100% | 3,151.1 | 50,055 | 25,025 | 2,685 |
| hybrid_50_50 | 10% | 1,738.2 | 90,730 | 45,365 | 2,685 |
| hybrid_50_50 | 50% | 2,914.7 | 54,115 | 27,055 | 2,685 |
| hybrid_50_50 | 100% | 4,385.3 | 35,970 | 17,985 | 2,685 |

## 4. Adversarial Shred-Starvation Spam & Witness Fee Curve Comparison

**Attack Profile:** Minimal 2-signer ML-DSA-44 transfer/memo spam (`7,620 B/tx`, `7,338` excess witness bytes, `1,899 CU/tx`). Saturating `32,768` data shreds (`31,555,584 B/slot`) requires `4,140` transactions per 200ms slot (using only `13.10%` of a 60M CU block without SIMD-0781 CU witness pricing).

| Fee Model | Attack Cost / Slot (SOL) | Attack Cost / Min (SOL) | Attack Cost / Hr (SOL) | Raw Flood (SOL/TB) | Honest 1-sig ML-DSA (lam) | Honest 2-sig ML-DSA (lam) | Honest 1-sig FN-DSA (lam) | Honest 2-sig FN-DSA (lam) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1. Current Flat Fee (5,000 lam/sig) | 0.0414 | 12.42 | 745.2 | 1,312.3 | 5,000 | 10,000 | 5,000 | 10,000 |
| 2a. Linear Byte-Tiered (20 lam/B) | 0.6490 | 194.70 | 11,681.8 | 20,572.2 | 78,380 | 156,760 | 35,000 | 70,000 |
| 2b. Linear Byte-Tiered (50 lam/B) | 1.5604 | 468.11 | 28,086.6 | 49,461.9 | 188,450 | 376,900 | 80,000 | 160,000 |
| 2c. Linear Ed25519 Parity (78.125 lam/B) | 2.4148 | 724.44 | 43,466.1 | 76,546.1 | 291,641 | 583,281 | 122,188 | 244,375 |
| 2d. SIMD-0781 Discrete (ceil(W/64)*5000) | 2.4219 | 726.57 | 43,594.2 | 76,771.7 | 295,000 | 585,000 | 125,000 | 245,000 |
| 2e. Linear Byte-Tiered (100 lam/B) | 3.0793 | 923.80 | 55,428.0 | 97,611.5 | 371,900 | 743,800 | 155,000 | 310,000 |
| 3. Piece-wise Tiered (78 / 117 / 195 lam/B) | 4.3120 | 1,293.61 | 77,616.3 | 136,686.4 | 354,401 | 1,041,550 | 122,000 | 281,128 |
| 4a. Convex Witness Market (50 lam/B, k=10, 11x cap) | 16.7500 | 5,012.35 | 301,487.8 | 530,958.0 | 188,450 | 376,900 | 80,000 | 160,000 |
| 4b. Convex Witness Market (50 lam/B, k=20, 21x cap) [Recommended] | 31.9397 | 9,556.59 | 574,889.0 | 1,012,454.1 | 188,450 | 376,900 | 80,000 | 160,000 |
| 4c. Convex Witness Market (78.125 lam/B, k=20, 21x cap) | 49.8825 | 14,925.18 | 897,844.9 | 1,581,221.3 | 291,641 | 583,281 | 122,188 | 244,375 |

*Note: Under all models, a 1-signer Ed25519 swap pays `5,000 lamports` (`0.000005 SOL`, zero regression). For the Congestion-Aware Convex models, honest fees are evaluated in the normal DeFi zone (`U <= 50%` witness budget), and attack costs include exact slot-1 ramp integration (`U: 0% -> 100%`) plus steady-state `U = 100%` saturation.*

### 4.1 Secondary Threshold: 16,384 Data Shreds (32,768 Total Shreds with 32:32 FEC)

- **Flat 5,000 lam/sig:** `0.0207 SOL/slot` | `6.21 SOL/min` | `372.6 SOL/hr`
- **Linear Parity (78.125 lam/B):** `1.2074 SOL/slot` | `362.22 SOL/min` | `21,733.1 SOL/hr`
- **Piece-wise Tiered:** `2.1560 SOL/slot` | `646.80 SOL/min` | `38,808.2 SOL/hr`
- **Recommended Convex (50 lam/B, k=20):** `15.9698 SOL/slot` | `4,790.95 SOL/min` | `287,457.2 SOL/hr`

## 5. Recommended SIMD-0781 Fee Parameter Spec

Ready to drop into SIMD-0781 or share with `@FortunaShield` / Anza:

```rust
// SIMD-0781 Recommended Witness Pricing & Congestion Parameters
pub const SIGNATURE_WITNESS_BASELINE_BYTES: u64 = 65;   // Ed25519 V2 typed sig = 0 excess bytes
pub const SIGNATURE_WITNESS_BYTE_COST_CU: u64 = 4;      // Caps 60M CU spam at 46.35% of 32,768 data shreds
pub const BASE_WITNESS_FEE_LAMPORTS_PER_BYTE: u64 = 50; // 35.4% cheaper than static parity under normal load
pub const SLOT_WITNESS_TARGET_RATIO_BPS: u64 = 5_000;   // U_target = 50% of slot witness budget
pub const CONGESTION_CURVE_K: u64 = 20;                 // Max 21x multiplier at U = 100% saturation

// Effective witness fee per transaction:
//   M(U) = 1.0                                         if U <= 0.50
//   M(U) = 1.0 + 20.0 * ((U - 0.50) / 0.50)^2          if U > 0.50
//   fee  = num_sigs * 5_000 + round(excess_witness_bytes * 50 * M(U))
```

**Why `Convex (50 lamports/B, U_target = 50%, k = 20)` wins over static parity:**
1. **Lower normal-load UX friction:** At realistic 1k-5k TPS DeFi traffic, slot witness utilization stays below 50%, so honest wallets pay **35.4% less** than static 78.125 lamports/B parity (`0.00018845 SOL` for 1-sig ML-DSA-44, `0.00008000 SOL` for 1-sig FN-DSA-512).
2. **Built-in incentive for compact PQ schemes:** FN-DSA-512 (`Scheme 0x02`) automatically earns a **57.5% witness fee discount** vs ML-DSA-44 with zero scheme-specific hardcoding.
3. **Prohibitive sustained DoS defense:** Any spammer pushing witness utilization toward saturation triggers the quadratic surge up to `21x`, raising sustained 1-hour shred-starvation cost from **745.2 SOL/hr** (flat) and **43,466.1 SOL/hr** (static parity) to **574,889.0 SOL/hr** (**771x** flat, **13.2x** static parity).
4. **Defense-in-depth with CU accounting:** Pairing this fee curve with `SIGNATURE_WITNESS_BYTE_COST = 4 CU/B` ensures `CostTracker` physically prevents shred starvation at `46.35%` shred utilization even if an attacker is willing to burn SOL.

## 6. Output Artifacts

- `witness-shredder-stress/report.md` (this report)
- `witness-shredder-stress/simd0781_witness_stress_chart.png` (2x2 dark-theme chart)
- `witness-shredder-stress/shred_stress_sim.py` & `shred_stress_results.json` & `shred_stress_summary.csv`
- `witness-shredder-stress/fee_curve_model.py` & `fee_curve_results.json` & `fee_curve_summary.csv`
- `witness-shredder-stress/generate_chart.py`
