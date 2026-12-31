//! The tests that launch kernels run where there is a GPU, and say so where there is none, as on CI.

use super::*;
use gpu_core::{Dim3, Param};

/// `vector_add(a, b, out, n)` adds two arrays of `f32`, one thread for each element.
const ADD: &str = "
.version 8.0
.target sm_70
.address_size 64
.visible .entry vector_add(.param .u64 a, .param .u64 b, .param .u64 out, .param .u32 n)
{
    .reg .pred %p;
    .reg .u32 %r<5>;
    .reg .u64 %rd<8>;
    .reg .f32 %f<3>;
    mov.u32 %r0, %ctaid.x;
    mov.u32 %r1, %ntid.x;
    mov.u32 %r2, %tid.x;
    mad.lo.u32 %r3, %r0, %r1, %r2;
    ld.param.u32 %r4, [n];
    setp.ge.u32 %p, %r3, %r4;
    @%p ret;
    ld.param.u64 %rd0, [a];
    ld.param.u64 %rd1, [b];
    ld.param.u64 %rd2, [out];
    mul.wide.u32 %rd3, %r3, 4;
    add.u64 %rd4, %rd0, %rd3;
    add.u64 %rd5, %rd1, %rd3;
    add.u64 %rd6, %rd2, %rd3;
    ld.global.f32 %f0, [%rd4];
    ld.global.f32 %f1, [%rd5];
    add.f32 %f2, %f0, %f1;
    st.global.f32 [%rd6], %f2;
    ret;
}
";

/// The first GPU, unless this machine has no driver or no GPU.
fn first() -> Option<Gpu> {
    match Gpu::new(0) {
        Ok(gpu) => Some(gpu),
        // `CUDA_ERROR_NO_DEVICE`.
        Err(Error::NoDriver | Error::Driver { code: 100, .. }) => {
            eprintln!("no GPU here: nothing was launched");
            None
        }
        Err(error) => panic!("{error}"),
    }
}

fn numbers(count: usize, step: f32) -> Vec<f32> {
    (0..count).map(|i| i as f32 * step).collect()
}

fn add_arguments(a: &Buffer<f32>, b: &Buffer<f32>, out: &Buffer<f32>, count: usize) -> [Arg; 4] {
    [a.arg(), b.arg(), out.arg(), Arg::U32(count as u32)]
}

#[test]
fn a_gpu_that_is_not_there_is_an_error() {
    assert!(Gpu::new(10_000).is_err());
    assert!(matches!(Gpu::new(u32::MAX), Err(Error::TooLarge | Error::NoDriver | Error::OldDriver(_))));
}

#[test]
fn a_kernel_adds_two_arrays_and_leaves_what_is_past_them() {
    let Some(gpu) = first() else { return };
    assert!(!gpu.name().unwrap().is_empty());
    let module = gpu.load(ADD).unwrap();
    for count in [1, 3, 256, 300, 10_000] {
        let a = gpu.buffer_from(&numbers(count, 1.0)).unwrap();
        let b = gpu.buffer_from(&numbers(count, 0.5)).unwrap();
        let out = gpu.buffer_from(&vec![-1.0f32; count + 37]).unwrap();
        let launch = Launch::over(count as u32, 256).unwrap();
        // SAFETY: each buffer has `count` numbers or more.
        unsafe { module.launch("vector_add", &launch, &add_arguments(&a, &b, &out, count)).unwrap() };
        let mut got = vec![0.0; count + 37];
        out.read(&mut got).unwrap();
        let mut expected = numbers(count, 1.5);
        expected.resize(count + 37, -1.0);
        assert_eq!(got, expected, "{count}");
    }
}

