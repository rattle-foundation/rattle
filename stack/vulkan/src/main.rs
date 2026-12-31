// SPDX-License-Identifier: Apache-2.0

use std::io::Write;
use vulkan::VulkanDevice;

/// Writes the answer.
fn answer(text: String) {
    if let Err(error) = vulkan::print(&text, &mut std::io::stdout().lock()) {
        let _ = writeln!(std::io::stderr(), "vulkan: {error}");
        std::process::exit(1);
    }
}

fn main() {
    let dev = match VulkanDevice::open() {
        Ok(d) => d,
        Err(e) => {
            let _ = writeln!(std::io::stderr(), "vulkan: {e}");
            std::process::exit(1);
        }
    };
    answer(format!("device: {}\n", dev.device_name()));

    let n = 65_536usize;
    let a: Vec<f32> = (0..n).map(|i| (i as f32) * 0.125 - 100.0).collect();
    let b: Vec<f32> = (0..n).map(|i| (i as f32) * -0.25 + 42.0).collect();

    let add = dev.run_vector_add(&a, &b).expect("run_vector_add");
    for i in 0..n {
        assert!((add[i] - (a[i] + b[i])).abs() < 1e-4, "vector_add mismatch at {i}");
    }
    answer(format!("vector_add: {n} elements ok\n"));

    let alpha = 1.75_f32;
    let saxpy = dev.run_saxpy(alpha, &a, &b).expect("run_saxpy");
    for i in 0..n {
        let expected = alpha * a[i] + b[i];
        assert!((saxpy[i] - expected).abs() < 1e-3, "saxpy mismatch at {i}");
    }
    answer(format!("saxpy: {n} elements ok\n"));

    let relu = dev.run_squared_relu(&a).expect("run_squared_relu");
    for i in 0..n {
        let expected = if a[i] <= 0.0 { 0.0_f32 } else { a[i] * a[i] };
        assert_eq!(relu[i].to_bits(), expected.to_bits(), "squared_relu mismatch at {i}");
    }
    answer(format!("squared_relu: {n} elements ok\n"));
}
