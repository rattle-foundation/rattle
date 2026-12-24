// SPDX-License-Identifier: Apache-2.0

//! A libFuzzer target for the certificate reader (`x509::Certificate::parse`). See `run.sh`.

#![no_main]

use x509::Certificate;

#[unsafe(no_mangle)]
pub extern "C" fn LLVMFuzzerTestOneInput(data: *const u8, size: usize) -> i32 {
    // SAFETY: libFuzzer gives `size` readable bytes at `data`, or a size of 0.
    let data = if size == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(data, size) } };
    let Ok(certificate) = Certificate::parse(data) else {
        return 0;
    };
    // The same bytes read the same way, and a certificate is all of its input: no byte more, none less.
    assert_eq!(format!("{certificate:?}"), format!("{:?}", Certificate::parse(data).unwrap()));
    let mut longer = data.to_vec();
    longer.push(0);
    assert!(Certificate::parse(&longer).is_err());
    assert!(Certificate::parse(&data[..data.len() - 1]).is_err());
    0
}
