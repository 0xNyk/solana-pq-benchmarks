# Proposed SIMD-0759 Scheme 0x02: Native FN-DSA-512 (Falcon-512) Typed Signers on Solana

**Experiment Date:** 2026-12-20 (CET / UTC+1)
**Target Specification:** Solana SIMD-0759 (TxV2 Typed Transaction Signers) + SIMD-0742 (8 KB) / Solana 3.0 (12 KB) + SIMD-0781 (Witness Separation & Byte-Weighted Fee)
**Dataset:** 1,000 real, distinct, confirmed Solana mainnet transactions (200 each from Jupiter v6, Kamino Lending, Drift v2, Raydium AMM/CLMM, Squads v4; slots 482,543,699 to 483,604,170; 200ms slots)
**Benchmark Hardware:** Intel(R) Xeon(R) Processor, 8 logical cores (x86_64), `rustc 1.85.1`, `--release` (LTO thin, opt-level 3)

---

## 1. Executive Summary

Under SIMD-0759 on Edgenet `5.0.0-alpha.2`, each **ML-DSA-44 (Scheme `0x01`)** typed signer consumes **3,734 bytes** on the wire. Because TxV2 drops Address Lookup Tables (ALTs), two ML-DSA-44 signers alone consume **7,468 bytes**, creating a hard multi-signer cliff at SIMD-0742's 8,192 B cap (breaking **26.0%** of Raydium and **25.5%** of Jupiter v6 transactions today) and breaking **69.8%** of mainnet DeFi transactions even at Solana 3.0's 12,288 B cap when two additional signers (gasless relayers, ephemeral keypairs, or atomic multi-party DeFi) are present.

We evaluate adding **Scheme `0x02` (Native FN-DSA-512 / Falcon-512 padded constant-size format)** to SIMD-0759 using the exact same typed-signer framing rules (**1,565 bytes** per signer, **58.09% smaller** than ML-DSA-44). Across 1,000 replayed mainnet DeFi transactions, real compiled Rust `--release` SigVerify benchmarks, and Agave 32:32 chained Merkle shred modeling:

1. **Eliminates the 8 KB and 12 KB Multi-Signer Cliff (0.0% breakage):**
   - **Actual multi-signer mainnet DeFi (Scenario B, 8 KB cap):** Breakage drops from **10.40% (104/1,000)** under ML-DSA-44 to **0.00% (0/1,000)** under FN-DSA-512 (max wire size **6,286 B**, leaving **1,906 B** of headroom on the largest 3-signer Jupiter v6 swap).
   - **+1 PQ signer stress test (Scenario C1, 8 KB cap):** Breakage drops from **82.20% (822/1,000)** under ML-DSA-44 (100.0% Drift, 99.5% Kamino, 97.0% Jupiter) to **0.00% (0/1,000)** under FN-DSA-512 (max **7,883 B**).
   - **+2 PQ signers stress test (Scenario C2, 12 KB cap):** Breakage drops from **69.80% (698/1,000)** under ML-DSA-44 to **0.00% (0/1,000)** under FN-DSA-512 (max **9,480 B**, leaving **2,808 B** headroom).
   - **4 KB Firedancer / TxV1 MTU (Scenario A, 1 PQ signer):** Breakage drops from **91.40% (914/1,000)** under ML-DSA-44 to **6.30% (63/1,000)** under FN-DSA-512.
2. **Validator Verification Is 5.24x Faster Than ML-DSA-44 and 2.23x Faster Than Ed25519:**
   - Single-thread wire-decode + verify p50 on 1,260 B TxV2 messages: **18.7 us** for FN-DSA-512 (`tide-fn-dsa 0.5.0`) vs **98.0 us** for ML-DSA-44 (`fips204 0.4.6`) vs **41.7 us** for Ed25519 (`ed25519-dalek 2.2.0`).
   - 8-core parallel batch SigVerify throughput: **353,920.2 verify/sec** for FN-DSA-512 (**4.86x** ML-DSA-44's **72,881.3/sec**, and **2.00x** Ed25519's **176,757.7/sec**).
   - Validator-side FN-DSA-512 verification uses **100% integer NTT arithmetic (mod q = 12,289, zero floating point)**, guaranteeing bit-exact consensus determinism across all validator CPUs.
