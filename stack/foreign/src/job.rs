//! A job object on Windows: a process and everything it starts, ended together.
//!
//! The process is started suspended ([`SUSPENDED`]), put into the job and only then resumed
//! ([`Job::start`]), so whatever it starts is in the job too. The job ends its processes when its last
//! handle closes (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), so also when this process dies. In a process that
//! is in a job already, the new one is nested in it, which Windows 8 and later allow
//! (<https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-assignprocesstojobobject>,
//! <https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_limit_information>).
//!
//! `std` does not give the handle of a new process's thread, so it is found in a snapshot of the threads
//! (<https://learn.microsoft.com/en-us/windows/win32/api/tlhelp32/nf-tlhelp32-createtoolhelp32snapshot>)
//! and resumed (<https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-resumethread>).

use std::ffi::c_void;
use std::io;
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle, RawHandle};
use std::process::Child;
use std::ptr::null;

/// `CREATE_SUSPENDED`, for `CommandExt::creation_flags`.
pub const SUSPENDED: u32 = 0x4;

const EXTENDED_LIMITS: i32 = 9; // JobObjectExtendedLimitInformation
const JOB_MEMORY: u32 = 0x0200;
const KILL_ON_CLOSE: u32 = 0x2000;
const THREADS: u32 = 0x4; // TH32CS_SNAPTHREAD
const SUSPEND_RESUME: u32 = 0x2;

#[repr(C)]
#[derive(Default)]
struct BasicLimits {
    per_process_time: i64,
    per_job_time: i64,
    flags: u32,
    minimum_set: usize,
    maximum_set: usize,
    processes: u32,
    affinity: usize,
    priority: u32,
    scheduling: u32,
}

#[repr(C)]
#[derive(Default)]
struct ExtendedLimits {
    basic: BasicLimits,
    io: [u64; 6],
    process_memory: usize,
    job_memory: usize,
    peak_process_memory: usize,
    peak_job_memory: usize,
}

#[repr(C)]
#[derive(Default)]
struct ThreadEntry {
    size: u32,
    usage: u32,
    thread: u32,
    owner: u32,
    base_priority: i32,
    delta_priority: i32,
    flags: u32,
}

#[link(name = "kernel32", kind = "raw-dylib")]
unsafe extern "system" {
    fn CreateJobObjectW(security: *const c_void, name: *const u16) -> RawHandle;
    fn SetInformationJobObject(job: RawHandle, class: i32, information: *const c_void, len: u32) -> i32;
    fn AssignProcessToJobObject(job: RawHandle, process: RawHandle) -> i32;
    fn TerminateJobObject(job: RawHandle, code: u32) -> i32;
    fn CreateToolhelp32Snapshot(flags: u32, process: u32) -> RawHandle;
    fn Thread32First(snapshot: RawHandle, entry: *mut ThreadEntry) -> i32;
    fn Thread32Next(snapshot: RawHandle, entry: *mut ThreadEntry) -> i32;
    fn OpenThread(access: u32, inherit: i32, thread: u32) -> RawHandle;
    fn ResumeThread(thread: RawHandle) -> u32;
}

pub struct Job(OwnedHandle);

impl Job {
    /// A new job whose processes may commit `memory` bytes together.
    pub fn new(memory: usize) -> io::Result<Job> {
        // SAFETY: no security attributes and no name.
        let job = unsafe { CreateJobObjectW(null(), null()) };
        if job.is_null() {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: a new handle that nothing else owns.
        let job = unsafe { OwnedHandle::from_raw_handle(job) };
        let mut limits = ExtendedLimits::default();
        limits.basic.flags = KILL_ON_CLOSE | JOB_MEMORY;
        limits.job_memory = memory;
        // SAFETY: `limits` is laid out as `winnt.h` says and lives through the call, which is told its size.
        let set = unsafe {
            SetInformationJobObject(job.as_raw_handle(), EXTENDED_LIMITS, (&raw const limits).cast(), size_of::<ExtendedLimits>() as u32)
        };
        if set == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(Job(job))
    }

    /// Puts `child`, started with [`SUSPENDED`], into the job and lets it run. On an error it may still be
    /// suspended: the caller kills it.
    pub fn start(&self, child: &Child) -> io::Result<()> {
        // SAFETY: both handles are open while `self` and `child` are borrowed.
        if unsafe { AssignProcessToJobObject(self.0.as_raw_handle(), child.as_raw_handle()) } == 0 {
            return Err(io::Error::last_os_error());
        }
        resume(child.id())
    }

    /// Ends every process of the job.
    pub fn end(&self) {
        // SAFETY: the handle is open while `self` is borrowed. A job that can't be ended now still ends when
        // the handle closes, so the answer is not needed.
        let _ = unsafe { TerminateJobObject(self.0.as_raw_handle(), 1) };
    }
}

/// Resumes the threads of `process`. Its `Child` is open, so no other process has its number.
fn resume(process: u32) -> io::Result<()> {
    // SAFETY: a snapshot of all threads; the second number is not used for it.
    let snapshot = unsafe { CreateToolhelp32Snapshot(THREADS, 0) };
    if snapshot as isize == -1 {
        return Err(io::Error::last_os_error());
    }
    // SAFETY: a new handle that nothing else owns.
    let snapshot = unsafe { OwnedHandle::from_raw_handle(snapshot) };
    let mut entry = ThreadEntry { size: size_of::<ThreadEntry>() as u32, ..ThreadEntry::default() };
    let mut resumed = false;
    // SAFETY: `entry` is valid for writes and says its own size.
    let mut more = unsafe { Thread32First(snapshot.as_raw_handle(), &mut entry) };
    while more != 0 {
        if entry.owner == process {
            // SAFETY: takes numbers and returns a handle or null.
            let thread = unsafe { OpenThread(SUSPEND_RESUME, 0, entry.thread) };
            if thread.is_null() {
                return Err(io::Error::last_os_error());
            }
            // SAFETY: a new handle that nothing else owns.
            let thread = unsafe { OwnedHandle::from_raw_handle(thread) };
            // SAFETY: the handle is open and has the right to resume.
            if unsafe { ResumeThread(thread.as_raw_handle()) } == u32::MAX {
                return Err(io::Error::last_os_error());
            }
            resumed = true;
        }
        // SAFETY: as above.
        more = unsafe { Thread32Next(snapshot.as_raw_handle(), &mut entry) };
    }
    if resumed {
        Ok(())
    } else {
        Err(io::Error::new(io::ErrorKind::NotFound, "the new process has no thread to resume"))
    }
}
