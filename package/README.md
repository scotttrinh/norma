# Linux runtime images

Run from the Phase 1 checkout with Docker BuildKit. Cross-platform builds require an emulator or a native builder for that platform.

```sh
for arch in arm64 amd64; do
  docker build --platform linux/$arch -f package/Dockerfile -t norma:local-$arch . || exit 1
  python3 package/smoke.py "$arch" || exit 1
done
```

The image contains `/usr/local/bin/norma`, the [official F* 2026.12.06 distribution](https://github.com/FStarLang/FStar/releases/tag/v2026.12.06) including Z3, and runtime libraries. The build checks the architecture-specific release SHA-256 and verifies Fold before extraction. Debian package updates are not frozen. Python and Docker are only needed on the smoke-test host. The test runs offline as UID 10001, checks `doctor`, edits a proof across separate exec calls, checks worker identity and error 19, runs a clean verification, then confirms stop removed the worker. It also discovers an editor config and checks that a dependency edit changes both incremental and clean verdicts.

For a writable project owned by your Linux user:

```sh
docker run -d --init --name norma-dev --network none --user "$(id -u):$(id -g)" \
  -v "$PWD:/work" norma:local-arm64 sleep infinity
docker exec norma-dev norma check fixtures/Rules.fst
docker exec norma-dev norma check fixtures/Rules.fst --clean
docker exec norma-dev norma stop
docker stop norma-dev
```

Use `local-amd64` on x86_64. Keep the same container, UID and working directory between calls. `--init` reaps orphaned children. If the sandbox kills descendants on every shell exit, use a long-lived sandbox service running the container above and send commands through `docker exec`. If that is unavailable, use `--clean` rather than assuming persistence. A new container per check loses all incremental state.

On the arm64 development container, one post-load `/proc` sample on the supplied workload showed 4,824 KiB daemon RSS, 203,040 KiB F* and 41,712 KiB Z3 after a 2.07 s first check. Their sum is about 244 MiB, not peak or unique memory. Budget additional space for an independent clean compiler and `doctor`. The amd64 smoke runs under emulation on this host, so do not infer native x86 performance from it.