3. **Cuts Shreds, Turbine Bandwidth, Blockstore Growth, and RPC Egress by 43.92%:**
   - At **5,000 TPS** (1,000 tx per 200ms slot, mean Scenario B mainnet DeFi wire size), data shreds/slot drop from **5,836** (ML-DSA-44) to **3,273** (FN-DSA-512), 1x Turbine stream bandwidth drops from **573.3 Mbps** to **321.5 Mbps**, and raw blockstore growth drops from **2.43 TB/day** to **1.36 TB/day** (or **0.61 TB/day** when paired with SIMD-0781 witness pruning).
   - Cuts the flat-fee byte-per-lamport subsidy by **2.39x** (**58.34x -> 24.45x** vs 64 B raw Ed25519) and cuts SIMD-0781 byte-weighted user fees by **58.1%** (**295,000 -> 125,000 lamports** for 1 signer; **585,000 -> 245,000 lamports** for 2 signers).

---

## 2. Exact SIMD-0759 Typed-Signer Wire Layout

All byte counts follow the exact Edgenet `5.0.0-alpha.2` TxV2 serializer verified to 0 bytes of error against live finalized Edgenet transactions:
- Fixed TxV2 header: `42 B` (`1 B` version `0x82` + `3 B` header + `4 B` `configMask` + `32 B` blockhash + `1 B` `numIx` + `1 B` `numStaticAccounts`)
- Static account keys: `32 B * numStaticAccounts` (hard cap 64)
- Typed signatures appended message-first with no outer length prefix:

| Scheme | Tag | Wire Layout | Raw Crypto (pk + sig) | Framing | Total Typed Signer | vs ML-DSA-44 |
| :--- | :---: | :--- | ---: | ---: | ---: | ---: |
| **Ed25519** | `0x00` | `[0x00 || 64B sig]` (pk in static accounts) | 64 B | 1 B | **65 B** | -98.26% |
| **ML-DSA-44 (FIPS 204)** | `0x01` | `[0x01 || 1B bump || 1,312B pk || 2,420B sig]` | 3,732 B | 2 B | **3,734 B** | baseline |
| **FN-DSA-512 (Proposed)** | `0x02` | `[0x02 || 1B bump || 897B pk || 666B padded sig]` | 1,563 B | 2 B | **1,565 B** | **-58.09% (-2,169 B)** |

**Why constant-size padded 666 B signatures instead of variable compressed (~617-655 B):**
Variable-length Golomb-Rice compressed Falcon-512 signatures typically range from ~617 B to 655 B (max 666 B). Adopting the NIST FN-DSA-512 / Falcon-512 **padded constant-size 666 B format** costs at most ~15-45 bytes on average while providing two critical protocol guarantees:
1. **Deterministic wire sizing:** Transaction builders, fee estimators, and SIMD-0781 witness-fee calculators know exact wire size prior to signing, preventing late-stage MTU overflow after signature generation.
2. **Side-channel hygiene:** Eliminates signature-length leakage of the Gaussian sampler's vector norm across repeated signatures from the same key.

---

## 3. 1,000-Tx Mainnet DeFi Replay Results

Replayed all 1,000 confirmed mainnet transactions from `mainnet_defi_1000tx_replay.json` (base TxV2 message verified to 0 B error across all 1,000 txs: `wire_b - wire_a == (num_signers - 1) * (3734 - 65)`). For synthetic stress tests (+1 and +2 signers, and fixed k-signer sweeps), each added signer includes both its `32 B` static account key and its typed signature.

