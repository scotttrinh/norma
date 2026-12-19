# Development and CI

Install Nix with flakes enabled. For [self-hosted development](README.md#developing-norma-with-norma), enter `./dev/shell` from a trusted checkout or use `direnv allow` after reviewing `.envrc` and installing the direnv shell hook. Use `nix develop` for the tools alone. The flake targets Linux x86_64, Linux arm64 and Apple Silicon. Linux is the reference test platform. Keep `flake.lock` in version control. If Nix rejects the Git extension `extensions.relativeworktrees` in a Jujutsu checkout, use `nix develop "path:$PWD"` as `.envrc` does. This form can copy the initialized corpus into the Nix store. Run these commands in the development shell:

```sh
git submodule update --init --depth 1 corpus/FStar
make self-check
python3 tests/dev_shell.py
make test
dune build @check
make extraction-bench > /tmp/norma-extraction.json
python3 tests/dogfood.py
python3 tests/corpus.py
python3 bench.py fixtures/workload/Rules.fst > /tmp/norma-benchmark.jsonl
zizmor --offline .github/workflows
```

The [workflow](.github/workflows/ci.yml) runs on pull requests, pushes to `main` and manual dispatch. It checks proofs, tests the CLI, compares upstream examples and measures all 26 benchmark snapshots. A verdict disagreement fails the job. Download `norma-benchmark` from the run for the raw verification samples and `extraction.json`, the [cross-language build regression](docs/extraction.md). Compare timing trends on similar hardware rather than applying a local latency threshold to hosted runners.

When changing an action, select its release tag, regenerate `.github/workflows/actions.lock` with [gh actions-lock](https://github.com/github/gh-actions-lock), review the SHA changes, then run `gh actions-lock --verify` and `zizmor --offline .github/workflows`. The workflow verifies the lock before entering the Nix environment.

## Original Debian benchmark environment

Test environment: Debian trixie arm64 under OrbStack, Apple M4 Pro, 14 visible CPUs, Linux 7.2.12. The [official F* release](https://github.com/FStarLang/FStar/releases/tag/v2026.12.06) reports commit `0d8280a1334fbb451565ec9936b718e430631d51`, OCaml 5.3.0. Its bundled Z3 reports 4.13.3. Run inside Linux as root for installation:

```sh
apt-get update
apt-get install -y curl ca-certificates ocaml-dune ocaml-findlib ocaml libcsexp-ocaml-dev libyojson-ocaml-dev libzarith-ocaml-dev libsha-ocaml-dev make python3
curl -fLSs https://github.com/FStarLang/FStar/releases/download/v2026.12.06/fstar-v2026.12.06-Linux-aarch64.tar.gz -o /tmp/f.tar.gz
echo '82f1f13333d74cbdf26f42abccf5fd596aa342d2d0234b0bc0a9b9d4e4ac3728  /tmp/f.tar.gz' | sha256sum -c -
tar xzf /tmp/f.tar.gz -C /opt
export PATH=/opt/fstar/bin:$PATH
fstar.exe --version
"$(fstar.exe --locate_z3 4.13.3)" --version
ocamlopt -version
dune --version
```

For x86_64 choose the matching Linux asset instead and verify its own checksum. The commands above are for arm64 only.

`fixtures/requests` and `fixtures/events` are JSON Lines captured with `fstar.exe --ide Rules.fst <requests >events` in `/probe`. The tiny Rules.fst is not the 300-rule benchmark. Run `python3 bench.py /path/to/Rules.fst > samples.jsonl` with the 300-rule original. It edits a temporary copy, times each child through exit, and aborts on disagreement or PID change.

## Supplied 300-rule workload

Run `python3 bench.py fixtures/workload/Rules.fst > workload.jsonl` in the Linux environment above. The [pristine input](fixtures/workload/Rules.fst) has SHA-256 `454138c700f629e577d7a19a168d1799eb881543d2ba8c85c5ebdc3613098140`. The runner edits a temporary copy. All 26 checks in the [raw samples](workload.jsonl) agreed with fresh F* on identical bytes and used worker PID 34917. Each series starts with the original, then changes only the named rule's subtraction constant to 2 through 6 or repeats the original five times.

Milliseconds, median [min, max]. CLI includes IPC through process exit.

| Series | CLI | Worker | Fresh |
|---|---:|---:|---:|
| rule299 | 21.2 [19.5, 22.3] | 16.2 [15.2, 17.2] | 1651.7 [1603.5, 1663.6] |
| rule150 | 861.1 [837.7, 983.9] | 858.5 [832.5, 978.4] | 1624.5 [1618.6, 1756.3] |
| rule0 | 1721.3 [1669.8, 1921.7] | 1715.6 [1667.2, 1915.8] | 1739.4 [1679.0, 1798.0] |
| unchanged | 15.6 [10.4, 16.1] | 9.9 [9.1, 10.6] | 1671.0 [1660.0, 1731.9] |

Startup took 86.4 ms. Single samples in milliseconds:

| Check | CLI | Worker | Fresh |
|---|---:|---:|---:|
| initial | 1704.2 | 1699.5 | 1612.1 |
| failure | 35.5 | 30.5 | 1668.9 |
| repair | 24.8 | 18.9 | 1667.1 |

## Replacement workload measurements

This earlier run used a generated fixture before the supplied file was available. These results apply only to `python3 synthetic.py > /tmp/Rules.fst` followed by `python3 bench.py /tmp/Rules.fst`. Each chain passes `cap + 1` to the preceding rule. The raw samples in [synthetic.jsonl](synthetic.jsonl) include five edits per position, constants 2 through 6, and five unchanged checks. Each series starts from a warm original. All 26 verdicts matched fresh verification on identical bytes with worker PID 23932.

Milliseconds, median [min, max]. CLI includes IPC through process exit.

| Series | CLI | Worker | Fresh |
|---|---:|---:|---:|
| rule299 | 18.6 [16.7, 20.0] | 12.9 [11.9, 17.1] | 1204.5 [1194.7, 1209.0] |
| rule150 | 625.1 [619.7, 640.7] | 619.8 [614.1, 635.6] | 1211.7 [1210.0, 1246.9] |
| rule0 | 1260.3 [1227.0, 1317.6] | 1254.4 [1221.6, 1311.9] | 1252.9 [1223.9, 1345.6] |
| unchanged | 13.1 [9.5, 13.2] | 7.9 [7.5, 8.4] | 1229.3 [1223.9, 1311.0] |

Startup took 16.5 ms, first check 1227.3 ms. The last-rule proof failure took 24.0 ms and repair 19.0 ms. The position effect is consistent with prefix reuse, but does not establish how F* invalidates fragments.
