use std::fs;
use std::hint::black_box;
use std::time::Instant;

use ed25519_dalek::{Signature as EdSig, Signer as EdSigner, SigningKey as EdSk, Verifier as EdVerifier, VerifyingKey as EdVk};
use fips204::ml_dsa_44;
use fips204::traits::{SerDes as MldsaSerDes, Signer as MldsaSigner, Verifier as MldsaVerifier};
use rand::rngs::OsRng;
use rand::RngCore;
use rayon::prelude::*;
use serde::Serialize;
use tide_fn_dsa::{
    CryptoRng as FnCryptoRng, KeyPairGenerator, KeyPairGeneratorStandard, RngCore as FnRngCore,
    RngError as FnRngError, SigningKey as FnSigningKey, SigningKeyStandard,
    VerifyingKey as FnVerifyingKey, VerifyingKeyStandard, DOMAIN_NONE, FN_DSA_LOGN_512,
    HASH_ID_RAW, SIGNATURE_SIZE_512, SIGN_KEY_SIZE_512, VRFY_KEY_SIZE_512,
};

struct XoshiroRng(u64);
impl FnCryptoRng for XoshiroRng {}
impl FnRngCore for XoshiroRng {
    fn next_u32(&mut self) -> u32 {
        self.next_u64() as u32
    }
    fn next_u64(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9e3779b97f4a7c15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
        z ^ (z >> 31)
    }
    fn fill_bytes(&mut self, dest: &mut [u8]) {
        for chunk in dest.chunks_mut(8) {
            let b = self.next_u64().to_le_bytes();
            chunk.copy_from_slice(&b[..chunk.len()]);
        }
    }
    fn try_fill_bytes(&mut self, dest: &mut [u8]) -> Result<(), FnRngError> {
        self.fill_bytes(dest);
        Ok(())
    }
}

#[derive(Serialize)]
struct LatencyStats {
    iterations: usize,
    p50_us: f64,
    mean_us: f64,
    p95_us: f64,
    p99_us: f64,
    min_us: f64,
    max_us: f64,
    ops_per_sec: f64,
}

#[derive(Serialize)]
struct BatchStats {
    threads: usize,
    batch_size: usize,
    rounds: usize,
    median_ms: f64,
    ops_per_sec: f64,
    per_200ms_slot_100pct: f64,
    per_200ms_slot_50pct: f64,
    per_200ms_slot_20pct: f64,
}

#[derive(Serialize)]
struct SchemeBench {
    scheme: String,
    scheme_tag: String,
    crate_used: String,
    pk_bytes: usize,
    sig_bytes: usize,
    typed_signer_wire_bytes: usize,
    verify_arithmetic: String,
    keygen: LatencyStats,
    sign: LatencyStats,
    verify_single_thread: LatencyStats,
    verify_parallel_batch: BatchStats,
}

#[derive(Serialize)]
struct BenchReport {
    cpu_model: String,
    logical_cores: usize,
    rustc_version: String,
    message_bytes: usize,
    slot_duration_ms: u64,
    schemes: Vec<SchemeBench>,
}

fn summarize_us(mut samples: Vec<f64>) -> LatencyStats {
    samples.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let n = samples.len();
    let sum: f64 = samples.iter().sum();
    let mean = sum / (n as f64);
    let pct = |p: f64| -> f64 {
        let idx = ((p / 100.0) * ((n - 1) as f64)).round() as usize;
        samples[idx.min(n - 1)]
    };
    let p50 = pct(50.0);
    LatencyStats {
        iterations: n,
        p50_us: (p50 * 100.0).round() / 100.0,
        mean_us: (mean * 100.0).round() / 100.0,
        p95_us: (pct(95.0) * 100.0).round() / 100.0,
        p99_us: (pct(99.0) * 100.0).round() / 100.0,
        min_us: (samples[0] * 100.0).round() / 100.0,
        max_us: (samples[n - 1] * 100.0).round() / 100.0,
        ops_per_sec: ((1_000_000.0 / mean) * 10.0).round() / 10.0,
    }
}

fn detect_cpu_model() -> String {
    if let Ok(txt) = fs::read_to_string("/proc/cpuinfo") {
        for line in txt.lines() {
            if let Some(rest) = line.strip_prefix("model name") {
                if let Some((_, val)) = rest.split_once(':') {
                    return val.trim().to_string();
                }
            }
        }
    }
    std::env::consts::ARCH.to_string()
}

