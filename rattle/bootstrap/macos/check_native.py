#!/usr/bin/env python3
"""Run ARM64 engine regressions through the installed Rattle driver, without a network."""
from pathlib import Path
import argparse
import os
import re
import shutil
import signal
import subprocess as sp
import tempfile

TESTS = Path(__file__).resolve().parent / 'tests'

# How a program ends that runs out of stack.
OVERFLOWED = -signal.SIGTRAP


def overflow_of(thread):
    return f"thread '{thread}' has overflowed its stack\nfatal runtime error: stack overflow\n".encode()


def private_io_test(source):
    # Use a private file. The bundled test writes to a fixed name under /tmp.
    data = source.read_text().replace('struct Big {', '#[derive(Drop)]\nstruct Big {')
    marker = 'let path: [u8; 27] = ['
    start = data.index(marker) + len(marker)
    end = data.index('];', start)
    name = b'rattle_codegen_scratch.tmp\0'
    assert len(name) == 27
    return data[:start] + ', '.join(map(str, name)) + data[end:]


def check(compiler, folder, suite, args, expected, stdout):
    lib = TESTS / ('features' if suite == 'registers' else suite)
    main = lib / 'app/src/main.rt'
    if suite == 'features':
        code = private_io_test(main)
        main = folder / 'main.rt'
        main.write_text(code)
    if suite == 'registers':
        main = TESTS / 'registers/main.rt'
    core = TESTS.parents[2] / 'library/core/src'
    if suite != 'smoke':
        # These two suites call operations that only `core` may declare, so a copy of `core` gets their declarations.
        copy = folder / f'core-{suite}{args[0]}'
        shutil.copytree(core, copy)
        with (copy / 'lib.rt').open('a') as file:
            file.write((lib / 'core_additions.rt').read_text())
        core = copy
    binary = folder / suite
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', 'core,std',
            f'core={core}/lib.rt', f'std={lib}/std/src/lib.rt,core',
            f'app={main},core,std'], cwd=folder, check=True, timeout=90)
    sp.run(['codesign', '--verify', binary], cwd=folder, check=True)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if (run.returncode, run.stdout) != (expected, stdout):
        raise SystemExit(f'{suite} {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    print(f'{suite} {args[0]} OK', flush=True)


def check_compiler_path(compiler, folder):
    """A symlink to the compiler must resolve to the executable itself."""
    (folder / 'compiler-link').symlink_to(compiler)
    for path in (compiler, './compiler-link'):
        run = sp.run([path, '--print', 'compiler-path'], cwd=folder, capture_output=True, timeout=30)
        if run.returncode or run.stdout != f'{compiler}\n'.encode() or run.stderr:
            raise SystemExit(f'compiler-path {path}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    print('compiler-path OK', flush=True)


def check_null_input(compiler, folder):
    """An empty source stays empty when the driver checks its inputs again."""
    alias = folder / 'null.rt'
    alias.symlink_to('/dev/null')
    for target in ('arm64-macos', 'x86_64-linux'):
        for i, source in enumerate(('/dev/null', alias)):
            output = folder / f'empty-{target}-{i}.interface'
            sp.run([compiler, 'interface', '--target', target, '--crate-name', 'empty',
                    '--output', output, source], cwd=folder, check=True, timeout=30)
            if not output.stat().st_size:
                raise SystemExit(f'empty interface for {source} on {target}')
    # A named pipe can give different bytes on a second open. It must still be refused.
    pipe = folder / 'named.rt'
    os.mkfifo(pipe)
    output = folder / 'named.interface'
    with sp.Popen(['/bin/sh', '-c', 'echo "// source" > "$1"', 'writer', pipe]) as writer:
        try:
            run = sp.run([compiler, 'interface', '--crate-name', 'empty', '--output', output, pipe],
                         cwd=folder, capture_output=True, text=True, timeout=30)
            if writer.wait(timeout=5) or run.returncode != 4 or output.exists() or 'pipe or a device' not in run.stderr:
                raise SystemExit(f'named pipe: writer={writer.returncode}, exit={run.returncode}, {run.stderr!r}')
        finally:
            writer.kill()
    print('null input OK', flush=True)


def check_current_exe(compiler, folder, args):
    """Exercise a retry, a short read and an ordinary symlink in a native program."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    work = folder / f'current-exe-{args[0]}'
    binary = work / ('a' * 128) / ('b' * 128) / 'app'
    binary.parent.mkdir(parents=True)
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/current_exe/src/main.rt,core,os,std'], cwd=work, check=True, timeout=90)
    (work / 'ordinary-alias').symlink_to('payload')
    (work / 'launch').symlink_to(binary)
    run = sp.run(['./launch'], cwd=work, capture_output=True, timeout=30)
    if run.returncode or run.stdout != f'{binary.resolve()}\n'.encode() or run.stderr:
        raise SystemExit(f'current_exe {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    print(f'current_exe {args[0]} OK', flush=True)
    # `vtool` clears what is between the load commands and the first section.
    copy = work / 'copy'
    sp.run(['vtool', '-set-build-version', 'macos', '15.0', '15.0', '-replace', '-output', copy, binary],
           cwd=work, check=True, capture_output=True, timeout=30)
    sp.run(['codesign', '-f', '-s', '-', copy], cwd=work, check=True, capture_output=True, timeout=30)
    run = sp.run([copy], cwd=work, capture_output=True, timeout=30)
    if run.returncode or run.stdout != f'{copy.resolve()}\n'.encode() or run.stderr:
        raise SystemExit(f'vtool {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    print(f'vtool {args[0]} OK', flush=True)


def check_remainder(compiler, folder, args):
    """The remainder of floats, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'remainder'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/remainder/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 55:
        raise SystemExit(f'remainder {args}: exit={run.returncode}, {run.stderr!r}')
    print(f'remainder {args[0]} OK', flush=True)


def check_unmap_parts(compiler, folder, args):
    """Unmapping part of a mapping leaves the memory beside it, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'unmap_parts'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/unmap_parts/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'unmap_parts {args}: exit={run.returncode}, {run.stderr!r}')
    print(f'unmap_parts {args[0]} OK', flush=True)


def check_spawn_failure(compiler, folder, args):
    """A thread that can't get its own thread locals doesn't start, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'spawn_failure'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/spawn_failure/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'spawn_failure {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'spawn_failure {args[0]} OK', flush=True)


def check_extremes(compiler, folder, args):
    """The operators `min` and `max` of floats, which only a library crate can name."""
    core = TESTS.parents[2] / 'library/core/src/lib.rt'
    tests = TESTS / 'extremes'
    # `app` has cases by hand, and `grid` has each pair of edge cases and random bits, also in vectors.
    for name in ('app', 'grid'):
        binary = folder / f'extremes-{name}'
        sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
                '--crate-name', 'app', '--output', binary, '--library-crates', 'core,std',
                f'core={core}', f'std={tests}/std/src/lib.rt,core',
                f'app={tests}/{name}/src/main.rt,core,std'], cwd=folder, stdin=sp.DEVNULL, check=True, timeout=90)
        run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
        if run.returncode != 55:
            raise SystemExit(f'extremes {name} {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'extremes {args[0]} OK', flush=True)


def check_remap_parts(compiler, folder, args):
    """Remapping part of a mapping leaves the memory beside it, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'remap_parts'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/remap_parts/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'remap_parts {args}: exit={run.returncode}, {run.stderr!r}')
    print(f'remap_parts {args[0]} OK', flush=True)


def check_sockets(compiler, folder, args):
    """Socket addresses, which have Linux's bytes in a program, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'sockets'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/sockets/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'sockets {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'sockets {args[0]} OK', flush=True)


def check_syscall_verify(compiler, folder, args):
    """Calls whose numbers Linux and Darwin give differently (getcwd, pipe, clocks, lseek, kill, nanosleep)."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'syscall_verify'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/syscall_verify/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 0 or not run.stdout.endswith(b'syscall_verify ok\n'):
        raise SystemExit(f'syscall_verify {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    print(f'syscall_verify {args[0]} OK', flush=True)


def check_record_locks(compiler, folder, args):
    """The locks of `fcntl` by Linux's numbers, between two open files and between two processes."""
    binary = build_with_library(compiler, folder, args, 'record_locks')
    run = sp.run([binary], cwd=folder, stdin=sp.DEVNULL, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'record_locks {args}: exit={run.returncode}, {run.stderr!r}')
    print(f'record_locks {args[0]} OK', flush=True)


def check_time_verify(compiler, folder, args):
    """The time group: time, gettimeofday, settimeofday, clock_settime, times, utime, utimes, futimesat."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'time_verify'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/time_verify/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 0 or not run.stdout.endswith(b'time_verify ok\n'):
        raise SystemExit(f'time_verify {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    print(f'time_verify {args[0]} OK', flush=True)


def check_thread_stack(compiler, folder, args):
    """Stack sizes that a thread asks for, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'thread_stack'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/thread_stack/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'thread_stack {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'thread_stack {args[0]} OK', flush=True)


def check_thread_leak(compiler, folder, args):
    """A thread that has ended gives back its stack and its heap's record: `vmmap` shows few stacks and little memory."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'thread_leak'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/thread_leak/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    threads = 3000
    process = sp.Popen([binary, str(threads)], cwd=folder, stdin=sp.PIPE, stdout=sp.PIPE, text=True)
    try:
        if process.stdout.readline().strip() != 'done':
            raise SystemExit(f'thread_leak {args}: the program did not finish')
        summary = sp.run(['vmmap', '-summary', str(process.pid)], capture_output=True, text=True,
                         timeout=30).stdout
        process.stdin.write('\n')
        process.stdin.close()
        code = process.wait(timeout=30)
    finally:
        process.kill()
    rows = [line.split() for line in summary.splitlines() if line.startswith('Stack ') and 'Guard' not in line]
    if code != 42 or len(rows) != 1:
        raise SystemExit(f'thread_leak {args}: exit {code}, vmmap rows {rows}')
    regions = int(rows[0][-1])
    # Without the fix there is one region for every thread that has run (about 3000 here).
    if regions > 100:
        raise SystemExit(f'thread_leak {args}: {regions} stack regions are left after {threads} threads')
    # A heap's record takes a page of 16 KiB, so 3000 threads that left theirs would show over 30 MB.
    footprint = next(line.split()[-1] for line in summary.splitlines() if line.startswith('Physical footprint:'))
    if not footprint.endswith('K') and not (footprint.endswith('M') and float(footprint[:-1]) < 10):
        raise SystemExit(f'thread_leak {args}: {footprint} are in use after {threads} threads')
    print(f'thread_leak {args[0]} OK ({regions} stack regions, {footprint})', flush=True)


def check_callbacks(compiler, folder, args):
    """C calls an `extern "C" fn` on each kind of thread, with that thread's own locals."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    callers = folder / 'libcallers.dylib'
    sp.run(['cc', '-O1', '-dynamiclib', '-install_name', callers, '-o', callers, TESTS / 'callbacks/callers.c'],
           check=True, timeout=60)
    binary = folder / 'callbacks'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args, '--image', callers,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/callbacks/src/main.rt,core,os,access,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=60)
    if run.returncode != 42:
        raise SystemExit(f'callbacks {args}: exit={run.returncode}, {run.stderr!r}')
    print(f'callbacks {args[0]} OK', flush=True)