#[test]
fn a_stream_copies_launches_and_times() {
    let Some(gpu) = first() else { return };
    let module = gpu.load(ADD).unwrap();
    let count = 100_000;
    let mut host = gpu.pinned::<f32>(count).unwrap();
    host.copy_from_slice(&numbers(count, 1.0));
    let mut back = gpu.pinned::<f32>(count).unwrap();
    let a = gpu.buffer::<f32>(count).unwrap();
    let out = gpu.buffer::<f32>(count).unwrap();
    let stream = gpu.stream().unwrap();
    let (before, after) = (gpu.event().unwrap(), gpu.event().unwrap());

    stream.record(&before).unwrap();
    stream
        .scope(|scope| {
            scope.write(&a, &host)?;
            let launch = Launch::over(count as u32, 256).unwrap();
            // SAFETY: the buffers have `count` numbers and live longer than the scope.
            unsafe { scope.launch(&module, "vector_add", &launch, &add_arguments(&a, &a, &out, count))? };
            scope.read(&out, &mut back)
        })
        .unwrap();
    stream.record(&after).unwrap();
    after.synchronize().unwrap();

    assert_eq!(&back[..], &numbers(count, 2.0)[..]);
    let milliseconds = after.since(&before).unwrap();
    assert!(milliseconds >= 0.0, "{milliseconds}");
}

#[test]
fn what_cannot_be_right_is_refused_before_the_driver_runs_it() {
    let Some(gpu) = first() else { return };
    let module = gpu.load(ADD).unwrap();
    let a = gpu.buffer::<f32>(4).unwrap();
    let launch = Launch::over(4, 4).unwrap();
    let launched = |kernel: &str, launch: &Launch, arguments: &[Arg]| {
        // SAFETY: nothing of this is launched.
        unsafe { module.launch(kernel, launch, arguments) }
    };
    let right = add_arguments(&a, &a, &a, 4);
    assert!(matches!(launched("absent", &launch, &right), Err(Error::NoKernel(_))));
    let short = launched("vector_add", &launch, &right[..3]);
    assert!(matches!(short, Err(Error::Arguments(ArgError::Count { declared: 4, given: 3 }))));
    let wrong = launched("vector_add", &launch, &[right[0], right[1], right[2], Arg::U64(4)]);
    assert!(matches!(wrong, Err(Error::Arguments(ArgError::Type { at: 3, declared: Param::Bits(32) }))));
    let large = Launch { block: Dim3::line(2048), ..launch };
    assert!(matches!(launched("vector_add", &large, &right), Err(Error::Launch(LaunchError::BlockTooLarge))));

    assert!(matches!(a.write(&[0.0; 5]), Err(Error::Lengths { buffer: 4, slice: 5 })));
    assert!(matches!(gpu.load(".version 8.0\nnonsense"), Err(Error::Module(_))));
    assert!(matches!(gpu.buffer::<f64>(usize::MAX), Err(Error::TooLarge)));
    assert!(gpu.buffer::<f32>(0).unwrap().is_empty());
    assert!(gpu.pinned::<f32>(0).unwrap().is_empty());
}

#[test]
fn f32_to_f16_bits_rounds_to_the_nearest_and_ties_to_even() {
    assert_eq!(f32_to_f16_bits(0.0), 0x0000);
    assert_eq!(f32_to_f16_bits(-0.0), 0x8000);
    assert_eq!(f32_to_f16_bits(1.0), 0x3C00);
    assert_eq!(f32_to_f16_bits(-2.0), 0xC000);
    assert_eq!(f32_to_f16_bits(0.5), 0x3800);
    assert_eq!(f32_to_f16_bits(f32::INFINITY), 0x7C00);
    assert_eq!(f32_to_f16_bits(f32::NEG_INFINITY), 0xFC00);
    assert_eq!(f32_to_f16_bits(f32::NAN) & 0x7C00, 0x7C00);
    assert_ne!(f32_to_f16_bits(f32::NAN) & 0x03FF, 0);
    // Halfway between two numbers, the even one; past it, the nearest.
    assert_eq!(f32_to_f16_bits(2049.0), 0x6800);
    assert_eq!(f32_to_f16_bits(2051.0), 0x6802);
    assert_eq!(f32_to_f16_bits(2049.0_f32.next_up()), 0x6801);
    // The carry goes into the exponent, and at the top to infinity.
    assert_eq!(f32_to_f16_bits(4095.0), 0x6C00);
    assert_eq!(f32_to_f16_bits(65520.0_f32.next_down()), 0x7BFF);
    assert_eq!(f32_to_f16_bits(65520.0), 0x7C00);
    assert_eq!(f32_to_f16_bits(-f32::MAX), 0xFC00);
    // Subnormal numbers: the smallest, half of it (a tie, to 0), and the step up to the normal ones.
    let least = 2.0_f32.powi(-24);
    assert_eq!(f32_to_f16_bits(least), 0x0001);
    assert_eq!(f32_to_f16_bits(least / 2.0), 0x0000);
    assert_eq!(f32_to_f16_bits((least / 2.0).next_up()), 0x0001);
    assert_eq!(f32_to_f16_bits(least * 1.5), 0x0002);
    assert_eq!(f32_to_f16_bits(least * 1023.5), 0x0400);
    assert_eq!(f32_to_f16_bits(-least / 4.0), 0x8000);
}

