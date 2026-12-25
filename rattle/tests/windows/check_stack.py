#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""check_stack.py EXE... reads the code of each program for Windows with `objdump -d` (binutils) and fails if an instruction
reads or writes memory below the stack pointer. Windows has no red zone: it may overwrite that memory at any moment.
check_stack.py --self-test OUT writes a small program with each kind of access into the folder OUT, and requires that this
script finds each one and lets the code beside it pass.
With `--o3`, a program is skipped if a crate in it was compiled with `--baseline` for Linux, which that generator's way of
opening a frame shows. The tests don't use it, since both generators' code for Windows has to pass.

An access is one of these:
- its operand is `rsp` with a negative displacement, as in `mov [rsp-8], rbp` (with an index as well, as in `[rsp+rdi-1]`, it
  may be above `rsp`, and usually is, so the script lets it pass);
- its operand is another register that holds an address below `rsp`, since `lea reg, [rsp-N]` or `mov reg, rsp` and `sub reg, N`
  gave it one and `rsp` has not moved below it since.
Computing such an address is allowed, and so are `push` and `call`, which lower `rsp` as they store. The script follows
registers only down one stretch of code, up to the next `jmp` or `ret`: it is a test, not a proof."""
import os, re, struct, subprocess, sys

LINE = re.compile(r'^\s*([0-9a-f]+):\t(?:[0-9a-f]{2} )+\s*\t(\S+)\s*(.*)$')
MEMORY = re.compile(r'\[([^\]]*)\]')
WIDE = ['rax', 'rcx', 'rdx', 'rbx', 'rsp', 'rbp', 'rsi', 'rdi'] + [f'r{n}' for n in range(8, 16)]
PREFIXES = {'lock', 'rep', 'repz', 'repnz', 'bnd', 'notrack', 'data16'}

def parts(name):
    """The names of the whole register that `name` is a part of, as `rax` for `al`."""
    if name in WIDE:
        return name
    if re.fullmatch(r'r\d+[bwd]', name):
        return name[:-1]
    core = name[1:] if name.startswith('e') and len(name) == 3 else name
    for wide in WIDE[:8]:
        if core == wide[1:] or core in (wide[1:] + 'l', wide[1] + 'l', wide[1] + 'h'):
            return wide
    return None

def address(text):
    """An operand's base, whether it has an index, and its displacement."""
    base, indexed, displacement = None, False, 0
    for sign, term in re.findall(r'([+-]?)([^+-]+)', text):
        if re.fullmatch(r'0x[0-9a-f]+|\d+', term):
            displacement += int(term, 0) * (-1 if sign == '-' else 1)
        elif base is None and '*' not in term:
            base = term
        else:
            indexed = True
    return base, indexed, displacement

def number(text):
    if not re.fullmatch(r'-?(0x[0-9a-f]+|\d+)', text):
        return None
    value = int(text, 0)
    return value - (1 << 64) if value >= 1 << 63 else value

def accesses(lines):
    """Gives the lines that touch memory below `rsp`."""
    held = {}  # how far above `rsp` the address in a register is
    for where, name, rest in lines:
        while name in PREFIXES and rest:
            name, _, rest = rest.partition(' ')
            rest = rest.strip()
        rest = re.sub(r'\s*(#|<).*$', '', rest)
        operands = re.split(r',(?![^\[]*\])', rest) if rest else []
        memory = MEMORY.search(rest)
        base, indexed, displacement = address(memory.group(1)) if memory else (None, False, 0)
        place = None
        if base == 'rsp' and not indexed:
            place = displacement
        elif base in held and not indexed:
            place = held[base] + displacement
        if place is not None and place < 0 and name != 'lea' and not name.startswith('nop'):
            yield where, name, rest
        if name in ('jmp', 'ret', 'ud2', 'int3', 'hlt'):
            held = {}
            continue
        if name.startswith('call'):
            held = {}
            continue
        if name in ('push', 'pop'):
            move = -8 if name == 'push' else 8
            held = {r: at - move for r, at in held.items()}
            if name == 'pop':
                held.pop(parts(operands[0]) or '', None)
            continue
        if not operands or name.startswith(('cmp', 'test', 'ucomis', 'comis', 'bt ', 'j')):
            continue
        target = operands[0] if operands[0] in WIDE else None
        known = None
        amount = number(operands[1]) if len(operands) == 2 else None
        if target and name == 'lea':
            known = None if indexed else place
        elif target and name == 'mov' and len(operands) == 2:
            known = 0 if operands[1] == 'rsp' else held.get(operands[1])
        elif target and name in ('add', 'sub') and amount is not None:
            start = 0 if target == 'rsp' else held.get(target)
            known = None if start is None else start + (amount if name == 'add' else -amount)
        if target == 'rsp':
            if known is not None:
                held = {r: at - known for r, at in held.items()}
            elif name == 'lea' and base and not indexed:
                held = {base: -displacement}
            elif name == 'mov' and operands[1] in WIDE:
                held = {operands[1]: 0}
            else:
                held = {}
        elif known is not None:
            held[target] = known
        else:
            for operand in operands if name in ('xchg', 'xadd', 'cmpxchg') else operands[:1]:
                held.pop(parts(operand) or '', None)
            if name in ('mul', 'div', 'idiv', 'cqo', 'cdq', 'cpuid', 'rdtsc', 'xgetbv') or (name == 'imul' and len(operands) == 1):
                for register in ('rax', 'rdx', 'rcx', 'rbx') if name == 'cpuid' else ('rax', 'rdx'):
                    held.pop(register, None)
            if name in ('cmpxchg', 'syscall'):
                held.pop('rax', None)

