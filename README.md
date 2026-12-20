# solana-pq-benchmarks

Reproducible post-quantum Solana benchmark suites backing **SIMD-0781** (Witness Separation & Byte-Weighted Fees) and **SIMD-0759 Scheme 0x02** (Native FN-DSA-512 / Falcon-512 Typed Signers).

All slot-level calculations use **200ms Solana slots (5 slots/sec)** and are grounded in a 1,000-transaction confirmed Solana mainnet DeFi replay (200 transactions each from Jupiter v6, Kamino Lending, Drift v2, Raydium AMM/CLMM, and Squads v4).

## Suite 1: FN-DSA-512 (Scheme 0x02) vs ML-DSA-44 (Scheme 0x01) vs Ed25519 (`falcon512-scheme02/`)

Evaluates adding padded constant-size **FN-DSA-512 (FIPS 206)** as Scheme `0x02` alongside **ML-DSA-44 (FIPS 204)** under SIMD-0759 typed transaction signers.

| Metric | Ed25519 (`0x00`) | ML-DSA-44 (`0x01`) | FN-DSA-512 (`0x02`) | FN-DSA-512 vs ML-DSA-44 |
|---|---:|---:|---:|---:|
| Typed signer wire size | 65 B | 3,734 B | 1,565 B | **-58.09%** |
| 1,000-tx Mainnet DeFi breakage (8 KB cap, actual multi-signer) | 0.00% | 10.40% (104/1,000) | **0.00% (0/1,000)** | Eliminates 8 KB cliff |
| +1 PQ signer stress breakage (8 KB cap) | 0.00% | 82.20% (822/1,000) | **0.00% (0/1,000)** | Eliminates cliff |
| +2 PQ signers stress breakage (12 KB cap) | 0.00% | 69.80% (698/1,000) | **0.00% (0/1,000)** | Eliminates 12 KB cliff |
| Single-thread wire-decode + verify p50 (`--release`) | 41.7 us | 98.0 us | **18.7 us** | **5.24x faster** |
| 8-core parallel SigVerify throughput (`--release`) | 176,757.7/sec | 72,881.3/sec | **353,920.2/sec** | **4.86x faster** |
| Data shreds/slot @ 5,000 TPS (100% PQ, 200ms slots) | 1,499 | 5,836 | **3,273** | **-43.92%** |
| 1x Turbine bandwidth @ 5,000 TPS | 148.1 Mbps | 573.3 Mbps | **321.5 Mbps** | **-43.92%** |

Validator-side FN-DSA-512 verification (`tide-fn-dsa 0.5.0`) uses 100% integer NTT arithmetic (`mod q = 12,289`, zero floating point) for bit-exact consensus determinism.

## Suite 2: SIMD-0781 Witness-Separated Shredder, FEC, Pruning & Convex Fee Curve (`witness-shredder-stress/`)

Stress-tests Agave's Merkle shredder (`963 B` data shred payload, `32,768` data shreds/slot cap, `32:32` vs `32:16` witness FEC), post-finality witness pruning, RPC egress, and shred-starvation attack economics across 200 seeded Monte Carlo slots per configuration.

| Dimension (5,000 TPS, 100% ML-DSA-44, 200ms slots) | Monolithic / Flat Fee | SIMD-0781 Witness-Separated / Convex Fee | Improvement |
|---|---:|---:|---:|
| Total shreds/slot (32:32 mono vs 32:16 witness FEC) | 11,684.0 | 9,489.5 | **-18.9%** |
| Validator blockstore growth (monolithic vs pruned) | 2.427 TB/day (72.8 TB/mo) | **0.593 TB/day (17.8 TB/mo)** | **-75.6%** |
| RPC `getBlock` egress per reader (Base64 / JSON-hex vs pruned) | 299.6 / 416.2 Mbps | **73.2 Mbps** | **-75.6% / -82.4%** |
| 2-signer ML-DSA-44 shred-starvation spam block fill | 100.0% shreds @ 13.1% CU | **46.35% shreds @ 100% CU** (`4 CU/B`) | Eliminates starvation |
| Sustained shred-starvation attack cost | 0.0414 SOL/slot (12.42 SOL/min) | **31.9397 SOL/slot (9,556.59 SOL/min)** | **771x harder** |
| Honest 1-sig ML-DSA-44 / FN-DSA-512 fee (normal load) | 5,000 lamports (flat) | 188,450 / 80,000 lamports (`50 lam/B`, `U_target=50%`, `k=20`, `21x` cap) | 35.4% below static parity |

## Quick Start & Reproduction

### 1. Compiled Rust SigVerify Benchmark (FN-DSA-512 vs ML-DSA-44 vs Ed25519)

```bash
cd falcon512-scheme02/rust-sigverify-bench
cargo run --release
```

### 2. Witness-Separated Shredder & Convex Fee Curve Simulation

```bash
# Requires Python 3.10+ (and matplotlib for chart regeneration)
cd witness-shredder-stress
python3 fee_curve_model.py
# To re-run shred_stress_sim.py against your own 1,000-tx replay JSON:
# SOLANA_PQ_REPLAY_JSON=/path/to/replay.json python3 shred_stress_sim.py
python3 generate_chart.py
```

### 3. FN-DSA-512 Shred Model & Chart Regeneration

```bash
cd falcon512-scheme02
python3 shred_model.py
python3 make_chart.py
```

## Related Specifications & Repositories

- **SIMD-0781 (Witness Separation & Byte-Weighted Fees):** https://github.com/solana-foundation/solana-improvement-documents/pull/781
- **SIMD-0782 (Q-Day Cutover & Two-Stage Account Recovery):** https://github.com/solana-foundation/solana-improvement-documents/pull/782
- **Q-Day Cutover & Recovery Rust Simulator:** https://github.com/0xNyk/solana-qday-simulator

## License

MIT License. See [LICENSE](LICENSE).
