// Copyright 2027 Rattle Foundation contributors
// SPDX-License-Identifier: Apache-2.0

mod common;
use serde_json::{Value, json};

#[test]
fn references_follow_the_binding_across_a_rename_but_not_a_namesake() {
    antt_terms::with_large_stack(|stack| {
        let dir = std::env::temp_dir().join(format!("antt-refs-{}", common::unique()));
        std::fs::create_dir_all(&dir).unwrap();
        common::scratch_project(&dir);
        let a = dir.join("A.antt");
        let b = dir.join("B.antt");
        let root = dir.join("Lib.antt");
        let defs = "pub data N : Type 0 where\n  z : N\npub f : N → N\nf x = x\n";
        std::fs::write(&a, defs).unwrap();
        std::fs::write(&b, defs).unwrap();
        let source = "pub mod A\npub mod B\nfrom scratch.A use N, z, f as other\ng : N → N\ng 𝑥 = other 𝑥\nzero : N\nzero = z\n";
        std::fs::write(&root, source).unwrap();
        let uri = common::file_uri(&root).replacen("file://", "file:", 1);
        let surface = antt_elab::ide::Surface::on_stack(stack);
        let fronts: [&dyn antt_ide::FrontEnd; 1] = [&surface];
        let mut server = antt_lsp::Server::new(&fronts);
        let init = server.handle(json!({"method":"initialize", "id":1}));
        assert_eq!(
            init[0]["result"]["capabilities"]["referencesProvider"],
            true
        );
        server.handle(json!({"method":"textDocument/didOpen","params":{
            "textDocument":{"uri":uri,"languageId":"antt","version":1,"text":source}}}));
        let mut refs = |line, character, include: bool| {
            let replies =
                server.handle(json!({"method":"textDocument/references","id":2,"params":{
                "textDocument":{"uri":uri}, "position":{"line":line,"character":character},
                "context":{"includeDeclaration":include}}}));
            assert!(replies[0].get("error").is_none(), "{replies:?}");
            replies[0]["result"].as_array().unwrap().clone()
        };
        let local = refs(4, 2, false);
        assert_eq!(local.len(), 1);
        assert_eq!(local[0]["range"]["start"], json!({"line":4,"character":13}));
        let from_a = refs(4, 7, true);
        assert!(from_a.iter().any(|v| v["uri"] == common::file_uri(&a)));
        assert!(!from_a.iter().any(|v| v["uri"] == common::file_uri(&b)));
        assert_eq!(refs(4, 7, false).len() + 1, from_a.len());
        let constructor = refs(6, 7, true);
        assert!(
            constructor
                .iter()
                .any(|v| v["uri"] == common::file_uri(&a) && v["range"]["start"]["line"] == 1)
        );
        let output = std::process::Command::new(common::antt_program())
            .args([
                "info",
                "--json",
                "--references",
                &format!("{}:3:5", a.display()),
            ])
            .output()
            .unwrap();
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        let reply: Value = serde_json::from_slice(&output.stdout).unwrap();
        let rows = reply["references"].as_array().unwrap();
        assert_eq!(rows.len(), from_a.len());
        assert!(
            rows.iter()
                .any(|v| v["line"] == 5 && v["column"] == 7 && v["file"] == root.to_str().unwrap())
        );
        // An open client can use a renamed import in text that is not on disk yet.
        let edited = source.replace("g 𝑥 = other 𝑥", "g 𝑥 = other (other 𝑥)");
        server.handle(json!({"method":"textDocument/didChange", "params":{
            "textDocument":{"uri":uri,"version":2},"contentChanges":[{"text":edited}]}}));
        let ask = || {
            json!({"method":"textDocument/references","id":3,"params":{
            "textDocument":{"uri":uri}, "position":{"line":4,"character":7},
            "context":{"includeDeclaration":true}}})
        };
        let updated = server.handle(ask());
        assert_eq!(
            updated[0]["result"].as_array().unwrap().len(),
            from_a.len() + 1
        );
        let a_uri = common::file_uri(&a).replacen("file://", "file://localhost", 1);
        server.handle(json!({"method":"textDocument/didOpen","params":{
            "textDocument":{"uri":a_uri,"languageId":"antt","version":1,"text":defs}}}));
        let uses = server.handle(json!({"method":"textDocument/references","id":4,"params":{
            "textDocument":{"uri":a_uri}, "position":{"line":2,"character":4},
            "context":{"includeDeclaration":true}}}));
        let uses = uses[0]["result"].as_array().unwrap();
        // The extra use exists only in the unsaved file:/ buffer. The result must keep that URI.
        assert_eq!(
            uses.iter()
                .filter(|v| v["uri"] == uri && v["range"]["start"]["line"] == 4)
                .count(),
            2
        );
        assert!(uses.iter().any(|v| v["uri"] == a_uri));
        // Imports see the saved declaration. Never use those offsets for a newer open document.
        server.handle(json!({"method":"textDocument/didChange","params":{
            "textDocument":{"uri":a_uri,"version":2},"contentChanges":[{"text":format!("-- moved\n{defs}")}]}}));
        let refused = server.handle(ask());
        assert_eq!(refused[0]["error"]["code"], -32803, "{refused:?}");
        for arg in ["Lib.antt", "Lib.antt:5:7-5:12"] {
            let invalid = std::process::Command::new(common::antt_program())
                .current_dir(&dir)
                .args(["info", "--json", "--references", arg])
                .output()
                .unwrap();
            assert_eq!(invalid.status.code(), Some(2));
        }
        std::fs::remove_dir_all(dir).unwrap();
    });
}
