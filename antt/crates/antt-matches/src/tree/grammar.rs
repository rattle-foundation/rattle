// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! What a left-hand side may be (4.1), as far as it is not held already by the types of
//! [`crate::text`] or by [`crate::state::State::initial`], which makes the refusal `Why::Arity`.

use crate::sem::{At, Sem, Types};
use crate::state::Label;
use crate::text::{Form, Function, Pat, PatVar};
use crate::why::{FailedOf, Why};
use std::collections::BTreeMap;

/// 4.1: "A variable occurs at most once on a left-hand side. A clause names no hypothesis." The
/// second is asked of a function's clauses alone: a case of a local `elim` may name one (12.4).
pub fn held_to_the_grammar<S: Sem>(
    s: &mut S,
    form: Form,
    f: &Function<S::T>,
) -> Result<(), FailedOf<S>> {
    let refuse = |s: &mut S, why, at| Err(Label::empty(form).refused(s, why, at));
    for clause in &f.clauses {
        let mut names: Vec<(PatVar, At<S>)> = Vec::new();
        let mut hypotheses: Vec<(Option<PatVar>, At<S>)> = Vec::new();
        let named_pats = clause.named.iter().map(|n| &n.pat);
        for pat in clause.explicit.iter().chain(named_pats) {
            names_and_hypotheses(pat, &mut names, &mut hypotheses);
        }
        if form == Form::Clauses
            && let Some(&(named, place)) = hypotheses.first()
        {
            return refuse(s, Why::Scope { named, place }, place);
        }
        names.extend(hypotheses.iter().filter_map(|&(h, at)| Some((h?, at))));
        // (counted once, so that the time goes by the number of names and not by its square)
        let mut times = BTreeMap::<PatVar, u32>::new();
        for &(variable, _) in &names {
            *times.entry(variable).or_default() += 1;
        }
        if let Some(&(variable, _)) = names.iter().find(|(name, _)| times[name] > 1) {
            let same = names.iter().filter(|(other, _)| *other == variable);
            let places: Vec<At<S>> = same.map(|(_, at)| *at).collect();
            let second = places[1];
            return refuse(s, Why::NonLinear { variable, places }, second);
        }
    }
    Ok(())
}

/// The names that a pattern binds, a constructor's explicit patterns before its named ones, and
/// the hypotheses that it names. A hypothesis is `None` where the pattern gives it no name; it
/// then binds nothing.
fn names_and_hypotheses<T: Types>(
    pat: &Pat<T>,
    names: &mut Vec<(PatVar, T::At)>,
    hypotheses: &mut Vec<(Option<PatVar>, T::At)>,
) {
    /// One thing that is still to be done.
    enum Next<'a, T: Types> {
        /// A pattern to read.
        Read(&'a Pat<T>),
        /// A hypothesis to note once its field has been read.
        Note(Option<PatVar>, T::At),
    }
    // A stack, not recursion, so that a deep pattern cannot overflow; the next thing to do is
    // last.
    let mut to_do = vec![Next::Read(pat)];
    while let Some(next) = to_do.pop() {
        let pat = match next {
            Next::Read(pat) => pat,
            Next::Note(hypothesis, at) => {
                hypotheses.push((hypothesis, at));
                continue;
            }
        };
        match pat {
            Pat::Variable { name, at }
            | Pat::Dimension {
                name: Some(name),
                at,
            } => names.push((*name, *at)),
            Pat::Blank { .. } | Pat::Dimension { name: None, .. } => {}
            Pat::Con {
                explicit, named, ..
            } => {
                let parts = explicit.iter().chain(named.iter().map(|n| &n.pat));
                to_do.extend(parts.rev().map(Next::Read));
            }
            Pat::Tuple { parts, .. } => to_do.extend(parts.iter().rev().map(Next::Read)),
            Pat::WithHypothesis {
                field,
                hypothesis,
                at,
            } => {
                to_do.push(Next::Note(*hypothesis, *at));
                to_do.push(Next::Read(field));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::held_to_the_grammar;
    use crate::model::prelude::Prelude;
    use crate::model::{M, Span};
    use crate::text::{
        Body, Clause, ClauseId, Form, Function, FunctionId, Labels, Pat, PatVar, Plicity,
    };
    use std::sync::mpsc::channel;
    use std::time::Duration;

    /// 4.1: the names of a left-hand side are counted once. Comparing each of these with each would be 10^12 comparisons,
    /// which is not done in the minute that is waited; counting them takes well under a second.
    #[test]
    fn a_long_left_hand_side_is_checked_in_time_by_its_length() {
        let (done, ended) = channel();
        std::thread::spawn(move || {
            let names = (0..1_000_000).map(|n| Pat::<M>::Variable {
                name: PatVar(n),
                at: Span(0),
            });
            let tuple = Pat::Tuple {
                parts: names.collect::<Vec<_>>().into(),
                labels: Labels::places(),
                at: Span(0),
            };
            let mut s = Prelude::new();
            // (nothing of the grammar reads the type)
            let ty = s.nat;
            let f = Function {
                id: FunctionId(0),
                at: Span(0),
                ty,
                binders: vec![Plicity::Explicit],
                explicit: 1,
                clauses: vec![Clause {
                    id: ClauseId(0),
                    at: Span(0),
                    explicit: vec![tuple],
                    named: Vec::new(),
                    body: Body::Term,
                    calls: Vec::new(),
                }],
            };
            done.send(held_to_the_grammar(&mut s.m, Form::Clauses, &f).is_ok())
        });
        assert_eq!(ended.recv_timeout(Duration::from_secs(60)), Ok(true));
    }
}
