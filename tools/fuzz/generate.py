#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Write a random small program that both rustc and Rattle's Rust dialect should accept.

    python3 tools/fuzz/generate.py SEED

The same seed gives the same program. The program ends by itself and prints its state. One seed in five may panic (overflow,
division by zero, bad index, `unwrap` of `None`); the others cannot. The text has no `#![dialect(Rust)]` line: run.py adds it.
"""
import random
import sys

INTS = {"i8": 8, "i16": 16, "i32": 32, "i64": 64, "u8": 8, "u16": 16, "u32": 32, "u64": 64}
MAX_VEC = 12


class Scope:
    """The names that an expression may read here."""

    def __init__(self):
        self.scalars = []  # (text, type, may be assigned)
        self.arrays = []   # (name, type, length)
        self.vecs = []     # (name, type)
        self.structs = []  # (name, index of the struct, is a `&mut`)
        self.enums = []    # (name, index of the enum, may be assigned)

    def copy(self):
        other = Scope()
        for key, value in vars(self).items():
            setattr(other, key, list(value))
        return other


class Generator:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.risky = self.rng.random() < 0.2
        self.names = 0
        self.structs = []  # [(field, type)], the last field "arr" is [type; 3]
        self.enums = []    # [(variant, kind, [types])]
        self.helpers = []  # (name, [types of scalars], struct by value, struct by &mut, enum, return type)

    def name(self, prefix):
        self.names += 1
        return f"{prefix}{self.names}"

    def chance(self, p):
        return self.rng.random() < p

    def ty(self):
        return self.rng.choice(list(INTS))

    # Expressions

    def literal(self, t):
        bits, signed = INTS[t], t[0] == "i"
        low = -(1 << (bits - 1)) if signed else 0
        high = (1 << (bits - 1)) - 1 if signed else (1 << bits) - 1
        pick = self.rng.randrange(6)
        if pick == 0:
            return f"{t}::MAX" if not signed or self.chance(0.5) else f"{t}::MIN"
        if pick == 1:
            value = self.rng.randint(low, high)
        elif pick == 2:
            value = (1 << self.rng.randrange(bits)) + self.rng.randint(-1, 1)
        else:
            value = self.rng.randint(-9 if signed else 0, 9)
        value = max(low, min(high, value))
        if value == low and signed:
            return f"{t}::MIN"
        return f"({value}{t})" if value < 0 else f"{value}{t}"

    def index(self, scope, length, depth):
        t = self.ty()
        return f"((({self.expr(scope, t, depth)}) as usize) % {length})"

    def place(self, scope, depth):
        """A value that is read from the state, with its type."""
        found = [(text, t) for text, t, _ in scope.scalars]
        for name, t, length in scope.arrays:
            found.append((f"{name}[{self.rng.randrange(length)}]", t))
        for name, k, _ in scope.structs:
            for field, t in self.structs[k]:
                text = f"{name}.{field}[{self.rng.randrange(3)}]" if field == "arr" else f"{name}.{field}"
                found.append((text, t))
        if depth > 0:
            for name, t, length in scope.arrays:
                found.append((f"{name}[{self.index(scope, length, depth - 1)}]", t))
            for name, t in scope.vecs:
                at = self.index(scope, MAX_VEC, depth - 1)
                if self.chance(0.5):
                    found.append((f"{name}.get({at}).copied().unwrap_or({self.literal(t)})", t))
                else:
                    found.append((f"(if {name}.is_empty() {{ {self.literal(t)} }} else {{ {name}[{at} % {name}.len()] }})", t))
                found.append((f"({name}.len() as {t})", t))
        return self.rng.choice(found) if found else None

    def atom(self, scope, t, depth):
        if self.chance(0.75):
            picked = self.place(scope, depth)
            if picked:
                text, other = picked
                return text if other == t else f"(({text}) as {t})"
        return self.literal(t)

    def expr(self, scope, t, depth):
        if depth <= 0 or self.chance(0.3):
            return self.atom(scope, t, depth)
        d = depth - 1
        a, b = self.expr(scope, t, d), self.expr(scope, t, d)
        bits = INTS[t]
        kind = self.rng.randrange(13)
        if kind == 0:
            return f"({a}).wrapping_{self.rng.choice(['add', 'sub', 'mul'])}({b})"
        if kind == 1:
            op = self.rng.choice(["add", "sub", "mul", "div", "rem"])
            return f"({a}).checked_{op}({b}).unwrap_or({self.atom(scope, t, d)})"
        if kind == 2:
            return f"(({a}) {self.rng.choice(['&', '|', '^'])} ({b}))"
        if kind == 3:
            amount = f"((({b}) as u32) % {bits})"
            if self.chance(0.5):
                return f"(({a}) {self.rng.choice(['<<', '>>'])} {amount})"
            method = self.rng.choice(["wrapping_shl", "wrapping_shr", "rotate_left", "rotate_right"])
            return f"({a}).{method}(({b}) as u32)"
        if kind == 4:
            # Neither 0 nor -1, so neither a division by zero nor MIN / -1.
            divisor = self.rng.choice([1, 2, 3, 5, 7, 10, 16, 100] + ([-2, -3, -7] if t[0] == "i" else []))
            text = f"({divisor}{t})" if divisor < 0 else f"{divisor}{t}"
            return f"(({a}) {self.rng.choice(['/', '%'])} {text})"
        if kind == 5:
            # Plain operators on small values, which the overflow checks see and let through.
            op = self.rng.choice(["+", "*", "-"])
            if op == "-" and t[0] == "u":
                return f"((({a}) | 8{t}) - (({b}) & 7{t}))"
            return f"((({a}) & 7{t}) {op} (({b}) & 7{t}))"
        if kind == 6:
            return f"({a}).saturating_{self.rng.choice(['add', 'sub', 'mul'])}({b})"
        if kind == 7:
            return f"(if {self.cond(scope, d)} {{ {a} }} else {{ {b} }})"
        if kind == 8:
            return self.rng.choice([f"(!({a}))", f"({a}).wrapping_neg()", f"(({a}).count_ones() as {t})"])
        if kind == 9:
            return f"({a}).{self.rng.choice(['min', 'max'])}({b})"
        if kind == 10:
            other = self.ty()
            return f"(({self.expr(scope, other, d)}) as {t})"
        if kind == 11:
            return f"({a}).overflowing_{self.rng.choice(['add', 'sub', 'mul'])}({b}).0"
        return f"({a}).wrapping_pow((({b}) as u32) % 8)"

    def risky_expr(self, scope, t):
        """An expression that panics for some values."""
        a, b = self.expr(scope, t, 1), self.expr(scope, t, 1)
        pick = self.rng.randrange(4)
        if pick == 0:
            return f"(({a}) {self.rng.choice(['+', '-', '*'])} ({b}))"
        if pick == 1:
            return f"(({a}) {self.rng.choice(['/', '%'])} ({b}))"
        if pick == 2:
            return f"({a}).checked_{self.rng.choice(['add', 'sub', 'mul'])}({b}).unwrap()"
        indexed = [(n, other) for n, other, _ in scope.arrays] + scope.vecs
        if not indexed:
            return f"(({a}) + ({b}))"
        name, other = self.rng.choice(indexed)
        return f"({name}[(({a}) as usize) % 16] as {t})"

    def cond(self, scope, depth):
        t = self.ty()
        kind = self.rng.randrange(7 if depth > 0 else 3)
        a, b = self.expr(scope, t, depth - 1), self.expr(scope, t, depth - 1)
        if kind < 3:
            return f"(({a}) {self.rng.choice(['<', '<=', '>', '>=', '==', '!='])} ({b}))"
        if kind == 3:
            return f"({self.cond(scope, depth - 1)} {self.rng.choice(['&&', '||'])} {self.cond(scope, depth - 1)})"
        if kind == 4:
            return f"(!{self.cond(scope, depth - 1)})"
        if kind == 5:
            return f"({a}).checked_{self.rng.choice(['add', 'sub', 'mul', 'div'])}({b}).is_none()"
        return f"({a}).overflowing_{self.rng.choice(['add', 'sub', 'mul'])}({b}).1"

    # Values of structs and enums

    def struct_value(self, scope, k):
        fields = []
        for field, t in self.structs[k]:
            if field == "arr":
                fields.append(f"arr: [{', '.join(self.expr(scope, t, 1) for _ in range(3))}]")
            else:
                fields.append(f"{field}: {self.expr(scope, t, 2)}")
        return f"S{k} {{ {', '.join(fields)} }}"

    def enum_value(self, scope, k):
        variant, kind, types = self.rng.choice(self.enums[k])
        values = [self.expr(scope, t, 2) for t in types]
        if kind == "unit":
            return f"E{k}::{variant}"
        if kind == "tuple":
            return f"E{k}::{variant}({', '.join(values)})"
        return f"E{k}::{variant} {{ x: {values[0]}, y: {values[1]} }}"

    # Statements. `loops` holds (label, may `break` without a value), `ret` the return type of a helper.

    def block(self, scope, depth, loops, ret, count):
        inner = scope.copy()
        lines = []
        for _ in range(count):
            lines += self.statement(inner, depth, loops, ret)
        return lines

    def nested(self, lines):
        return ["    " + line for line in lines]

    def statement(self, scope, depth, loops, ret):
        rng = self.rng
        if self.risky and self.chance(0.06):
            targets = [(text, t) for text, t, mutable in scope.scalars if mutable]
            if targets:
                text, t = rng.choice(targets)
                return [f"{text} = {self.risky_expr(scope, t)};"]
        kinds = ["assign", "assign", "assign", "compound", "let", "print", "struct", "enum", "array", "vec"]
        if depth > 0:
            kinds += ["if", "if", "match_int", "match_enum", "match_checked", "for", "while", "loop", "iterate", "call", "call"]
        if loops:
            kinds += ["jump"]
        if ret and depth < 2:
            kinds += ["return"]
        kind = rng.choice(kinds)
        d = depth - 1
        mutable = [(text, t) for text, t, may in scope.scalars if may]

        if kind == "assign" and mutable:
            text, t = rng.choice(mutable)
            return [f"{text} = {self.expr(scope, t, 3)};"]
        if kind == "compound" and mutable:
            text, t = rng.choice(mutable)
            value = self.expr(scope, t, 2)
            if self.chance(0.5):
                return [f"{text} {rng.choice(['^=', '&=', '|='])} {value};"]
            return [f"{text} = {text}.wrapping_{rng.choice(['add', 'sub', 'mul'])}({value});"]
        if kind == "let":
            t, name = self.ty(), self.name("v")
            line = f"let mut {name}: {t} = {self.expr(scope, t, 3)};"
            scope.scalars.append((name, t, True))
            return [line]
        if kind == "print":
            picked = [p for p in (self.place(scope, 1) for _ in range(rng.randint(1, 4))) if p]
            if picked:
                holes = " ".join("{}" for _ in picked)
                return [f'println!("p{self.name("")} {holes}", {", ".join(text for text, _ in picked)});']
        if kind == "struct" and scope.structs:
            name, k, is_ref = rng.choice(scope.structs)
            target = f"*{name}" if is_ref else name
            pick = rng.randrange(4)
            if pick == 0:
                return [f"{target} = {self.struct_value(scope, k)};"]
            same = [(n, r) for n, other, r in scope.structs if other == k and n != name]
            if pick == 1 and same:
                source, source_ref = rng.choice(same)
                return [f"{target} = {'*' if source_ref else ''}{source};"]
            field, t = rng.choice(self.structs[k])
            value = self.expr(scope, t, 3)
            if field == "arr":
                return ["{", f"    let at = {self.index(scope, 3, 1)};", f"    let value = {value};",
                        f"    {name}.arr[at] = value;", "}"]
            return [f"{name}.{field} = {value};"]
        if kind == "enum":
            targets = [(n, k) for n, k, may in scope.enums if may]
            if targets:
                name, k = rng.choice(targets)
                return [f"{name} = {self.enum_value(scope, k)};"]
        if kind == "array" and scope.arrays:
            name, t, length = rng.choice(scope.arrays)
            if self.chance(0.2):
                return ["{", f"    let i = {self.index(scope, length, 1)};", f"    let j = {self.index(scope, length, 1)};",
                        f"    {name}.swap(i, j);", "}"]
            return ["{", f"    let at = {self.index(scope, length, 2)};", f"    let value = {self.expr(scope, t, 3)};",
                    f"    {name}[at] = value;", "}"]
        if kind == "vec" and scope.vecs:
            return self.vec_statement(scope, *rng.choice(scope.vecs))
        if kind == "if":
            lines = [f"if {self.cond(scope, 2)} {{"] + self.nested(self.block(scope, d, loops, ret, rng.randint(1, 3)))
            if self.chance(0.3):
                lines += [f"}} else if {self.cond(scope, 2)} {{"] + self.nested(self.block(scope, d, loops, ret, rng.randint(1, 2)))
            if self.chance(0.5):
                lines += ["} else {"] + self.nested(self.block(scope, d, loops, ret, rng.randint(1, 2)))
            return lines + ["}"]
        if kind == "match_int":
            t = self.ty()
            modulus = rng.randint(4, 9)
            low = -(modulus - 1) if t[0] == "i" else 0
            cut = rng.randint(2, modulus - 1)
            arms = [f"0{t}", f"1{t} if {self.cond(scope, 1)}", f"{cut}{t}..={modulus}{t}", f"1{t} | {cut}{t}", "_"]
            if low < 0:
                arms.insert(0, f"{low}{t}..=-1{t}")
            lines = [f"match ({self.expr(scope, t, 2)}) % {modulus}{t} {{"]
            for arm in arms:
                lines += [f"    {arm} => {{"] + self.nested(self.nested(self.block(scope, d, loops, ret, 1))) + ["    }"]
            return lines + ["}"]
        if kind == "match_enum" and scope.enums:
            name, k, _ = rng.choice(scope.enums)
            lines = [f"match {name} {{"]
            for variant, shape, types in self.enums[k]:
                binds = [self.name("b") for _ in types]
                inner = scope.copy()
                inner.scalars += [(b, t, False) for b, t in zip(binds, types)]
                pattern = f"E{k}::{variant}"
                if shape == "tuple":
                    pattern += f"({', '.join(binds)})"
                elif shape == "named":
                    pattern += f" {{ x: {binds[0]}, y: {binds[1]} }}"
                if types and self.chance(0.35):
                    lines += [f"    {pattern} if {self.cond(inner, 1)} => {{"]
                    lines += self.nested(self.nested(self.block(inner, d, loops, ret, 1))) + ["    }"]
                lines += [f"    {pattern} => {{"] + self.nested(self.nested(self.block(inner, d, loops, ret, 2))) + ["    }"]
            return lines + ["}"]
        if kind == "match_checked":
            t, bind = self.ty(), self.name("b")
            op = rng.choice(["add", "sub", "mul", "div", "rem"])
            inner = scope.copy()
            inner.scalars.append((bind, t, False))
            lines = [f"match ({self.expr(scope, t, 2)}).checked_{op}({self.expr(scope, t, 2)}) {{", f"    Some({bind}) => {{"]
            lines += self.nested(self.nested(self.block(inner, d, loops, ret, 2))) + ["    }", "    None => {"]
            return lines + self.nested(self.nested(self.block(scope, d, loops, ret, 1))) + ["    }", "}"]
        if kind == "for":
            label, var = f"'l{self.name('')}", self.name("i")
            inner = scope.copy()
            inner.scalars.append((var, "u32", False))
            backwards = self.chance(0.2)
            span = f"0u32..{rng.randint(1, 5)}u32"
            span = f"({span}).rev()" if backwards else span
            lines = [f"{label}: for {var} in {span} {{"]
            return lines + self.nested(self.block(inner, d, loops + [(label, True)], ret, rng.randint(1, 3))) + ["}"]
        if kind == "while":
            label, var = f"'l{self.name('')}", self.name("c")
            inner = scope.copy()
            inner.scalars.append((var, "u32", False))
            extra = f" && {self.cond(scope, 1)}" if self.chance(0.3) else ""
            body = [f"{var} += 1;"] + self.block(inner, d, loops + [(label, True)], ret, rng.randint(1, 3))
            return [f"let mut {var}: u32 = 0;", f"{label}: while {var} < {rng.randint(1, 5)}{extra} {{"] + self.nested(body) + ["}"]
        if kind == "loop":
            label, var, result, t = f"'l{self.name('')}", self.name("c"), self.name("v"), self.ty()
            inner = scope.copy()
            inner.scalars.append((var, "u32", False))
            # The exit comes first, so that a `continue` cannot run past it.
            body = [f"{var} += 1;", f"if {var} > {rng.randint(1, 4)} {{", f"    break {label} {self.expr(inner, t, 2)};", "}"]
            body += self.block(inner, d, loops + [(label, False)], ret, rng.randint(1, 3))
            lines = [f"let mut {var}: u32 = 0;", f"let mut {result}: {t} = {label}: loop {{"] + self.nested(body) + ["};"]
            scope.scalars.append((result, t, True))
            return lines
        if kind == "iterate":
            return self.iterate(scope, d, loops, ret)
        if kind == "call" and self.helpers and mutable:
            return self.call(scope, rng.choice(self.helpers), mutable)
        if kind == "jump":
            label, breaks = rng.choice(loops)
            jump = rng.choice(["break", "continue"]) if breaks else "continue"
            return [f"if {self.cond(scope, 2)} {{", f"    {jump} {label};", "}"]
        if kind == "return":
            return [f"if {self.cond(scope, 2)} {{", f"    return {self.expr(scope, ret, 2)};", "}"]
        return []

    def vec_statement(self, scope, name, t):
        value = self.expr(scope, t, 3)
        at = self.index(scope, MAX_VEC, 1)
        kind = self.rng.randrange(7)
        if kind == 0:
            return [f"if {name}.len() < {MAX_VEC} {{", f"    let value = {value};", f"    {name}.push(value);", "}"]
        if kind == 1:
            targets = [(text, other) for text, other, may in scope.scalars if may]
            if targets:
                text, other = self.rng.choice(targets)
                return [f"match {name}.pop() {{", f"    Some(x) => {text} = x as {other},",
                        f"    None => {text} = {self.literal(other)},", "}"]
        if kind == 2:
            return [f"if !{name}.is_empty() {{", f"    let at = {at} % {name}.len();", f"    let value = {value};",
                    f"    {name}[at] = value;", "}"]
        if kind == 3:
            return [f"if {name}.len() < {MAX_VEC} {{", f"    let at = {at} % ({name}.len() + 1);", f"    let value = {value};",
                    f"    {name}.insert(at, value);", "}"]
        if kind == 4:
            return [f"if !{name}.is_empty() {{", f"    let at = {at} % {name}.len();", f"    {name}.remove(at);", "}"]
        if kind == 5:
            return ["{", f"    let keep = {at};", f"    {name}.truncate(keep);", "}"]
        return [f"if !{name}.is_empty() {{", f"    let i = {at} % {name}.len();",
                f"    let j = {self.index(scope, MAX_VEC, 1)} % {name}.len();", f"    {name}.swap(i, j);", "}"]

    def iterate(self, scope, depth, loops, ret):
        sources = [("array", n, t) for n, t, _ in scope.arrays] + [("vec", n, t) for n, t in scope.vecs]
        if not sources:
            return []
        shape, name, t = self.rng.choice(sources)
        # The loop borrows the collection, so its body does not see it.
        inner = scope.copy()
        inner.arrays = [a for a in inner.arrays if a[0] != name]
        inner.vecs = [v for v in inner.vecs if v[0] != name]
        label, item = f"'l{self.name('')}", self.name("x")
        if self.chance(0.5):
            inner.scalars.append((f"(*{item})", t, True))
            lines = [f"{label}: for {item} in {name}.iter_mut() {{"]
        else:
            inner.scalars.append((f"(*{item})", t, False))
            lines = [f"{label}: for {item} in {name}.iter() {{"]
        body = self.block(inner, depth, loops + [(label, True)], ret, self.rng.randint(1, 3))
        return lines + self.nested(body) + ["}"]

    def call(self, scope, helper, mutable):
        name, params, by_value, by_ref, enum, result = helper
        args = [self.expr(scope, t, 2) for t in params]
        values = [f"{'*' if r else ''}{n}" for n, k, r in scope.structs if k == by_value]
        args.append(self.rng.choice(values) if values and self.chance(0.6) else self.struct_value(scope, by_value))
        enums = [n for n, k, _ in scope.enums if k == enum]
        args.append(self.rng.choice(enums) if enums and self.chance(0.6) else self.enum_value(scope, enum))
        refs = [f"&mut *{n}" if r else f"&mut {n}" for n, k, r in scope.structs if k == by_ref]
        lines = ["{"]
        if not refs:
            lines.append(f"    let mut tmp = {self.struct_value(scope, by_ref)};")
            refs = ["&mut tmp"]
        for i, arg in enumerate(args):
            lines.append(f"    let a{i} = {arg};")
        passed = ", ".join([f"a{i}" for i in range(len(args))] + [self.rng.choice(refs)])
        text, t = self.rng.choice(mutable)
        lines.append(f"    let got = {name}({passed});")
        lines.append(f"    {text} = got as {t};")
        lines.append(f'    println!("r {{}}", got);')
        return lines + ["}"]

    # The program

    def declare(self):
        lines = []
        for k in range(self.rng.randint(1, 2)):
            fields = [(f"f{i}", self.ty()) for i in range(self.rng.randint(1, 5))] + [("arr", self.ty())]
            self.structs.append(fields)
            lines += ["#[derive(Clone, Copy)]", f"struct S{k} {{"]
            lines += [f"    {f}: [{t}; 3]," if f == "arr" else f"    {f}: {t}," for f, t in fields]
            lines += ["}", ""]
        for k in range(self.rng.randint(1, 2)):
            variants = [("A", "unit", []), ("B", "tuple", [self.ty()]), ("C", "tuple", [self.ty(), self.ty()]),
                        ("D", "named", [self.ty(), self.ty()])]
            variants = variants[:self.rng.randint(2, 4)]
            self.enums.append(variants)
            lines += ["#[derive(Clone, Copy)]", f"enum E{k} {{"]
            for variant, shape, types in variants:
                if shape == "unit":
                    lines.append(f"    {variant},")
                elif shape == "tuple":
                    lines.append(f"    {variant}({', '.join(types)}),")
                else:
                    lines.append(f"    {variant} {{ x: {types[0]}, y: {types[1]} }},")
            lines += ["}", ""]
        return lines

    def helper(self):
        rng = self.rng
        name = f"h{len(self.helpers)}"
        params = [self.ty() for _ in range(rng.randint(1, 4))]
        by_value, by_ref = rng.randrange(len(self.structs)), rng.randrange(len(self.structs))
        enum, result = rng.randrange(len(self.enums)), self.ty()
        scope = Scope()
        scope.scalars = [(f"p{i}", t, True) for i, t in enumerate(params)]
        scope.structs = [("q", by_value, False), ("r", by_ref, True)]
        scope.enums = [("e", enum, False)]
        signature = [f"mut p{i}: {t}" for i, t in enumerate(params)]
        signature += [f"mut q: S{by_value}", f"e: E{enum}", f"r: &mut S{by_ref}"]
        body = []
        for _ in range(rng.randint(2, 5)):
            body += self.statement(scope, 2, [], result)
        body.append(self.expr(scope, result, 3))
        lines = [f"fn {name}({', '.join(signature)}) -> {result} {{"] + self.nested(body) + ["}", ""]
        self.helpers.append((name, params, by_value, by_ref, enum, result))
        return lines

    def main(self):
        rng = self.rng
        scope = Scope()
        body = []
        for _ in range(rng.randint(3, 6)):
            t, name = self.ty(), self.name("v")
            body.append(f"let mut {name}: {t} = {self.literal(t)};")
            scope.scalars.append((name, t, True))
        for _ in range(rng.randint(1, 2)):
            t, name, length = self.ty(), self.name("a"), rng.randint(1, 8)
            body.append(f"let mut {name}: [{t}; {length}] = [{', '.join(self.literal(t) for _ in range(length))}];")
            scope.arrays.append((name, t, length))
        for _ in range(rng.randint(1, 2)):
            t, name = self.ty(), self.name("w")
            body.append(f"let mut {name}: Vec<{t}> = vec![{', '.join(self.literal(t) for _ in range(rng.randint(1, 5)))}];")
            scope.vecs.append((name, t))
        for _ in range(rng.randint(1, 3)):
            k, name = rng.randrange(len(self.structs)), self.name("s")
            body.append(f"let mut {name} = {self.struct_value(scope, k)};")
            scope.structs.append((name, k, False))
        for _ in range(rng.randint(1, 2)):
            k, name = rng.randrange(len(self.enums)), self.name("e")
            body.append(f"let mut {name} = {self.enum_value(scope, k)};")
            scope.enums.append((name, k, True))
        for _ in range(rng.randint(6, 14)):
            body += self.statement(scope, 3, [], None)
        return ["fn main() {"] + self.nested(body + self.final_state(scope)) + ["}"]

    def final_state(self, scope):
        lines = [f'println!("{name} {{}}", {name});' for name, _, _ in scope.scalars]
        for name, _, _ in scope.arrays:
            lines += [f"for x in {name}.iter() {{", f'    println!("{name} {{}}", *x);', "}"]
        for name, _ in scope.vecs:
            lines += [f'println!("{name} len {{}}", {name}.len());', f"for x in {name}.iter() {{",
                      f'    println!("{name} {{}}", *x);', "}"]
        for name, k, _ in scope.structs:
            for field, _ in self.structs[k]:
                texts = [f"{name}.arr[{i}]" for i in range(3)] if field == "arr" else [f"{name}.{field}"]
                lines += [f'println!("{text} {{}}", {text});' for text in texts]
        for name, k, _ in scope.enums:
            lines.append(f"match {name} {{")
            for variant, shape, types in self.enums[k]:
                binds = ["x", "y"][:len(types)]
                pattern = f"E{k}::{variant}"
                if shape == "tuple":
                    pattern += f"({', '.join(binds)})"
                elif shape == "named":
                    pattern += " { x, y }"
                holes = "".join(" {}" for _ in binds)
                values = "".join(f", {b}" for b in binds)
                lines.append(f'    {pattern} => println!("{name} {variant}{holes}"{values}),')
            lines.append("}")
        return lines

    def program(self):
        lines = self.declare()
        for _ in range(self.rng.randint(1, 3)):
            lines += self.helper()
        return "\n".join(lines + self.main()) + "\n"


def generate(seed):
    return Generator(seed).program()


def main(argv):
    usage = "usage: generate.py SEED"
    if argv in (["-h"], ["--help"]):
        print(usage)
        return 0
    if len(argv) != 1:
        print(usage, file=sys.stderr)
        return 2
    try:
        seed = int(argv[0])
    except ValueError:
        print(f"generate.py: seed must be an integer: {argv[0]}", file=sys.stderr)
        return 2
    sys.stdout.write(generate(seed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