### 3.1 Overall Replay Summary (All 1,000 Transactions)

| Scenario | Scheme | p50 (B) | p95 (B) | Max (B) | Breaks 4 KB | Breaks 8 KB | 8 KB Headroom (p50) | Breaks 12 KB | 12 KB Headroom (p50) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **A: 1 PQ signer (ALTs stripped)** | Ed25519 | 1,325 | 2,639 | 3,201 | 0.00% (0) | 0.00% (0) | +6,867 B | 0.00% (0) | +10,963 B |
| **A: 1 PQ signer (ALTs stripped)** | ML-DSA-44 | 4,994 | 6,308 | 6,870 | 91.40% (914) | 0.00% (0) | +3,198 B | 0.00% (0) | +7,294 B |
| **A: 1 PQ signer (ALTs stripped)** | **FN-DSA-512** | **2,825** | **4,139** | **4,701** | **6.30% (63)** | **0.00% (0)** | **+5,367 B** | **0.00% (0)** | **+9,463 B** |
| **B: All actual signers PQ** | ML-DSA-44 | 5,131 | 9,055 | 12,793 | 91.70% (917) | 10.40% (104) | +3,061 B | 0.10% (1) | +7,157 B |
| **B: All actual signers PQ** | **FN-DSA-512** | **2,962** | **4,717** | **6,286** | **16.20% (162)** | **0.00% (0)** | **+5,230 B** | **0.00% (0)** | **+9,326 B** |
| **C1: +1 PQ signer (relayer/ephemeral)** | ML-DSA-44 | 8,897 | 12,821 | 16,559 | 100.00% (1,000) | 82.20% (822) | -705 B | 9.60% (96) | +3,391 B |
| **C1: +1 PQ signer (relayer/ephemeral)** | **FN-DSA-512** | **4,559** | **6,314** | **7,883** | **71.50% (715)** | **0.00% (0)** | **+3,633 B** | **0.00% (0)** | **+7,729 B** |
| **C2: +2 PQ signers (atomic multi-party)** | ML-DSA-44 | 12,663 | 16,587 | 20,325 | 100.00% (1,000) | 100.00% (1,000) | -4,471 B | 69.80% (698) | -375 B |
| **C2: +2 PQ signers (atomic multi-party)** | **FN-DSA-512** | **6,156** | **7,911** | **9,480** | **100.00% (1,000)** | **2.50% (25)** | **+2,036 B** | **0.00% (0)** | **+6,132 B** |
| **Fixed 2 PQ signers (all 1,000 txs)** | ML-DSA-44 | 8,751 | 10,074 | 10,636 | 100.00% (1,000) | 79.00% (790) | -559 B | 0.00% (0) | +3,537 B |
| **Fixed 2 PQ signers (all 1,000 txs)** | **FN-DSA-512** | **4,413** | **5,736** | **6,298** | **67.80% (678)** | **0.00% (0)** | **+3,779 B** | **0.00% (0)** | **+7,875 B** |
| **Fixed 3 PQ signers (all 1,000 txs)** | ML-DSA-44 | 12,517 | 13,840 | 14,402 | 100.00% (1,000) | 100.00% (1,000) | -4,325 B | 65.70% (657) | -229 B |
| **Fixed 3 PQ signers (all 1,000 txs)** | **FN-DSA-512** | **6,010** | **7,333** | **7,895** | **100.00% (1,000)** | **0.00% (0)** | **+2,182 B** | **0.00% (0)** | **+6,278 B** |
| **Fixed 4 PQ signers (all 1,000 txs)** | ML-DSA-44 | 16,283 | 17,606 | 18,168 | 100.00% (1,000) | 100.00% (1,000) | -8,091 B | 100.00% (1,000) | -3,995 B |
| **Fixed 4 PQ signers (all 1,000 txs)** | **FN-DSA-512** | **7,607** | **8,930** | **9,492** | **100.00% (1,000)** | **27.10% (271)** | **+585 B** | **0.00% (0)** | **+4,681 B** |

