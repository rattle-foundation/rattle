#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Planted faults: each is one wrong rule in a copy of the kernel, and the comparison with the Rust kernels has to see it.

    python3 tools/controls.py BUILD             BUILD SOURCE OUTPUT makes a program from a copy of this folder
    python3 tools/controls.py BUILD fence conv  only the faults whose group is named

A fault is caught if a file that the clean kernel answers as the reference does gets the wrong yes or no, a crash or a limit, or, where the
file is one of tests/ or a fixture whose header names it, another kind of refusal. The clean kernel has to pass first. A fault that nothing sees is
a survivor, and a test that is owed. A fault that does not build is an error of this list and fails the run.
"""

import functools
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import compare
import fixtures as f

HERE = f.HERE.parent
# Where programs are built: SCRATCH may be a file system from which nothing is run
PROGRAMS = Path(os.environ.get("PROGRAMS", Path(tempfile.gettempdir()) / "rattle-kernel-programs"))

# (group, file, exact text, replacement, what is wrong); the text stands there once
CONTROLS = [
    # The fence: what it holds back is asked for those files alone that the clean kernel calls unsupported and the reference refuses
    ("fence", "fragment.rt", "FENCE", "", "nothing is refused by the fence"),
    ("scope", "scope.rt", 'self.locals.push(if x == "_" { None } else { Some(x.to_string()) })', "self.locals.push(Some(x.to_string()))", "`_` binds a name"),
    ("scope", "scope.rt", "self.locals.push(Some(x.to_string()))\n    }\n\n    fn forget", 'self.locals.push(if x == "_" { None } else { Some(x.to_string()) })\n    }\n\n    fn forget', "a field named `_` does not bind"),
    ("scope", "scope.rt", "if left == 0 {", "if true {", "`x@k` is x"),
    ("scope", "scope.rt", "Err(_) => return Err(Fault::No(\"UnboundName\")),", "Err(_) => {}", "`x@k` past every binding is the item x"),
    ("scope", "scope.rt", "self.names.label(&k.to_string())", 'self.names.label("0")', "every part of a product has one label"),
    ("scope", "scope.rt", 'self.bind("_");\n        }', "self.bind(&xs[0]);\n        }", "the first name of a group is in scope in the type of the next"),
    ("scope", "scope.rt", "if level::is_small(&l) { Ok(l) }", "if true { Ok(l) }", "a level of any size"),
    ("scope", "scope.rt", "RawLevel::Plus(a, n) => Ok(level::plus(&self.level_of(a)?, *n as u64)),", "RawLevel::Plus(a, _) => self.level_of(a),", "`ℓ + n` is ℓ"),
    ("load", "load.rt", "is_taken_by_the_kernel(x) || names.is_taken(x)", "is_taken_by_the_kernel(x)", "two items of one name"),
    ("load", "load.rt", "    new_name(names, x, Named::Definition(id))?;\n    Ok(Item::Definition", "    let _ = new_name(names, x, Named::Definition(id));\n    Ok(Item::Definition", "a definition whose name is taken is admitted"),
    ("fence", "scope.rt", 'x == "Prim" || x.starts_with("Prim.")', "false", "a user's name under Prim"),
    # Levels
    ("level", "level.rt", "offsets.push((a.offsets[i].0, larger(a.offsets[i].1, b.offsets[j].1)));", "offsets.push((a.offsets[i].0, a.offsets[i].1));", "the join takes the left offset"),
    ("level", "level.rt", "constant: larger(a.constant, b.constant)", "constant: a.constant", "the join takes the left constant"),
    ("level", "level.rt", "offsets.push(b.offsets[j]);\n            j += 1;", "j += 1;", "the join drops the right side's parameters"),
    ("level", "level.rt", "offsets.push(a.offsets[i]);\n            i += 1;", "i += 1;", "the join drops the left side's parameters"),
    ("level", "level.rt", "offsets.push((pair.0, pair.1 + n));", "offsets.push((pair.0, pair.1));", "`+ n` misses the parameters"),
    ("level", "level.rt", "constant: l.constant + n, offsets", "constant: l.constant, offsets", "`+ n` misses the constant"),
    ("level", "level.rt", "&plus(&args[pair.0 as usize], pair.1)", "&args[pair.0 as usize]", "an instance loses the offset"),
    ("level", "level.rt", "let mut sum = constant(l.constant);", "let mut sum = constant(0);", "an instance loses the constant"),
    ("level", "level.rt", "equal(&max(a, b), b)", "a.constant <= b.constant", "≤ compares the constants alone"),
    ("level", "level.rt", "equal(&max(a, b), b)", "equal(&max(a, b), a)", "≤ is ≥"),
    ("level", "level.rt", "#[derive(Clone, PartialEq, Debug)]\npub struct Level {", "impl PartialEq for Level {\n    fn eq(&self, other: &Level) -> bool {\n        self.constant == other.constant\n    }\n}\n\n#[derive(Clone, Debug)]\npub struct Level {", "levels are equal if the constants are"),
    # Terms
    ("term", "term.rt", "Term::Lam(_, b) | Term::Cube(b) => facts.child(b, 1),", "Term::Lam(_, b) | Term::Cube(b) => facts.child(b, 2),", "a λ hides one bound variable too many"),
    ("term", "term.rt", "Term::Lam(sort, b) => Term::Lam(*sort, walk(put, b, depth + 1)),", "Term::Lam(sort, b) => Term::Lam(*sort, walk(put, b, depth)),", "substitution does not count a λ"),
    ("term", "term.rt", "Term::Pi(walk(put, a, depth), walk(put, b, depth + 1))", "Term::Pi(walk(put, a, depth), walk(put, b, depth))", "substitution does not count a function type"),
    ("term", "term.rt", "walk(put, u, depth + 1))", "walk(put, u, depth))", "substitution does not count a `let`"),
    ("term", "term.rt", "walk(put, &field.1, inside)", "walk(put, &field.1, depth)", "substitution does not count the earlier fields"),
    ("term", "term.rt", "values[(*i - depth) as usize].clone()", "values[0].clone()", "every bound variable is the innermost"),
    ("term", "term.rt", "Put::Variable(x, _) => t.free <= *x,", "Put::Variable(_, _) => true,", "the variable of a `let` stays in the type"),
    ("term", "term.rt", "Term::Def(d, ls) => Term::Def(*d, put_levels(put, ls)),", "Term::Def(d, ls) => Term::Def(*d, ls.clone()),", "a definition's levels are not instantiated"),
    ("term", "term.rt", "Term::Record(r, ls) => Term::Record(*r, put_levels(put, ls)),", "Term::Record(r, ls) => Term::Record(*r, ls.clone()),", "a record's levels are not instantiated"),
    # Evaluation
    ("eval", "steps.rt", "if field.0 == label {", "if true {", "a projection of a literal takes the first field"),
    ("eval", "steps.rt", "values.insert(0, arguments[k].clone());", "values.push(arguments[k].clone());", "several β steps take the arguments in the wrong order"),
    ("eval", "steps.rt", "apply(&instantiate_all(&body, &values), &arguments[k..])", "instantiate_all(&body, &values)", "β drops the arguments past the last λ"),
    ("eval", "steps.rt", "Term::Lam(_, b) | Term::LamProof(_, b) => b.clone(),", "Term::Lam(_, b) | Term::LamProof(_, b) | Term::Cube(b) => b.clone(),", "a cube at an argument is a function"),
    ("eval", "eval.rt", "values.insert(0, before[i].clone());", "values.insert(i, before[i].clone());", "the earlier fields in the wrong order"),
    ("eval", "eval.rt", "if outside.len() != self.records[r as usize].params {", "if outside.len() > self.records[r as usize].params {", "a record without all of its parameters has fields"),
    ("eval", "eval.rt", "fields.push((label, self.instance(ty, levels)));", "fields.push((label, if levels.len() == 4294967295 { self.instance(ty, levels) } else { ty }));", "a declared field's levels are not instantiated"),
    ("eval", "eval.rt", "Some(body) => self.instance(body.clone(), levels),", "Some(body) => if levels.len() == 4294967295 { t.clone() } else { body.clone() },", "δ does not instantiate the levels"),
    # Conversion
    ("conv", "term.rt", "if !level::equal(&ks[i], &ls[i]) {", "if false {", "level arguments are not compared"),
    ("conv", "conv.rt", "(Term::Type(l), Term::Type(k)) => Ok(l == k),", "(Term::Type(l), Term::Type(k)) => Ok(crate::level::at_most(l, k)),", "universes are cumulative"),
    ("conv", "conv.rt", "(Term::Type(l), Term::Type(k)) => Ok(l == k),", "(Term::Type(_), Term::Type(_)) => Ok(true),", "every universe is every other"),
    ("conv", "conv.rt", "if !self.equal_types(a1, b1)? {", "if false {", "the domains are not compared"),
    ("conv", "conv.rt", "self.equal_types(&instantiate(a2, &x), &instantiate(b2, &x))?", "true", "the codomains are not compared"),
    ("conv", "conv.rt", "if fields.len() != others.len() {", "if fields.len() > others.len() {", "a record type is equal to a longer one"),
    ("conv", "conv.rt", "fields[k].0 == others[k].0 && self.equal_types(&ty, &other)?", "self.equal_types(&ty, &other)?", "the labels of record types are not compared"),
    ("conv", "conv.rt", "fields[k].0 == others[k].0 && self.equal_types(&ty, &other)?", "fields[k].0 == others[k].0", "the field types are not compared"),
    ("conv", "conv.rt", "values.insert(0, x);", "values.push(x);", "record types are compared with the earlier fields in the wrong order"),
    ("conv", "conv.rt", "if !self.equal(&record.of(k, a), &proj(a, label), &proj(b, label))? {", "if k == 0 && !self.equal(&record.of(k, a), &proj(a, label), &proj(b, label))? {", "η compares the first field alone"),
    ("conv", "conv.rt", "if !self.equal(&record.of(k, a), &proj(a, label), &proj(b, label))? {", "if k + 1 == record.fields.len() && !self.equal(&record.of(k, a), &proj(a, label), &proj(b, label))? {", "η compares the last field alone"),
    ("conv", "conv.rt", "(Term::Free(x), Term::Free(y)) if x == y =>", "(Term::Free(x), Term::Free(_)) =>", "every variable is every other"),
    ("conv", "conv.rt", "if d == e && are_same_levels(ls, ks) => {\n                Ok(Some(self.instance(self.definitions", "if d == e => {\n                Ok(Some(self.instance(self.definitions", "one definition at two levels"),
    ("conv", "conv.rt", "if r == q && are_same_levels(ls, ks) =>", "if r == q =>", "one record at two levels"),
    ("conv", "conv.rt", "if r == q && are_same_levels(ls, ks) =>", "if are_same_levels(ls, ks) =>", "every declared record is every other"),
    ("conv", "conv.rt", "                if !self.equal_arguments(domain, x, y)? {", "                if false {", "the arguments of a stuck application are not compared"),
    ("conv", "conv.rt", "(Term::Proj(r, label), Term::Proj(s, other)) if label == other =>", "(Term::Proj(r, label), Term::Proj(s, _)) =>", "the labels of stuck projections are not compared"),
    ("conv", "eval.rt", "                let k = record.find(*label)?;\n", "                let k = 0 * record.find(*label)?;\n", "a stuck projection has the first field's type"),
    ("conv", "conv.rt", "Ok(Some(instantiate(codomain, x)))", "Ok(Some(codomain.clone()))", "a stuck application's type keeps the bound variable"),
    # Typing
    ("check", "check.rt", "Term::Type(l) => Ok(universe(level::plus(l, 1))),", "Term::Type(l) => Ok(universe(l.clone())),", "Type is in Type"),
    ("check", "check.rt", "(Some(l), Some(k)) => Some(level::max(&l, &k)),", "(Some(l), Some(_)) => Some(l),", "a function type is at its domain's level"),
    ("check", "check.rt", "(Some(l), Some(k)) => Some(level::max(&l, &k)),", "(Some(_), Some(k)) => Some(k),", "functions are impredicative"),
    ("check", "check.rt", "                self.check_argument(x, domain)?;\n", "", "an argument is not checked"),
    ("check", "check.rt", "        let _ = self.sort_of(a)?;\n        self.check(value, a)?;", "        self.check(value, a)?;", "a `let`'s type is not checked"),
    ("check", "check.rt", "        let _ = self.sort_of(a)?;\n        self.check(value, a)?;", "        let _ = self.sort_of(a)?;", "a `let`'s value is not checked"),
    ("check", "check.rt", "                let _ = self.sort_of(a)?;\n                self.check(t, a)?;", "                self.check(t, a)?;", "the type of `the` is not checked"),
    ("check", "check.rt", "self.check(t, a)?;\n                Ok(a.clone())", "Ok(a.clone())", "the term of `the` is not checked"),
    ("check", "check.rt", 'if !distinct(fields) {\n                    return Err(Fault::No("InvalidRecordType"));\n                }', "", "a record type with one label twice"),
    ("check", "check.rt", "        for j in 0..i {\n            if labels[i]", "        for j in (if i > 0 { i - 1 } else { 0 })..i {\n            if labels[i]", "labels are compared with the one before alone"),
    ("check", "check.rt", "sum = level::max(&sum, &l);", "sum = l;", "a record type is at its last field's level"),
    ("class", "class.rt", "if levels.len() == wanted {", "if levels.len() >= wanted {", "too many levels"),
    ("check", "check.rt", "if literal.len() != record.fields.len() {", "if literal.len() > record.fields.len() {", "a literal may leave out the last fields"),
    ("check", "check.rt", "if literal[k].0 != record.fields[k].0 {", "if false {", "a literal's labels are not compared"),
    ("check", "check.rt", "self.check(&literal[k].1, &record.in_literal(k, literal))?;", "if k == 0 {\n                self.check(&literal[k].1, &record.in_literal(k, literal))?;\n            }", "only a literal's first field is checked"),
    ("check", "check.rt", "if self.equal_types(&found, ty)? {", "if true {", "the type that is found is not compared"),
    # Data: the shape of a declaration
    ("signature", "signature.rt", "external(index, signature, fields, domains.len())?;", "", "a recursive field's index may mention anything"),
    ("signature", "signature.rt", "external(&domains[k], signature, fields, k)?;", "", "a sort to the left of an arrow"),
    ("signature", "signature.rt", "external(a, signature, &fields, 0)?;", "", "a sort anywhere in a field's type"),
    ("signature", "signature.rt", "!is_external(index, signature.first_sort, &fields, dimensions as u32) || ", "", "the target's index may mention anything"),
    ("signature", "signature.rt", "Term::Sort(s, _) | Term::Elim(s, _) => *s < first_sort,", "Term::Sort(s, _) | Term::Elim(s, _) => *s != first_sort,", "only the first sort is kept out"),
    ("signature", "signature.rt", "fields[fields.len() - 1 - past].recursive.is_none()", "true", "a field's type may mention a recursive field"),
    ("signature", "signature.rt", "is_external(&part.0, first_sort, fields, inside + part.1)", "is_external(&part.0, first_sort, fields, inside)", "the binders inside of a field's type are not counted"),
    ("signature", "signature.rt", "*k as usize == depth + np - 1 - i", "*k as usize >= depth", "the parameters may vary"),
    ("signature", "signature.rt", "if first != l {", "if false {", "sorts in two universes"),
    ("signature", "signature.rt", "twice = twice || x == y;", "", "a declaration may give one name twice"),
    ("signature", "signature.rt", "(is_sort && names.is_taken(x))", "false", "a sort may be named like a constructor"),
    ("scope", "scope.rt", "if self.levels(ls)? != self.own_levels() {", "if false {", "a sort in its declaration at other levels"),
    ("scope", "scope.rt", "Some(all) if all.len() == 1 => Ok(Some(all[0])),", "Some(all) if all.len() > 0 => Ok(Some(all[0])),", "a name of two constructors is the first's"),
    ("scope", "scope.rt", "if constructor.sort == sort {", "if true {", "`X.c` is any constructor c"),
    ("scope", "scope.rt", "c.fields == Some(arguments.len())", "c.fields >= Some(arguments.len())", "a constructor without its last fields"),
    ("load", "load.rt", "is_taken_by_the_kernel(x) || names.is_taken(x)", "is_taken_by_the_kernel(x) || names.items.get(x).is_some()", "an item may be named like a constructor"),
    # Data: its typing
    ("data", "data.rt", "if !level::at_most(&l, bound) {", "if false {", "fields of any size"),
    ("data", "data.rt", "self.check(&t, &instantiate_all(&telescope[k], &values))?;", "", "an index is not checked"),
    ("data", "data.rt", "self.fitting(&r.domains, &signature.level, &mut inside)?;", "let _ = self.assume_all(&r.domains, &inside);\n                    inside = reversed(&self.assume_all(&r.domains, &values));\n                    for v in &values {\n                        inside.push(v.clone());\n                    }", "infinitary domains are not checked"),
    ("data", "data.rt", "self.fitting(indices, &signature.level, &mut params.clone())?;", "", "index telescopes are not checked"),
    ("data", "data.rt", "let _ = self.is_type(&ty)?;\n            let x = self.assume(&ty);\n            params", "let x = self.assume(&ty);\n            params", "parameters are not checked"),
    ("data", "data.rt", "self.check_indices(&constructor.target, &values, &signature.sorts[sort], params)", "Ok(())", "the target's indices are not checked"),
    ("data", "data.rt", "self.check_indices(&r.indices, &inside, &signature.sorts[sort], params)?;", "", "a recursive field's indices are not checked"),
    ("data", "data.rt", "if self.constructors[constructor as usize].sort != s {", "if self.data_of(self.constructors[constructor as usize].sort).first_sort != self.data_of(s).first_sort {", "a constructor is of any sort of its declaration"),
    ("data", "data.rt", "self.check(&fields[k], &types[k])?;", "", "a constructor's fields are not checked"),
    ("data", "data.rt", "if self.equal_types(&target, ty)? { Ok(()) }", "if true { Ok(()) }", "a constructor's indices are not compared"),
    ("data", "data.rt", "self.data_of(s).constructors == 0 && self.data_of(s).is_plain", "self.data_of(s).constructors == 0", "E5 with indices"),
    ("data", "data.rt", "self.data_of(s).constructors == 0 && self.data_of(s).is_plain", "self.data_of(s).is_plain", "E5 with constructors"),
    ("data", "data.rt", "has_indices = has_indices || indices.len() > 0;", "has_indices = indices.len() > 0;", "E5 looks at the last sort alone"),
    ("data", "data.rt", "(constructor - d.first_constructor) as usize", "0", "ι takes the first method"),
    ("data", "data.rt", "out.push(instantiate_all(&ty, &values));", "out.push(instantiate_all(&self.constructors[constructor as usize].fields[k].ty, &values));", "a field's type keeps the declaration's levels"),
    ("data", "data.rt", "let index = at_levels(index, &levels[0..levels.len() - 1]);", "", "a hypothesis's index keeps the declaration's levels"),
    ("data", "data.rt", "Term::Elim(r.sort, levels.to_vec())", "Term::Elim(self.data_of(r.sort).first_sort, levels.to_vec())", "a hypothesis is by the first sort's eliminator"),
    ("data", "data.rt", "t = app(&t, &self.hypothesis(r, levels, shared, &values, &fields[k]));", "t = app(&t, &fields[k]);", "ι passes the field for its hypothesis"),
    ("data", "data.rt", "(n - 1 - i) as u32", "i as u32", "a hypothesis's variables in the other order"),
    ("data", "data.rt", "&motives[(r.sort - signature.first_sort) as usize]", "&motives[0]", "a hypothesis is of the first motive"),
    ("data", "data.rt", "&motives[(c.sort - signature.first_sort) as usize]", "&motives[0]", "a method is of the first motive"),
    ("data", "data.rt", "known = Some(self.assume(&hypothesis));", "let _ = hypothesis;", "a method has no hypothesis"),
    ("data", "data.rt", "level::param(signature.levels as u32)", "signature.level.clone()", "the motives are at the declaration's level"),
    ("conv", "conv.rt", "return if c == e { self.equal", "return if fields.len() == others.len() { self.equal", "two constructors are equal"),
    ("conv", "conv.rt", "if !self.equal(&types[k], &fields[k], &others[k])? {", "if k + 1 == fields.len() && !self.equal(&types[k], &fields[k], &others[k])? {", "a constructor's last field alone is compared"),
    ("conv", "conv.rt", "if s == q && are_same_levels(ls, ks) => {\n                Ok(Some(self.instance(self.sorts[*s as usize].ty", "if are_same_levels(ls, ks) => {\n                Ok(Some(self.instance(self.sorts[*s as usize].ty", "every sort is every other"),
    ("conv", "conv.rt", "if s == q && are_same_levels(ls, ks) => {\n                Ok(Some(self.instance(self.sorts[*s as usize].ty", "if s == q => {\n                Ok(Some(self.instance(self.sorts[*s as usize].ty", "one sort at two levels"),
    ("conv", "conv.rt", "if s == q && are_same_levels(ls, ks) => {\n                Ok(Some(self.eliminator_type", "if are_same_levels(ls, ks) => {\n                Ok(Some(self.eliminator_type", "every eliminator is every other"),
    ("class", "class.rt", "self.data_of(*s).levels + 1, levels", "self.data_of(*s).levels, levels", "an eliminator without the motives' level"),
    # Declarations
    ("declare", "load.rt", "let _ = self.sort_of(&ty)?;\n                if let", "if let", "a definition's type is not checked"),
    ("declare", "load.rt", "self.check(body, &ty)?;\n", "let _ = body;\n", "a definition's body is not checked"),
    ("declare", "load.rt", "if !distinct(&all) {", "if !distinct(&new.fields) {", "a field may have a parameter's name"),
    ("declare", "load.rt", "if !distinct(&all) {", "if !distinct(&new.params) {", "two fields of a declared record of one name"),
    ("declare", "load.rt", "if !level::at_most(&least, &new.level) {", "if false {", "a record in too small a universe"),
    ("declare", "load.rt", "let _ = self.telescope(&new.params, &mut values)?;", "for param in &new.params {\n            let ty = crate::term::instantiate_all(&param.1, &values);\n            let x = self.assume(&ty);\n            values.insert(0, x);\n        }", "a declared record's parameters are not checked"),
    # Cofibrations
    ("cof", "cof.rt", "Term::And(a, b) => holds(assumed, a) && holds(assumed, b),", "Term::And(a, _) => holds(assumed, a),", "φ ∧ ψ holds if φ does"),
    ("cof", "cof.rt", "Term::Or(a, b) => holds(assumed, a) || holds(assumed, b),", "Term::Or(a, _) => holds(assumed, a),", "φ ∨ ψ holds only if φ does"),
    ("cof", "cof.rt", "Term::Bot => false,", "Term::Bot => true,", "⊥ holds"),
    ("cof", "cof.rt", "Term::Free(x) => has(assumed, Atom::Holds(*x)),", "Term::Free(_) => true,", "a variable of 𝔽 holds"),
    ("cof", "cof.rt", "Term::Free(x) => has(assumed, Atom::Holds(*x)),", "Term::Free(_) => assumed.len() > 0,", "a variable of 𝔽 holds under any hypothesis"),
    ("cof", "cof.rt", "Term::Free(x) => out.push(with(assumed, Atom::Holds(*x))),", "Term::Free(_) => out.push(assumed.to_vec()),", "a variable of 𝔽 is assumed and not known"),
    ("cof", "cof.rt", "                r = s;\n", "                return s;\n", "an equation is not followed twice"),
    ("cof", "cof.rt", "            if is_same(one, other) {\n                out.push(assumed.to_vec());\n            }\n", "            out.push(assumed.to_vec());\n", "0 = 1 can hold"),
    ("cof", "cof.rt", "for clause in clauses(&first, b) {", "for clause in clauses(assumed, b) {", "φ ∧ ψ is assumed as ψ"),
    ("cof", "cof.rt", "            for clause in clauses(assumed, b) {\n                add(&mut out, clause);\n            }\n        }\n        Term::Free", "        }\n        Term::Free", "φ ∨ ψ is assumed as φ"),
    ("cof", "cof.rt", "entails(assumed, phi, psi) && entails(assumed, psi, phi)", "entails(assumed, phi, psi)", "two cofibrations are equal if one entails the other"),
    ("cof", "cof.rt", "entails(assumed, phi, psi) && entails(assumed, psi, phi)", "entails(assumed, psi, phi)", "the same the other way round"),
    ("cof", "cof.rt", "(Dimension::Variable(x), Dimension::Variable(y)) => x == y,", "(Dimension::Variable(_), Dimension::Variable(_)) => true,", "all variables of 𝕀 are one"),
    ("cof", "cof.rt", "x == y && is_same(r, s),", "x == y,", "two equations of one variable are one"),
    ("cof", "cof.rt", "x == y && is_same(r, s),", "is_same(r, s),", "two equations with one end are one"),
    ("cof", "cof.rt", "(Atom::Holds(x), Atom::Holds(y)) => x == y,", "(Atom::Holds(_), Atom::Holds(_)) => true,", "all variables of 𝔽 are one"),
    ("cof", "cof.rt", "        if are_same(known, &clause) {", "        if known.len() == clause.len() {", "a clause is there if one as long is"),
    ("cof", "cof.rt", "phi = node(Term::And(phi, one));", "phi = one;", "a clause is written as its last atom"),
    # The walk
    ("class", "class.rt", "Class::Dimension => place == Place::Dimension || place == Place::Argument,", "Class::Dimension => true,", "a dimension may stand anywhere"),
    ("class", "class.rt", "Class::Cofibration => place == Place::Cofibration || place == Place::Argument,", "Class::Cofibration => true,", "a cofibration may stand anywhere"),
    ("class", "class.rt", "Class::Term => place != Place::Dimension && place != Place::Cofibration,", "Class::Term => true,", "a term may stand anywhere"),
    ("class", "class.rt", "Class::Proof => false,", "Class::Proof => true,", "a proof variable may stand anywhere"),
    ("class", "class.rt", "Term::Star => if place == Place::Argument { Ok(()) } else { Err(ILL_SORTED) },", "Term::Star => Ok(()),", "`*` may stand anywhere"),
    ("class", "class.rt", "Term::Interval | Term::Cofibration => if place == Place::Domain { Ok(()) } else { Err(ILL_SORTED) },", "Term::Interval | Term::Cofibration => Ok(()),", "𝕀 may stand anywhere"),
    ("class", "class.rt", "                if place != Place::Domain {\n                    return Err(ILL_SORTED);\n                }\n", "", "`[φ]` may stand anywhere"),
    ("class", "class.rt", "                if within(place) != Place::Type {\n                    return Err(ILL_SORTED);\n                }\n", "", "a subtype may stand for a term"),
    ("class", "class.rt", "if part == Place::Type { Place::Domain } else { Place::Term }", "Place::Domain", "a function type over 𝕀 may stand for a term"),
    ("class", "class.rt", "self.walk(binders, &row.1, part)?;", "self.walk(binders, &row.1, Place::Type)?;", "a component of a system of terms may be a pretype"),
    ("class", "class.rt", "self.walk_under(binders, Class::Term, 1, u, part)", "self.walk_under(binders, Class::Term, 1, u, Place::Type)", "the body of a `let` for a term may be a pretype"),
    ("class", "class.rt", "self.walk(binders, &tube.0, Place::Cofibration)?;", "", "a tube's face is not walked"),
    ("class", "class.rt", "self.walk_under(binders, Class::Dimension, 1, &tube.1, Place::Term)?;", "", "a tube is not walked"),
    ("class", "class.rt", "self.walk_under(binders, Class::Dimension, n, &row.1, Place::Term)?;", "", "what stands on a face of an extension type is not walked"),
    ("class", "class.rt", "self.walk(binders, u, Place::Term)\n            }\n            Term::Pi", "Ok(())\n            }\n            Term::Pi", "the element of a subtype is not walked"),
    ("class", "class.rt", "if levels.len() == wanted { Ok(()) }", "if true { Ok(()) }", "a constant at any number of levels"),
    ("class", "load.rt", "self.walk(&mut Vec::new(), body, Place::Term)?;", "", "no body is walked"),
    ("class", "load.rt", "self.walk(&mut Vec::new(), &ty, Place::Type)?;\n                if let", "if let", "no type is walked"),
    ("class", "load.rt", "self.walk(&mut binders, &entry.1, Place::Term)?;", "", "no record is walked"),
    ("class", "data.rt", "        self.walk_signature(&signature)?;\n", "", "no data declaration is walked"),
    # Typing at the cube
    ("cube", "check.rt", "        self.covers(rows)?;\n                self.check_partial", "        self.check_partial", "a system need not cover"),
    ("cube", "check.rt", "                self.covers(rows)?;\n                let mut sort = None;", "                let mut sort = None;", "a system of types need not cover"),
    ("cube", "check.rt", "        self.agree(ty, rows)\n", "        Ok(())\n", "components need not agree"),
    ("cube", "check.rt", "                    self.agree_with_earlier(None, rows, i)?;\n", "", "components that are types need not agree"),
    ("cube", "check.rt", "                        if *sort.get_or_insert(found.clone()) != found {", "                        if false {", "types of different sorts in one system"),
    ("cube", "check.rt", "            self.check_under(&row.0, &row.1, ty)?;", "", "a component is not typed"),
    ("cube", "check.rt", "        for clause in clauses(&outer, phi) {\n            self.assumed = clause;\n            self.check(t, ty)?;", "        for _ in clauses(&outer, phi) {\n            self.check(t, ty)?;", "a term under a face is typed without the face"),
    ("cube", "check.rt", "if holds(&self.assumed, phi) { Ok(()) } else { Err(Fault::No(\"CofibrationNotEntailed\")) }", "Ok(())", "`*` proves everything"),
    ("cube", "check.rt", "            if row.0.free > 0 || has_symbol(&row.0) {", "            if has_symbol(&row.0) {", "a face of an extension type may name any dimension"),
    ("cube", "check.rt", "            if clauses(&self.assumed, &row.0).len() == 0 {", "            if false {", "a face of an extension type that cannot hold"),
    ("cube", "check.rt", "        self.check_partial(&rows, &family)?;\n        self.forget_dimensions(n);", "        self.forget_dimensions(n);", "the boundary of an extension type is not typed"),
    ("cube", "check.rt", "                    self.meet(&row.0, Some(&family), &body, &row.1)?;", "", "a cube need not meet its boundary"),
    ("cube", "check.rt", "                self.check(&body, &family)?;\n                for row", "                for row", "the body of a cube is not typed"),
    ("cube", "check.rt", "                self.meet(phi, Some(base), t, u)", "                Ok(())", "`in_s` need not meet the face"),
    ("cube", "check.rt", "                self.check(t, base)?;\n                self.meet", "                self.meet", "what `in_s` holds is not typed"),
    ("cube", "check.rt", "            Term::Sub(a, phi, u) => {\n                let _ = self.sort_of(a)?;\n                self.check_under(phi, u, a)?;", "            Term::Sub(a, _, _) => {\n                let _ = self.sort_of(a)?;", "the element of a subtype is not typed"),
    ("cube", "check.rt", "Term::Interval => *sort == BinderSort::Interval,", "Term::Interval => true,", "a λ of terms makes a function of dimensions"),
    ("cube", "check.rt", "                    Term::Interval | Term::Cofibration => None,\n                    _ => self.sort_of(a)?,", "                    Term::Interval | Term::Cofibration => Some(level::constant(0)),\n                    _ => self.sort_of(a)?,", "a function type over 𝕀 is Kan"),
    ("cube", "check.rt", "                        let _ = self.sort_of(&b)?;\n                    }\n                    self.assumed = outer;\n                    return Ok(None);", "                        let _ = self.sort_of(&b)?;\n                    }\n                    self.assumed = outer;\n                    return Ok(Some(level::constant(0)));", "a partial type is Kan"),
    ("cube", "check.rt", "                if !equivalent(&self.assumed, phi, psi) {", "                if false {", "`λ[φ].` at any `[ψ] → A`"),
    ("cube", "check.rt", "Term::Ext(n, family, _) if *n as usize == rs.len() => Ok", "Term::Ext(_, family, _) => Ok", "a cube at any number of dimensions"),
    # Typing of the Kan operations
    ("kan", "check.rt", "                self.is_kan(&instantiate(line, &z))?;", "                let _ = &z;", "the line of a `coe` is not typed"),
    ("kan", "check.rt", "                self.check(t, &instantiate(line, r))?;", "                self.check(t, &instantiate(line, s))?;", "`coe` takes an element of the far end"),
    ("kan", "check.rt", "                self.check(t, &instantiate(line, r))?;\n                Ok(instantiate(line, s))", "                self.check(t, &instantiate(line, r))?;\n                Ok(instantiate(line, r))", "`coe` stays in the near end"),
    ("kan", "check.rt", "                self.is_kan(a)?;\n", "                let _ = self.sort_of(a)?;\n", "`hcom` at a pretype"),
    ("kan", "check.rt", "                self.check(cap, a)?;\n", "", "the cap is not typed"),
    ("kan", "check.rt", "                self.check_tubes(r, a, tubes, cap)?;\n", "", "the tubes are not typed"),
    ("kan", "check.rt", "            self.meet(&tube.0, Some(ty), &instantiate(&tube.1, r), cap)?;\n", "", "a tube need not meet the cap"),
    ("kan", "check.rt", "        self.agree(ty, &tubes_at(tubes, &z))?;\n", "        let _ = &z;\n", "tubes need not agree"),
    # Their equations
    ("kan", "steps.rt", "Term::Coe(r, s, _, u) => {\n            if same_dimension(assumed, r, s) {", "Term::Coe(_, _, _, u) => {\n            if false {", "`coe r r` is stuck"),
    ("kan", "steps.rt", "Term::Hcom(r, s, _, tubes, cap) => {\n            if same_dimension(assumed, r, s) {", "Term::Hcom(_, s, _, tubes, cap) => {\n            if false {", "`hcom r r` is stuck"),
    ("kan", "steps.rt", "Term::Hcom(r, s, _, tubes, cap) => {\n            if same_dimension(assumed, r, s) {\n                return Some(cap.clone());\n            }\n            if let Some(tube) = live(assumed, tubes) {\n                return Some(instantiate(&tube, s));", "Term::Hcom(r, s, _, tubes, cap) => {\n            if same_dimension(assumed, r, s) {\n                return Some(cap.clone());\n            }\n            if let Some(tube) = live(assumed, tubes) {\n                return Some(instantiate(&tube, r));", "a composite on a face is the tube's near end"),
    ("kan", "kan.rt", "coe(&z, s, line, &tube.1)", "coe(&z, r, line, &tube.1)", "`com` moves its tubes to the near end"),
    ("kan", "kan.rt", "let line = bind(&instantiate_all(b, &[coe(s, &z, a, &x), z.clone()]), mark + 1);", "let line = bind(&instantiate_all(b, &[x.clone(), z.clone()]), mark + 1);", "`coe` at a dependent function type does not move the argument along the line"),
    ("kan", "kan.rt", "app(f, &coe(s, r, a, &x))", "app(f, &x)", "`coe` at a function type does not move the argument back"),
    ("kan", "kan.rt", "let body = if rows.len() == 0 { coe(r, s, &line, &cap) } else { com", "let body = if true { coe(r, s, &line, &cap) } else { com", "`coe` at an extension type forgets the boundary"),
    ("kan", "kan.rt", "let body = if rows.len() == 0 { coe(r, s, &line, &cap) } else { com", "let body = if false { coe(r, s, &line, &cap) } else { com", "`coe` at an extension type without a face is a composite"),
    ("kan", "kan.rt", "            all.push((instantiate_all(&row.0, &values), instantiate_all(&row.1, &values)));\n", "            let _ = row;\n", "`hcom` at an extension type forgets the boundary"),
    ("kan", "kan.rt", "            fillers.push(coe(r, &z, &line, &values[k]));", "            fillers.push(values[k].clone());", "a field's line runs over fields that did not move"),
    ("kan", "kan.rt", "                by_com.push(k > 0);", "                by_com.push(false);", "a record's later fields go by `hcom`"),
    ("kan", "kan.rt", "                by_com.push(k > 0);", "                by_com.push(true);", "a record's first field goes by `com`"),
    ("kan", "kan.rt", "            by_com.push(mentions(&telescope.fields[k].1, k as u32, 0));", "            by_com.push(false);", "a constructor's dependent field goes by `hcom`"),
    ("kan", "kan.rt", "            by_com.push(mentions(&telescope.fields[k].1, k as u32, 0));", "            by_com.push(true);", "every field of a constructor goes by `com`"),
    ("kan", "signature.rt", "        return *i < inside + k;", "        return true;", "a field that names a parameter goes by `com`"),
    ("kan", "kan.rt", "                        _ => same = false,", "                        _ => {}", "a composite of different constructors computes"),
    ("kan", "kan.rt", "let face = conjunction(&clause[outer.len()..clause.len()]);", "let face = node(Term::Top);", "a tube's field holds everywhere"),
    ("kan", "kan.rt", "        if self.data_of(sort).is_closed {\n            return Ok(Some(t.clone()));\n        }", "", "`coe` at a closed sort is stuck on a variable"),
    ("kan", "kan.rt", "        if self.data_of(sort).is_closed {", "        if true {", "`coe` at every plain sort is the identity"),
    # Conversion and evaluation at the cube
    ("cube", "eval.rt", "    fn on_boundary(&mut self, e: &T, rs: &[T]) -> Result<Option<T>, Fault> {", "    fn on_boundary(&mut self, e: &T, rs: &[T]) -> Result<Option<T>, Fault> {\n        if self.context.len() < 4294967295 { return Ok(None); }", "a stuck cube has no boundary"),
    ("cube", "eval.rt", "    fn on_face(&mut self, t: &T) -> Result<Option<T>, Fault> {", "    fn on_face(&mut self, t: &T) -> Result<Option<T>, Fault> {\n        if self.context.len() < 4294967295 { return Ok(None); }", "a stuck `out_s` has no face"),
    ("cube", "eval.rt", "            if holds(&self.assumed, &under_dimensions(&row.0, rs)) {", "            if true {", "a stuck cube is its first face everywhere"),
    ("cube", "eval.rt", "Term::Sub(_, phi, u) if holds(&self.assumed, phi) => Ok", "Term::Sub(_, _, u) => Ok", "`out_s` is its face everywhere"),
    ("cube", "steps.rt", "values.insert(0, r.clone());", "values.push(r.clone());", "a cube's dimensions in the wrong order"),
    ("cube", "conv.rt", "Term::Interval => Ok(same_dimension(&self.assumed, x, y)),", "Term::Interval => Ok(true),", "every two dimensions are equal as arguments"),
    ("cube", "conv.rt", "Term::Cofibration => Ok(equivalent(&self.assumed, x, y)),", "Term::Cofibration => Ok(true),", "every two cofibrations are equal as arguments"),
    ("cube", "conv.rt", "                    if !same_dimension(&self.assumed, &rs[i], &ss[i]) {", "                    if false {", "a stuck cube is equal to itself at other dimensions"),
    ("cube", "conv.rt", "                if n != m {", "                if false {", "extension types of different dimensions"),
    ("cube", "conv.rt", "        if !equivalent(&self.assumed, &phi, &cover(others)) {", "        if false {", "systems on different faces are compared where the first is"),
    ("cube", "conv.rt", "                if !equivalent(&self.assumed, phi, psi) || !self.equal_types(base, other)? {", "                if !self.equal_types(base, other)? {", "subtypes on different faces"),
    ("cube", "conv.rt", "                self.equal_under(phi, Some(base), u, v)\n", "                Ok(true)\n", "subtypes with different elements"),
    ("cube", "conv.rt", "let same = equivalent(&self.assumed, phi, psi);", "let same = true;", "partial types on different faces"),
    ("cube", "conv.rt", "                self.assumed = clause;\n", "                let _ = clause;\n", "a face is not assumed in a comparison"),
    ("kan", "conv.rt", "                if !same || !self.equal(&instantiate(line, r), t, t1)? {", "                if !same {", "two stuck `coe` of different elements"),
    ("kan", "conv.rt", "                if !same || !self.equal(&instantiate(line, r), t, t1)? {", "                if !self.equal(&instantiate(line, r), t, t1)? {", "two stuck `coe` along different lines"),
    ("kan", "conv.rt", "|| !self.equal(ty, cap, cap1)? {", "{", "two stuck composites of different caps"),
    ("kan", "conv.rt", "                Ok(if same { Some(ty.clone()) } else { None })", "                let _ = same;\n                Ok(Some(ty.clone()))", "two stuck composites of different tubes"),
    # Constructors with dimensions, and the Kan operations at data
    ("load", "load.rt", "|| x == \"coe:V/across\"", "", "a name that AnTT keeps is free"),
    ("hit", "boundary.rt", "if r == s || pair.0 >= n || seen.contains(&pair)", "if pair.0 >= n || seen.contains(&pair)", "a face that always holds"),
    ("hit", "boundary.rt", "if r == s || pair.0 >= n || seen.contains(&pair)", "if r == s || seen.contains(&pair)", "a face that never holds"),
    ("hit", "boundary.rt", "if r == s || pair.0 >= n || seen.contains(&pair)", "if r == s || pair.0 >= n", "a face is given twice"),
    ("hit", "boundary.rt", "(c - self.first_constructor) as usize >= self.methods.len()", "false", "a face names a later constructor"),
    ("hit", "boundary.rt", "            Term::Sort(s, _) | Term::Elim(s, _) if *s >= self.signature.first_sort => false,\n", "", "an external term names a sort of the declaration"),
    ("hit", "boundary.rt", "            Term::Con(c, _) | Term::PathCon(c, _) if *c >= self.first_constructor => false,\n", "", "an external term names a constructor of the declaration"),
    ("hit", "boundary.rt", "                Some(k) => self.fields[k].1.is_none(),", "                Some(_) => true,", "an external term names a recursive field"),
    ("hit", "boundary.rt", "            Term::Free(_) => !kernel.is_dimension(t),\n", "            Term::Free(_) => true,\n", "a dimension for an external term"),
    ("hit", "boundary.rt", "if r.domains.len() != length + arguments.len() {", "if false {", "a recursive field at any number of arguments in a face"),
    ("hit", "boundary.rt", "            for x in &arguments {\n                self.external(kernel, x)?;\n            }\n", "", "the arguments of a recursive field in a face are not looked at"),
    ("hit", "boundary.rt", "            if length == 0 {\n                return Err(SHAPE);\n            }\n            let mark", "            let mark", "a λ in a face where no argument is to come"),
    ("hit", "boundary.rt", "                None => self.external(kernel, &fields[k])?,", "                None => {}", "an external field of a face's constructor is not looked at"),
    ("hit", "boundary.rt", "if levels[..] != *self.levels || !same_variables(&arguments[0..np], self.params) {", "if !same_variables(&arguments[0..np], self.params) {", "a constructor at other levels in a face"),
    ("hit", "boundary.rt", "if levels[..] != *self.levels || !same_variables(&arguments[0..np], self.params) {", "if levels[..] != *self.levels {", "a constructor at other parameters in a face"),
    ("hit", "boundary.rt", "                if !kernel.is_dimension(r) {\n                    return Err(SHAPE);\n                }\n", "                let _ = r;\n", "a constructor in a face at what is no dimension"),
    ("hit", "boundary.rt", "                    if !self.keeps_off(&tube.0) || has_symbol(&tube.0) {", "                    if has_symbol(&tube.0) {", "the face of a tube in a face names a sort"),
    ("hit", "boundary.rt", "            self.external(kernel, index)?;\n            motive", "            motive", "the index of a composite in a face is not looked at"),
    ("hit", "boundary.rt", "                if unwind(&at_w).1.len() == self.params.len() {\n                    return Err(SHAPE);\n                }\n", "", "`fcoe` in a face at a sort without indices"),
    ("hit", "boundary.rt", "Ok(com(r, s, &line, &read, &self.read(kernel, cap, 0)?))", "Ok(com(r, s, &line, &[], &self.read(kernel, cap, 0)?))", "the reading of a composite drops its tubes"),
    ("hit", "boundary.rt", "Some(r) => t = app(&t, &self.read(kernel, &fields[k], r.domains.len())?),", "Some(r) => t = app(&t, &{ let _ = self.read(kernel, &fields[k], r.domains.len())?; fields[k].clone() }),", "the reading of a recursive argument is the argument"),
    ("hit", "signature.rt", "            if dimensions > 0 {\n                return Err(Fault::No(\"Parse\"));\n            }\n            let recursive", "            let recursive", "a field after a dimension"),
    ("hit", "signature.rt", " || mentions(index, dimensions as u32, 0) {", " {", "a dimension in the target's index"),
    ("hit", "signature.rt", "if mentions_a_sort(&row.0, signature.first_sort) {", "if false {", "a sort in the cofibration of a face"),
    ("hit", "data.rt", "        self.check_faces(&signature)\n", "        Ok(())\n", "the faces of a constructor are not typed"),
    ("hit", "data.rt", "        self.walk_faces(&signature)?;\n", "", "the faces of a constructor are not walked"),
    ("hit", "data.rt", "            check_equations(constructor)?;\n", "            let _ = check_equations(constructor);\n", "the equations of the faces are not looked at"),
    ("hit", "data.rt", "            if holds(&self.assumed, &instantiate_all(&face.0, &values)) {", "            if false {", "a constructor has no faces"),
    ("hit", "data.rt", "            if holds(&self.assumed, &instantiate_all(&face.0, &values)) {", "            if true {", "a constructor is its first face everywhere"),
    ("hit", "data.rt", "is_plain: !has_indices && !has_dimensions", "is_plain: !has_indices", "a declaration with path constructors is plain"),
    ("hit", "data.rt", "        is_simple = is_simple && !has_indices;\n", "", "a declaration with an index is closed"),
    ("hit", "data.rt", "let mut is_simple = signature.params.len() == 0;", "let mut is_simple = true;", "a declaration with a parameter is closed"),
    ("hit", "data.rt", "sides.push((tube.0.clone(), shared.at(indices, &tube.1)));", "", "an eliminator drops the tubes of a composite"),
    ("hit", "data.rt", "Ok(Some(com(r, s, &line, &sides, &shared.at(indices, cap))))", "Ok(Some(shared.at(indices, cap)))", "an eliminator at a composite is that at its cap"),
    ("hit", "data.rt", "Ok(Some(node(Term::Coe(r.clone(), s.clone(), app(&apply(&motive, &along), &filler), shared.at(&start, t)))))", "{ let _ = filler; Ok(Some(shared.at(&start, t))) }", "an eliminator at a formal coercion does not coerce"),
    ("hit", "data.rt", "Ok(Some(at(&cube, &own[dimensions..own.len()])))", "Ok(Some(at(&cube, &{ let mut b = own[dimensions..own.len()].to_vec(); b.reverse(); b })))", "an eliminator at a constructor swaps its dimensions"),
    ("hit", "data.rt", "family = bind_outside(&family, x, i);", "family = bind_outside(&family, x, c.dimensions as u32 - 1 - i);", "a method's dimensions in the wrong order"),
    ("hit", "steps.rt", "Term::Fcoe(r, s, _, u) => {\n            if same_dimension(assumed, r, s) {", "Term::Fcoe(_, _, _, u) => {\n            if true {", "a formal coercion is its argument"),
    ("hit", "kan.rt", "        // G3\n        if self.data_of(sort).is_closed {", "        if self.data_of(sort).params == 0 {", "`coe` at a sort without parameters is the identity"),
    ("hit", "kan.rt", "        // G2: elsewhere the composite is a value\n        if !self.data_of(sort).is_plain {\n            return Ok(None);\n        }\n", "        if !self.data_of(sort).is_plain {\n            return Ok(Some(cap.clone()));\n        }\n", "a composite with no live tube is its cap"),
    ("hit", "kan.rt", "moved.push((tube.0.clone(), line.tcoe(r, s, indices, &tube.1)));", "", "`tcoe` drops the tubes of a composite"),
    ("hit", "kan.rt", "Ok(Some(fcoe(u, v, &moved, &line.tcoe(r, s, &start, inner))))", "{ let _ = moved; Ok(Some(line.tcoe(r, s, &start, inner))) }", "`tcoe` drops a formal coercion"),
    ("hit", "kan.rt", "            tubes.push((instantiate_all(&face.0, &all), bind(&side, x)));\n", "            let _ = side;\n", "`coe` at a constructor has no correction at its faces"),
    ("hit", "kan.rt", "        if indices.len() == 0 && faces.len() == 0 {\n            return built;\n        }\n", "        if faces.len() == 0 {\n            return built;\n        }\n", "`tcoe` at a constructor does not go back to the index"),
    ("hit", "kan.rt", "            if is_indexed {\n                side = fcoe", "            if false {\n                side = fcoe", "the correction at a face does not go back to the index"),
    ("hit", "kan.rt", "line.tcoe(&y, s, &target, &instantiate_all(&at_levels(&face.1, &line.levels), &all));", "line.tcoe(r, s, &target, &instantiate_all(&at_levels(&face.1, &line.levels), &all));", "the correction at a face starts at r"),
    ("hit", "kan.rt", "hcom(s, r, &ty, &tubes, &core)", "hcom(r, s, &ty, &tubes, &core)", "the correction of `coe` goes from r to s"),
    ("hit", "kan.rt", "Ok(Some(fcoe(r, s, &along, &line.tcoe(r, s, &start, t))))", "{ let _ = along; Ok(Some(line.tcoe(r, s, &start, t))) }", "`coe` at an indexed sort leaves out the indices' own line"),
    ("hit", "kan.rt", "let mut values = reversed(&self.coe_fields(line.z, r, &y, &telescope, fields));", "let mut values = reversed(&self.coe_fields(line.z, r, s, &telescope, fields));", "a stage of a constructor has the fields at s"),
    ("hit", "check.rt", "        if arguments.len() == np {\n            return Err(Fault::No(\"ExpectedDataType\"));\n        }\n", "", "`fcoe` at a sort without indices"),
    ("hit", "check.rt", "        if !self.equal_types(&apply(&head, &arguments[0..np]), &apply(&head, &first[0..np]))? {", "        if false {", "`fcoe` moves the parameters"),
    ("hit", "check.rt", "        self.check(t, &start)?;\n        Ok(instantiate(line, s))", "        Ok(instantiate(line, s))", "the argument of `fcoe` is not typed"),
    ("hit", "check.rt", "        if params.len() != self.data_of(*sort).params || telescope.len() == 0 {", "        if params.len() != self.data_of(*sort).params {", "`tcoe` at a sort without indices"),
    ("hit", "check.rt", "        let _ = self.infer(&instantiate(line, &z))?;\n", "        let _ = z;\n", "the line of `tcoe` is not typed"),
    ("hit", "check.rt", "            self.check(&indices[k], &instantiate_all(&at_levels(&telescope[k], levels), &values))?;\n", "", "the indices of `tcoe` are not typed"),
    ("hit", "check.rt", "        self.check(t, &apply(&start, indices))?;\n", "", "the argument of `tcoe` is not typed"),
    ("hit", "class.rt", "                if !matches!(&head.term, Term::Sort(_, _)) {\n                    return Err(ILL_SORTED);\n                }\n", "", "the line of `tcoe` is any term"),
    ("hit", "class.rt", "self.at_arity(self.data_of(self.constructors[*c as usize].sort).levels, levels)", "Ok(())", "a constructor at any number of levels"),
    ("hit", "conv.rt", "(Term::PathCon(c, ls), Term::PathCon(d, ks)) if c == d && are_same_levels(ls, ks) =>", "(Term::PathCon(c, ls), Term::PathCon(d, ks)) if are_same_levels(ls, ks) || c == d =>", "two constructors with dimensions are equal"),
    ("hit", "conv.rt", "if !same || !self.equal_types(&start, &apply(&instantiate(line, r), indices1))? || !self.equal(&start, t, t1)? {", "if !same || !self.equal(&start, t, t1)? {", "two `tcoe` are compared without their indices"),
    ("hit", "conv.rt", "if !same || !self.equal_types(&start, &apply(&instantiate(line, r), indices1))? || !self.equal(&start, t, t1)? {", "if !same || !self.equal_types(&start, &apply(&instantiate(line, r), indices1))? {", "two `tcoe` are compared without their arguments"),
    # Found by an attack on the kernel: some were caught by no file at the time
    ("attack", "term.rt", "facts.child(u, 1);", "facts.child(u, 2);", "a let hides one bound variable too many"),
    ("attack", "term.rt", "self.child(&field.1, before);", "self.child(&field.1, before + 1);", "a record type's field hides one variable too many"),
    ("attack", "term.rt", "self.levels = self.levels || *levels;", "self.levels = *levels;", "a node has level parameters only if its last child has"),
    ("attack", "term.rt", "if *free > self.free {", "if *free > self.free && binders == 0 {", "`free` misses what is under a binder"),
    ("attack", "term.rt", "Term::Type(l) => facts.levels(&[l.clone()]),", "Term::Type(l) => facts.digest = mixed(facts.digest, level::digest(l)),", "`levels` misses Type ℓ"),
    ("attack", "term.rt", "self.levels = self.levels || level::has_params(l);", "self.levels = level::has_params(l);", "`levels` looks at the last level argument alone"),
    ("attack", "term.rt", "Term::Let(walk(put, a, depth), walk(put, t, depth),", "Term::Let(walk(put, a, depth), t.clone(),", "substitution passes over a let's value"),
    ("attack", "term.rt", "Term::Let(walk(put, a, depth), walk(put, t, depth),", "Term::Let(a.clone(), walk(put, t, depth),", "substitution passes over a let's type"),
    ("attack", "term.rt", "out.push((field.0, walk(put, &field.1, depth)));", "out.push((field.0, walk(put, &field.1, depth + 1)));", "substitution counts a binder at a literal's fields"),
    ("attack", "level.rt", "const LARGEST: u64 = 16777216;", "const LARGEST: u64 = 16777217;", "the greatest level is one more"),
    ("attack", "level.rt", "larger(a.offsets[i].1, b.offsets[j].1)", "b.offsets[j].1", "the join takes the right offset"),
    ("attack", "level.rt", "l.offsets.len() > 0", "l.offsets.len() > 1", "a level with one parameter has none"),
    ("attack", "level.rt", "sum = max(&sum, &plus(&args[pair.0 as usize], pair.1));", "sum = plus(&args[pair.0 as usize], pair.1);", "an instance keeps the last parameter alone"),
    ("attack", "level.rt", "Level { constant: l.constant + n, offsets }", "Level { constant: if offsets.len() > 0 { l.constant } else { l.constant + n }, offsets }", "α + n is not saturated"),
    ("attack", "eval.rt", "values.insert(0, proj(t, self.fields[i].0));", "values.insert(0, proj(t, self.fields[0].0));", "a field's type sees only the first field of the element"),
    ("attack", "eval.rt", "before.push(literal[i].1.clone());", "before.push(literal[0].1.clone());", "a literal's field type sees only the first field"),
    ("attack", "eval.rt", "Some(value) => value.clone(),\n                None => return Ok(Err(t.clone())),", "Some(_) => return Ok(Err(t.clone())),\n                None => return Ok(Err(t.clone())),", "a let's variable is not unfolded"),
    ("attack", "eval.rt", "Ok(self.unfolded_head(&stuck))", "Err(self.unfolded_head(&stuck))", "whnf unfolds one definition"),
    ("attack", "eval.rt", "Some(Fields { fields, outside })", "{ let mut outside = outside; outside.reverse(); Some(Fields { fields, outside }) }", "a declared record's parameters in the wrong order"),
    ("attack", "term.rt", "for i in 0..ks.len() {", "for i in 1..ks.len() {", "the first level argument is not compared"),
    ("attack", "term.rt", "for i in 0..ks.len() {", "for i in 0..(if ks.len() > 1 { 1 } else { ks.len() }) {", "only the first level argument is compared"),
    ("attack", "conv.rt", "(Term::Type(l), Term::Type(k)) => Ok(l == k),", "(Term::Type(l), Term::Type(k)) => Ok(crate::level::at_most(k, l)),", "universes are cumulative downwards"),
    ("attack", "conv.rt", "if let Some(record) = self.fields(&ty) {\n            for", "if let (Some(record), Term::RecTy(_)) = (self.fields(&ty), &ty.term) {\n            for", "no η at declared records"),
    ("attack", "conv.rt", "let ty = self.whnf(&ty)?;\n                let Term::Pi", "let ty = self.whnf_core(&ty)?;\n                let Term::Pi", "a stuck application's type is not unfolded"),
    ("attack", "conv.rt", "if fields.len() != others.len() {", "if fields.len() < others.len() {", "a record type is equal to a shorter one"),
    ("attack", "check.rt", "for k in 0..literal.len() {\n            if literal[k].0", "for k in 1..literal.len() {\n            if literal[k].0", "a literal's first label is not compared"),
    ("attack", "check.rt", "for k in 0..literal.len() {\n            if literal[k].0", "for k in 0..(if literal.len() > 2 { 2 } else { literal.len() }) {\n            if literal[k].0", "only a literal's first two labels are compared"),
    ("attack", "check.rt", "sum = level::max(&sum, &l);", "if sum == level::constant(0) {\n                sum = l;\n            }", "a telescope is at its first level that is not 0"),
    ("attack", "check.rt", "let ty = self.infer(f)?;\n                let ty = self.whnf(&ty)?;", "let ty = self.infer(f)?;\n                let ty = self.whnf_core(&ty)?;", "a function's type is not unfolded"),
    ("attack", "check.rt", "let ty = self.infer(r)?;\n                let ty = self.whnf(&ty)?;", "let ty = self.infer(r)?;\n                let ty = self.whnf_core(&ty)?;", "a projected term's type is not unfolded"),
    ("attack", "check.rt", "let ty = self.whnf(ty)?;\n                match self.fields", "let ty = self.whnf_core(ty)?;\n                match self.fields", "a literal's type is not unfolded"),
    ("attack", "load.rt", "if !level::at_most(&least, &new.level) {", "if !level::at_most(&new.level, &least) {", "a declared record's universe is at most its fields'"),
    ("attack", "load.rt", "ty = node(Term::Pi(new.params[k].1.clone(), ty));", "ty = node(Term::Pi(new.params[new.params.len() - 1 - k].1.clone(), ty));", "a declared record's parameters in the wrong order"),
    ("attack", "load.rt", "let _ = self.telescope(&new.params, &mut values)?;\n        let least = self.telescope(&new.fields, &mut values)?;", "let params = self.telescope(&new.params, &mut values)?;\n        let least = level::max(&params, &self.telescope(&new.fields, &mut values)?);", "a declared record has to hold its parameters"),
    ("attack", "load.rt", "is_taken_by_the_kernel(x) || ", "", "the kernel's names may be taken"),
    ("attack", "load.rt", "scope.bind_label(&field.0);", "scope.bind(&field.0);", "a declared field named `_` does not bind"),
    ("attack", "load.rt", "scope.bind(&param.0);", "scope.bind_label(&param.0);", "a parameter named `_` binds"),
    ("attack", "scope.rt", "            self.bind(\"_\");\n        }\n        self.forget(self.locals.len() - depth);", "        }\n        self.forget(self.locals.len() - depth);", "a group's domains are not moved under the names before"),
    ("attack", "scope.rt", "if ls.len() > 0 {\n                    return Err(Fault::No(\"Parse\"));\n                }", "", "level arguments after a projection are ignored"),
    ("attack", "scope.rt", "self.bind(&parts[k].0);", "self.bind_label(&parts[k].0);", "`_` in a product binds"),
    ("attack", "parser.rt", "if last_named && self.peek() == Tok::Arrow {", "if false {", "`(x : A) × (y : B) → C` is read"),
    ("attack", "parser.rt", "if names[..i].contains(&names[i]) {", "if false {", "a level parameter twice"),
    ("attack", "parser.rt", "if names.len() == 0 { None } else { Some(names) }", "Some(names)", "empty level parameters"),
    ("attack", "parser.rt", "let x = xs.pop()?;\n            if xs.len() > 0 {\n                return None;\n            }", "let x = xs.pop()?;", "a declared record's group of parameters is its last name"),
    ("attack", "parser.rt", "let y = names.pop()?;\n                if names.len() > 0 {\n                    return None;\n                }", "let y = names.pop()?;", "a group in a product is its last name"),
    ("attack", "parser.rt", "if token.column < column {\n                    return None;\n                }", "", "a field's line may begin left of the first"),
    ("attack", "parser.rt", "if waiting != defines {", "if waiting.is_some() != defines.is_some() {", "a signature and a definition of two names"),
    ("attack", "parser.rt", "} else if token.column > 0 && block.len() == 0 {", "} else if false {", "a text that begins in no declaration's column"),
    ("attack", "parser.rt", "_ => return None,\n            },\n            Tok::LBrack", "_ => Raw::I1,\n            },\n            Tok::LBrack", "every number is a term"),
    ("attack", "lexer.rt", " || (word.len() > 1 && word[0] == b'0')", "", "a number may begin with 0"),
    ("attack", "lexer.rt", "if !all_digits(word) || word[0] == b'0' {", "if !all_digits(word) {", "`x@0`"),
    ("attack", "lexer.rt", "depth += 1;\n            i += 2;", "depth = 1;\n            i += 2;", "comments do not nest"),
    ("attack", "lexer.rt", "let touching = start > 0 && text[start - 1] != b' ' && text[start - 1] != b'\\n';", "let touching = true;", "a projection's dot may stand after a space"),
    ("attack", "lexer.rt", "if !is_escaped(code) {\n            return None;\n        }", "", "an escape that is not needed"),
    ("attack", "lexer.rt", "|| (text[after] == b'{' && after + 1 < text.len() && text[after + 1] == b'-')", "", "no comment after a binder's dot"),
    ("attack", "characters.rt", "if FORBIDDEN[middle].1 < c {", "if FORBIDDEN[middle].1 <= c {", "the last character of each forbidden range is allowed"),
    ("attack", "characters.rt", "c != 10 && (c < 32 || c == 127)", "c != 10 && c < 32", "DEL is allowed"),
    # V types, composites of types and the built-in definitions
    ("universe", "universe.rt", "Term::Pi(a.clone(), b.clone())), node(Term::Pi(b.clone(), contractible))", "Term::Pi(a.clone(), b.clone())), node(Term::Pi(a.clone(), contractible))", "an equivalence is over its domain"),
    ("universe", "universe.rt", "let to_center = path(over(3), bound(1), bound(2));", "let to_center = path(over(3), bound(2), bound(1));", "the paths of a contractible type lead away from the center"),
    ("universe", "universe.rt", "path(b.clone(), app(&f, &bound(1)), y)", "path(b.clone(), y, app(&f, &bound(1)))", "a path of a fiber goes the other way"),
    ("universe", "universe.rt", "let start = v.at(r);\n    let end = v.at(s);\n    let n", "let start = v.at(s);\n    let end = v.at(s);\n    let n", "HV3 projects at its end"),
    ("universe", "universe.rt", "let n = coe(r, s, &v.b, &start.vproj(u));", "let n = start.vproj(u);", "HV3 does not coerce in B"),
    ("universe", "universe.rt", "node(Term::Rec(pair(u.clone(), node(Term::Cube(n.clone())))))", "node(Term::Rec(pair(proj(&center, FIRST), node(Term::Cube(n.clone())))))", "HV3 has another point in the fiber"),
    ("universe", "universe.rt", "vec![(equation(r, &zero()), from_point), (equation(r, &one()), proj(&center, FIRST))]", "vec![(equation(r, &one()), proj(&center, FIRST))]", "HV3 loses the tube of r = 0 in its fiber"),
    ("universe", "universe.rt", "vec![(equation(r, &zero()), from_point), (equation(r, &one()), proj(&center, FIRST))]", "vec![(equation(r, &zero()), from_point)]", "HV3 loses the tube of r = 1 in its fiber"),
    ("universe", "universe.rt", "let o = hcom(&one(), &zero(), &fibers, &sides, &proj(&center, FIRST));", "let o = hcom(&zero(), &one(), &fibers, &sides, &proj(&center, FIRST));", "HV3 composes the other way in its fiber"),
    ("universe", "universe.rt", "        (equation(r, &zero()), n.clone()),\n        (equation(r, s), n.clone()),", "        (equation(r, s), n.clone()),", "HV3 loses the tube of r = 0 in B"),
    ("universe", "universe.rt", "        (equation(r, &zero()), n.clone()),\n        (equation(r, s), n.clone()),", "        (equation(r, &zero()), n.clone()),", "HV3 loses the tube of r = s in B"),
    ("universe", "universe.rt", "(equation(s, &zero()), at(&proj(&o, SECOND), &[bound(0)])),", "", "HV3 loses the tube of s = 0 in B"),
    ("universe", "universe.rt", "let corrected = hcom(&one(), s, &end.b, &tubes, &n);", "let corrected = n;", "HV3 leaves its second part uncorrected"),
    ("universe", "universe.rt", "if same_dimension(&self.assumed, &v.r, &node(Term::Free(z))) {", "if false {", "HV2 is used where the line moves the dimension"),
    ("universe", "universe.rt", "app(&proj(&instantiate(&line.e, &w), FIRST), &coe(r, &w, &line.a, u))", "app(&proj(&instantiate(&line.e, r), FIRST), &coe(r, &w, &line.a, u))", "HV2 takes the equivalence of its start all along"),
    ("universe", "universe.rt", "let tubes = vec![(equation(&v.r, &zero()), bind(&moved, x)), (equation(&v.r, &one()), bind(&coe(r, &w, &line.b, u), x))];", "let tubes = vec![(equation(&v.r, &one()), bind(&coe(r, &w, &line.b, u), x))];", "HV2 loses its tube at 0"),
    ("universe", "universe.rt", "let tubes = vec![(equation(&v.r, &zero()), bind(&moved, x)), (equation(&v.r, &one()), bind(&coe(r, &w, &line.b, u), x))];", "let tubes = vec![(equation(&v.r, &zero()), bind(&moved, x))];", "HV2 loses its tube at 1"),
    ("universe", "universe.rt", "line.at(s).vin(&coe(r, s, &line.a, u), &com(", "line.at(r).vin(&coe(r, s, &line.a, u), &com(", "HV2 answers at its start"),
    ("universe", "universe.rt", "all.push((tube.0.clone(), v.vproj(&tube.1)));", "", "HV1 loses the tubes"),
    ("universe", "universe.rt", "        all.push((equation(&v.r, &zero()), bind(&moved, x)));\n", "", "HV1 loses its tube at 0"),
    ("universe", "universe.rt", "        all.push((equation(&v.r, &one()), bind(&hcom(r, &w, &v.b, tubes, cap), x)));\n", "", "HV1 loses its tube at 1"),
    ("universe", "universe.rt", "v.vin(&hcom(r, s, &v.a, tubes, cap), &hcom(r, s, &v.b, &all, &v.vproj(cap)))", "v.vin(cap, &hcom(r, s, &v.b, &all, &v.vproj(cap)))", "HV1 does not compose in A"),
    ("universe", "universe.rt", "all.push((tube.0.clone(), c.cap(&tube.1)));", "", "HU1 loses the tubes"),
    ("universe", "universe.rt", "all.push((tube.0.clone(), bind(&coe(&c.s, &c.r, &tube.1, &hcom(r, &w, &far, tubes, cap)), x)));", "", "HU1 loses the tubes of the type"),
    ("universe", "universe.rt", "all.push((tube.0.clone(), bind(&coe(&c.s, &c.r, &tube.1, &hcom(r, &w, &far, tubes, cap)), x)));", "all.push((tube.0.clone(), bind(&coe(&c.s, &c.r, &tube.1, &hcom(r, s, &far, tubes, cap)), x)));", "HU1 does not compose along its tubes"),
    ("universe", "universe.rt", "        all.push((equation(&c.r, &c.s), bind(&hcom(r, &w, &c.a, tubes, cap), x)));\n", "", "HU1 loses its tube of r = s"),
    ("universe", "universe.rt", "sides.push(hcom(r, s, &far, tubes, cap));", "sides.push(cap.clone());", "HU1 does not compose in its sides"),
    ("universe", "universe.rt", "let far = instantiate(&tube.1, &c.s);\n            all", "let far = instantiate(&tube.1, &c.r);\n            all", "HU1 composes in the near types"),
    ("universe", "universe.rt", "far.push(bind(&instantiate(&tube.1, &c.s), x));", "far.push(bind(&instantiate(&tube.1, &c.r), x));", "HU2 coerces in the near types"),
    ("universe", "universe.rt", "always.push(for_all(&tube.0, x));", "always.push(node(Term::Bot));", "HU2 loses the tubes that stay"),
    ("universe", "universe.rt", "coe(&there.s, z, &there.tubes[i].1, &coe(r, w, &far[i], m))", "coe(&there.r, z, &there.tubes[i].1, &coe(r, w, &far[i], m))", "HU2 starts at the near end"),
    ("universe", "universe.rt", "            o_tubes.push((tube.0.clone(), bind(&coe(&v, &start.r, &tube.1, &coe(&start.s, &v, &tube.1, m)), k)));\n", "", "HU2 forgets the tubes of its start"),
    ("universe", "universe.rt", "let o = |z: &T| hcom(&start.s, z, &start.a, &o_tubes, &start.cap(m));", "let o = |z: &T| start.cap(m);", "HU2 does not correct its cap"),
    ("universe", "universe.rt", "p_tubes.push((always[i].clone(), bind(&n(i, &v, &instantiate(&line.r, &v)), k)));", "", "HU2 loses the tubes of its cap"),
    ("universe", "universe.rt", "q_tubes.push((always[i].clone(), bind(&n(i, s, &v), k)));", "", "HU2 loses the tubes of its sides"),
    ("universe", "universe.rt", "        p_tubes.push((for_all(&equation(&c.r, &c.s), x), bind(&coe(r, &v, &line.a, m), k)));\n", "", "HU2 loses the tube of ends that are always equal"),
    ("universe", "universe.rt", "for_all(&equation(&c.r, &c.s), x)", "bind(&equation(&c.r, &c.s), x)", "HU2 takes ends that are equal somewhere"),
    ("universe", "universe.rt", "            own.push((equation(r, s), bind(&coe(&end.s, &v, &tube.1, m), k)));\n", "", "HU2 loses the tube of r = s in its sides"),
    ("universe", "universe.rt", "            h_tubes.push((tube.0.clone(), bind(&coe(&v, &end.r, &tube.1, &q(&v)), k)));\n", "", "HU2 loses the faces of its end"),
    ("universe", "universe.rt", "        h_tubes.push((equation(r, s), bind(&o(&v), k)));\n", "", "HU2 loses the tube of r = s"),
    ("universe", "universe.rt", "let p = com(r, s, &line.a, &p_tubes, &o(&start.r));", "let p = o(&start.r);", "HU2 does not coerce its cap"),
    ("universe", "steps.rt", "return Some(app(&proj(e, FIRST), u));", "return Some(u.clone());", "`vproj` at 0 is the identity"),
    ("universe", "universe.rt", "return Ok(Ok(b.clone()));", "return Ok(Err(t.clone()));", "`vproj` does not compute at `vin`"),
    ("universe", "steps.rt", "Term::Coe(s.clone(), r.clone(), line, u.clone())", "Term::Coe(r.clone(), s.clone(), line, u.clone())", "`cap` on a tube coerces the other way"),
    ("universe", "universe.rt", "return Ok(Ok(cap.clone()));", "return Ok(Err(t.clone()));", "`cap` does not compute at `box`"),
    ("universe", "steps.rt", "return live_side(assumed, sides);", "return live_side(assumed, sides).map(|_| cap.clone());", "a `box` is its cap on a side"),
    ("universe", "steps.rt", "Term::Box(r, s, _, sides, cap) => {\n            if same_dimension(assumed, r, s) {\n                return Some(cap.clone());\n            }\n", "Term::Box(_, _, _, sides, _) => {\n", "a `box` of equal ends does not compute"),
    ("universe", "universe.rt", "        self.check_under(&start, &v.e, &equivalence(&v.a, &v.b))?;\n", "", "V: the equivalence is not checked"),
    ("universe", "universe.rt", "        self.check_under(&start, &v.a, &universe(l.clone()))?;\n", "", "V: A is not checked"),
    ("universe", "universe.rt", "        let l = self.is_type(&v.b)?;\n", "        let l = level::constant(0);\n", "V: B is not checked"),
    ("universe", "universe.rt", "        self.check_tubes(&c.r, &ty, &c.tubes, &c.a)?;\n", "", "a composite whose tubes are not checked"),
    ("universe", "universe.rt", "        if !level::is_small(&l) {\n            return Err(Fault::No(\"LevelTooLarge\"));\n        }\n", "", "a composite in a universe of any size"),
    ("universe", "universe.rt", "        if !self.equal_types(&v.ty(), ty)? {", "        if false {", "the type that a `vin` carries is not compared"),
    ("universe", "universe.rt", "        self.check(b, &v.b)?;\n", "", "`vin`: v is not checked"),
    ("universe", "universe.rt", "        self.check_under(&start, u, &v.a)?;\n", "", "`vin`: u is not checked"),
    ("universe", "universe.rt", "self.meet(&start, Some(&v.b), &app(&proj(&v.e, FIRST), u), b)", "Ok(())", "`vin`: u and v need not meet"),
    ("universe", "universe.rt", "        if !self.equal_types(&found, ty)? {", "        if false {", "the type that a `box` carries is not compared"),
    ("universe", "universe.rt", "        self.check(cap, &c.a)?;\n", "", "`box`: the cap is not checked"),
    ("universe", "universe.rt", "            self.check_under(&side.0, &side.1.1, &instantiate(&side.1.0, &c.s))?;\n", "", "`box`: a side is not checked"),
    ("universe", "universe.rt", "self.check_under(&side.0, &side.1.1, &instantiate(&side.1.0, &c.s))?;", "self.check_under(&side.0, &side.1.1, &instantiate(&side.1.0, &c.r))?;", "`box`: a side is checked at the near end"),
    ("universe", "universe.rt", "            self.meet(&side.0, Some(&c.a), &coe(&c.s, &c.r, &side.1.0, &side.1.1), cap)?;\n", "", "`box`: a side need not meet the cap"),
    ("universe", "universe.rt", "                self.meet(&both, Some(&instantiate(&sides[i].1.0, &c.s)), &sides[i].1.1, &sides[j].1.1)?;\n", "", "`box`: two sides need not agree"),
    ("universe", "universe.rt", "if !same_dimension(&self.assumed, &v.r, &w.r) || !self.equal_types(&v.b, &w.b)? {", "if !self.equal_types(&v.b, &w.b)? {", "V types at two dimensions are equal"),
    ("universe", "universe.rt", "if !same_dimension(&self.assumed, &v.r, &w.r) || !self.equal_types(&v.b, &w.b)? {", "if !same_dimension(&self.assumed, &v.r, &w.r) {", "V types over two B are equal"),
    ("universe", "universe.rt", "Ok(self.equal_under(&start, None, &v.a, &w.a)? && self", "Ok(self", "V types over two A are equal"),
    ("universe", "universe.rt", "self.equal_under(&start, None, &v.a, &w.a)? && self.equal_under(&start, Some(&equivalence(&v.a, &v.b)), &v.e, &w.e)?", "self.equal_under(&start, None, &v.a, &w.a)?", "V types over two equivalences are equal"),
    ("universe", "universe.rt", "if !same_dimension(&self.assumed, &c.r, &d.r) || ", "if ", "composites of two starts are equal"),
    ("universe", "universe.rt", "!same_dimension(&self.assumed, &c.s, &d.s) || !self.equal_types(&c.a, &d.a)?", "!self.equal_types(&c.a, &d.a)?", "composites of two ends are equal"),
    ("universe", "universe.rt", "!same_dimension(&self.assumed, &c.s, &d.s) || !self.equal_types(&c.a, &d.a)?", "!same_dimension(&self.assumed, &c.s, &d.s)", "composites of two caps are equal"),
    ("universe", "universe.rt", "        let answer = self.equal_systems(&ty, &tubes_at(&c.tubes, &z), &tubes_at(&d.tubes, &z))?;", "        let answer = true;", "composites of two systems are equal"),
    ("universe", "conv.rt", "self.equal(y, &v.vproj(a), &v.vproj(b))? && self.equal_under(&start, Some(x), a, b)?", "self.equal(y, &v.vproj(a), &v.vproj(b))?", "η at V forgets the face"),
    ("universe", "conv.rt", "self.equal(y, &v.vproj(a), &v.vproj(b))? && self.equal_under(&start, Some(x), a, b)?", "self.equal_under(&start, Some(x), a, b)?", "η at V forgets `vproj`"),
    ("universe", "conv.rt", "self.equal(base, &c.cap(a), &c.cap(b))? && self.equal_under(&cover(tubes), Some(&ty), a, b)?", "self.equal(base, &c.cap(a), &c.cap(b))?", "η at a composite forgets its faces"),
    ("universe", "conv.rt", "self.equal(base, &c.cap(a), &c.cap(b))? && self.equal_under(&cover(tubes), Some(&ty), a, b)?", "self.equal_under(&cover(tubes), Some(&ty), a, b)?", "η at a composite forgets `cap`"),
    ("universe", "cof.rt", "            } else if is_variable(s, x) {\n                node(Term::Bot)\n", "            } else if is_variable(s, x) {\n                phi.clone()\n", "∀x keeps an equation of x"),
    ("universe", "cof.rt", "if is_variable(s, x) { node(Term::Top) } else { node(Term::Bot) }", "node(Term::Bot)", "∀x of `x = x` is ⊥"),
    ("universe", "cof.rt", "Term::Or(a, b) => node(Term::Or(for_all(a, x), for_all(b, x))),", "Term::Or(_, _) => phi.clone(),", "∀x does not go under ∨"),
    ("universe", "scope.rt", "\"Fiber\" => Some(0),\n        \"IsContr\" => Some(1),", "\"Fiber\" => Some(1),\n        \"IsContr\" => Some(0),", "two built-in definitions are exchanged"),
    ("universe", "scope.rt", "Err(1) if self.names.is_taken(x) => past_the_item = true,", "", "`x@k` does not reach the built-in definition"),
    ("universe", "load.rt", "= λ C. (c : C) × ((d : C) → Path C d c)", "= λ C. (c : C) × ((d : C) → Path C c d)", "the built-in `IsContr` is another"),
    # Proposition symbols and sealed constants
    ("seal", "cof.rt", "Term::Symbol(p, _) => has(assumed, Atom::Symbol(*p)),", "Term::Symbol(_, _) => true,", "every symbol holds"),
    ("seal", "cof.rt", "Term::Symbol(p, _) => has(assumed, Atom::Symbol(*p)),", "Term::Symbol(_, _) => { let mut any = false; for atom in assumed { any = any || matches!(atom, Atom::Symbol(_)); } any }", "one symbol is as good as another"),
    ("seal", "cof.rt", "            for clause in clauses(assumed, bound) {\n                add(&mut out, with(&clause, Atom::Symbol(*p)));\n            }", "            let _ = bound;\n            add(&mut out, with(assumed, Atom::Symbol(*p)));", "a symbol does not entail its bound"),
    ("seal", "cof.rt", "                add(&mut out, with(&clause, Atom::Symbol(*p)));", "                add(&mut out, clause);", "a symbol that is assumed is its bound"),
    ("seal", "cof.rt", "        Term::Symbol(_, _) => true,\n        Term::And(a, b) | Term::Or(a, b) => has_symbol(a) || has_symbol(b),", "        Term::Symbol(_, _) => true,", "only a bare symbol is kept out of a face"),
    ("seal", "cof.rt", "        Term::Symbol(_, _) | Term::Top => true,\n        Term::And(a, b) => is_of_symbols(a) && is_of_symbols(b),", "        Term::Symbol(_, _) | Term::Top => true,\n        Term::And(a, b) | Term::Or(a, b) => is_of_symbols(a) && is_of_symbols(b),", "the shape rule lets ∨ through"),
    ("seal", "cof.rt", "        Term::Symbol(_, _) | Term::Top => true,\n        Term::And(a, b) => is_of_symbols(a) && is_of_symbols(b),", "        Term::Symbol(_, _) | Term::Top => true,\n        Term::And(a, _) => is_of_symbols(a),", "the shape rule looks at one side"),
    ("seal", "cof.rt", "        Term::Symbol(_, _) | Term::Top => true,\n        Term::And(a, b) => is_of", "        Term::Symbol(_, _) | Term::Top | Term::Bot => true,\n        Term::And(a, b) => is_of", "the shape rule lets ⊥ through"),
    ("seal", "cof.rt", "        Term::Symbol(_, _) | Term::Top => true,\n        Term::And(a, b) => is_of", "        Term::Symbol(_, _) | Term::Top | Term::Eq(_, _) => true,\n        Term::And(a, b) => is_of", "the shape rule lets an equation through"),
    ("seal", "eval.rt", "Body::Sealed(phi, t) if holds(&self.assumed, phi) => Some(t),", "Body::Sealed(_, t) => Some(t),", "a seal is open everywhere"),
    ("seal", "eval.rt", "Body::Sealed(phi, t) if holds(&self.assumed, phi) => Some(t),", "", "a seal never opens"),
    ("seal", "class.rt", "Term::Def(d, _) if self.is_symbol(*d) => Err(Fault::No(\"ExpectedCofibration\")),", "", "a symbol's name is a term"),
    ("seal", "class.rt", "Term::Symbol(d, _) if !self.is_symbol(*d) => Err(Fault::No(\"ExpectedCofibration\")),", "", "every definition has a symbol"),
    ("seal", "class.rt", "Term::Symbol(_, _) => wants(place, Class::Cofibration),", "Term::Symbol(_, _) => Ok(()),", "a symbol may stand anywhere"),
    ("seal", "check.rt", "row.0.free > 0 || has_symbol(&row.0)", "row.0.free > 0", "a symbol in a face of an extension type"),
    ("seal", "boundary.rt", "!self.keeps_off(&tube.0) || has_symbol(&tube.0)", "!self.keeps_off(&tube.0)", "a symbol on a tube in a constructor's face"),
    ("seal", "load.rt", "Term::Sub(a, phi, u) if is_of_symbols(phi) => (a", "Term::Sub(a, phi, u) => (a", "a seal under any face"),
    ("seal", "load.rt", "                    _ => return Err(Fault::No(\"InvalidSeal\")),\n                };\n                let _ = self.sort_of(&ty)?;\n", "                    _ => return Err(Fault::No(\"InvalidSeal\")),\n                };\n", "a seal's type is not checked"),
    ("seal", "load.rt", "                    _ => return Err(Fault::No(\"InvalidSeal\")),\n                };\n                let _ = self.sort_of(&ty)?;\n", "                    _ => return Err(Fault::No(\"InvalidSeal\")),\n                };\n                let _ = self.sort_of(&a)?;\n", "a seal's term is not checked"),
    ("seal", "load.rt", "self.enter(levels, a, Body::Sealed(phi, u))", "self.enter(levels, ty, Body::Sealed(phi, u))", "a reference to a sealed constant is of the subtype"),
    ("seal", "load.rt", "                if !is_of_symbols(&bound) {\n                    return Err(Fault::No(\"InvalidSeal\"));\n                }\n", "", "a bound of any shape"),
    ("seal", "load.rt", "                self.walk(&mut Vec::new(), &bound, Place::Cofibration)?;\n", "", "a bound is not walked"),
    ("seal", "load.rt", "    names.bounds.insert(id, bound.clone());\n", "", "a symbol forgets its bound"),
    ("seal", "scope.rt", "                    None => built_in(x.strip_prefix(\"Prim.\").unwrap_or(\"\")),\n", "                    None => None,\n", "`Υ` does not find a built-in name"),
    ("seal", "scope.rt", "                    None => built_in(x.strip_prefix(\"Prim.\").unwrap_or(\"\")),\n", "                    None => built_in(x.strip_prefix(\"Prim.\").unwrap_or(x)),\n", "`Υ` finds a bare built-in name"),
    # Natives, sharing and the library
    ("native", "eval.rt", "if unfolds && self.has_arithmetic(*d) {", "if false {", "a sum counts where its own seal is open"),
    ("native", "native.rt", "operation.arithmetic.is_some() && holds(&self.assumed, phi),", "operation.arithmetic.is_some(),", "machine arithmetic is asked first, whatever the seal"),
    ("native", "load.rt", " && self.counts_itself(suc) {", " {", "the numbers' `suc` may take anything"),
    ("native", "class.rt", "constructor.dimensions == 0 && constructor.fields.len() == n", "constructor.fields.len() == n", "a constructor with a dimension makes a term of its fields"),
    ("native", "class.rt", "constructor.dimensions == 0 && constructor.fields.len() == n", "constructor.dimensions == 0", "a constructor makes a term of any number of fields"),
    ("native", "class.rt", "                self.at_fields(*c, fields.len())?;\n", "", "the walk does not count a constructor's fields"),
    ("native", "data.rt", "        self.at_fields(constructor, fields.len())?;\n", "", "typing does not count a constructor's fields"),
    ("native", "native.rt", "data.levels == 0 && data.params == 0", "data.params == 0", "a sort with a level is taken for the numbers"),
    ("native", "native.rt", "Some(d) if self.takes_numbers(d as usize, if name == \"◌/◌\" || name == \"◌%◌\" { 4 } else { 2 }, true) =>", "Some(d) =>", "the equations are asked of a helper of any type"),
    ("native", "native.rt", "self.is_law(&nat, &at(&zero, &n), &n)? && self.is_law(&nat, &at(&suc(&m), &n), &suc(&at(&m, &n)))?", "self.is_law(&nat, &at(&zero, &n), &n)?", "the machine is used without the equation of the sum at a successor"),
    ("native", "native.rt", "self.is_law(&nat, &at(&zero, &n), &n)? && self.is_law(&nat, &at(&suc(&m), &n), &suc(&at(&m, &n)))?", "self.is_law(&nat, &at(&suc(&m), &n), &suc(&at(&m, &n)))?", "the machine is used without the equation of the sum at zero"),
    ("native", "native.rt", "self.is_law(&nat, &at(&zero, &n), &zero)? && self.is_law(&nat, &at(&suc(&m), &n), &by(add, &n, &at(&m, &n)))?", "self.is_law(&nat, &at(&zero, &n), &zero)?", "the machine is used without the equation of the product at a successor"),
    ("native", "native.rt", "self.is_law(&nat, &at(&zero, &n), &zero)? && self.is_law(&nat, &at(&suc(&m), &n), &by(add, &n, &at(&m, &n)))?", "self.is_law(&nat, &at(&suc(&m), &n), &by(add, &n, &at(&m, &n)))?", "the machine is used without the equation of the product at zero"),
    ("native", "native.rt", "self.is_law(&nat, &at(&m, &zero), &m)?\n                    && self.is_law(&nat, &at(&zero, &suc(&n)), &zero)?", "self.is_law(&nat, &at(&zero, &suc(&n)), &zero)?", "the machine is used without the equation of the difference with zero"),
    ("native", "native.rt", "\n                    && self.is_law(&nat, &at(&zero, &suc(&n)), &zero)?", "", "the machine is used without the equation of the difference from zero"),
    ("native", "native.rt", "\n                    && self.is_law(&nat, &at(&suc(&m), &suc(&n)), &at(&m, &n))?", "", "the machine is used without the equation of the difference of successors"),
    ("native", "native.rt", "self.is_law(&nat, &at(&m, &zero), &suc(&zero))? && ", "", "the machine is used without the equation of the power to zero"),
    ("native", "native.rt", " && self.is_law(&nat, &at(&m, &suc(&n)), &by(multiply, &at(&m, &n), &m))?", "", "the machine is used without the equation of the power to a successor"),
    ("native", "native.rt", "let holds = self.is_law(&nat, &at(&zero, &n), &zero)?\n                    && self.is_law(&nat, &at(&suc(&m), &zero), &zero)?", "let holds = self.is_law(&nat, &at(&suc(&m), &zero), &zero)?", "the machine is used without the equation of the least with zero first"),
    ("native", "native.rt", "\n                    && self.is_law(&nat, &at(&suc(&m), &zero), &zero)?", "", "the machine is used without the equation of the least with zero last"),
    ("native", "native.rt", "&& self.is_law(&nat, &at(&suc(&m), &zero), &zero)?\n                    && self.is_law(&nat, &at(&suc(&m), &suc(&n)), &suc(&at(&m, &n)))?", "&& self.is_law(&nat, &at(&suc(&m), &zero), &zero)?", "the machine is used without the equation of the least of successors"),
    ("native", "native.rt", "let holds = self.is_law(&nat, &at(&zero, &n), &n)?\n                    && self.is_law(&nat, &at(&suc(&m), &zero), &suc(&m))?", "let holds = self.is_law(&nat, &at(&suc(&m), &zero), &suc(&m))?", "the machine is used without the equation of the greatest with zero first"),
    ("native", "native.rt", "\n                    && self.is_law(&nat, &at(&suc(&m), &zero), &suc(&m))?", "", "the machine is used without the equation of the greatest with zero last"),
    ("native", "native.rt", "&& self.is_law(&nat, &at(&suc(&m), &zero), &suc(&m))?\n                    && self.is_law(&nat, &at(&suc(&m), &suc(&n)), &suc(&at(&m, &n)))?", "&& self.is_law(&nat, &at(&suc(&m), &zero), &suc(&m))?", "the machine is used without the equation of the greatest of successors"),
    ("native", "native.rt", "self.is_law(&nat, &at(&m, &zero), &by_zero)?\n                        && ", "", "the machine is used without the equation of division by zero"),
    ("native", "native.rt", "\n                        && self.is_law(&nat, &at(&m, &suc(&n)), &whole)?", "", "the machine is used without the equation of what division begins with"),
    ("native", "native.rt", "\n                        && self.is_helper(h, numbers, divides)?", "", "the machine is used without the equation of the helper's equations"),
    ("native", "native.rt", "self.is_law(&nat, &at(&k, &zero, &j), &k)?\n            && ", "", "the machine is used without the equation of the helper's end"),
    ("native", "native.rt", "\n            && self.is_law(&nat, &at(&k, &suc(&n), &zero), &at(&carried, &n, &m))?", "", "the machine is used without the equation of the helper's carry"),
    ("native", "native.rt", "\n            && self.is_law(&nat, &at(&k, &suc(&n), &suc(&j)), &at(&kept, &n, &j))?", "", "the machine is used without the equation of the helper's count"),
    ("native", "native.rt", "let holds = self.is_law(&ty, &further, &apply(u, &[m.clone(), n.clone()]))?;", "let holds = true || self.is_law(&ty, &further, &apply(u, &[m.clone(), n.clone()]))?;", "the machine is used without the equation of the order of successors"),
    ("native", "native.rt", "Some(add) if is_known(&*self, add, Arithmetic::Add) =>", "Some(add) =>", "the machine is used and nobody asks that a product adds by the sum"),
    ("native", "native.rt", "Some(multiply) if is_known(&*self, multiply, Arithmetic::Multiply) =>", "Some(multiply) =>", "the machine is used and nobody asks that a power multiplies by the product"),
    ("native", "native.rt", "Term::Number(zero, suc, n) if *zero == numbers.zero && *suc == numbers.suc => Some(*n),", "Term::Number(_, _, n) => Some(*n),", "a number of other constructors is one of the equations"),
    ("native", "native.rt", "(digits.len() > 1 && digits[0] == b'0')", "false", "a numeral may begin with 0"),
    ("native", "native.rt", "if codes.len() != 1 {", "if codes.len() == 0 {", "a character literal of two characters"),
    ("native", "native.rt", "codes[codes.len() - 1 - i]", "codes[i]", "a text is read backward"),
    ("native", "native.rt", "if !(is_forbidden(code) || code < 32) || code == 10 || code == 13 || code == 9 || code == 0 {", "if false {", "a character has two spellings"),
    ("native", "native.rt", "            self.assumed = clause;\n            answer", "            let _ = clause;\n            answer", "an operation computes with its seal shut"),
    ("native", "native.rt", "        self.assumed = outer;\n        answer", "        let _ = outer;\n        answer", "an operation's seal stays open after it"),
    ("native", "numerals.rt", "Arithmetic::Subtract => Some(if m < n { 0 } else { m - n }),", "Arithmetic::Subtract => Some(if m < n { n - m } else { m - n }),", "a difference below zero"),
    ("native", "numerals.rt", "Arithmetic::Divide => Some(if n == 0 { 0 }", "Arithmetic::Divide => Some(if n == 0 { m }", "a quotient by zero"),
    ("native", "numerals.rt", "Arithmetic::Remainder => Some(if n == 0 { m }", "Arithmetic::Remainder => Some(if n == 0 { 0 }", "a remainder by zero"),
    ("native", "numerals.rt", "Some(if n == 0 { 1 } else { m })", "Some(m)", "zero to the power of zero"),
    ("native", "numerals.rt", "        equal\n", "        greater\n", "equal numbers are not equal"),
    ("native", "numerals.rt", "Arithmetic::Multiply => m.checked_mul(n),", "Arithmetic::Multiply => Some(m.wrapping_mul(n)),", "a product past the word wraps"),
    ("native", "load.rt", "return if is_sealed && is_operation(natives, x) {", "return if is_operation(natives, x) {", "a text's operation that is no sealed constant"),
    ("native", "load.rt", "if !is_sealed || !is_operation(natives, x) {", "if !is_operation(natives, x) {", "an operation's name on a declaration that is no sealed constant"),
    ("native", "load.rt", "if !is_sealed || !is_operation(natives, x) {", "if !is_sealed {", "every sealed constant of the module computes at literals"),
    ("native", "conv.rt", "z == y && c == d && n == m", "c == d && n == m", "two numbers over different constructors"),
    ("native", "conv.rt", "z == y && c == d && n == m", "z == y && c == d", "two numbers with the same constructors"),
    ("native", "check.rt", "self.check_constructor_term(*suc, &[number(*zero, *suc, 0)], &ty)", "{ let _ = (ty, suc); Ok(()) }", "a number is not checked"),
    ("native", "kan.rt", "if matches!(&cap.term, Term::Number(_, _, _)) && tubes.len() == 0 {", "if matches!(&cap.term, Term::Number(_, _, _)) {", "a composite over a numeral is the numeral whatever its tubes"),
    ("native", "class.rt", "self.at_fields(*suc, 1)\n", "Err(Fault::No(\"Parse\"))\n", "a numeral has no class"),
    ("shared", "eval.rt", "Atom::Equal(x, _) | Atom::Holds(x) => *x < free,", "Atom::Equal(x, _) | Atom::Holds(x) => *x + 1 < free,", "a term forgets what is assumed of its last variable"),
    ("shared", "eval.rt", "Atom::Equal(x, _) | Atom::Holds(x) => *x < free,", "Atom::Equal(x, _) => *x < free,\n        Atom::Holds(_) => false,", "a term forgets which cofibrations are assumed"),
    ("shared", "eval.rt", "        Atom::Symbol(_) => true,\n", "        Atom::Symbol(_) => free > 0,\n", "a closed term forgets which symbols are assumed"),
    ("shared", "eval.rt", "            if is_same_value && is_same_text(&variable.ty, ty, &mut LOOK.clone()) {", "            if is_same_text(&variable.ty, ty, &mut LOOK.clone()) {", "two contexts that differ in the value of a `let` are one"),
    ("shared", "eval.rt", "self.contexts.entry((before, ty.digest))", "self.contexts.entry((0, ty.digest))", "two contexts with the same last variable are one"),
    ("shared", "eval.rt", "    let mut free = if a.free < b.free { b.free } else { a.free };", "    let mut free = a.free;", "a comparison forgets what is assumed of the second term"),
    ("shared", "eval.rt", "        if free < ty.free {\n            free = ty.free;\n        }\n", "        let _ = ty;\n", "a comparison forgets what is assumed of the type"),
    ("shared", "eval.rt", "    k == known.len()\n", "    true\n", "what was found under more is taken under less"),
    ("shared", "eval.rt", "found.stamp == stamp && is_assumed(&found.assumed, assumed, t.free) &&", "is_assumed(&found.assumed, assumed, t.free) &&", "a head form is found again in another context"),
    ("shared", "eval.rt", "found.stamp == stamp && is_assumed(&found.assumed, assumed, t.free) &&", "found.stamp == stamp &&", "a head form is found again under another hypothesis"),
    ("shared", "eval.rt", "let is_same = found.stamp == self.stamp_of(ty, a, b) && ", "let is_same = ", "an answer is found again in another context"),
    ("shared", "eval.rt", "if is_at_type && is_same && is_assumed(&found.assumed, &self.assumed, most_free(ty, a, b)) {", "if is_at_type && is_same {", "an answer is found again under another hypothesis"),
    ("shared", "eval.rt", "if is_at_type && is_same && is_assumed", "if is_same && is_assumed", "an answer is found again at another type"),
    ("shared", "eval.rt", "let known = unfolds as usize;", "let known = 0 * (unfolds as usize);", "the two evaluations share their head forms"),
    ("shared", "eval.rt", "if t.free == 0 { 0 } else { self.context[t.free as usize - 1].stamp }", "if t.free == 0 { 0 } else { self.context[0].stamp }", "a term's stamp is the first variable's"),
    ("shared", "conv.rt", "Some(other) => Ok(self.equal_stuck(t, &other)?.is_some()),", "Some(other) => Ok(self.equal_stuck(t, &other)?.is_some() || true),", "a form that was passed is equal to any other of its definition"),
    ("shared", "eval.rt", "if known.0[..] == *levels {", "if true {", "an item at other levels is found again"),
    ("text", "term.rt", "(Term::App(f, x), Term::App(g, y)) => is_same_text(f, g, left) && is_same_text(x, y, left),", "(Term::App(f, _), Term::App(g, _)) => is_same_text(f, g, left),", "two terms are one text whatever the arguments are"),
    ("text", "term.rt", "(Term::App(f, x), Term::App(g, y)) => is_same_text(f, g, left) && is_same_text(x, y, left),", "(Term::App(_, x), Term::App(_, y)) => is_same_text(x, y, left),", "two terms are one text whatever the functions are"),
    ("text", "term.rt", "is_same_text(x, z, left) && is_same_text(y, w, left),\n        (Term::Lam", "is_same_text(x, z, left),\n        (Term::Lam", "two terms are one text whatever the codomains are"),
    ("text", "term.rt", "(Term::Lam(x, b), Term::Lam(y, c)) => is_same_sort(*x, *y) && is_same_text(b, c, left),", "(Term::Lam(x, _), Term::Lam(y, _)) => is_same_sort(*x, *y),", "two terms are one text whatever the bodies of functions are"),
    ("text", "term.rt", "(Term::Let(a, t, u), Term::Let(b, v, w)) => is_same_text(a, b, left) && is_same_text(t, v, left) && is_same_text(u, w, left),", "(Term::Let(a, _, u), Term::Let(b, _, w)) => is_same_text(a, b, left) && is_same_text(u, w, left),", "two terms are one text whatever the values of `let` are"),
    ("text", "term.rt", "k == l && is_same_text(x, y, left),", "is_same_text(x, y, left),", "two terms are one text whatever the labels of projections are"),
    ("text", "term.rt", "(Term::Free(x), Term::Free(y)) | (Term::Bound(x), Term::Bound(y)) => x == y,\n        (Term::Def(x, k), Term::Def(y, l))\n", "(Term::Free(_), Term::Free(_)) | (Term::Bound(_), Term::Bound(_)) => true,\n        (Term::Def(x, k), Term::Def(y, l))\n", "two terms are one text whatever variables are"),
    ("text", "term.rt", "(Term::PathCon(x, k), Term::PathCon(y, l)) => x == y && are_same_levels(k, l),", "(Term::PathCon(x, k), Term::PathCon(y, l)) => x == y && k.len() == l.len(),", "two terms are one text whatever levels are"),
    ("text", "term.rt", "(Term::PathCon(x, k), Term::PathCon(y, l)) => x == y && are_same_levels(k, l),", "(Term::PathCon(x, k), Term::PathCon(y, l)) => (x == y || true) && are_same_levels(k, l),", "two terms are one text whatever the numbers of items are"),
    ("text", "term.rt", "(Term::Type(k), Term::Type(l)) => level::equal(k, l),\n        (Term::Zero", "(Term::Type(_), Term::Type(_)) => true,\n        (Term::Zero", "two terms are one text whatever universes are"),
    ("text", "term.rt", "(Term::Con(c, xs), Term::Con(d, ys)) => c == d && are_same_texts", "(Term::Con(c, xs), Term::Con(d, ys)) => (c == d || true) && are_same_texts", "two terms are one text whatever constructors are"),
    ("text", "term.rt", "are_same_rows(xs, ys, left),\n        (Term::Ext", "xs.len() == ys.len(),\n        (Term::Ext", "two terms are one text whatever the rows of systems are"),
    ("text", "term.rt", "n == m && is_same_text(x, y, left) && are_same_rows(xs, ys, left),", "n == m && is_same_text(x, y, left),", "two terms are one text whatever the faces of extension types are"),
    ("text", "term.rt", "is_same_text(e, f, left) && are_same_texts(rs, ss, left),", "is_same_text(e, f, left),", "two terms are one text whatever the dimensions that a term is applied to are"),
    ("text", "term.rt", "is_same_text(r, p, left) && is_same_text(s, q, left) && is_same_text(x, y, left) && is_same_text(t, u, left)\n", "is_same_text(r, p, left) && is_same_text(x, y, left) && is_same_text(t, u, left)\n", "two terms are one text whatever the end of `coe` are"),
    ("text", "term.rt", "is_same_text(r, p, left) && is_same_text(s, q, left) && is_same_text(x, y, left) && are_same_rows(xs, ys, left) && is_same_text(t, u, left)", "is_same_text(r, p, left) && is_same_text(s, q, left) && is_same_text(x, y, left) && is_same_text(t, u, left)", "two terms are one text whatever the tubes of `hcom` are"),
    ("text", "term.rt", "if xs[i].0 != ys[i].0 || !is_same_text(&xs[i].1, &ys[i].1, left) {", "if !is_same_text(&xs[i].1, &ys[i].1, left) {", "two terms are one text whatever the labels of records are"),
    ("text", "term.rt", "        if !is_same_text(&xs[i], &ys[i], left) {\n", "        if i == 0 && !is_same_text(&xs[i], &ys[i], left) {\n", "two terms are one text whatever all fields but the first are"),
    ("library", "load.rt", "                    self.kernel.take_back(&next);\n", "", "what a refused item added stays"),
    ("library", "load.rt", "                    self.names.refuse(&names_of(&clauses[i]), &next);\n", "", "a refused item's name stays"),
    ("library", "scope.rt", "if constructor.id < first.constructors {", "if true {", "a refused constructor's name stays"),
    ("library", "scope.rt", "Some(Named::Definition(d)) => *d >= first.definitions,", "Some(Named::Definition(_)) => true,", "a refused repetition takes the name of the first"),
    ("library", "scope.rt", "if self.refused.get(x).is_some() {", "if false {", "what rests on a refused item is refused as if the name were none"),
]


DIGEST = "a.digest != b.digest || "


def planted(number, control, scratch):
    """A copy of the kernel with the fault, or None if the text does not stand there once."""
    _, name, old, new, _ = control
    copy = scratch / str(number)
    shutil.rmtree(copy, ignore_errors=True)
    for folder in ("src", "cli"):
        shutil.copytree(HERE / folder, copy / folder)
    path = copy / "src" / name
    text = path.read_text(encoding="utf-8")
    if old == "FENCE":
        path = copy / "src" / "load.rt"
        text = path.read_text(encoding="utf-8")
        old, new = "if let Err((i, why)) = fragment(&clauses, axioms, natives.len() > 0) {", "if let (true, Err((i, why))) = (false, fragment(&clauses, axioms, natives.len() > 0)) {"
    if text.count(old) != 1:
        return None
    if control[0] == "text":
        # terms with different digests are not looked at, which would hide the fault
        assert text.count(DIGEST) == 1
        text = text.replace(DIGEST, "")
    path.write_text(text.replace(old, new), encoding="utf-8")
    return copy


def right(row, answer):
    """Whether the answer is the reference's, in the kind too where the file's own header states it."""
    outcome = compare.outcome_of(row, answer)
    return outcome in ("AGREE yes", "AGREE kind") or (outcome == "AGREE no" and row.get("header", "none") == "none")


# The areas that are looked at first for a group, so that most faults are seen soon. The order changes no result
FIRST = {"hit": ("hits", "indexed-families", "kan-data"), "universe": ("universe", "theory"), "seal": ("sealed", "axioms")}


def seen(items, number_and_control, build, scratch):
    number, control = number_and_control
    first = FIRST.get(control[0], ())
    items = sorted(items, key=lambda item: 0 if item[1]["file"].startswith("tests/") else 1 if f.area_of(item[1]["file"]) in first else 2)
    copy = planted(number, control, scratch)
    if copy is None:
        return "error: the text does not stand there exactly once"
    program = PROGRAMS / f"kernel-{number}"
    done = subprocess.run([build, copy, program], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode or not program.exists():
        return "error: does not build: " + done.stdout.decode("utf-8", "replace")[:600]
    try:
        for path, row in items:
            answer = compare.run_kernel(program, path)
            if not right(row, answer):
                which = " ".join([row["file"], row.get("kind", ""), row.get("number", "")]).strip()
                return f"caught by {which}: `{answer}` for `{row['new']}`"
        return "SURVIVED"
    finally:
        shutil.rmtree(copy, ignore_errors=True)
        program.unlink()


def main():
    build, groups = sys.argv[1], sys.argv[2:]
    scratch = f.SCRATCH / "rattle-kernel-controls"
    scratch.mkdir(exist_ok=True)
    PROGRAMS.mkdir(parents=True, exist_ok=True)
    clean = PROGRAMS / "kernel-clean"
    done = subprocess.run([build, HERE, clean], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert done.returncode == 0, done.stdout.decode()
    # The files on which a fault can show: those that the clean kernel decides, this kernel's own first, and for the fence a part of the others
    items = compare.rows_of(False, []) + compare.rows_of(True, [])
    answers = list(f.in_parallel(functools.partial(compare.compare_one, clean), items))
    decided = [item for item, (_, answer) in zip(items, answers) if not answer.startswith(("unsupported", "limit"))]
    wrong = []
    for (_, row), (_, answer) in zip(items, answers):
        if not answer.startswith(("unsupported", "limit")) and not right(row, answer):
            wrong.append((row["file"], answer))
    assert not wrong, f"the clean kernel is wrong on {wrong[:5]}"
    decided.sort(key=lambda item: not item[1]["file"].startswith("tests/"))
    fenced = [item for item, (_, answer) in zip(items, answers) if answer.startswith("unsupported") and not f.yes(item[1]["new"])]
    todo = [(k, c) for k, c in enumerate(CONTROLS) if not groups or c[0] in groups]
    print(f"clean: right on {len(decided)} decided files", flush=True)
    fence = [t for t in todo if t[1][0] == "fence"]
    rest = [t for t in todo if t[1][0] != "fence"]
    results = [seen(fenced, t, build, scratch) for t in fence]
    results += f.in_parallel(functools.partial(seen, decided, build=build, scratch=scratch), rest)
    for (_, control), result in zip(fence + rest, results):
        print(f"{control[0]:8} {control[4]}: {result}")
    caught = sum(r.startswith("caught") for r in results)
    print(f"caught {caught} of {len(results)}, {sum(r == 'SURVIVED' for r in results)} survived, {sum(r.startswith('error') for r in results)} errors")
    return 0 if caught == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
