"""Generate a mixed arithmetic package for the cargo-rattle proof benchmark."""
import argparse
import json
from pathlib import Path

SHAPES = (
    ("next", "x: u8", "    requires { x < 255 }\n    ensures { result ≡ x + 1 }", "if x == 0 { 1 } else { x + 1 }"),
    ("previous", "x: u8", "    ensures { result ≤ x }", "if x == 0 { 0 } else { x - 1 }"),
    ("cap", "x: u8, ceiling: u8", "    ensures { result ≤ x × result ≤ ceiling }", "if x < ceiling { x } else { ceiling }"),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new directory for the generated package")
    parser.add_argument("--functions", type=int, default=3000)
    args = parser.parse_args()
    if args.functions < 1:
        parser.error("--functions must be positive")

    root = args.destination
    root.mkdir()
    (root / "src").mkdir()
    (root / "proofs").mkdir()
    manifest = {
        "name": "manyfunctions",
        "version": "0.1.0",
        "crates": {"manyfunctions": {"path": ".", "deps": ["std"]}},
    }
    (root / "Rattle.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    (root / "proofs" / "Lib.antt").write_bytes(
        b"pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n"
    )
    with (root / "src" / "lib.rt").open("w", encoding="utf-8", newline="\n") as source:
        for i in range(args.functions):
            name, inputs, contract, body = SHAPES[i % len(SHAPES)]
            source.write(f"#[total]\npub fn {name}_{i:04}({inputs}) -> u8\n{contract}\n{{\n    {body}\n}}\n\n")


if __name__ == "__main__":
    main()
