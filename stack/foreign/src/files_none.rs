//! `files` for a program that Rattle built on Windows: the same functions, and each says that it cannot. So a crate
//! that uses them builds, and refuses at run time what it cannot do safely.

use std::ffi::OsStr;
use std::fs::File;
use std::io;
use std::path::{Path, PathBuf};

fn none<T>() -> io::Result<T> {
    let why = "not in a program that Rattle built for Windows: its standard library gives no file handles yet";
    Err(io::Error::new(io::ErrorKind::Unsupported, why))
}

pub fn final_path(_file: &File) -> io::Result<PathBuf> {
    none()
}

pub fn open_folder(_path: &Path) -> io::Result<File> {
    none()
}

pub fn create_file(_folder: &File, _name: &OsStr) -> io::Result<File> {
    none()
}

pub fn create_folder(_folder: &File, _name: &OsStr) -> io::Result<File> {
    none()
}
