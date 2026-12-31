# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS toolchain
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG TARGETARCH
# The compiler is pinned by hash, so a replaced release cannot enter the build.
ARG BLOOD_VERSION=0.0.28
ARG BLOOD_SHA256_AMD64=6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b
ARG BLOOD_SHA256_ARM64=657610f36a2c0b04148a651f2f1308f58ef304e11f2991a4b7e0ad2207db1bce
# hadolint ignore=DL3008
RUN apt-get update \
  && apt-get install -y --no-install-recommends ca-certificates clang curl git lld \
  && rm -rf /var/lib/apt/lists/*
RUN case "$TARGETARCH" in \
    amd64) arch=x86_64 sha="$BLOOD_SHA256_AMD64" ;; \
    arm64) arch=arm64 sha="$BLOOD_SHA256_ARM64" ;; \
    *) echo "unsupported architecture: $TARGETARCH" >&2; exit 1 ;; \
  esac \
  && base=https://github.com/anomalyco/blood \
  && curl --proto '=https' --tlsv1.2 -fsSL -o /tmp/blood.tar.gz \
    "$base/releases/download/v$BLOOD_VERSION/blood-$BLOOD_VERSION-linux-$arch.tar.gz" \
  && echo "$sha  /tmp/blood.tar.gz" | sha256sum -c - \
  && mkdir /opt/blood && tar -xzf /tmp/blood.tar.gz -C /opt/blood \
  && rm /tmp/blood.tar.gz \
  && /opt/blood/blood --version
# Without this the binary would use instructions that only the build machine may have.
ENV PATH=/opt/blood:$PATH BLOOD_CPU=generic

FROM toolchain AS source
WORKDIR /src
COPY package.blood package.lock ./
RUN blood pkg fetch
COPY *.blood ./

FROM source AS check
RUN blood --frozen check && blood --frozen lint && blood --frozen test

FROM source AS build
RUN blood --frozen build api.main -o /out/api

FROM gcr.io/distroless/cc-debian13:nonroot@sha256:147226966a55b5d45e282d5c504872f2b0abcc2ef2a3a7eba44f8e175f872bdd
COPY --from=build /out/api /api
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["/api"]
