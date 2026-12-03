<!-- skill: code-standards | schema: 1 | generated: von Hand, Baustein für Rust -->
# clippy für Rust

Baustein der Skill code-standards. Rust hat keine Konfigurationsdatei für die Lint-Auswahl, die
überall gleich greift; die Lints stehen im `Cargo.toml` des Workspace und der Aufruf im
Prüfbefehl des Repos.

## Aufruf

```bash
cargo clippy --all-targets --all-features -- -D warnings
```

## Lints im Cargo.toml

```toml
[workspace.lints.clippy]
unwrap_used = "deny"                      # ERR-01
expect_used = "deny"                      # ERR-01
let_underscore_must_use = "deny"          # ERR-01
cognitive_complexity = "warn"             # FNC-01
too_many_arguments = "warn"               # FNC-03
fn_params_excessive_bools = "warn"        # FNC-03
too_many_lines = "warn"                   # FNC-02
wildcard_enum_match_arm = "warn"          # TYP-02
allow_attributes_without_reason = "deny"  # TYP-01
```

Jedes Crate übernimmt sie mit `[lints] workspace = true`. Die Schwellen der zählenden Lints
stehen in `clippy.toml` (`cognitive-complexity-threshold`, `too-many-arguments-threshold`,
`too-many-lines-threshold`). In Tests sind `unwrap` und `expect` üblich: `clippy.toml` mit
`allow-unwrap-in-tests = true` und `allow-expect-in-tests = true`.

Was clippy nicht zählt (Dateigröße, Kommentare, neue `#[allow(`), prüft `check_conventions.py`.
