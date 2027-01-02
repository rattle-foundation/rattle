// Copyright 2027 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

//! A reference has the same single binding site, not necessarily the same spelling.
//! Search the library, not just the modules imported by the file of the declaration.

use antt_ide::{Analysis, DefSite, FrontEnd, Span, TokenKind};
use std::collections::BTreeSet;
use std::path::PathBuf;

pub(super) fn absolute(path: &str) -> PathBuf {
    std::path::absolute(path).unwrap_or_else(|_| PathBuf::from(path))
}

fn target(here: &str, sites: &[DefSite]) -> Option<(PathBuf, Span)> {
    match sites {
        [DefSite::ThisFile(span)] => Some((absolute(here), *span)),
        [DefSite::OtherFile { path, span }] => Some((absolute(path), *span)),
        _ => None,
    }
}

fn collect(
    analysis: &dyn Analysis,
    path: &str,
    wanted: &(PathBuf, Span),
    include: bool,
) -> Vec<Span> {
    let here = absolute(path);
    analysis
        .tokens()
        .into_iter()
        .filter_map(|token| {
            let span = token.span;
            if !include && span == wanted.1 && here == wanted.0 {
                return None;
            }
            let sites = analysis.definition(span.start);
            let same = match sites.as_slice() {
                [DefSite::ThisFile(at)] => *at == wanted.1 && here == wanted.0,
                [DefSite::OtherFile { path, span }] => {
                    *span == wanted.1 && absolute(path) == wanted.0
                }
                _ => false,
            };
            same.then_some(span)
        })
        .collect()
}

/// Call `emit` once per matching document, while its exact source text is available.
/// Never compare a disk import's offsets with an unsaved version of that declaration.
pub fn visit<'a>(
    front: &dyn FrontEnd,
    path: &str,
    text: &str,
    offset: u32,
    include_declaration: bool,
    open: impl Fn(&str) -> Option<&'a str>,
    mut emit: impl FnMut(&str, &str, &[Span]),
) -> Result<(), String> {
    let analysis = front.analyze(path, text);
    if let Some(reason) = analysis.refused() {
        return Err(reason);
    }
    let Some(wanted) = target(path, &analysis.definition(offset)) else {
        return Ok(());
    };
    let here = absolute(path);
    let local = here == wanted.0
        && analysis
            .tokens()
            .iter()
            .any(|t| t.span == wanted.1 && t.kind == TokenKind::Binder);
    let own = collect(&*analysis, path, &wanted, include_declaration);
    if !own.is_empty() {
        emit(path, text, &own);
    }
    if local {
        return Ok(());
    }
    let mut files = front.reference_files(path)?;
    if here != wanted.0 {
        files.push(wanted.0.to_string_lossy().into_owned());
    }
    if let Some(decl) = wanted.0.to_str()
        && let Some(buf) = open(decl)
        && (here != wanted.0 || files.iter().any(|p| absolute(p) != wanted.0))
        && front.reference_source(decl).as_deref().ok() != Some(buf)
    {
        return Err("save the declaration before finding references in other modules".into());
    }
    let mut seen = BTreeSet::from([here]);
    for file in files {
        if !seen.insert(absolute(&file)) {
            continue;
        }
        let from_disk;
        let source = match open(&file) {
            Some(buffer) => buffer,
            None => {
                from_disk = front
                    .reference_source(&file)
                    .map_err(|e| format!("{file}: {e}"))?;
                &from_disk
            }
        };
        let checked = front.analyze(&file, source);
        if let Some(reason) = checked.refused() {
            return Err(format!("{file}: {reason}"));
        }
        let spans = collect(&*checked, &file, &wanted, include_declaration);
        if !spans.is_empty() {
            emit(&file, source, &spans);
        }
    }
    Ok(())
}