### 3.2 Per-Protocol Breakage Breakdown (200 Txs Each)

| Protocol | Scen B @ 8 KB (ML-DSA / FN-DSA) | +1 Signer @ 8 KB (ML-DSA / FN-DSA) | +2 Signers @ 12 KB (ML-DSA / FN-DSA) |
| :--- | :---: | :---: | :---: |
| **Jupiter v6** | 25.5% / **0.0%** | 97.0% / **0.0%** | 75.5% / **0.0%** |
| **Kamino Lending** | 0.0% / **0.0%** | 99.5% / **0.0%** | 99.5% / **0.0%** |
| **Drift v2** | 0.0% / **0.0%** | 100.0% / **0.0%** | 100.0% / **0.0%** |
| **Raydium AMM/CLMM** | 26.0% / **0.0%** | 84.0% / **0.0%** | 65.5% / **0.0%** |
| **Squads v4** | 0.5% / **0.0%** | 30.5% / **0.0%** | 8.5% / **0.0%** |

---

## 4. Real Compiled Rust `--release` SigVerify Benchmark

Compiled and executed on this box (`Intel(R) Xeon(R) Processor`, 8 logical cores, `rustc 1.85.1`, `--release` with `opt-level = 3`, `lto = "thin"`, `codegen-units = 1`). Every verification call decodes the raw public key bytes from wire format and verifies over a **1,260-byte message** (matching the real mainnet DeFi median TxV2 base message payload), mirroring Agave's stateless TPU SigVerify stage.

- **Crates:** `ed25519-dalek 2.2.0`, `fips204 0.4.6` (FIPS 204 ML-DSA-44), `tide-fn-dsa 0.5.0` (pure-Rust NIST FN-DSA-512 / Falcon-512 padded), `rayon 1.10`.
- **Iterations:** Keygen (60-200 timed), Sign (300-500 timed), Single-Thread Verify (2,000 timed after warmup), Parallel Batch Verify (4,096-8,192 items x 5 rounds across 8 threads, median taken).

| Scheme | Keygen p50 (us) | Sign p50 (us) | 1T Verify p50 (us) | 1T Verify p95 (us) | 1T Verify p99 (us) | 1T Verify (ops/s) | 8-Core Verify (ops/s) | 200ms Slot @ 20% CPU | 200ms Slot @ 50% CPU |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Ed25519 (`0x00`)** | 14.8 | 20.1 | 41.7 | 43.8 | 46.9 | 23,541.9 | 176,757.7 | 7,070 | 17,676 |
| **ML-DSA-44 (`0x01`)** | 163.3 | 252.0 | 98.0 | 103.3 | 109.1 | 9,620.4 | 72,881.3 | 2,915 | 7,288 |
| **FN-DSA-512 (`0x02`)** | 3,054.6 | 212.7 | **18.7** | **20.3** | **22.9** | **52,379.2** | **353,920.2** | **14,157** | **35,392** |