fn bench_ed25519(msg: &[u8], threads: usize) -> SchemeBench {
    let mut csprng = OsRng;

    // Keygen
    for _ in 0..10 {
        let sk = EdSk::generate(&mut csprng);
        black_box(sk.verifying_key());
    }
    let mut kg_us = Vec::with_capacity(200);
    for _ in 0..200 {
        let t0 = Instant::now();
        let sk = EdSk::generate(&mut csprng);
        black_box(sk.verifying_key());
        kg_us.push(t0.elapsed().as_secs_f64() * 1e6);
    }

    let sk = EdSk::generate(&mut csprng);
    let vk = sk.verifying_key();
    let pk_bytes = vk.to_bytes();
    assert_eq!(pk_bytes.len(), 32);

    // Sign
    for _ in 0..50 {
        black_box(sk.sign(msg));
    }
    let mut sign_us = Vec::with_capacity(500);
    let mut sig_bytes = [0u8; 64];
    for _ in 0..500 {
        let t0 = Instant::now();
        let sig = sk.sign(msg);
        sig_bytes = sig.to_bytes();
        black_box(&sig_bytes);
        sign_us.push(t0.elapsed().as_secs_f64() * 1e6);
    }
    assert_eq!(sig_bytes.len(), 64);

    // Verify single-thread (includes raw wire decode of pk + sig, matching Agave SigVerify)
    for _ in 0..200 {
        let dvk = EdVk::from_bytes(&pk_bytes).unwrap();
        let dsig = EdSig::from_bytes(&sig_bytes);
        assert!(dvk.verify(msg, &dsig).is_ok());
    }
    let mut vrfy_us = Vec::with_capacity(2000);
    for _ in 0..2000 {
        let t0 = Instant::now();
        let dvk = EdVk::from_bytes(black_box(&pk_bytes)).unwrap();
        let dsig = EdSig::from_bytes(black_box(&sig_bytes));
        let ok = dvk.verify(black_box(msg), &dsig).is_ok();
        assert!(black_box(ok));
        vrfy_us.push(t0.elapsed().as_secs_f64() * 1e6);
    }

    // Parallel batch verify (8,192 distinct key/sig pairs)
    let batch_size = 8192usize;
    let items: Vec<([u8; 32], [u8; 64])> = (0..batch_size)
        .map(|_| {
            let s = EdSk::generate(&mut OsRng);
            let p = s.verifying_key().to_bytes();
            let sg = s.sign(msg).to_bytes();
            (p, sg)
        })
        .collect();

    // Warmup parallel
    let ok_cnt: usize = items
        .par_iter()
        .filter(|(p, sg)| {
            let dvk = EdVk::from_bytes(p).unwrap();
            let dsig = EdSig::from_bytes(sg);
            dvk.verify(msg, &dsig).is_ok()
        })
        .count();
    assert_eq!(ok_cnt, batch_size);

    let mut round_ms = Vec::new();
    for _ in 0..5 {
        let t0 = Instant::now();
        let ok: usize = items
            .par_iter()
            .filter(|(p, sg)| {
                let dvk = EdVk::from_bytes(black_box(p)).unwrap();
                let dsig = EdSig::from_bytes(black_box(sg));
                dvk.verify(black_box(msg), &dsig).is_ok()
            })
            .count();
        assert_eq!(ok, batch_size);
        round_ms.push(t0.elapsed().as_secs_f64() * 1e3);
    }
    round_ms.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let med_ms = round_ms[round_ms.len() / 2];
    let batch_ops = (batch_size as f64) / (med_ms / 1000.0);

    SchemeBench {
        scheme: "Ed25519".into(),
        scheme_tag: "0x00".into(),
        crate_used: "ed25519-dalek 2.2.0".into(),
        pk_bytes: 32,
        sig_bytes: 64,
        typed_signer_wire_bytes: 65,
        verify_arithmetic: "Curve25519 integer field arithmetic (non-PQ)".into(),
        keygen: summarize_us(kg_us),
        sign: summarize_us(sign_us),
        verify_single_thread: summarize_us(vrfy_us),
        verify_parallel_batch: BatchStats {
            threads,
            batch_size,
            rounds: 5,
            median_ms: (med_ms * 100.0).round() / 100.0,
            ops_per_sec: (batch_ops * 10.0).round() / 10.0,
            per_200ms_slot_100pct: ((batch_ops * 0.2) * 10.0).round() / 10.0,
            per_200ms_slot_50pct: ((batch_ops * 0.1) * 10.0).round() / 10.0,
            per_200ms_slot_20pct: ((batch_ops * 0.04) * 10.0).round() / 10.0,
        },
    }
}

