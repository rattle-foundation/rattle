//! Where an open file is, on Windows: `GetFinalPathNameByHandleW`.
//!
//! `std::fs::canonicalize` makes this call for a file that it opens itself. This one is for a file that is open
//! already, so that a program can tell which file it is about to read, whatever the path means by then
//! (<https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfinalpathnamebyhandlew>).

use std::ffi::{OsString, c_void};
use std::fs::File;
use std::io;
use std::os::windows::ffi::OsStringExt;
use std::path::PathBuf;

#[link(name = "kernel32")]
unsafe extern "system" {
    fn GetFinalPathNameByHandleW(file: *mut c_void, path: *mut u16, room: u32, flags: u32) -> u32;
}

/// For a library that does not give a file's handle, which is Rattle's. Any other has a trait of this name, and
/// `handle` takes that one, since its `use` is nearer.
#[allow(dead_code)]
trait AsRawHandle {
    fn as_raw_handle(&self) -> *mut c_void;
}

impl AsRawHandle for File {
    fn as_raw_handle(&self) -> *mut c_void {
        std::ptr::null_mut()
    }
}

/// The handle of `file`, or null if the library does not give it.
fn handle(file: &File) -> *mut c_void {
    #[allow(unused_imports)]
    use std::os::windows::io::*;
    AsRawHandle::as_raw_handle(file)
}

/// The path of the file that `file` holds, in the form that `std::fs::canonicalize` gives, or `None` in a program that
/// Rattle built: its library does not give a file's handle.
pub fn path(file: &File) -> Option<io::Result<PathBuf>> {
    let handle = handle(file);
    if handle.is_null() {
        return None;
    }
    let mut path = vec![0u16; 512];
    loop {
        // SAFETY: the call writes at most `path.len()` units into `path`, which is borrowed for it alone, and keeps no
        // pointer to it; `file` keeps the handle open.
        let length = unsafe { GetFinalPathNameByHandleW(handle, path.as_mut_ptr(), path.len() as u32, 0) } as usize;
        if length == 0 {
            return Some(Err(io::Error::last_os_error()));
        }
        // The length without the zero at the end if the path fits, and else the room that it needs, with the zero.
        let fits = length < path.len();
        path.resize(length, 0);
        if fits {
            return Some(Ok(PathBuf::from(OsString::from_wide(&path))));
        }
    }
}
