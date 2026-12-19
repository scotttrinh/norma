FROM debian:trixie@sha256:3cda3ca472ce45507a5109c6a3907093e24d9ae67d55954c9a07a45665dafba2 AS base
ENV PATH=/opt/fstar/bin:$PATH

FROM base AS compiler
ARG TARGETARCH
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl
RUN set -eu; case "$TARGETARCH" in \
    arm64) cpu=aarch64; sha=82f1f13333d74cbdf26f42abccf5fd596aa342d2d0234b0bc0a9b9d4e4ac3728 ;; \
    amd64) cpu=x86_64; sha=c51cf31f46173382d4897ed63289338bef9b89b28b686b52bcaf2b77d2486512 ;; \
    *) exit 2 ;; esac; \
    curl -fLsS --retry 3 "https://github.com/FStarLang/FStar/releases/download/v2026.12.06/fstar-v2026.12.06-Linux-$cpu.tar.gz" -o /tmp/f.tar.gz; \
    echo "$sha  /tmp/f.tar.gz" | sha256sum -c -; tar xzf /tmp/f.tar.gz -C /opt

RUN chmod a+r /opt/fstar/lib/fstar/ulib.checked/*.checked

FROM base AS build
RUN apt-get update && apt-get install -y make ocaml-dune ocaml-findlib ocaml libcsexp-ocaml-dev libyojson-ocaml-dev libsha-ocaml-dev libzarith-ocaml-dev
COPY --from=compiler /opt/fstar /opt/fstar
WORKDIR /src
COPY Makefile dune dune-project ./
COPY src/ src/
RUN make norma

FROM base AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends libgmp10 libzstd1 && rm -rf /var/lib/apt/lists/*
COPY --from=compiler /opt/fstar /opt/fstar
COPY --from=build /src/norma /usr/local/bin/norma
WORKDIR /work
