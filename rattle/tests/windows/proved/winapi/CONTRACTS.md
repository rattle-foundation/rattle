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
| `CreateFileW` | `requires share ≤ 7` | CreateFileW, `dwShareMode`: 0, or a combination of 1, 2 and 4. The page doesn't say what another bit does | `Param.flags 7` |
| `CreateFileW` | `ensures* specs.open_file_unless types.INVALID_HANDLE result` | CreateFileW, Return value: an open handle, or `INVALID_HANDLE_VALUE` after a failure. The page doesn't give its number, which is all ones in the model | `orOnes`, and `Effect.opens Kind.file 3`: the result is a new handle |
| `ReadFile` | `buffer: &mut [u8; 4096]` with `requires count ≤ 4096` | ReadFile, `nNumberOfBytesToRead`: the most bytes to read. `lpBuffer`: it gets the data, and has to stay valid and unused until the read is complete | `Param.writes (Extent.items 2 1)` |
| `ReadFile` | `requires overlapped ≡ 0` | ReadFile, `lpOverlapped`: it can be null if the file wasn't opened with `FILE_FLAG_OVERLAPPED`. Synchronization and File Position: such a read returns only once it is complete | `overlapped true`, which also takes a struct |
| `ReadFile` | `read: &mut u32` | ReadFile, `lpNumberOfBytesRead`: it can't be null if `lpOverlapped` is. It is set to 0 first, and gets the number of bytes read | `outCount 2` |
| `ReadFile` | `ensures ¬ (result ≡ pos 0) → read.new ≤ count` | ReadFile, Return value: a success isn't zero. `lpNumberOfBytesRead` is the number of bytes read, and `nNumberOfBytesToRead` is the most that are read. No sentence has the inequality itself | `truth`, and `outCount 2`, whose number is at most parameter 2 |
| `ReadFile` | `requires* specs.open_file file` | ReadFile, `hFile`: a handle that was made with read access. The clause doesn't ask for that access, see below. `lpOverlapped`: a handle that was opened with `FILE_FLAG_OVERLAPPED` needs a struct, which no call here can pass | `Param.handle Need.io`: an open file, pipe or standard handle, or 0 or all ones, for which the call fails |
| `ReadFile` | `ensures* specs.open_file file` | CloseHandle, Remarks: a program closes each handle once, by `CloseHandle`. So a read leaves it open | `Effect.none` |
| `CloseHandle` | `requires* specs.open_file object` | CloseHandle, `hObject`: a valid handle to an open object. Return value: under a debugger, any other throws an exception, as if one is closed twice | `Param.handle Need.kernel`: an open handle that isn't a socket's |
| `CloseHandle` | No `ensures*`, so the right to use the handle is gone, even after a failure | CloseHandle, Remarks: the call makes the handle invalid. The page doesn't say what a failed call leaves. To give nothing back is the safe reading | `Effect.closes` |
| `CloseHandle` | No `ensures` | CloseHandle, Return value: zero is a failure | `truth` |
| `GetLastError` | `safe`, with no clause | GetLastError: it takes nothing, and gives the calling thread's last error, a `DWORD` | No parameters, `Returns.any top32` |

A comment in `src/lib.rt` says that for a file, 0 bytes are its end. No clause says so. Testing for the end of a file says it of a synchronous read. The page of ReadFile adds that on a pipe, 0 bytes mean that the other end wrote 0 bytes. It also says that a read which starts at the end fails with `ERROR_HANDLE_EOF`, with no word about which handles it means.

## The right to use a handle

`specs.open_file handle` stands for this: this process opened the handle by `CreateFileW`, for synchronous use, nobody has closed it, and nobody else uses it. A proof gets it only from `CreateFileW`, `ReadFile` needs it and gives it back, and `CloseHandle` takes it. So a proved program can't read or close a number that it made up, use a handle after it is closed, or close one twice.

The logic can't state that meaning, since it has no word for what Windows keeps of a handle. [`specs/Handles.antt`](specs/Handles.antt) defines `open_file` as a formula that owns nothing, and seals it: the definition is neither `abbrev` nor `unfoldable`, so AnTT opens it only in its own module and in modules below that one. There are none below it, and it has no lemma about `open_file`. A proof can then only pass on an `open_file` that a contract gave it, or drop it. Such a proof doesn't depend on the definition, so it would hold as well with the real meaning in its place.

This is what a reader has to trust:

- **The argument is ours, and AnTT doesn't check it.** What AnTT checks has the definition that owns nothing. Read with that one, `ReadFile`'s axiom covers any number, and is false. The verdict means what we say only with the other reading.
- **The seal is part of the trusted text.** A line `unfolding open_file`, a mark on the definition, or a lemma in its module that says what it is would break it. `check_seal` in [`variants.sh`](../sum/variants.sh) looks for the first two.
- **The verdict doesn't show it.** It prints `specs.open_file file`, and not the definition. So read `specs/Handles.antt` with the axioms.
- **Another import could give it.** An axiom of another crate with `ensures* { specs.open_file .. }` would make one. And one that says nothing of `open_file`, such as a second declaration of `CloseHandle`, or `DuplicateHandle` or `SetHandleInformation`, could close, replace or protect a handle whose right is still held, since a handle is a plain number. The verdict lists each axiom, so look for both.

## What no page says

The contracts rest on these too:

- **No other part of the process breaks the program's handles.** Another part of the process, such as a DLL, may have opened a handle with `FILE_FLAG_OVERLAPPED`, for which Windows may still write to the buffer after `ReadFile` has returned. A proof can't pass such a handle, since `open_file` comes only from `CreateFileW` here, whose `flags` leave that one out. But if somebody else closes the program's handle, its number may come to name theirs. The contracts assume that nobody does.
- **Closing a handle that belongs to somebody else in the process.** No page says what that breaks in other code. A proof can't do it, for the same reason and under the same assumption.
- **Bits that no page defines do no harm.** `access` has no clause, and `flags` leaves out only its two highest bits. The contracts assume that the undefined ones make a call fail or do nothing, and don't turn on overlapped reads or callbacks.
- **No handle is protected from closing.** `SetHandleInformation` can do that, and then `CloseHandle` fails, and raises an exception under a debugger.
- **A call uses no other memory of the program.** Each call is assumed to read and write only what its references point to. The pages name the buffers, but none says that nothing else is touched. `CLAIM.md` assumes the same, also of the kernel's drivers.
- **The functions are those of Windows.** Other software in the process could have changed them.
- **A failed read keeps to the buffer as well.** No page says what a failed `ReadFile` leaves in `buffer`. The contract promises nothing about the bytes, but it does assume that they are all within the array.
- **A read without read access only fails.** `open_file` doesn't say which access the handle has. The page asks for read access, and doesn't say in general what a call without it does. The contract assumes that it writes nothing outside the buffer and the count.
- **A new handle is nobody else's.** The page says that the result is an open handle, and not that its number differs from each other open one.