def check_variadic(compiler, folder, args):
    """What C reads for `...`: the calls that every target makes, and then Apple's rules, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    common = TESTS.parents[2] / 'tests/ffi/variadic'
    for name, test, expected, stdout in (('calls', common, 0, (common / 'expected.txt').read_bytes()),
                                         ('stack', TESTS / 'variadic', 42, b'')):
        readers = folder / f'lib{name}.dylib'
        sp.run(['cc', '-O1', '-dynamiclib', '-install_name', readers, '-o', readers,
                test / 'readers.c'], check=True, timeout=60)
        binary = folder / f'variadic_{name}'
        sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args, '--image', readers,
                '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
                *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
                f'app={test}/src/main.rt,core,os,std'], cwd=folder, stdin=sp.DEVNULL, check=True, timeout=90)
        run = sp.run([binary], cwd=folder, capture_output=True, timeout=60)
        if (run.returncode, run.stdout) != (expected, stdout):
            raise SystemExit(f'variadic {name} {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
        print(f'variadic {name} {args[0]} OK', flush=True)


def check_process(compiler, folder, args):
    """`Command` starts programs, waits for them and ends them: Linux's test, Mac's own, and the calls below them."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    tests, linux = TESTS / 'process', lib / 'std/tests/system/process'
    helper, library = folder / 'child', folder / 'libchild.dylib'
    sp.run(['cc', '-O1', '-o', helper, tests / 'child.c'], check=True, timeout=60)
    sp.run(['cc', '-O1', '-dynamiclib', '-install_name', library, '-o', library, tests / 'child.c'],
           check=True, timeout=60)
    for name, main, options, expected, stdout in (
            ('shared', linux / 'src/main.rs', [], 0, (linux / 'expected.txt').read_text()),
            ('mac', tests / 'src/main.rs', ['--image', library], 0, (tests / 'expected.txt').read_text()),
            ('calls', tests / 'src/calls.rt', ['--image', library], 42, 'kept\n')):
        binary = folder / f'process_{name}'
        sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args, *options,
                '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
                *(f'{crate}={lib}/{crate}/src/lib.rt{uses}' for crate, uses in crates.items()),
                f'app={main},core,os,std'], cwd=folder, stdin=sp.DEVNULL, check=True, timeout=90)
        run = sp.run([binary, helper], cwd=folder, stdin=sp.DEVNULL, capture_output=True, text=True, timeout=60)
        if (run.returncode, run.stdout) != (expected, stdout):
            raise SystemExit(f'process {name} {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
        print(f'process {name} {args[0]} OK', flush=True)


def check_casts(compiler, folder, args):
    """Casts to and from 128 bits, in both dialects, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    for source in ('main.rt', 'rust.rs'):
        binary = folder / 'casts'
        sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
                '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
                *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
                f'app={TESTS}/casts/src/{source},core,os,std'], cwd=folder, check=True, timeout=90)
        run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
        if run.returncode != 55:
            raise SystemExit(f'casts {source} {args}: section {run.returncode - 1} differs from rustc, {run.stderr!r}')
        print(f'casts {source} {args[0]} OK', flush=True)


def build_with_library(compiler, folder, args, name, *options, stderr=None):
    """Builds the program in the folder `name`, or in the file with that path, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    main = name if isinstance(name, Path) else TESTS / name / 'src/main.rt'
    binary = folder / Path(name).stem
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args, *options,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{crate}={lib}/{crate}/src/lib.rt{uses}' for crate, uses in crates.items()),
            f'app={main},core,os,std'], cwd=folder, stdin=sp.DEVNULL, stderr=stderr, check=True, timeout=90)
    return binary


