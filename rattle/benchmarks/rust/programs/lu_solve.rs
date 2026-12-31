// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    let n = u64::from_le_bytes([data[0], data[1], data[2], data[3],
                                data[4], data[5], data[6], data[7]]) as usize;
    assert_eq!(data.len(), 8 * (1 + n * n + n));
    let mut a = Vec::with_capacity(n * n);
    let mut x = Vec::with_capacity(n);
    for i in 0..n * n + n {
        let p = 8 * (i + 1);
        let v = f64::from_le_bytes([data[p], data[p + 1], data[p + 2], data[p + 3],
                                    data[p + 4], data[p + 5], data[p + 6], data[p + 7]]);
        if i < n * n {
            a.push(v);
        } else {
            x.push(v);
        }
    }

    // Store L below the diagonal and U on and above it. The generated
    // resistance matrix is strictly diagonally dominant.
    for k in 0..n {
        let pivot = a[k * n + k];
        assert!(pivot > 0.0);
        for i in k + 1..n {
            let factor = a[i * n + k] / pivot;
            a[i * n + k] = factor;
            for j in k + 1..n {
                let term = factor * a[k * n + j];
                a[i * n + j] -= term;
            }
        }
    }

    // Forward and backward substitution, reusing the voltage vector.
    for i in 0..n {
        for j in 0..i {
            let term = a[i * n + j] * x[j];
            x[i] -= term;
        }
    }
    let mut total = 0u64;
    for step in 0..n {
        let i = n - 1 - step;
        for j in i + 1..n {
            let term = a[i * n + j] * x[j];
            x[i] -= term;
        }
        x[i] /= a[i * n + i];
        total += (i + 1) as u64 * x[i].round() as u64;
    }
    println!("{}", total);
}
