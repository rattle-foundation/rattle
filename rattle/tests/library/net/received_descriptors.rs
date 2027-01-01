// Copyright 2027 the Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! No way of receiving from a Unix socket leaves open the descriptors that came with the data: the
//! program couldn't know their numbers.

use std::fs::File;
use std::io::{self, IoSliceMut, Read};
use std::os::fd::AsRawFd;
use std::os::unix::net::{UnixDatagram, UnixStream};

const COUNT: usize = 100;
const MSG_PEEK: u32 = 2;
const MSG_CTRUNC: u32 = 8;
const SCM_RIGHTS: u32 = 1;

#[repr(C)]
struct Buffer {
    start: *const u8,
    length: usize,
}

/// The two systems lay these out in their own ways.
#[cfg(target_os = "linux")]
#[repr(C)]
struct Header {
    name: usize,
    name_length: usize,
    buffers: *const Buffer,
    buffer_count: usize,
    control: *const Rights,
    control_length: usize,
    flags: usize,
}

#[cfg(target_os = "linux")]
#[repr(C, align(8))]
struct Rights {
    length: usize,
    level: u32,
    kind: u32,
    descriptors: [i32; COUNT],
}

#[cfg(target_os = "macos")]
#[repr(C)]
struct Header {
    name: usize,
    name_length: usize,
    buffers: *const Buffer,
    buffer_count: usize,
    control: *const Rights,
    control_length: u32,
    flags: u32,
}

#[cfg(target_os = "macos")]
#[repr(C, align(8))]
struct Rights {
    length: u32,
    level: u32,
    kind: u32,
    descriptors: [i32; COUNT],
}

#[cfg(target_os = "linux")]
fn rights(descriptor: i32) -> (Rights, usize) {
    let length = 16 + 4 * COUNT;
    let rights = Rights { length, level: 1, kind: SCM_RIGHTS, descriptors: [descriptor; COUNT] };
    (rights, length)
}

#[cfg(target_os = "macos")]
fn rights(descriptor: i32) -> (Rights, u32) {
    let length = 12 + 4 * COUNT as u32;
    let descriptors = [descriptor; COUNT];
    let rights = Rights { length, level: 0xffff, kind: SCM_RIGHTS, descriptors };
    (rights, length)
}

unsafe extern "C" {
    fn sendmsg(socket: i32, header: *const Header, flags: i32) -> isize;
}

/// Sends the byte `x` with `COUNT` descriptors beside it.
fn send_descriptors(to: i32) -> io::Result<()> {
    let file = File::open("/dev/null")?;
    let (rights, control_length) = rights(file.as_raw_fd());
    let byte = *b"x";
    let buffer = Buffer { start: byte.as_ptr(), length: 1 };
    let header = Header {
        name: 0,
        name_length: 0,
        buffers: &buffer,
        buffer_count: 1,
        control: &rights,
        control_length,
        flags: 0,
    };
    assert!(unsafe { sendmsg(to, &header, 0) } == 1);
    Ok(())
}

/// The number that the next open gives. It is higher after a receive that left descriptors open.
fn lowest_free() -> io::Result<i32> {
    Ok(File::open("/dev/null")?.as_raw_fd())
}

/// Sends a byte with descriptors to `to`, receives, and checks that none of them stays open.
fn leaves_none(to: i32, receive: impl FnOnce() -> io::Result<()>) -> io::Result<()> {
    let before = lowest_free()?;
    send_descriptors(to)?;
    receive()?;
    assert!(lowest_free()? == before);
    Ok(())
}

fn message(socket: i32, flags: u32) -> u32 {
    let mut byte = [0; 1];
    let mut list = [IoSliceMut::new(&mut byte)];
    let received = io::receive_message(socket as u32, &mut list, &mut [], flags);
    let Ok(received) = received else { panic!("receive_message failed") };
    assert!(received.count == 1 && byte == *b"x");
    received.flags as u32
}

fn main() -> io::Result<()> {
    let (from, to) = UnixDatagram::pair()?;
    let sender = from.as_raw_fd();
    leaves_none(sender, || {
        let mut byte = [0; 1];
        assert!(to.recv(&mut byte)? == 1 && byte == *b"x");
        Ok(())
    })?;
    leaves_none(sender, || {
        let mut byte = [0; 1];
        let (count, _) = to.recv_from(&mut byte)?;
        assert!(count == 1 && byte == *b"x");
        Ok(())
    })?;
    leaves_none(sender, || {
        // A look takes nothing away, and closes nothing of the program's own.
        message(to.as_raw_fd(), MSG_PEEK);
        assert!(message(to.as_raw_fd(), 0) & MSG_CTRUNC != 0);
        Ok(())
    })?;

    let (from, mut to) = UnixStream::pair()?;
    let sender = from.as_raw_fd();
    leaves_none(sender, || {
        let mut byte = [0; 1];
        assert!(to.read(&mut byte)? == 1 && byte == *b"x");
        Ok(())
    })?;
    leaves_none(sender, || {
        let (mut first, mut second) = ([0; 1], [0; 1]);
        let mut list = [IoSliceMut::new(&mut first), IoSliceMut::new(&mut second)];
        assert!(to.read_vectored(&mut list)? == 1 && first == *b"x");
        Ok(())
    })?;

    // What is no socket is read as before.
    let mut zeros = File::open("/dev/zero")?;
    let (mut one, mut two) = ([1; 3], [1; 5]);
    zeros.read_exact(&mut one)?;
    assert!(one == [0; 3]);
    one = [1; 3];
    let mut list = [IoSliceMut::new(&mut one), IoSliceMut::new(&mut two)];
    assert!(zeros.read_vectored(&mut list)? == 8 && one == [0; 3] && two == [0; 5]);
    println!("no descriptor is left open");
    Ok(())
}