fn bench_mldsa44(msg: &[u8], threads: usize) -> SchemeBench {
    // Keygen
    for _ in 0..10 {
        let (pk, sk) = ml_dsa_44::try_keygen().unwrap();
        black_box((pk, sk));
    }
    let mut kg_us = Vec::with_capacity(200);
    for _ in 0..200 {
        let t0 = Instant::now();
        let (pk, sk) = ml_dsa_44::try_keygen().unwrap();
        black_box((pk.into_bytes(), sk.into_bytes()));
        kg_us.push(t0.elapsed().as_secs_f64() * 1e6);
    }

    let (pk, sk) = ml_dsa_44::try_keygen().unwrap();
    let pk_bytes = pk.into_bytes();
    assert_eq!(pk_bytes.len(), 1312);

    // Sign
    for _ in 0..20 {
        black_box(sk.try_sign(msg, &[]).unwrap());
    }
    let mut sign_us = Vec::with_capacity(300);
    let mut sig_bytes = [0u8; 2420];
    for _ in 0..300 {
        let t0 = Instant::now();
        sig_bytes = sk.try_sign(msg, &[]).unwrap();
        black_box(&sig_bytes);
        sign_us.push(t0.elapsed().as_secs_f64() * 1e6);
    }
    assert_eq!(sig_bytes.len(), 2420);

    // Verify single-thread (includes raw wire decode of pk)
    for _ in 0..100 {
        let dpk = ml_dsa_44::PublicKey::try_from_bytes(pk_bytes).unwrap();
        assert!(dpk.verify(msg, &sig_bytes, &[]));
    }
    let mut vrfy_us = Vec::with_capacity(2000);
    for _ in 0..2000 {
        let t0 = Instant::now();
        let dpk = ml_dsa_44::PublicKey::try_from_bytes(black_box(pk_bytes)).unwrap();
        let ok = dpk.verify(black_box(msg), black_box(&sig_bytes), &[]);
        assert!(black_box(ok));
        vrfy_us.push(t0.elapsed().as_secs_f64() * 1e6);
    }

    // Parallel batch verify (4,096 items, 64 distinct keys repeated across batch to keep setup fast)
    let batch_size = 4096usize;
    let pool: Vec<([u8; 1312], [u8; 2420])> = (0..64)
        .map(|_| {
            let (p, s) = ml_dsa_44::try_keygen().unwrap();
            let sg = s.try_sign(msg, &[]).unwrap();
            (p.into_bytes(), sg)
        })
        .collect();
    let items: Vec<([u8; 1312], [u8; 2420])> = (0..batch_size).map(|i| pool[i % pool.len()]).collect();

    // Warmup
    let ok_cnt: usize = items
        .par_iter()
        .filter(|(p, sg)| ml_dsa_44::PublicKey::try_from_bytes(*p).unwrap().verify(msg, sg, &[]))
        .count();
    assert_eq!(ok_cnt, batch_size);

    let mut round_ms = Vec::new();
    for _ in 0..5 {
        let t0 = Instant::now();
        let ok: usize = items
            .par_iter()
            .filter(|(p, sg)| {
                let dpk = ml_dsa_44::PublicKey::try_from_bytes(black_box(*p)).unwrap();
                dpk.verify(black_box(msg), black_box(sg), &[])
            })
            .count();
        assert_eq!(ok, batch_size);
        round_ms.push(t0.elapsed().as_secs_f64() * 1e3);
    }
    round_ms.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let med_ms = round_ms[round_ms.len() / 2];
    let batch_ops = (batch_size as f64) / (med_ms / 1000.0);

    SchemeBench {
        scheme: "ML-DSA-44".into(),
        scheme_tag: "0x01".into(),
        crate_used: "fips204 0.4.6 (FIPS 204)".into(),
        pk_bytes: 1312,
        sig_bytes: 2420,
        typed_signer_wire_bytes: 3734,
        verify_arithmetic: "100% integer NTT arithmetic (mod q = 8380417)".into(),
        keygen: summarize_us(kg_us),
        sign: summarize_us(sign_us),
        verify_single_thread: summarize_us(vrfy_us),
        verify_parallel_batch: BatchStats {
            threads,
            batch_size,
            rounds: 5,
            median_ms: (med_ms * 100.0).round() / 100.0,
            ops_per_sec: (batch_ops * 10.0).round() / 10.0,
            per_200ms_slot_100pct: ((batch_ops * 0.2) * 10.0).round() / 10.0,
            per_200ms_slot_50pct: ((batch_ops * 0.1) * 10.0).round() / 10.0,
            per_200ms_slot_20pct: ((batch_ops * 0.04) * 10.0).round() / 10.0,
        },
    }
}