#[test]
fn a_product_takes_only_buffers_of_its_sizes() {
    use crate::cublas::gemm_sizes;
    assert!(matches!(gemm_sizes((2, 4, 3), (6, 12, 8)), Ok((2, 4, 3))));
    assert!(matches!(gemm_sizes((2, 4, 3), (5, 12, 8)), Err(Error::Lengths { buffer: 5, slice: 6 })));
    assert!(matches!(gemm_sizes((2, 4, 3), (6, 8, 8)), Err(Error::Lengths { buffer: 8, slice: 12 })));
    assert!(matches!(gemm_sizes((2, 4, 3), (6, 12, 12)), Err(Error::Lengths { buffer: 12, slice: 8 })));
    assert!(matches!(gemm_sizes((usize::MAX, 1, 2), (0, 2, 0)), Err(Error::TooLarge)));
    assert!(matches!(gemm_sizes((1 << 31, 0, 0), (0, 0, 0)), Err(Error::TooLarge)));
}

/// What a product may be off by: `rounding` for each number of `a` and `b`, and 2^-24 for each of the at most `k + 3`
/// steps that a term goes through in `f32`. The sums that this is compared with are `f64`.
fn assert_product(
    what: &str,
    (m, n, k): (usize, usize, usize),
    (alpha, beta): (f32, f32),
    (a, b, c): (&[f32], &[f32], &[f32]),
    got: &[f32],
    rounding: f64,
) {
    let steps = (1.0 + 2.0_f64.powi(-24)).powi(k as i32 + 3);
    let (alpha, beta, mut worst) = (f64::from(alpha), f64::from(beta), 0.0_f64);
    for i in 0..m {
        for j in 0..n {
            let terms = (0..k).map(|l| f64::from(a[i * k + l]) * f64::from(b[l * n + j]));
            let (sum, size) = terms.fold((0.0, 0.0), |(sum, size), term| (sum + term, size + term.abs()));
            let old = beta * f64::from(c[i * n + j]);
            let bound = alpha.abs() * size * ((1.0 + rounding).powi(2) * steps - 1.0) + old.abs() * (steps - 1.0);
            let off = (f64::from(got[i * n + j]) - (alpha * sum + old)).abs();
            assert!(off <= bound, "{what} {m}x{k}x{n} at {i}, {j}: off by {off:e}, and {bound:e} is allowed");
            worst = worst.max(off / (alpha.abs() * size + old.abs()));
        }
    }
    eprintln!("{what} {m}x{k}x{n}: off by at most {worst:.1e} of the sum of the terms' sizes");
}

