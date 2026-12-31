//! Files on Windows by handle: where an open file is, and a new file or folder by its name in an open
//! folder.
//!
//! [`final_path`] is `GetFinalPathNameByHandleW`, which `std::fs::canonicalize` asks too, so the two write
//! a path the same way: `\\?\C:\..`, or `\\?\UNC\server\share\..` for a share or a mapped drive
//! (<https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfinalpathnamebyhandlew>).
//!
//! [`create_file`] and [`create_folder`] are `NtCreateFile` with the open folder as `RootDirectory`, so
//! the name is looked up in that folder, whatever its path names by then
//! (<https://learn.microsoft.com/en-us/windows/win32/api/winternl/nf-winternl-ntcreatefile>), and with
//! `OBJ_DONT_REPARSE`, so no reparse point is followed
//! (<https://learn.microsoft.com/en-us/windows/win32/api/ntdef/ns-ntdef-_object_attributes>).

use std::ffi::{c_void, OsStr, OsString};
use std::fs::{File, OpenOptions};
use std::io;
use std::os::windows::ffi::{OsStrExt, OsStringExt};
use std::os::windows::fs::OpenOptionsExt;
use std::os::windows::io::{AsRawHandle, FromRawHandle, RawHandle};
use std::path::{Path, PathBuf};
use std::ptr::{null, null_mut};

#[repr(C)]
struct UnicodeString {
    length: u16,
    capacity: u16,
    buffer: *const u16,
}

#[repr(C)]
struct ObjectAttributes {
    length: u32,
    root: RawHandle,
    name: *const UnicodeString,
    attributes: u32,
    security: *const c_void,
    quality: *const c_void,
}

/// `IO_STATUS_BLOCK`: a status or a pointer, then a count.
#[repr(C)]
struct IoStatus {
    status: usize,
    information: usize,
}

#[link(name = "kernel32", kind = "raw-dylib")]
unsafe extern "system" {
    fn GetFinalPathNameByHandleW(file: RawHandle, path: *mut u16, len: u32, flags: u32) -> u32;
}

#[link(name = "ntdll", kind = "raw-dylib")]
unsafe extern "system" {
    fn NtCreateFile(
        file: *mut RawHandle,
        access: u32,
        object: *const ObjectAttributes,
        status: *mut IoStatus,
        allocation: *const i64,
        attributes: u32,
        share: u32,
        disposition: u32,
        options: u32,
        extended: *const c_void,
        extended_len: u32,
    ) -> i32;
    fn RtlNtStatusToDosError(status: i32) -> u32;
}

const SHARE_READ: u32 = 1;
const SHARE_WRITE: u32 = 2;
const BACKUP_SEMANTICS: u32 = 0x0200_0000; // what opens a folder
const LIST_DIRECTORY: u32 = 0x0001;
const READ_ATTRIBUTES: u32 = 0x0080;
const SYNCHRONIZE: u32 = 0x0010_0000;
const GENERIC_WRITE: u32 = 0x4000_0000;
const ATTRIBUTE_NORMAL: u32 = 0x80;
const CASE_INSENSITIVE: u32 = 0x40;
const DONT_REPARSE: u32 = 0x1000;
const CREATE: u32 = 2;
const OPEN_IF: u32 = 3;
const DIRECTORY_FILE: u32 = 0x0001;
const SYNCHRONOUS_IO: u32 = 0x0020;
const NOT_A_DIRECTORY: u32 = 0x0040;
const OPEN_REPARSE_POINT: u32 = 0x0020_0000;

/// Where the file or folder that `file` holds is now: every link on the way to it is resolved.
pub fn final_path(file: &File) -> io::Result<PathBuf> {
    let mut path = vec![0_u16; 512];
    loop {
        let len = u32::try_from(path.len()).map_err(|_| io::Error::from(io::ErrorKind::InvalidData))?;
        // SAFETY: the handle is open for as long as `file` is borrowed, and `path` is valid for writes of
        // `len` units; nothing is kept after the call.
        let written = unsafe { GetFinalPathNameByHandleW(file.as_raw_handle(), path.as_mut_ptr(), len, 0) };
        if written == 0 {
            return Err(io::Error::last_os_error());
        }
        if written < len {
            path.truncate(written as usize);
            return Ok(PathBuf::from(OsString::from_wide(&path)));
        }
        // Too small: `written` is the size that is needed, its end included.
        path.resize(written as usize + 1, 0);
    }
}

