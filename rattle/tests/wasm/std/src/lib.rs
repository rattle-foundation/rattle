// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! What `std` does where there is no operating system, one export for each case. An export gives 1 if `std` did what
//! Rust's `std` does on a `wasm*-unknown-unknown` target, and stops the module where Rust's panics or aborts.
//! `check.mjs` says which is which. Rust's compiler builds this file for wasm32 too, and its module has to answer
//! the same, so that the list is Rust's and not ours.

#![allow(deprecated)]

use std::collections::HashMap;
use std::env;
use std::fs;
use std::io::{ErrorKind, Read, Write};
use std::net::{TcpListener, TcpStream, ToSocketAddrs, UdpSocket};
use std::process;
use std::sync::{Mutex, mpsc};
use std::thread;
use std::time::{Duration, Instant, SystemTime};

fn unsupported<T>(result: std::io::Result<T>) -> u32 {
    match result {
        Err(error) if error.kind() == ErrorKind::Unsupported => 1,
        Err(_) => 2,
        Ok(_) => 3,
    }
}

macro_rules! case {
    ($name:ident, $body:expr) => {
        #[unsafe(no_mangle)]
        pub extern "C" fn $name() -> u32 {
            $body
        }
    };
}

case!(file_open, unsupported(fs::File::open("a")));
case!(file_create, unsupported(fs::File::create("a")));
case!(file_read, unsupported(fs::read("a")));
case!(file_write, unsupported(fs::write("a", b"b")));
case!(file_remove, unsupported(fs::remove_file("a")));
case!(file_rename, unsupported(fs::rename("a", "b")));
case!(file_metadata, unsupported(fs::metadata("a")));
case!(folder_create, unsupported(fs::create_dir("a")));
case!(folder_read, unsupported(fs::read_dir("a")));
case!(path_exists, u32::from(!std::path::Path::new("a").exists()));
case!(current_dir, unsupported(env::current_dir()));
case!(current_exe, unsupported(env::current_exe()));
case!(home_dir, u32::from(env::home_dir().is_none()));
case!(temp_dir, env::temp_dir().as_os_str().len() as u32);
case!(env_args, u32::from(env::args().count() == 0 && env::args_os().count() == 0));
case!(env_var, u32::from(env::var("PATH") == Err(env::VarError::NotPresent) && env::var_os("HOME").is_none()));
case!(env_vars, env::vars_os().count() as u32 + 1);
case!(instant_now, Instant::now().elapsed().as_secs() as u32);
case!(system_time_now, u32::from(SystemTime::now() > SystemTime::UNIX_EPOCH));
case!(sleeps, {
    thread::sleep(Duration::from_millis(1));
    1
});
case!(yields, {
    thread::yield_now();
    1
});
case!(spawn, thread::spawn(|| 2).join().unwrap_or(3));
case!(builder_spawn, unsupported(thread::Builder::new().spawn(|| 2)));
case!(scoped_spawn, thread::scope(|scope| scope.spawn(|| 2).join().unwrap_or(3)));
case!(scope_without_a_thread, thread::scope(|_| 1));
case!(parallelism, match thread::available_parallelism() {
    Err(error) if error.kind() == ErrorKind::NotFound => 1,
    Err(error) if error.kind() == ErrorKind::Unsupported => 2,
    _ => 3,
});
case!(exits, process::exit(0));
case!(aborts, process::abort());
case!(process_id, process::id());
case!(command, unsupported(process::Command::new("a").status()));
case!(command_output, unsupported(process::Command::new("a").output()));
case!(tcp_connect, unsupported(TcpStream::connect("127.0.0.1:1")));
case!(tcp_listen, unsupported(TcpListener::bind("127.0.0.1:0")));
case!(udp_bind, unsupported(UdpSocket::bind("127.0.0.1:0")));
case!(name_lookup, unsupported("localhost:1".to_socket_addrs()));
case!(prints, {
    println!("out");
    print!("more");
    eprintln!("err");
    u32::from(std::io::stdout().flush().is_ok() && std::io::stderr().write_all(b"x").is_ok())
});
case!(reads_standard_input, {
    let mut line = String::new();
    let mut bytes = Vec::new();
    let read = std::io::stdin().read_line(&mut line);
    let all = std::io::stdin().read_to_end(&mut bytes);
    u32::from(matches!(read, Ok(0)) && matches!(all, Ok(0)) && line.is_empty() && bytes.is_empty())
});
case!(hash_map, {
    let mut map = HashMap::new();
    for number in 0..100u32 {
        map.insert(number, number * 2);
    }
    u32::from(map.len() == 100 && map.get(&7) == Some(&14))
});
case!(lock_and_channel, {
    let lock = Mutex::new(1);
    *lock.lock().unwrap() += 1;
    let (sender, receiver) = mpsc::channel();
    sender.send(*lock.lock().unwrap()).unwrap();
    u32::from(receiver.recv() == Ok(2))
});
case!(constants, {
    use std::env::consts::{ARCH, DLL_EXTENSION, DLL_PREFIX, DLL_SUFFIX, EXE_EXTENSION, EXE_SUFFIX, FAMILY, OS};
    u32::from(
        (ARCH == "wasm32" || ARCH == "wasm64")
            && FAMILY == ""
            && OS == ""
            && DLL_PREFIX == ""
            && DLL_SUFFIX == ".wasm"
            && DLL_EXTENSION == "wasm"
            && EXE_SUFFIX == ".wasm"
            && EXE_EXTENSION == "wasm",
    )
});

/// One bit for each condition. The first four tell the architecture and the pointers, and are the only ones that may
/// differ between Rust's wasm32 module and ours.
#[unsafe(no_mangle)]
pub extern "C" fn conditions() -> u32 {
    let held = [
        cfg!(target_arch = "wasm64"),
        cfg!(target_arch = "wasm32"),
        cfg!(target_pointer_width = "64"),
        cfg!(target_pointer_width = "32"),
        cfg!(target_family = "wasm"),
        cfg!(target_os = "unknown"),
        cfg!(target_vendor = "unknown"),
        cfg!(target_env = ""),
        cfg!(target_abi = ""),
        cfg!(target_endian = "little"),
        cfg!(panic = "abort"),
        cfg!(target_has_atomic = "64"),
        cfg!(target_has_atomic = "ptr"),
        cfg!(target_feature = "bulk-memory"),
        cfg!(target_feature = "multivalue"),
        cfg!(target_feature = "mutable-globals"),
        cfg!(target_feature = "nontrapping-fptoint"),
        cfg!(target_feature = "reference-types"),
        cfg!(target_feature = "sign-ext"),
        cfg!(target_feature = "simd128"),
        cfg!(unix),
        cfg!(windows),
        cfg!(target_os = "linux"),
        cfg!(target_arch = "x86_64"),
        cfg!(target_family = "unix"),
    ];
    let mut bits = 0;
    for (place, holds) in held.iter().enumerate() {
        bits |= u32::from(*holds) << place;
    }
    bits
}