#[test]
fn cublas_multiplies_and_adds_as_the_host_does() {
    let Some(gpu) = first() else { return };
    let blas = match gpu.blas() {
        Ok(b) => b,
        Err(Error::NoCublas) => {
            eprintln!("no cuBLAS library here: skipping cuBLAS GPU test");
            return;
        }
        Err(e) => panic!("{e}"),
    };

    // Thirds, which neither TF32 nor binary16 holds, and no two sizes alike but in the last.
    for (m, n, k) in [(17, 19, 23), (64, 31, 47), (256, 256, 256)] {
        let thirds = |count: usize, step: usize, of: usize| -> Vec<f32> {
            (0..count).map(|i| ((i * step % of) as f32 - 4.0) / 3.0).collect()
        };
        let (a, b, c) = (thirds(m * k, 7, 13), thirds(k * n, 5, 11), thirds(m * n, 3, 17));
        let (on_a, on_b) = (gpu.buffer_from(&a).unwrap(), gpu.buffer_from(&b).unwrap());
        let halves = |all: &[f32]| -> Vec<u16> { all.iter().copied().map(f32_to_f16_bits).collect() };
        let (half_a, half_b) = (gpu.buffer_from(&halves(&a)).unwrap(), gpu.buffer_from(&halves(&b)).unwrap());

        // Both formats keep 10 bits of the fraction, so rounding to the nearest is off by at most 2^-11.
        let half = 2.0_f64.powi(-11);
        for (what, rounding) in [("sgemm", 0.0), ("gemm_tf32", half), ("gemm_f16_f32", half)] {
            let mut on_c = gpu.buffer_from(&c).unwrap();
            match what {
                "sgemm" => blas.sgemm(m, n, k, 1.5, &on_a, &on_b, -0.5, &mut on_c),
                "gemm_tf32" => blas.gemm_tf32(m, n, k, 1.5, &on_a, &on_b, -0.5, &mut on_c),
                _ => blas.gemm_f16_f32(m, n, k, 1.5, &half_a, &half_b, -0.5, &mut on_c),
            }
            .unwrap();
            let mut got = vec![0.0_f32; m * n];
            on_c.read(&mut got).unwrap();
            assert_product(what, (m, n, k), (1.5, -0.5), (&a, &b, &c), &got, rounding);
        }
    }

    // sdot and saxpy on 1000 elements.
    let len = 1000;
    let x: Vec<f32> = (0..len).map(|i| (i % 13) as f32 * 0.25 - 1.5).collect();
    let y: Vec<f32> = (0..len).map(|i| (i % 7) as f32 * 0.5 - 1.0).collect();
    let x_d = gpu.buffer_from(&x).unwrap();
    let mut y_d = gpu.buffer_from(&y).unwrap();
    let dot_gpu = blas.sdot(&x_d, &y_d).unwrap();
    let dot_cpu: f32 = x.iter().zip(y.iter()).map(|(&a, &b)| a * b).sum();
    assert!((dot_gpu - dot_cpu).abs() < 1e-3, "sdot mismatch: {dot_gpu} vs {dot_cpu}");

    blas.saxpy(2.25, &x_d, &mut y_d).unwrap();
    let mut y_out = vec![0.0_f32; len];
    y_d.read(&mut y_out).unwrap();
    for i in 0..len {
        let e = y[i] + 2.25 * x[i];
        assert!((y_out[i] - e).abs() < 1e-4, "saxpy mismatch at {i}: {} vs {e}", y_out[i]);
    }

    // With nothing to sum, `beta * C` is left.
    let none = gpu.buffer::<f32>(0).unwrap();
    let none_f16 = gpu.buffer::<u16>(0).unwrap();
    let mut left = gpu.buffer_from(&[1.0_f32, 2.0, 3.0, 4.0]).unwrap();
    blas.sgemm(2, 2, 0, 1.0, &none, &none, 0.5, &mut left).unwrap();
    blas.gemm_tf32(2, 2, 0, 1.0, &none, &none, 0.5, &mut left).unwrap();
    blas.gemm_f16_f32(2, 2, 0, 1.0, &none_f16, &none_f16, 0.5, &mut left).unwrap();
    let mut got_left = [0.0_f32; 4];
    left.read(&mut got_left).unwrap();
    assert_eq!(got_left, [0.125, 0.25, 0.375, 0.5]);

    let other = Gpu::new(0).unwrap();
    let theirs = other.buffer::<f32>(len).unwrap();
    assert!(matches!(blas.sdot(&x_d, &theirs), Err(Error::OtherGpu)));

    // Empty and mismatch paths.
    let e0 = gpu.buffer::<f32>(0).unwrap();
    let mut e1 = gpu.buffer::<f32>(0).unwrap();
    assert_eq!(blas.sdot(&e0, &e0).unwrap(), 0.0);
    blas.saxpy(1.0, &e0, &mut e1).unwrap();
    let b_12 = gpu.buffer::<f32>(12).unwrap();
    blas.sgemm(0, 4, 3, 1.0, &e0, &b_12, 0.0, &mut e1).unwrap();
    assert!(matches!(blas.sdot(&e0, &x_d), Err(Error::Lengths { buffer: 0, slice: 1000 })));
    assert!(matches!(blas.saxpy(1.0, &e0, &mut y_d), Err(Error::Lengths { buffer: 0, slice: 1000 })));
    assert!(matches!(blas.sgemm(2, 2, 2, 1.0, &x_d, &x_d, 0.0, &mut y_d), Err(Error::Lengths { .. })));
}