fn bench_fndsa512(msg: &[u8], threads: usize) -> SchemeBench {
    assert_eq!(VRFY_KEY_SIZE_512, 897);
    assert_eq!(SIGNATURE_SIZE_512, 666);

    let mut rng = XoshiroRng(0x501a_a4a0_0000_0002);
    let mut kg = KeyPairGeneratorStandard::default();
    let mut sk_bytes = [0u8; SIGN_KEY_SIZE_512];
    let mut pk_bytes = [0u8; VRFY_KEY_SIZE_512];

    // Keygen (5 warmup + 60 timed)
    for _ in 0..5 {
        kg.keygen(FN_DSA_LOGN_512, &mut rng, &mut sk_bytes, &mut pk_bytes).unwrap();
    }
    let mut kg_us = Vec::with_capacity(60);
    for _ in 0..60 {
        let t0 = Instant::now();
        kg.keygen(FN_DSA_LOGN_512, &mut rng, &mut sk_bytes, &mut pk_bytes).unwrap();
        black_box(&pk_bytes);
        kg_us.push(t0.elapsed().as_secs_f64() * 1e6);
    }

    // Sign (20 warmup + 300 timed)
    let mut sk = SigningKeyStandard::decode(&sk_bytes).expect("valid fn-dsa sk");
    let mut sig_bytes = [0u8; SIGNATURE_SIZE_512];
    for _ in 0..20 {
        sk.sign(&mut rng, &DOMAIN_NONE, &HASH_ID_RAW, msg, &mut sig_bytes).unwrap();
    }
    let mut sign_us = Vec::with_capacity(300);
    for _ in 0..300 {
        let t0 = Instant::now();
        sk.sign(&mut rng, &DOMAIN_NONE, &HASH_ID_RAW, msg, &mut sig_bytes).unwrap();
        black_box(&sig_bytes);
        sign_us.push(t0.elapsed().as_secs_f64() * 1e6);
    }

    // Verify single-thread (includes raw wire decode of 897 B pk + 666 B sig, 100% integer NTT)
    for _ in 0..200 {
        let vk = VerifyingKeyStandard::decode(&pk_bytes).expect("valid pk");
        assert!(vk.verify(&sig_bytes, &DOMAIN_NONE, &HASH_ID_RAW, msg));
    }
    let mut vrfy_us = Vec::with_capacity(2000);
    for _ in 0..2000 {
        let t0 = Instant::now();
        let vk = VerifyingKeyStandard::decode(black_box(&pk_bytes)).expect("valid pk");
        let ok = vk.verify(black_box(&sig_bytes), &DOMAIN_NONE, &HASH_ID_RAW, black_box(msg));
        assert!(black_box(ok));
        vrfy_us.push(t0.elapsed().as_secs_f64() * 1e6);
    }

    // Parallel batch verify (8,192 items from 64 distinct key/sig pairs)
    let batch_size = 8192usize;
    let pool: Vec<([u8; VRFY_KEY_SIZE_512], [u8; SIGNATURE_SIZE_512])> = (0..64)
        .map(|_| {
            let mut sbuf = [0u8; SIGN_KEY_SIZE_512];
            let mut pbuf = [0u8; VRFY_KEY_SIZE_512];
            let mut sgbuf = [0u8; SIGNATURE_SIZE_512];
            kg.keygen(FN_DSA_LOGN_512, &mut rng, &mut sbuf, &mut pbuf).unwrap();
            let mut s = SigningKeyStandard::decode(&sbuf).unwrap();
            s.sign(&mut rng, &DOMAIN_NONE, &HASH_ID_RAW, msg, &mut sgbuf).unwrap();
            (pbuf, sgbuf)
        })
        .collect();
    let items: Vec<([u8; VRFY_KEY_SIZE_512], [u8; SIGNATURE_SIZE_512])> =
        (0..batch_size).map(|i| pool[i % pool.len()]).collect();

    // Warmup
    let ok_cnt: usize = items
        .par_iter()
        .filter(|(p, sg)| {
            let vk = VerifyingKeyStandard::decode(p).unwrap();
            vk.verify(sg, &DOMAIN_NONE, &HASH_ID_RAW, msg)
        })
        .count();
    assert_eq!(ok_cnt, batch_size);

    let mut round_ms = Vec::new();
    for _ in 0..5 {
        let t0 = Instant::now();
        let ok: usize = items
            .par_iter()
            .filter(|(p, sg)| {
                let vk = VerifyingKeyStandard::decode(black_box(p)).unwrap();
                vk.verify(black_box(sg), &DOMAIN_NONE, &HASH_ID_RAW, black_box(msg))
            })
            .count();
        assert_eq!(ok, batch_size);
        round_ms.push(t0.elapsed().as_secs_f64() * 1e3);
    }
    round_ms.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let med_ms = round_ms[round_ms.len() / 2];
    let batch_ops = (batch_size as f64) / (med_ms / 1000.0);

    SchemeBench {
        scheme: "FN-DSA-512".into(),
        scheme_tag: "0x02".into(),
        crate_used: "tide-fn-dsa 0.5.0 (pure Rust FN-DSA-512 / Falcon-512 padded)".into(),
        pk_bytes: VRFY_KEY_SIZE_512,
        sig_bytes: SIGNATURE_SIZE_512,
        typed_signer_wire_bytes: 1 + 1 + VRFY_KEY_SIZE_512 + SIGNATURE_SIZE_512,
        verify_arithmetic: "100% integer NTT arithmetic (mod q = 12289, zero floating point)".into(),
        keygen: summarize_us(kg_us),
        sign: summarize_us(sign_us),
        verify_single_thread: summarize_us(vrfy_us),
        verify_parallel_batch: BatchStats {
            threads,
            batch_size,
            rounds: 5,
            median_ms: (med_ms * 100.0).round() / 100.0,
            ops_per_sec: (batch_ops * 10.0).round() / 10.0,
            per_200ms_slot_100pct: ((batch_ops * 0.2) * 10.0).round() / 10.0,
            per_200ms_slot_50pct: ((batch_ops * 0.1) * 10.0).round() / 10.0,
            per_200ms_slot_20pct: ((batch_ops * 0.04) * 10.0).round() / 10.0,
        },
    }
}