def check_constant_arguments(compiler, folder, args):
    """Constants of 16 bytes in calls of up to eleven arguments."""
    binary = build_with_library(compiler, folder, args, 'constant_arguments')
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'constant_arguments {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'constant_arguments {args[0]} OK', flush=True)


def check_large_frames(compiler, folder, args):
    """A function whose frame doesn't fit in the stack ends the program as a stack overflow, on any thread."""
    binary = build_with_library(compiler, folder, args, 'large_frames')
    for thread in ([], ['thread']):
        for frame in range(12):
            run = sp.run([binary, str(frame), *thread], cwd=folder, capture_output=True, timeout=30)
            if run.returncode != (42 if frame == 0 else -signal.SIGTRAP):
                raise SystemExit(f'large_frames {args} {frame} {thread}: exit={run.returncode}, {run.stderr!r}')
    print(f'large_frames {args[0]} OK', flush=True)


def check_mixed_homes(compiler, folder, args):
    """Locals of 1, 24 and 16 bytes, which `-O3` doesn't lay out in the order of their declarations."""
    binary = build_with_library(compiler, folder, args, 'mixed_homes')
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'mixed_homes {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'mixed_homes {args[0]} OK', flush=True)


def check_narrow_homes(compiler, folder, args):
    """Locals of one to four bytes in large frames, which `-O3` lays out nearest SP."""
    binary = build_with_library(compiler, folder, args, 'narrow_homes')
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 55:
        raise SystemExit(f'narrow_homes {args}: section {run.returncode - 1} differs from rustc, {run.stderr!r}')
    print(f'narrow_homes {args[0]} OK', flush=True)