**Critical Validator Engineering Property (Zero Floating-Point Consensus Risk):**
A common objection to Falcon / FN-DSA is floating-point complexity during Gaussian sampling. That complexity exists **exclusively on the client signing and keygen side** (where modern wallets can use IEEE-754 hardware FP, fixed-point / integer emulation such as `tide-fn-dsa`'s deterministic integer path, or hardware enclaves). **Validator-side FN-DSA-512 verification is 100% integer NTT arithmetic modulo q = 12,289 with zero floating-point instructions.** Validators never execute floating-point math during SigVerify or consensus replay, eliminating cross-architecture rounding divergence.

---

## 5. Shred-Packing, Turbine Bandwidth, RPC Egress & Fee Subsidy Model

Consistent with our SIMD-0781 Agave v5.0 constants: **200ms slots** (5 slots/sec, 432,000 slots/day), **963 B** data payload per data shred in 32:32 chained Merkle shreds (`DEFAULT_MAX_DATA_SHREDS_PER_SLOT = 32,768` = 31.56 MB/slot), **32:32 FEC** (2x total shreds), **1,228 B** UDP shred packet size, and real empirical Scenario B mean wire sizes across our 1,000 mainnet DeFi transactions (**1,444.1 B** Ed25519, **5,619.4 B** ML-DSA-44, **3,151.1 B** FN-DSA-512; exact mean signers = **1.138**).

### 5.1 Per-Slot Shreds, Turbine Bandwidth, Blockstore & RPC Egress

| TPS (tx / 200ms slot) | Scheme | Data Shreds / Slot | Total Shreds (32:32 FEC) | % of 32,768 Cap | Turbine 1x Stream (Mbps) | Raw Blockstore (TB/day) | w/ SIMD-0781 Pruned (TB/day) | RPC `getBlock` b64 (Mbps/reader) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **1,000 TPS (200)** | Ed25519 | 300 | 600 | 0.92% | 29.5 | 0.12 | 0.12 | 15.4 |
| **1,000 TPS (200)** | ML-DSA-44 | 1,168 | 2,336 | 3.56% | 114.7 | 0.49 | 0.12 | 59.9 |
| **1,000 TPS (200)** | **FN-DSA-512** | **655** | **1,310** | **2.00%** | **64.3** | **0.27** | **0.12** | **33.6** |
| **3,000 TPS (600)** | Ed25519 | 900 | 1,800 | 2.75% | 88.4 | 0.37 | 0.36 | 46.2 |
| **3,000 TPS (600)** | ML-DSA-44 | 3,502 | 7,004 | 10.69% | 344.0 | 1.46 | 0.36 | 179.8 |
| **3,000 TPS (600)** | **FN-DSA-512** | **1,964** | **3,928** | **5.99%** | **192.9** | **0.82** | **0.36** | **100.8** |
| **5,000 TPS (1,000)** | Ed25519 | 1,500 | 3,000 | 4.58% | 147.4 | 0.62 | 0.61 | 77.0 |
| **5,000 TPS (1,000)** | ML-DSA-44 | 5,836 | 11,672 | 17.81% | 573.3 | 2.43 | 0.61 | 299.7 |
| **5,000 TPS (1,000)** | **FN-DSA-512** | **3,273** | **6,546** | **9.99%** | **321.5** | **1.36** | **0.61** | **168.1** |

Switching from ML-DSA-44 to FN-DSA-512 reduces data shreds, total FEC shreds, Turbine 1x bandwidth, raw blockstore growth, and RPC Base64 egress by **43.92%** at every TPS tier. Pairing FN-DSA-512 with SIMD-0781 witness pruning reduces 5,000 TPS blockstore growth from **2.43 TB/day** to **0.61 TB/day (-74.9%)** while keeping live Turbine propagation 43.92% lighter than ML-DSA-44.

### 5.2 Fee Subsidy & Shred-Starvation Resistance

| Scheme | Typed Signer | Flat Subsidy vs Ed25519 (64B raw / 65B typed) | SIMD-0781 Fee (1 sig / 2 sig) | Min 2-Sig Shred Saturation (CU % of 60M) | 2-Sig Flood Cost (Flat -> SIMD-0781) |
| :--- | ---: | :---: | :---: | ---: | :---: |
| **Ed25519 (`0x00`)** | 65 B | 1.02x / 1.00x | 5,000 L / 10,000 L | 349.21% (blocked) | 34,963.7 -> 34,963.7 SOL/TB |
| **ML-DSA-44 (`0x01`)** | 3,734 B | 58.34x / 57.45x | 295,000 L / 585,000 L | 13.10% (vulnerable) | 1,312.0 -> 76,712.3 SOL/TB |
| **FN-DSA-512 (`0x02`)** | **1,565 B** | **24.45x / 24.08x** | **125,000 L / 245,000 L** | **30.39% (2.32x harder)** | **3,042.3 -> 74,557.3 SOL/TB** |

Under SIMD-0781's byte-weighted witness fee (`ceil(excess_bytes / 64) * 5,000` lamports), FN-DSA-512 gives wallets an immediate **58.1% transaction fee discount** relative to ML-DSA-44 (**0.000125 SOL** vs **0.000295 SOL** for 1 signer; **0.000245 SOL** vs **0.000585 SOL** for 2 signers), creating a natural economic incentive for DeFi wallets to migrate to the smaller, faster scheme.

---

## 6. Proposed SIMD-0759 Scheme `0x02` Spec Summary

1. **Scheme Tag & Wire Format:**
   - Reserve typed-signer scheme tag `0x02` for **FN-DSA-512** (NIST FIPS 206 draft / Falcon-512, degree `N = 512`, modulus `q = 12,289`, padded constant-size encoding).
   - Exact typed-signer payload: `[0x02 (1B) || bump (1B) || public_key (897B) || signature (666B)]` = **1,565 bytes**.
   - Verifiers MUST reject non-canonical public key header bytes (first byte != `0x09`) and non-canonical padded signature header bytes (first byte != `0x39`) or non-zero padding tail bytes.
2. **Off-Curve PDA Address Derivation:**
   - Identical to Scheme `0x01`, domain-separated by scheme tag `0x02` so an FN-DSA-512 key can never collide with an ML-DSA-44 or Ed25519 address:
     `address = create_program_address(&[b"solana-pq-signer-v1", &[0x02], &sha256(public_key), &[bump]], SYSTEM_PROGRAM_ID)`.
   - Verifiers validate the single supplied `bump` in O(1) without searching.
3. **Validator Consensus Safety:**
   - Verification executes strictly in **integer arithmetic mod q = 12,289** (SHAKE-256 hash-to-point + integer NTT polynomial multiplication + L2 norm check). Zero floating-point operations are permitted in validator code.
   - Stateless SigVerify stage runs in parallel across worker threads with **4.86x higher throughput** than ML-DSA-44.
4. **Tradeoffs vs ML-DSA-44 (`0x01`):**
   - **Pros of FN-DSA-512 (`0x02`):** 58.09% smaller typed signers (1,565 B vs 3,734 B), 0.0% multi-signer breakage at 8 KB and 12 KB, 5.24x faster single-thread verify (18.7 us vs 98.0 us), 4.86x higher 8-core verify throughput, 43.92% fewer shreds and Turbine bandwidth, 58.1% lower SIMD-0781 witness fees.
   - **Cons / Caveats:** Slower one-time keygen (3.05 ms vs 0.16 ms), trickier constant-time client-side signing implementation (requires careful Gaussian sampling or integer/fixed-point signing library on constrained hardware wallets), and NIST FIPS 206 final standardization is still completing (whereas FIPS 204 ML-DSA-44 is already final). **Recommendation:** Ship Scheme `0x01` (ML-DSA-44) as the conservative FIPS-204 baseline and add Scheme `0x02` (FN-DSA-512) behind a feature gate once FIPS 206 finalizes, giving multi-signer DeFi and high-TPS wallets a 2.39x smaller, 5.24x faster native PQ signer.

---

## 7. Reproducibility & Artifacts

All code, raw outputs, and visuals live in `falcon512-scheme02/`:
- `replay_falcon.py` -> `replay_results.json`, `replay_summary.csv`
- `rust-sigverify-bench/` (`Cargo.toml`, `src/main.rs`) -> `sigverify_bench.json`
- `shred_model.py` -> `shred_model.json`
- `make_chart.py` -> `falcon512_scheme02_benchmark.png`
- `report.md` (this report)