def disassembled(path):
    shown = subprocess.run(['objdump', '-d', '-w', '-M', 'intel', '-z', path],
                           check=True, capture_output=True, text=True, env={**os.environ, 'LC_ALL': 'C'}).stdout
    lines = []
    for line in shown.splitlines():
        found = LINE.match(line)
        if found:
            lines.append((int(found.group(1), 16), found.group(2), found.group(3).strip()))
    return lines

def is_baseline(lines):
    """Whether a function saves `rbp` below `rsp` and takes that address, as only the baseline generator's for Linux do."""
    return any(first[1:] == ('mov', 'QWORD PTR [rsp-0x8],rbp') and second[1:] == ('lea', 'rbp,[rsp-0x8]')
               for first, second in zip(lines, lines[1:]))

def judge(path, only_o3):
    lines = disassembled(path)
    if not lines:
        print(f'FAIL {path}: objdump shows no code'); return False
    if only_o3 and is_baseline(lines):
        print(f'SKIP {path}: it has functions of the baseline generator for Linux'); return True
    found = list(accesses(lines))
    for where, name, rest in found[:20]:
        print(f'FAIL {path}: {where:#x}: {name} {rest}: this memory is below rsp')
    if len(found) > 20:
        print(f'FAIL {path}: and {len(found) - 20} more')
    if not found:
        print(f'OK   {path}: none of {len(lines)} instructions touches memory below rsp')
    return not found

# ## Planted accesses

RET = bytes.fromhex('c3')
PLANTED = [  # the code, and how many accesses it has
    ('a store below rsp', '48896c24f8', 1),                            # mov [rsp-8], rbp
    ('a load below rsp', '488b4424f0', 1),                             # mov rax, [rsp-16]
    ('a store with a long displacement', '48898424 70ffffff', 1),      # mov [rsp-144], rax
    ('a store through lea', '488d4424f0 488908', 1),                   # lea rax, [rsp-16]; mov [rax], rcx
    ('a store through mov and sub', '4889e2 4883ea08 488902', 1),      # mov rdx, rsp; sub rdx, 8; mov [rdx], rax
    ('a frame that is closed too early', '488d6508 488b6d00', 1),       # lea rsp, [rbp+8]; mov rbp, [rbp]
    ('a frame that is closed in order', '488d6500 488b2c24 488d642408', 0),  # lea rsp, [rbp]; mov rbp, [rsp]; lea rsp, [rsp+8]
    ('an arithmetic operand', '48034424f8', 1),                        # add rax, [rsp-8]
    ('a store before rsp moves', '488d4424f0 488908 4889c4', 1),       # lea rax, [rsp-16]; mov [rax], rcx; mov rsp, rax
    ('a store after rsp moves', '488d4424f0 4889c4 488908', 0),        # lea rax, [rsp-16]; mov rsp, rax; mov [rax], rcx
    ('a store after sub', '488d4424f0 4883ec10 488908', 0),            # lea rax, [rsp-16]; sub rsp, 16; mov [rax], rcx
    ('a store at rsp', '48890424', 0),                                 # mov [rsp], rax
    ('push', '55', 0),
    ('an address only', '488d4424f0 4839f8', 0),                       # lea rax, [rsp-16]; cmp rax, rdi
    ('a register that was replaced', '488d4424f0 4889f8 488908', 0),   # lea rax, [rsp-16]; mov rax, rdi; mov [rax], rcx
]

def program(code):
    """The least PE that objdump reads: headers and one section of code."""
    size = (len(code) + 511) // 512 * 512
    header = b'MZ' + bytes(58) + struct.pack('<I', 64)
    header += b'PE\0\0' + struct.pack('<HHIIIHH', 0x8664, 1, 0, 0, 0, 240, 0x22)
    header += struct.pack('<HBBIIIII', 0x20b, 0, 0, size, 0, 0, 0x1000, 0x1000)
    header += struct.pack('<QII', 0x140000000, 0x1000, 0x200) + struct.pack('<HHHHHHI', 6, 0, 0, 0, 6, 0, 0)
    header += struct.pack('<IIIHH', 0x2000, 0x200, 0, 3, 0x100) + struct.pack('<QQQQII', 1 << 20, 4096, 1 << 20, 4096, 0, 16) + bytes(128)
    header += struct.pack('<8sIIIIIIHHI', b'.text', len(code), 0x1000, size, 0x200, 0, 0, 0, 0, 0x60000020)
    return header.ljust(512, b'\0') + code.ljust(size, b'\xcc')

def self_test(out):
    os.makedirs(out, exist_ok=True)
    fine = True
    for number, (name, code, count) in enumerate(PLANTED):
        path = os.path.join(out, f'planted_{number}.exe')
        with open(path, 'wb') as file:
            file.write(program(bytes.fromhex(code) + RET))
        found = len(list(accesses(disassembled(path))))
        if found != count:
            print(f'FAIL {name}: found {found} accesses below rsp, wanted {count}'); fine = False
    if fine:
        print(f'OK   check_stack.py finds the {sum(1 for _, _, count in PLANTED if count)} planted accesses, and lets {sum(1 for _, _, count in PLANTED if not count)} other pieces of code pass')
    return fine

if __name__ == '__main__':
    arguments = sys.argv[1:]
    if arguments[:1] == ['--self-test'] and len(arguments) == 2:
        sys.exit(0 if self_test(arguments[1]) else 1)
    only_o3 = arguments[:1] == ['--o3']
    files = arguments[1:] if only_o3 else arguments
    if not files:
        print(__doc__); sys.exit(2)
    sys.exit(0 if all([judge(path, only_o3) for path in files]) else 1)
