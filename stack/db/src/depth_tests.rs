// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Tests for the parser's depth limit counting the depth of the built
//! expression tree, not just the nesting of parentheses and the length of
//! an operator chain at one level: a parenthesized subtree keeps its depth
//! when an operator chain is built around it, because the chain functions
//! reset `self.depth` to their entry value.

use crate::parse::{self, MAX_DEPTH};

/// E(0) = `1 AND 1`; E(n+1) = `(` + E(n) + `)` + (` OR 1` repeated 32 times).
/// The tree depth of E(n) is 2 + 32*n: each level adds 32 `OR` nodes on top
/// of the previous subtree. The parser's `self.depth` counter never sees
/// more than 64 at any one level, because each `or()` resets it.
fn deep_expr(n: usize) -> String {
    let mut e = "1 AND 1".to_string();
    for _ in 0..n {
        e = format!("({}){}", e, " OR 1".repeat(32));
    }
    e
}

#[test]
fn the_depth_limit_counts_the_depth_of_a_parenthesized_subtree() {
    // E(1) has tree depth 2 + 32 = 34, within MAX_DEPTH = 64.
    let e1 = deep_expr(1);
    assert!(parse::parse(&format!("SELECT {} FROM t", e1)).is_ok(), "E(1) was refused");
    // E(2) has tree depth 2 + 32 + 32 = 66, beyond MAX_DEPTH.
    let e2 = deep_expr(2);
    assert!(
        parse::parse(&format!("SELECT {} FROM t", e2)).unwrap_err().contains("nests deeper"),
        "E(2) was accepted"
    );
    // The same holds in every clause that takes an expression.
    for sql in [
        format!("SELECT x FROM t WHERE {} = 1", e2),
        format!("SELECT x FROM t GROUP BY {}", e2),
        format!("SELECT x FROM t GROUP BY x HAVING {} > 1", e2),
        format!("SELECT x FROM t ORDER BY {}", e2),
        format!("SELECT x FROM t LIMIT {}", e2),
        format!("INSERT INTO t VALUES ({})", e2),
        format!("UPDATE t SET x = {}", e2),
        format!("DELETE FROM t WHERE {}", e2),
    ] {
        assert!(parse::parse(&sql).unwrap_err().contains("nests deeper"), "{sql}");
    }
}

#[test]
fn a_deep_subtree_inside_an_operator_chain_is_counted() {
    // A parenthesized chain of MAX_DEPTH - 4 operators has tree depth
    // MAX_DEPTH - 3; adding 4 more operators around it exceeds MAX_DEPTH.
    let inner = format!("(1{})", "+1".repeat(MAX_DEPTH - 4));
    let too_deep = format!("SELECT {} +1 +1 +1 +1 FROM t", inner);
    assert!(parse::parse(&too_deep).unwrap_err().contains("nests deeper"), "{too_deep}");
    // One fewer operator still parses: the tree depth is exactly MAX_DEPTH.
    let ok = format!("SELECT {} +1 +1 +1 FROM t", inner);
    assert!(parse::parse(&ok).is_ok(), "{ok}");
}

#[test]
fn the_depth_limit_still_counts_plain_operator_chains() {
    // A chain of MAX_DEPTH + 1 operators is refused as before.
    let deep = format!("1{}", "+1".repeat(MAX_DEPTH + 1));
    assert!(parse::parse(&format!("SELECT {deep} FROM t")).unwrap_err().contains("nests deeper"));
    // A chain of MAX_DEPTH - 1 operators parses and runs.
    let ok = format!("1{}", "+1".repeat(MAX_DEPTH - 1));
    assert!(parse::parse(&format!("SELECT {ok} FROM t")).is_ok());
}

/// A statement that the caller built, not the parser: refused before anything walks it by recursion.
#[test]
fn a_built_statement_deeper_than_the_parser_allows_is_refused() {
    use crate::engine::{self, Tables};
    use crate::parse::{Expr, Statement};
    use crate::value::Value;
    let mut tables = Tables::new();
    let (create, _) = parse::parse("CREATE TABLE t (x INTEGER)").unwrap();
    engine::run(&mut tables, &create, &[]).unwrap();
    let nots = |n: usize| (1..n).fold(Expr::Value(Value::Int(1)), |e, _| Expr::Not(Box::new(e)));
    for depth in [MAX_DEPTH + 1, 1_000_000] {
        let insert = Statement::Insert { table: "t".into(), columns: None, rows: vec![vec![nots(depth)]] };
        let delete = Statement::Delete { table: "t".into(), filter: Some(nots(depth)) };
        let (mut select, _) = parse::parse("SELECT x FROM t").unwrap();
        if let Statement::Select { filter, .. } = &mut select {
            *filter = Some(nots(depth));
        }
        let refused = [
            engine::run(&mut tables, &insert, &[]),
            engine::run(&mut tables, &delete, &[]),
            engine::run(&mut tables, &select, &[]),
            engine::read(&tables, &select, &[]),
        ];
        // (Dropping so deep a tree recurses, and that is the caller's own.)
        std::mem::forget((insert, delete, select));
        for result in refused {
            assert!(result.unwrap_err().to_string().contains("nests deeper"));
        }
    }
    let insert = Statement::Insert { table: "t".into(), columns: None, rows: vec![vec![nots(MAX_DEPTH)]] };
    assert_eq!(engine::run(&mut tables, &insert, &[]).unwrap().changed, 1);
}

/// The public helpers take a tree that the caller built too.
#[test]
fn the_public_helpers_take_a_tree_of_any_depth() {
    use crate::parse::{Agg, Expr};
    use crate::value::Value;
    use crate::{aggregate, join};
    let deep = (0..1_000_000).fold(Expr::Agg(Agg::Sum, Box::new(Expr::Value(Value::Int(1)))), |e, _| Expr::Not(Box::new(e)));
    assert!(aggregate::has_agg(&deep));
    let refused = [
        aggregate::check_grouped(&deep, &[]),
        aggregate::check_nested(&deep),
        aggregate::check_types(&deep, &[]),
        aggregate::check_columns(&deep, &[]),
        aggregate::check_grouped(&Expr::Value(Value::Int(1)), std::slice::from_ref(&deep)),
    ];
    for result in refused {
        assert!(result.unwrap_err().to_string().contains("nests deeper"));
    }
    let table = crate::engine::Table { columns: Vec::new(), rows: Vec::new(), index: Default::default() };
    let mut exprs = join::Exprs { picks: Vec::new(), filter: Some(deep), group: Vec::new(), having: None, order: Vec::new() };
    assert!(join::plain("t", None, &table, &mut exprs).unwrap_err().contains("nests deeper"));
    let tables = crate::engine::Tables::new();
    assert!(join::joined(&tables, "t", None, &[], &mut exprs, &[]).err().unwrap().contains("nests deeper"));
    // (Dropping so deep a tree recurses, and that is the caller's own.)
    std::mem::forget(exprs);
}