fn main() {
    let threads = rayon::current_num_threads();
    let cpu_model = detect_cpu_model();

    // 1,260-byte message matches median real mainnet DeFi TxV2 base message payload
    let mut msg = vec![0u8; 1260];
    OsRng.fill_bytes(&mut msg);

    println!("Running compiled --release SigVerify benchmark on {} ({} logical cores)...", cpu_model, threads);

    let ed = bench_ed25519(&msg, threads);
    let ml = bench_mldsa44(&msg, threads);
    let fn512 = bench_fndsa512(&msg, threads);

    let report = BenchReport {
        cpu_model,
        logical_cores: threads,
        rustc_version: "rustc 1.85.1".into(),
        message_bytes: msg.len(),
        slot_duration_ms: 200,
        schemes: vec![ed, ml, fn512],
    };

    for s in &report.schemes {
        println!(
            "{:10} ({} | pk={:4}B sig={:4}B wire={:4}B | keygen p50={:8.1}us | sign p50={:7.1}us | vrfy1T p50={:6.1}us p95={:6.1}us ({:8.1}/s) | vrfy{}T={:9.1}/s (200ms slot @50%={:7.0} @20%={:6.0})",
            s.scheme,
            s.scheme_tag,
            s.pk_bytes,
            s.sig_bytes,
            s.typed_signer_wire_bytes,
            s.keygen.p50_us,
            s.sign.p50_us,
            s.verify_single_thread.p50_us,
            s.verify_single_thread.p95_us,
            s.verify_single_thread.ops_per_sec,
            s.verify_parallel_batch.threads,
            s.verify_parallel_batch.ops_per_sec,
            s.verify_parallel_batch.per_200ms_slot_50pct,
            s.verify_parallel_batch.per_200ms_slot_20pct,
        );
    }

    let out_path = std::env::args().nth(1).unwrap_or_else(|| "../sigverify_bench.json".to_string());
    fs::write(&out_path, serde_json::to_string_pretty(&report).unwrap()).unwrap();
    println!("Saved {}", out_path);
}
