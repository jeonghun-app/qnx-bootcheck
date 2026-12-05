# QNX Bootcheck

A small host-side static checker for a common QNX OS 8 `mkifs` buildfile mistake: a startup script names an executable at a path that the image does not provide. It runs with Python 3.9+ on Linux and does not need the QNX SDK. It only reads a buildfile; it never runs `mkifs` or target binaries.

[Hands-on codelab: trace a stale QNX startup path](codelab/README.md) · [MIT license](LICENSE)

## Run

```sh
python3 bootcheck.py tests/fixtures/good.build
python3 bootcheck.py --format json tests/fixtures/bad.build
python3 -m unittest discover -s tests -v
```

Each finding has a source line, severity, stable code and explanation. Text output is `file:line: severity CODE: message`. JSON has `schema_version: 1`, `file`, and an ordered `findings` array with `line`, `severity`, `code`, and `message`. Exit status is 1 for an error finding, 0 otherwise, and 2 for CLI usage or file errors. `PATH_MISMATCH` is a warning because a filesystem started earlier might still provide the command.

## Supported syntax and interpretation

- A literal inline `[+script] name = { ... }` block and literal script command words; preceding `[modifier]` groups, `&`, arguments, and standalone or command-local `PATH=...` assignments. The initial inline bootstrap block (`virtual=` or `physical=`) may also set PATH. Other inline file content is ignored.
- `display_msg`, `procmgr_symlink`, `reopen`, and `waitfor` are internal script commands unless marked `[+external]`. A `procmgr_symlink source link` affects only later script commands; `[type=link]` entries are static image links.
- Image entries after inline blocks: `host-name`, `relative/name`, `/absolute/image/name=host-name`, and `[type=link] image/path=target`. Unqualified image entries use the documented default `/proc/boot` prefix. Relative link targets resolve from the link's directory; chains and cycles are handled.
- An absent explicit `/proc/boot/name` script command or a link ending at an absent `/proc/boot/name` is an error when the image layout is known. A bare command with a fully absolute, literal PATH is checked against declared image destinations. If the image contains that basename elsewhere, Bootcheck emits `PATH_MISMATCH`. Paths outside `/proc/boot` and bare commands without a provable image match are informational because later filesystems may supply them.

`tests/fixtures/good.build` illustrates a valid alias. `tests/fixtures/bad.build` illustrates a missing explicit image executable, a broken link, and a PATH mismatch. These fixtures were authored for this project; they are not QNX SDK examples.

## Limits

This is not a `mkifs` parser, linker, binary validator, or proof of boot success. It does not inspect host source files, permissions, CPU architecture, runtime libraries, startup program, external script files, generated files, conditional expansions, shell semantics, or filesystem startup order. Dynamic command expressions, relative or empty PATH components, and children of declared directories are left unresolved. Dynamic image destinations and `[+include]` buildfiles suppress definite image-absence checks because they may add unseen files. An optional image entry may be absent when its host source is unavailable, so it is not treated as a proven file. Custom `prefix` or `mount` attributes suppress definite image-absence checks. Literal directory link prefixes are followed, but nonliteral path transforms and external script files are not modeled. A command from a later-mounted filesystem can legitimately be absent from the image. Check the generated IFS and boot logs with the QNX toolchain before release.

## QNX OS 8 references

- [Buildfile structure](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.building/topic/buildfiles/buildfile_structure.html): bootstrap, `[+script]`, and image content sections.
- [Script file](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.building/topic/buildfiles/nto_script.html): internal commands, PATH, executable availability, and script processing.
- [Buildfile syntax](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.building/topic/buildfiles/buildfile_syntax.html): attributes and inline files.
- [`mkifs`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkifs.html): `target_path=host_path`, default prefix, link type, and examples.