/// Takes nothing, for the reason it holds.
struct Ends(std::io::ErrorKind);

impl std::io::Write for Ends {
    fn write(&mut self, _: &[u8]) -> std::io::Result<usize> {
        Err(self.0.into())
    }

    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}

#[test]
fn only_a_reader_that_has_gone_is_no_error() {
    let gone = crate::print("a\n", &mut Ends(std::io::ErrorKind::BrokenPipe));
    assert_eq!(gone, Ok(()));
    let full = crate::print("a\n", &mut Ends(std::io::ErrorKind::StorageFull)).unwrap_err();
    assert!(full.starts_with("can't write to standard output: "), "{full}");
}

// The program itself, with nobody at the other end of what it writes. Rattle's std can't start a program.
#[test]
#[cfg(all(unix, panic = "unwind"))]
fn the_program_ends_well_when_its_readers_have_gone() {
    use std::process::{Command, Stdio};
    let here = std::path::Path::new(file!()).parent().unwrap();
    let libraries = std::env::current_exe().unwrap().parent().unwrap().to_path_buf();
    let work = std::env::temp_dir().join(format!("gpu-gone-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&work);
    std::fs::create_dir_all(&work).unwrap();
    let program = work.join("gpu");
    let built = Command::new("rustc")
        .args(["--edition", "2024", "--crate-name", "gpu", "-o"])
        .arg(&program)
        .arg("-L")
        .arg(&libraries)
        .arg("--extern")
        .arg(format!("gpu={}", libraries.join("libgpu.rlib").display()))
        .arg("--extern")
        .arg(format!("gpu_core={}", libraries.join("libgpu_core.rlib").display()))
        .arg(here.join("main.rs"))
        .output()
        .unwrap();
    assert!(built.status.success(), "{}", String::from_utf8_lossy(&built.stderr));
    let gone = || std::io::pipe().unwrap().1;
    let ends = |words: &[&str], input: &str| {
        let mut child = Command::new(&program)
            .args(words)
            .current_dir(&work)
            .stdin(Stdio::piped())
            .stdout(gone())
            .stderr(gone())
            .spawn()
            .unwrap();
        // A program that does not read it may have ended.
        let _ = std::io::Write::write_all(&mut child.stdin.take().unwrap(), input.as_bytes());
        child.wait().unwrap().code()
    };
    for (words, status) in [(&["gone.ptx"][..], 1), (&["gone.ptx", "many"], 2), (&[], 2)] {
        assert_eq!(ends(words, ""), Some(status), "{words:?}");
    }
    std::fs::remove_dir_all(&work).unwrap();
}
