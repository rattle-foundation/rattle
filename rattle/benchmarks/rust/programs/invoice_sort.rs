// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
fn field(data: &[u8], i: usize) -> u32 {
    u32::from_le_bytes([data[i], data[i + 1], data[i + 2], data[i + 3]])
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let data = std::fs::read(&args[1]).unwrap();
    assert_eq!(data.len() % 12, 0);
    let mut invoices = Vec::with_capacity(data.len() / 12);
    for i in 0..data.len() / 12 {
        let pos = i * 12;
        let customer = field(&data, pos);
        let due = field(&data, pos + 4);
        let cents = field(&data, pos + 8);
        invoices.push((customer, due, cents, i + 1));
    }

    // Invoice numbers preserve the input order of otherwise equal records.
    invoices.sort_unstable();
    let mut customers = 0;
    let mut sum = 0u64;
    for i in 0..invoices.len() {
        if i > 0 {
            assert!(invoices[i - 1] <= invoices[i]);
        }
        if i == 0 || invoices[i - 1].0 != invoices[i].0 {
            customers += 1;
        }
        sum += (i + 1) as u64 * invoices[i].3 as u64;
    }
    println!("{} {}", customers, sum);
}