/// Opens the folder at `path`, links followed. While the handle lives, the folder and each folder above
/// it can't be renamed or removed, because deletion is not shared.
pub fn open_folder(path: &Path) -> io::Result<File> {
    let folder = OpenOptions::new().read(true).share_mode(SHARE_READ | SHARE_WRITE).custom_flags(BACKUP_SEMANTICS).open(path)?;
    if folder.metadata()?.is_dir() {
        Ok(folder)
    } else {
        Err(io::Error::new(io::ErrorKind::InvalidInput, "not a folder"))
    }
}

/// Makes the new file `name` in the open folder, for writing. Whatever is there by that name, a link
/// too, is `AlreadyExists`.
pub fn create_file(folder: &File, name: &OsStr) -> io::Result<File> {
    let options = SYNCHRONOUS_IO | NOT_A_DIRECTORY | OPEN_REPARSE_POINT;
    in_folder(folder, name, GENERIC_WRITE | READ_ATTRIBUTES | SYNCHRONIZE, SHARE_READ, CREATE, options)
}

/// Opens the folder `name` in the open folder, and makes it if it is not there. A link by that name is
/// opened itself and not followed: `metadata().file_type().is_symlink()` says so. The handle holds the
/// folder as [`open_folder`]'s does.
pub fn create_folder(folder: &File, name: &OsStr) -> io::Result<File> {
    let options = SYNCHRONOUS_IO | DIRECTORY_FILE | OPEN_REPARSE_POINT;
    in_folder(folder, name, LIST_DIRECTORY | READ_ATTRIBUTES | SYNCHRONIZE, SHARE_READ | SHARE_WRITE, OPEN_IF, options)
}

fn in_folder(folder: &File, name: &OsStr, access: u32, share: u32, disposition: u32, options: u32) -> io::Result<File> {
    let wide: Vec<u16> = name.encode_wide().collect();
    let one_name = !wide.is_empty()
        && name != "."
        && name != ".."
        && !wide.iter().any(|&unit| [0, u16::from(b'\\'), u16::from(b'/'), u16::from(b':')].contains(&unit));
    let bytes = wide.len().checked_mul(2).and_then(|bytes| u16::try_from(bytes).ok()).filter(|_| one_name);
    let Some(bytes) = bytes else {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "not one file name"));
    };
    let text = UnicodeString { length: bytes, capacity: bytes, buffer: wide.as_ptr() };
    let object = ObjectAttributes {
        length: size_of::<ObjectAttributes>() as u32,
        root: folder.as_raw_handle(),
        name: &text,
        attributes: CASE_INSENSITIVE | DONT_REPARSE,
        security: null(),
        quality: null(),
    };
    let mut handle: RawHandle = null_mut();
    let mut done = IoStatus { status: 0, information: 0 };
    // SAFETY: `object`, `text` and `wide` outlive the call and are laid out as `ntdef.h` says; `handle`
    // and `done` are valid for writes; the folder's handle is open while `folder` is borrowed. The handle
    // is synchronous, so nothing is written after the call returns.
    let status = unsafe {
        NtCreateFile(&mut handle, access, &object, &mut done, null(), ATTRIBUTE_NORMAL, share, disposition, options, null(), 0)
    };
    if status < 0 {
        // SAFETY: takes a number and returns one.
        let code = unsafe { RtlNtStatusToDosError(status) };
        return Err(io::Error::from_raw_os_error(code as i32));
    }
    // SAFETY: the call succeeded, so `handle` is a new handle that nothing else owns.
    Ok(unsafe { File::from_raw_handle(handle) })
}