def check_exit(compiler, folder, args):
    """A return from `main` and `process::exit` run C's `exit`, on any thread. A panic, abort or full stack doesn't."""
    # The program that says so for every target, with its C functions.
    shared = TESTS.parents[2] / 'tests/ffi'
    probes = folder / 'libprobes.dylib'
    sp.run(['cc', '-O1', '-dynamiclib', '-Wl,-reexport-lSystem', '-install_name', probes, '-o', probes,
            shared / 'probes/probes.c'], check=True, timeout=60)
    core = TESTS.parents[2] / 'library/core/src/lib.rt'
    binary = folder / 'exit_shared'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args, '--image', probes,
            '--crate-name', 'app', '--output', binary, '--library-crates', 'core', f'core={core}',
            f'probes={shared}/probes/src/lib.rt,core', f'app={shared}/exit/src/main.rt,core,probes'],
           cwd=folder, stdin=sp.DEVNULL, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if (run.returncode, run.stdout) != (7, (shared / 'exit/expected.txt').read_bytes()):
        raise SystemExit(f'exit shared {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')

    binary = build_with_library(compiler, folder, args, 'exit')
    # C's stream comes after the lines from Rattle, since `exit` flushes it last.
    ways = {'main': (7, b'from Rattle\nsecond handler, local 2\nfrom C\nfirst handler\n'),
            'exit': (8, b'from Rattle\nsecond handler, local 2\nfrom C\nfirst handler\n'),
            'thread': (9, b'from Rattle\nsecond handler, local 7\nfrom C\nfirst handler\n'),
            'again': (10, b'from Rattle\nsecond handler, local 2\nfrom C\nexits again\nfirst handler\n'),
            'busy': (11, b'from Rattle\nsecond handler, local 2\nfrom C\nthe other thread goes on\nfirst handler\n'),
            'panic': (-signal.SIGILL, b'from Rattle\n'), 'abort': (-signal.SIGILL, b'from Rattle\n'),
            'room': (-signal.SIGTRAP, b'from Rattle\n')}
    for way, expected in ways.items():
        run = sp.run([binary, way], cwd=folder, capture_output=True, timeout=30)
        if (run.returncode, run.stdout) != expected or way == 'room' and run.stderr != overflow_of('main'):
            raise SystemExit(f'exit {way} {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    # Two threads that exit at once share the handlers, and none runs twice. C's stream is flushed, though not in every run:
    # Darwin lets the one thread end the program while the other still writes. A program in C does the same.
    flushed = False
    for _ in range(30):
        run = sp.run([binary, 'together'], cwd=folder, capture_output=True, timeout=30)
        lines = run.stdout.splitlines()
        if run.returncode != 12 or len(lines) != len(set(lines)):
            raise SystemExit(f'exit together {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
        flushed |= b'from C' in lines
    if not flushed:
        raise SystemExit(f'exit together {args}: no run flushed the stream of C')
    print(f'exit {args[0]} OK', flush=True)


def check_large_counts(compiler, folder, args):
    """A call that asks to move more bytes than Darwin takes moves fewer, and says how many."""
    binary = build_with_library(compiler, folder, args, 'large_counts')
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=60)
    if run.returncode != 42:
        raise SystemExit(f'large_counts {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'large_counts {args[0]} OK', flush=True)


def check_closed_sockets(compiler, folder, args):
    """A write to a closed peer gives EPIPE and no signal, also on a socket from C."""
    # The second is the program that says so for every target.
    for name, expected in {'closed_sockets': 42, '../../../tests/ffi/closed_peer': 0}.items():
        binary = build_with_library(compiler, folder, args, name)
        run = sp.run([binary], cwd=folder, stdin=sp.DEVNULL, capture_output=True, timeout=30)
        if run.returncode != expected:
            raise SystemExit(f'{binary.name} {args}: exit={run.returncode}, {run.stderr!r}')
    print(f'closed_sockets {args[0]} OK', flush=True)


def check_foreign_thread(compiler, folder, args):
    """A thread that C starts drops its thread locals, in a program that starts none itself, with the real library."""
    # Each crate optimized alone goes through other passes than `--whole-program`.
    for options in (args, ['-O3', '--no-fallback']) if '-O3' in args else (args,):
        binary = build_with_library(compiler, folder, options, 'foreign_thread')
        run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
        if run.returncode != 42:
            raise SystemExit(f'foreign_thread {options}: check {run.returncode} failed, {run.stderr!r}')
        print(f'foreign_thread {" ".join(options)} OK', flush=True)


def check_c_enums(compiler, folder, args):
    """C gets and gives an enum with no fields as the integer that it is, by Apple's rules for short ones."""
    enums = folder / 'libenums.dylib'
    sp.run(['cc', '-O1', '-dynamiclib', '-install_name', enums, '-o', enums, TESTS / 'c_enums/enums.c'],
           check=True, timeout=60)
    binary = build_with_library(compiler, folder, args, 'c_enums', '--image', enums)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'c_enums {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'c_enums {args[0]} OK', flush=True)


def check_c_pointers(compiler, folder, args):
    """Calls through `extern "C" fn` pointers to C's functions and to the program's own, by each side."""
    callees = folder / 'libcallees.dylib'
    sp.run(['cc', '-O1', '-dynamiclib', '-install_name', callees, '-o', callees, TESTS / 'c_pointers/callees.c'],
           check=True, timeout=60)
    binary = build_with_library(compiler, folder, args, 'c_pointers', '--image', callees)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'c_pointers {args}: check {run.returncode} failed, {run.stderr!r}')
    # A panic that C's call would have to pass through ends the process there, and so does the end of the stack.
    for how, why, message in (('panic', signal.SIGILL, b'panicked'), ('deep', signal.SIGTRAP, overflow_of('<unknown>'))):
        run = sp.run([binary, how], cwd=folder, capture_output=True, timeout=30)
        if run.returncode != -why or run.stdout or message not in run.stderr:
            raise SystemExit(f'c_pointers {args} {how}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    # The caller fits before the copy of its argument does, so one of these sizes has room for only the caller.
    codes = [sp.run([binary, str(size)], cwd=folder, capture_output=True, timeout=30).returncode
             for size in range(1, 17)]
    if set(codes) != {42, -signal.SIGTRAP}:
        raise SystemExit(f'c_pointers {args}: exit codes {codes} for a large argument')
    print(f'c_pointers {args[0]} OK', flush=True)


def check_callback_stack(compiler, folder, args):
    """The stack limit of a function that C calls, on each kind of stack."""
    # callers.c reads KEYS_LEFT, so only the runs below that are about it may have it.
    environment = {name: value for name, value in os.environ.items() if name != 'KEYS_LEFT'}
    callers = folder / 'libcallers.dylib'
    sp.run(['cc', '-O1', '-dynamiclib', '-install_name', callers, '-o', callers, TESTS / 'callback_stack/callers.c'],
           check=True, timeout=60)
    binary = build_with_library(compiler, folder, args, 'callback_stack', '--image', callers)
    # C that calls back and never returns can have changed the limit's register.
    cases = [([], 42), (['exits'], 42), (['border'], 42)]
    cases += [(['large', place], 42) for place in ('main', 'thread', 'default')]
    # A callback has 384 KiB at most, copies of arguments for C included.
    cases += [(['larger', place], OVERFLOWED) for place in ('main', 'thread')]
    cases += [(['pass_part', place], 42) for place in ('main', 'thread', 'default')]
    # Each copy for C needs its own check. Without it, one of these begins below the limit.
    cases += [(['pass_again', place], OVERFLOWED) for place in ('main', 'thread')]
    cases += [(['small', place], 42) for place in ('deep', 'of_c')]
    cases += [(['large', place], OVERFLOWED) for place in ('deep', 'of_c')]
    cases += [([how, place], OVERFLOWED) for how in ('again', 'again_wide', 'endless')
              for place in ('main', 'thread', 'of_c', 'default')]
    cases += [(['nested', place], 42) for place in ('main', 'thread', 'default')]
    # A stack of 1 MiB that C made, by itself or as a local array of the thread's stack. What fits has to run, and what
    # doesn't has to stop before it changes the memory below.
    for place in ('coroutine', 'carved', 'carved_on_thread'):
        cases += [([what, place], 42) for what in ('small', 'large', 'nested', 'pass_part')]
        cases += [([what, place], OVERFLOWED) for what in ('larger', 'endless')]
    # A thread's end drops its locals on the same stack.
    cases += [(['local', 'default'], 42), (['local', 'of_c'], OVERFLOWED)]
    for case, expected in cases:
        run = sp.run([binary, *case], cwd=folder, env=environment, capture_output=True, timeout=30)
        if run.returncode != expected or (expected == OVERFLOWED) != (b'fatal runtime error: stack overflow' in run.stderr):
            raise SystemExit(f'callback_stack {args} {case}: exit={run.returncode} and not {expected}, {run.stderr!r}')
    # libpthread has only so many thread-specific keys left. The program needs one, and does without the other two.
    for left in range(4):
        for case in [], ['border']:
            run = sp.run([binary, *case], cwd=folder, env={**environment, 'KEYS_LEFT': str(left)},
                         capture_output=True, timeout=30)
            if run.returncode != (42 if left else -signal.SIGTRAP):
                raise SystemExit(f'callback_stack {args} {case}, {left} keys: exit={run.returncode}, {run.stderr!r}')
    # Structs of 300 KiB, eight of 64 KiB, and 4 MiB by value, with less and less of the stack left, and one of 64 KiB on
    # smaller and smaller threads of C's. The function that makes the call fits before the copies do, so some of these
    # have room for only the function.
    for which, place, sizes in [*((which, 'thread', range(1900, 200, -100)) for which in (0, 1, 2)),
                                (3, 'main', range(20000, 2000, -1000)), (4, 'of_c', range(512, 48, -16))]:
        codes = [sp.run([binary, str(which), place, str(left)], cwd=folder, env=environment, capture_output=True,
                        timeout=30).returncode for left in sizes]
        fitting = codes.count(42)
        if codes != [42] * fitting + [OVERFLOWED] * (len(codes) - fitting) or fitting in (0, len(codes)):
            raise SystemExit(f'callback_stack {args} {which} {place}: exit codes {codes}')
    # What a callback itself needs, in a program without thread locals. Each program with the real `std` has some, so
    # this one has that of `smoke`, and `border` above is with them.
    binary = folder / 'no_locals'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args, '--image', callers,
            '--crate-name', 'app', '--output', binary, '--library-crates', 'core,std',
            f'core={TESTS.parents[2]}/library/core/src/lib.rt', f'std={TESTS}/smoke/std/src/lib.rt,core',
            f'app={TESTS}/callback_stack/src/no_locals.rt,core,std'], cwd=folder, stdin=sp.DEVNULL, check=True,
           timeout=90)
    run = sp.run([binary], cwd=folder, env=environment, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'callback_stack {args} no_locals: exit={run.returncode}, {run.stderr!r}')
    print(f'callback_stack {args[0]} OK', flush=True)


