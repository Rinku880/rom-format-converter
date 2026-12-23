# Verification notes

## File safety

Each recognized file gets a preview containing a source fingerprint and the adapter's available routes. The registry checks the device, inode, length, modification and change timestamps, repeats detection, and rechecks the route before starting. Symbolic links and nonregular inputs are rejected. Output paths are single filenames beside the source. This workflow assumes a local directory you control. Do not edit the files or move their directory during conversion.

A job uses a private `.rom-format-converter-*` directory on the destination filesystem. The adapter verifies the staged output before returning a proof. The core flushes the file, checks the source again, and publishes with Linux no-replace rename or exclusive hard-link creation. Existing files, including dangling symlinks, are never replaced. A late name collision leaves the other writer's file intact. A failed directory sync blocks removal. Interrupted jobs clean up their own staging area. A power loss or forced kill can leave temporary directories. Inspect them after all jobs have stopped.

The disk preflight is an estimate, not a reservation. Allow headroom on the destination. A native disc needs its logical size plus a buffer of at least 1 MiB or 1%. A loader destination from a non-raw source also needs a full staging ISO. Unknown loader sizes use a full disc estimate for that console. Switch estimates use NCZ section metadata or the XCI size plus a margin. NSZ 5.0.0 is case-sensitive, so a mixed-case suffix may need an additional private copy of the input. The adapter first tries a filesystem clone where available. Outputs are single files, so the destination filesystem must support the resulting file size.

## Disc adapters

The detector checks both extension and bounded disc data. It validates metadata checksums for WIA/RVZ, examines the first GCZ block, checks WBFS sector sizes and a single occupied slot, and validates Nintendo CISO block maps. It then identifies Wii or GameCube by the embedded header. Detection alone cannot prove that a complete image is intact.

English GameTDB entries supply the title and six-character game ID. A later disc gets a suffix such as `Example (Disc 2) [ABC123].rvz`. Unsafe characters are sanitized and the ID and disc suffix are preserved within the filename byte limit. An unknown or conflicting title is skipped. When two jobs would use the same path, the first successfully published file wins and the other job skips.

Native conversion uses DolphinTool without scrubbing. RVZ uses zstd level 5 and 128 KiB blocks, GCZ uses 16 KiB blocks, and WIA uses LZMA2 level 5 and 2 MiB blocks. The proof compares reconstructed disc content. It does not check against an independent Redump database.

Loader outputs use WIT COPY with all partitions. The adapter verifies any intermediate ISO against the original before copying. A Wii loader output must have a positive WIT VERIFY result for that game's DATA partition. Both consoles require successful WIT DIFF. GameCube lacks the Wii partition hash tree. A loader's reconstructed hash can differ because unused content may be removed.

The only accepted exceptions to a clean Dolphin result are the following specific Low warnings.

- A detected loader input requires explicit opt-in for missing original size, unused-block errors or an already missing update partition.
- A loader output can report missing size and unused-block errors. The size warning is forbidden on every size-preserving container.
- An intermediate or output image may inherit a missing update partition only if the accepted source report identified that same condition. Unused-block warnings on a native reconstruction require an accepted non-clean loader source.
- Unrecognized warnings, higher severity, missing proof fields and malformed or ambiguous status or hash values stop the job. The option never waives the remaining verification checks.

## Switch adapters

NSZ uses a bounded PFS0/NCZ index, then requires content markers on the source and output, a completion marker during decompression and one full reconstructed NSP SHA-256 per verification. The final hash is streamed from the actual NSP and must match both reports. A successful process exit by itself is insufficient.

XCI uses the cartridge header, root HFS0 and secure partition to identify content. The pinned engine runs text-list verification with explicit `lv3` on each side. The adapter checks the bad-file list, expected report count, decryption, signature and hash verdicts and NCA coverage. If a distribution header changed, the output report must show a matching restored original digest. Only one nonempty NSP may be produced. Missing evidence, an unknown verdict or a changed NCA set stops publication.

## Test coverage

The suite uses synthetic headers, temporary files, simulated engines and real filesystem operations. It covers the original 50 disc regressions including all 32 native pairs, WIT warnings and failed checks, Switch report parsing, altered sources and outputs, late collisions, cancellation, mixed queues, Qt workers and Linux installation. A headless installation test calls an executable test double through the installed launcher. A separate local smoke check exercised the real NSZ 5.0.0 version probe, help output and marker formatting.

File manager tests cover selection handling, quoting, shared action ownership, repeated installation, exclusions and removal in temporary homes. The tests simulate desktop callbacks or launch commands. See the [interactive checks](file-managers.md) for the next step.

Tests do not establish compatibility with a real game library, physical console, loader or every release of an external tool. The current XCI path needs real-file validation. For a first local check, use a copy of one known-good file, inspect it, convert with removal disabled, and test the result in your intended reader before relying on it.

## Adding an adapter

Implement the `Backend` protocol in `src/rom_format_converter/core/models.py`. Register the adapter in the `default_registry()` factory in `backends/__init__.py`. Several detectors can share an extension. Multiple positive matches are treated as ambiguous. Provide bounded detection, route-specific dependency and retention decisions, diagnostics, output naming, a temporary-space budget and backend-specific verification. Return a proof only for a verified regular file under the provided staging directory. Let the core publish it. Add synthetic success and rejection tests and update the README matrix and the shared file manager suffix hints in `scripts/file_managers/common.py`. Check Dolphin MIME associations too.
