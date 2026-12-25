# Where each clause comes from

Each contract in [`src/lib.rt`](src/lib.rt) is an axiom: nothing checks it against Windows. This page gives the source of each clause, so that a reader can. The rows of the model are in [`Rows.antt`](../../../../../win-model/win-user/antt/WinUser/Rows.antt), and what they assume is in [`CLAIM.md`](../../../../../win-model/win-user/docs/CLAIM.md). No proof relates the clauses to the rows.

The pages were read on 25 December 2026:

- [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew)
- [ReadFile](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-readfile)
- [CloseHandle](https://learn.microsoft.com/en-us/windows/win32/api/handleapi/nf-handleapi-closehandle)
- [GetLastError](https://learn.microsoft.com/en-us/windows/win32/api/errhandlingapi/nf-errhandlingapi-getlasterror)
- [Windows data types](https://learn.microsoft.com/en-us/windows/win32/winprog/windows-data-types)
- [Testing for the end of a file](https://learn.microsoft.com/en-us/windows/win32/fileio/testing-for-the-end-of-a-file)

## The clauses

| Function | Clause | Page, and what it says | Row of the model |
|---|---|---|---|
| all | The widths: `u32`, `i32`, `usize` | Windows data types: `DWORD` is 32 bits without a sign, `BOOL` is an `int`, and `HANDLE` is a pointer, so 64 bits here | `dword`, `truth` and `orOnes` have the same widths |
| `CreateFileW` | `requires get_elem? name.now 15 ≡ Some 0` | CreateFileW, Syntax: the name is an `LPCWSTR`. Windows data types: that points to 16-bit characters that end with a zero. A zero in the last place means that there is one in the array | `Param.text` |
| `CreateFileW` | `name: &[u16; 16]`, so the call only reads it | CreateFileW, Syntax: `lpFileName` is an input | `Param.text`, which is read only |
| `CreateFileW` | `requires security ≡ 0` | CreateFileW, `lpSecurityAttributes`: it can be null, and no child process inherits the handle then | `Param.security`, which also takes a struct |
| `CreateFileW` | `requires 1 ≤ disposition` and `disposition ≤ 5` | CreateFileW, `dwCreationDisposition`: it has to be one of five values, which are 1 to 5 | `Param.oneOf [ 1, 2, 3, 4, 5 ]` |
| `CreateFileW` | `requires flags < 0x4000_0000` | CreateFileW, `dwFlagsAndAttributes`: `FILE_FLAG_OVERLAPPED` is 0x40000000 and `FILE_FLAG_WRITE_THROUGH` is 0x80000000. Synchronous and Asynchronous I/O Handles: without the first, a call on the handle returns only once it is complete | `fileFlags`, which refuses only `FILE_FLAG_OVERLAPPED` |
| `CreateFileW` | `requires template ≡ 0` | CreateFileW, `hTemplateFile`: it can be null | `noHandle` |
| `CreateFileW` | No clause on `access` | CreateFileW, `dwDesiredAccess`: a set of rights | `dword` |
| `CreateFileW` | No clause on `share` | CreateFileW, `dwShareMode`: a combination of 1, 2 and 4, or 0. The page doesn't say what another bit does | `Param.flags 7`, which refuses other bits |
| `CreateFileW` | No `ensures` | CreateFileW, Return value: a handle, or `INVALID_HANDLE_VALUE` after a failure | `orOnes` |
| `ReadFile` | `buffer: &mut [u8; 4096]` with `requires count ≤ 4096` | ReadFile, `nNumberOfBytesToRead`: the most bytes to read. `lpBuffer`: it gets the data, and has to stay valid and unused until the read is complete | `Param.writes (Extent.items 2 1)` |
| `ReadFile` | `requires overlapped ≡ 0` | ReadFile, `lpOverlapped`: it can be null if the file wasn't opened with `FILE_FLAG_OVERLAPPED`. Synchronization and File Position: such a read returns only once it is complete | `overlapped true`, which also takes a struct |
| `ReadFile` | `read: &mut u32` | ReadFile, `lpNumberOfBytesRead`: it can't be null if `lpOverlapped` is. It is set to 0 first, and gets the number of bytes read | `outCount 2` |
| `ReadFile` | `ensures ¬ (result ≡ pos 0) → read.new ≤ count` | ReadFile, Return value: a success isn't zero. `lpNumberOfBytesRead` is the number of bytes read, and `nNumberOfBytesToRead` is the most that are read. No sentence has the inequality itself | `truth`, and `outCount 2`, whose number is at most parameter 2 |
| `ReadFile` | No clause on `file` | ReadFile, `hFile`: a handle with read access. The page doesn't say in general what another number does | `Param.handle Need.io`: an open file, pipe or standard handle, or 0 or all ones, for which the call fails |
| `CloseHandle` | `requires ¬ (object ≡ 0)` | CloseHandle, `hObject`: a valid handle to an open object. The clause asks for less, see below | `Param.handle Need.kernel`: an open handle that isn't a socket's |
| `CloseHandle` | No `ensures` | CloseHandle, Return value: zero is a failure | `truth` |
| `GetLastError` | `safe`, with no clause | GetLastError: it takes nothing, and gives the calling thread's last error, a `DWORD` | No parameters, `Returns.any top32` |

A comment in `src/lib.rt` says that 0 bytes are the end of the file. No clause says so. Testing for the end of a file says it of a synchronous read. The page of ReadFile adds that on a pipe, 0 bytes mean that the other end wrote 0 bytes. That page also says that a read which starts at the end fails with `ERROR_HANDLE_EOF`, with no word about which handles it means.

## What no page says

The contracts rest on these too:

- **No handle of somebody else is overlapped.** Another part of the process, such as a DLL, or whoever started the program, may have opened a handle with `FILE_FLAG_OVERLAPPED`. `ReadFile` takes any number, and on such a handle Windows may still write to the buffer after the call has returned. The page only warns that the call can then wrongly report that the read is complete. So the contract is false of a call with such a handle, and no clause rules it out. A caller has to pass only handles that it got from `CreateFileW` here and hasn't closed.
- **A handle belongs to who closes it.** `CloseHandle` takes any number but 0, so a program can close a handle that belongs to somebody else in the process, or its own for a second time. A number may be used again after it is closed. What that breaks in other code, no contract says.
- **`CloseHandle` returns for a handle that isn't valid.** Under a debugger, the page says, it throws an exception then. The logic assumes that a foreign function doesn't unwind and doesn't end the process, so the contract is false of such a call.
- **A call uses no other memory of the program.** Each call is assumed to read and write only what its references point to. The pages name the buffers, but none says that nothing else is touched. `CLAIM.md` assumes the same.
- **A failed read keeps to the buffer as well.** No page says what a failed `ReadFile` leaves in `buffer`. The contract promises nothing about the bytes, but it does assume that they are all within the array.
- **A file's handle is never 0.** The contract doesn't claim it, since the page gives only `INVALID_HANDLE_VALUE` for a failure. A caller has to test for 0 before it calls `CloseHandle`.
