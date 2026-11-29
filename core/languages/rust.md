# Rust language pack

Applies when `.agentic/agentic.toml` lists `rust`. Rules hold for a single crate and a workspace. The profile names the check recipe and any private registry.

## Idioms (first-draft expectations)

- `Result`, `?`, and `match` are the native composition. A function returns at the first `?`. The caller matches the error enum exhaustively.
- Do not port another language's error pattern. Write no wrapper around `?` or `and_then`, and no trait that imitates `Result`.
- An exported error is an enum with one variant per failure mode and structured fields. A `From` impl or `map_err` lifts a dependency error where it enters.
- `unwrap` and `expect` belong in tests, or behind an invariant the code proves.
- No panic crosses an FFI boundary. An error crosses it as a typed value, not a string.
- `anyhow` is for binaries and tests only. A library crate exposes typed errors.
- The root lint table sets `unsafe_code` to `forbid`, or to `deny` when the profile names crates that need it.
- Only those named crates allow `unsafe_code`, on the item. Each `unsafe` block carries a `SAFETY:` comment that justifies it.
- The root lint table sets `missing_docs` and enables clippy `pedantic` at `priority = -1`. Each allowed pedantic lint is named there and overrides the group.
- In a workspace, each member inherits its package fields from `[workspace.package]` and its lints through `[lints] workspace = true`.
- `rust-toolchain.toml` pins the release. It, the manifest `rust-version`, and `rustc` agree on major.minor.
- The profile can declare a lower minimum supported Rust version. Then the manifest `rust-version` states that minimum instead.
- `rustfmt.toml` sets stable options only.
- The repository root holds `rustfmt.toml` and `clippy.toml`. When neither the plain nor the dotted name exists, seed that file from `core/languages/rust/` in agentic-config, then tune it.
- In a workspace, declare each dependency once in the root `[workspace.dependencies]`. A member consumes it with `workspace = true`.
- `Cargo.lock` is committed. After a manifest edit, update it with `cargo update --workspace`, which compiles nothing.
- Never run `cargo generate-lockfile`, or `cargo update` without `--workspace`, in a feature change.
- Change a dependency table or `Cargo.lock` only when the plan names the change.

## Checks

The profile's check recipe runs these in order. Clippy and tests use `--locked`, so a stale lockfile fails instead of being rewritten. `cargo audit` is the third-party `cargo-audit` tool. The profile or the dev shell supplies it.

1. The toolchain comparison above, when the profile names a script for it.
2. `cargo fmt --all --check`
3. `cargo clippy --workspace --all-targets --locked -- -D warnings`
4. `cargo test --workspace --locked`
5. `cargo audit`

## Review items

- A workspace member without `[lints] workspace = true`, or with a lint table of its own.
- An inline `#[allow(...)]` or `#[rustfmt::skip]` that silences a clippy or format failure instead of fixing the code.
- An `anyhow` error in the public API of a library crate.
- `unwrap` or `expect` outside tests with no invariant the code proves.

## Security items

- `unsafe_code` in the root lint table below `forbid` when the profile names no crate, or below `deny` when it does.
- An `unsafe_code` allow outside a named crate, or a crate-level `#![allow(unsafe_code)]` anywhere.
- A diff that adds a crate to the profile's `unsafe_code` list, or lowers its minimum Rust version, without the plan naming it.
- An `unsafe` block without a `SAFETY:` comment that justifies it.
- A panic path that can cross an FFI boundary, or an error that crosses it as a string.
- In a workspace, a dependency declared outside the root `[workspace.dependencies]`, or consumed without `workspace = true`.
- A `Cargo.lock` move without a manifest change, or a diff that does not name what moved, transitive crates included.
- A private crate without its `registry =` key, which resolves on crates.io (dependency confusion). A near-miss crate name is a typosquat.
- A git dependency without a pinned `rev`.
- A `[patch]` or `[replace]` table, or a new registry in cargo's `config.toml`, is a finding unless the plan names it.
- A change to cargo's `config.toml` that sets a wrapper, runner, linker, `[env]`, or `[source]` replacement, or a `rust-toolchain.toml` `path`.
- A new or changed `build.rs` or proc-macro crate in the repo.
- A new direct or transitive dependency that has a build script or is a proc-macro.
- A script or CI step that runs `cargo build`, `check`, `clippy`, `test`, `run`, or `install` without `--locked`.
- A `cargo install` in a script or CI step without an exact `--version`.
- A new advisory ignore in `audit.toml`, or a `cargo audit --ignore`.
- `serde` over untrusted input without `deny_unknown_fields` where the shape is a contract, or without a depth and size bound.