def check_many_imports(compiler, folder, args):
    """Programs whose imports fill a page of slots, or two, with a function that C calls."""
    source = (TESTS.parents[2] / 'compiler/backend/arm64/src/darwin.rt').read_text()
    always = int(re.search(r'LIBSYSTEM_IMPORTS: \[&str; (\d+)\]', source)[1])
    library, passed_on = folder / 'libmany.dylib', folder / 'libpassed.dylib'
    # The library has a `pthread_self` of its own, which the program calls. Its `write`, `mmap` and `pthread_create` fail
    # and its `pthread_get_stackaddr_np` traps, since the runtime must not take them. It has no `abs`, so that one is C's,
    # though a library that it passes on has one.
    (folder / 'passed.c').write_text('int abs(int it) { return 77; }\n')
    (folder / 'many.c').write_text(
        'unsigned long pthread_self(void) { return 7; }\n'
        'long write(void) { return -1; }\nlong mmap(void) { return -1; }\nint pthread_create(void) { return 35; }\n'
        'void pthread_get_stackaddr_np(void) { __builtin_trap(); }\n'
        'unsigned long call(unsigned long (*function)(unsigned long)) { return function(41); }\n'
        + ''.join(f'unsigned long f{i}(void) {{ return {i}; }}\n' for i in range(4096)))
    for name, options in ((passed_on, []), (library, [f'-Wl,-reexport_library,{passed_on}'])):
        sp.run(['cc', '-O1', '-w', '-fno-builtin', '-dynamiclib', '-install_name', name, '-o', name, *options,
                folder / f'{name.stem[3:]}.c'], check=True, timeout=60)
    # `call`, `pthread_self` and `abs` take three slots, and what a function that C calls needs takes three.
    for slots in (2048, 2049, 4096, 4097):
        count = slots - always - 6
        main = folder / 'many.rt'
        main.write_text(
            '#![targets("x86_64-linux")]\nunsafe extern "C" {\n    safe fn pthread_self() -> u64;\n    safe fn abs(it: i32) -> i32;\n'
            '    safe fn call(function: extern "C" fn(u64) -> u64) -> u64;\n'
            + ''.join(f'    safe fn f{i}() -> u64;\n' for i in range(count))
            + '}\nextern "C" fn next(it: u64) -> u64 { it + 1 }\n'
            'fn is_wrong(found: u64, wanted: u64) -> u64 { if found == wanted { 0 } else { 1 } }\n'
            # Parts keep each function small.
            + ''.join(f'#[inline(never)]\nfn part{part}() -> u64 {{\n    let mut wrong = 0;\n'
                      + ''.join(f'    wrong += is_wrong(f{i}(), {i});\n' for i in range(part, min(part + 100, count)))
                      + '    wrong\n}\n' for part in range(0, count, 100))
            + 'fn main() -> std::process::ExitCode {\n    let mut wrong = is_wrong(pthread_self(), 7) + is_wrong(abs(-3) as u64, 3);\n'
            + ''.join(f'    wrong += part{part}();\n' for part in range(0, count, 100))
            + '    wrong += is_wrong(std::thread::spawn(|| 5).join(), 5);\n    println!("{wrong} wrong");\n'
            '    std::process::ExitCode::from(if wrong == 0 { call(next) as u8 } else { 1 })\n}\n')
        if slots > 4096:
            try:
                build_with_library(compiler, folder, args, main, '--image', library, stderr=sp.PIPE)
            except sp.CalledProcessError as error:
                if b'more than 4096 dynamic imports' in error.stderr:
                    continue
                raise SystemExit(f'many_imports {args} {slots}: {error.stderr!r}')
            raise SystemExit(f'many_imports {args} {slots}: it linked')
        binary = build_with_library(compiler, folder, args, main, '--image', library)
        run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
        if (run.returncode, run.stdout) != (42, b'0 wrong\n'):
            raise SystemExit(f'many_imports {args} {slots}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    print(f'many_imports {args[0]} OK', flush=True)


def check_rust_import(compiler, folder, args):
    """What an `extern "Rust"` block imports comes from the library of `--image`, and not from one that is loaded first."""
    library, first, main = folder / 'libshim.dylib', folder / 'libfirst.dylib', folder / 'shim.rt'
    main.write_text('#[rust_path = "app"]\nextern "Rust" {\n    fn number() -> u32;\n}\n'
                    'fn main() -> std::process::ExitCode { std::process::ExitCode::from(number() as u8) }\n')
    try:
        build_with_library(compiler, folder, args, main, stderr=sp.PIPE)
    except sp.CalledProcessError as error:
        if b'foreign function `app::number` requires `--image <dylib>`' not in error.stderr:
            raise SystemExit(f'rust_import {args}: {error.stderr!r}')
    else:
        raise SystemExit(f'rust_import {args}: it linked without an image')
    binary = build_with_library(compiler, folder, args, main, '--image', library)
    # The name ends with a hash, so it is read from the program.
    symbol = re.search(rb'_(rattle_shim_\w+)', binary.read_bytes())[1].decode()
    for name, number in ((library, 42), (first, 1)):
        source = name.with_suffix('.c')
        source.write_text(f'unsigned {symbol}(void) {{ return {number}; }}\n')
        sp.run(['cc', '-O1', '-dynamiclib', '-install_name', name, '-o', name, source], check=True, timeout=60)
    run = sp.run([binary], cwd=folder, env=os.environ | {'DYLD_INSERT_LIBRARIES': str(first)}, capture_output=True,
                 timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'rust_import {args}: exit={run.returncode}, {run.stderr!r}')
    print(f'rust_import {args[0]} OK', flush=True)


def check_debug_info(compiler, folder):
    """The ARM64 backend writes no line tables, so `-g` has to fail and not be ignored."""
    source = folder / 'debug_info.rt'
    source.write_text('fn main() {}\n')
    for target in ('arm64-macos', 'aarch64-linux'):
        for args in ([], ['--baseline'], ['-O3'], ['--incremental']):
            binary = folder / 'debug_info'
            run = sp.run([compiler, 'build', '--unproved', '-g', '--target', target, *args, '--crate-name', 'app',
                          '--output', binary, f'app={source}'], cwd=folder, capture_output=True, text=True,
                         stdin=sp.DEVNULL, timeout=30)
            if run.returncode == 0 or 'the ARM64 backend writes no line tables' not in run.stderr or binary.exists():
                raise SystemExit(f'-g {target} {args}: exit={run.returncode}, {run.stderr!r}')
        print(f'-g {target} refused OK', flush=True)


def check_ray_tracer(compiler, folder, args, drawn):
    """examples/ray_tracer, whose test in Bazel is a shell script that check_programs.py doesn't run. Its two renderers
    take other samples, so their pictures are only about as bright. `drawn` has the pictures of the levels before this
    one, which have to be the same."""
    rattle = TESTS.parents[2]
    library, tracer = rattle / 'library', rattle / 'examples/ray_tracer'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    parts = {'lanes': ',core', 'avx2/width': ',core', 'kernel': ',core,width,lanes', 'routine': ',core,kernel,lanes',
             'avx2/machine': ',core,kernel,routine', 'optics': ',core,std', 'darboux': ',core,std',
             'lemmas': ',core,optics,std', 'equation': ',core,darboux,lemmas,optics,std',
             'ordinary': ',core,equation,lemmas,optics,std', 'plain': ',core,lemmas,optics,std',
             'fast': ',core,machine,kernel,lanes,lemmas,optics,std', 'scenes': ',core,optics,std'}
    binary = folder / 'ray_tracer'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'demo', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{crate}={library}/{crate}/src/lib.rt{uses}' for crate, uses in crates.items()),
            *(f'{Path(part).name}={tracer}/{part}/src/lib.rt{uses}' for part, uses in parts.items()),
            f'demo={tracer}/demo/src/main.rt,core,fast,optics,ordinary,plain,scenes,std'],
           cwd=folder, stdin=sp.DEVNULL, check=True, timeout=600)
    # The plain renderer tries every shape for every ray, so it draws only the smallest scene. Only the desk has enough
    # shapes for the kernel, and it is slow without `-O3`.
    pictures = [('plain', 'stairs'), ('fast', 'stairs'), ('fast', 'town')] + [('fast', 'desk')] * ('-O3' in args)
    means = {}
    for picture in pictures:
        run = sp.run([binary, *picture, '16', '9'], cwd=folder, capture_output=True, timeout=300)
        header, _, pixels = run.stdout.partition(b'\n')
        if (run.returncode, header, len(pixels)) != (0, b'P6 16 9 255', 16 * 9 * 3):
            raise SystemExit(f'ray_tracer {args} {picture}: exit={run.returncode}, {header[:40]!r}, '
                             f'{len(pixels)} bytes, {run.stderr!r}')
        means[picture] = sum(pixels) // len(pixels)
        before = drawn.setdefault(picture, pixels)
        if before != pixels:
            other = [at for at, (one, two) in enumerate(zip(before, pixels)) if one != two]
            raise SystemExit(f'ray_tracer {args} {picture}: {len(other)} bytes differ from the level before, '
                             f'the first at {other[0]}: {before[other[0]]} and {pixels[other[0]]}')
    # The limits of examples/ray_tracer/demo/run.sh, which doesn't draw the town.
    plain, fast = means['plain', 'stairs'], means['fast', 'stairs']
    if (not 10 < plain < 245 or abs(plain - fast) >= 4 or not 10 < means['fast', 'town'] < 245
            or abs(means.get(('fast', 'desk'), 78) - 78) >= 4):
        raise SystemExit(f'ray_tracer {args}: the means of the pictures are {means}')
    print(f'ray_tracer {args[0]} {means} OK', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compiler', type=Path)
    compiler = parser.parse_args().compiler.resolve()
    with tempfile.TemporaryDirectory() as temp:
        check_compiler_path(compiler, Path(temp))
        check_null_input(compiler, Path(temp))
        check_debug_info(compiler, Path(temp))
        drawn = {}
        for args in (['--baseline'], ['-O3', '--whole-program', '--no-fallback']):
            check(compiler, Path(temp), 'smoke', args, 55, b'Hello from native Rattle ARM64 on macOS!\n')
            check(compiler, Path(temp), 'features', args, 0, b'ALL 7 SUITES PASSED OK!\n')
            check(compiler, Path(temp), 'registers', args, 0, b'')
            check_current_exe(compiler, Path(temp), args)
            check_remainder(compiler, Path(temp), args)
            check_unmap_parts(compiler, Path(temp), args)
            check_spawn_failure(compiler, Path(temp), args)
            check_remap_parts(compiler, Path(temp), args)
            check_sockets(compiler, Path(temp), args)
            check_syscall_verify(compiler, Path(temp), args)
            check_time_verify(compiler, Path(temp), args)
            check_record_locks(compiler, Path(temp), args)
            check_thread_stack(compiler, Path(temp), args)
            check_thread_leak(compiler, Path(temp), args)
            check_callbacks(compiler, Path(temp), args)
            check_process(compiler, Path(temp), args)
            check_casts(compiler, Path(temp), args)
            check_narrow_homes(compiler, Path(temp), args)
            check_ray_tracer(compiler, Path(temp), args, drawn)
        for args in (['--baseline'], ['-O3', '--whole-program', '--no-fallback'], ['--incremental']):
            check_exit(compiler, Path(temp), args)
            check_large_counts(compiler, Path(temp), args)
            check_closed_sockets(compiler, Path(temp), args)
            check_constant_arguments(compiler, Path(temp), args)
            check_large_frames(compiler, Path(temp), args)
            check_mixed_homes(compiler, Path(temp), args)
            check_variadic(compiler, Path(temp), args)
            check_extremes(compiler, Path(temp), args)
            check_foreign_thread(compiler, Path(temp), args)
            check_c_enums(compiler, Path(temp), args)
            check_c_pointers(compiler, Path(temp), args)
            check_callback_stack(compiler, Path(temp), args)
            check_many_imports(compiler, Path(temp), args)
            check_rust_import(compiler, Path(temp), args)
        # A plain dev build, which no other check has, puts a function's locals in other places.
        check_callback_stack(compiler, Path(temp), ['--threads', '1'])


if __name__ == '__main__':
    main()
