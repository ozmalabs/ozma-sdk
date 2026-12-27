# Git sources and executable distributions (experimental)

`ozmapack_git.snapshot` reads a committed tree from a trusted local Git
repository. A final `git:source` binding marks the complete snapshot, recording
the source commit, tree and entry count. `file:` plus a safe UTF-8 path binds
each native blob. `git_mode` preserves regular, executable and symlink modes.
Reject submodules and unsupported paths. Project symlink targets as inert
regular files; the Git writer restores their mode. The source pack holds one
Git snapshot plus OzmaPack history. Checkout uses ordinary independent writes.
Capture accepts explicit edits, additions and retirements with a base generation
and candidate review. Publish reconstructs a temporary Git index from native
bindings and previews the proposed tree against a caller-selected upstream.
The approved push is a single child of the expected Git base with an exact
ref lease. Refresh the source snapshot after upstream changes.

`ozmapack_build.build` accepts a host-owned recipe with application `id`,
`version`, optional `requires`, and 1–256 `binaries`. Each entry has `name`,
`target` and an `argv` array. Each command gets a fresh source projection and
must write a regular file to `OZMA_OUTPUT`. These are trusted, unsandboxed
builds with the caller's environment. Never supply secrets in recipes. Run
untrusted builds in an isolated external builder. A binary pack contains
`bin:NAME:TARGET` resources, `build:source` (source generation and recipe
digest), and an OzmaOS release index committing to these bytes. The digest
does not attest a compiler, reproducibility or publisher identity.

Before calling `executable`, budget the logical sizes of all `bin:` resources,
`build:source` and `release.json` at the chosen generation. Release validation
streams binaries for every target. The appended [OZBOOT01](ozmaos-pack.md#ozboot01-projection)
image contains all matching host binaries plus `build:source` and `release.json`.
Choosing one program at launch does not reduce export work.

`executable` compiles a Linux launcher for host-matching ELF programs
(for example, `x86_64-linux` or `aarch64-linux`). Distribute one launcher
per architecture. The launcher checks
the entire projection digest while copying the selected program into a Linux
memfd and uses fexecve. No Python, source pack or installed Ozma SDK is needed.
The launcher needs compatible libc, libcrypto, /proc and executable memfds;
payload runtime dependencies remain external. `--ozma-list` lists entries.
For multiple programs the first argument chooses the entry. Validate or sign
the final distribution externally: replacing the launcher can replace its
embedded commitment. These tools provide no automatic execution or grants.
