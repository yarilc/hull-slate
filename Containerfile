# Image inputs are pinned. Update them only through the maintenance procedure in
# docs/opencode.md ("Updating pinned image inputs") and record the result in docs/validation.md.
FROM docker.io/library/node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202

# Official anomalyco/opencode v2.6.5 release archives and SHA-256 values from
# https://github.com/anomalyco/opencode/releases/download/v2.6.5/SHA256SUMS
# (published 2026-12-19T21:22:27Z). On 2.6.5, opencode-linux-x64.tar.gz and
# opencode-linux-x64-baseline.tar.gz share the same SHA-256.
ARG OPENCODE_VERSION=2.6.5
ARG OPENCODE_URL_AMD64=https://github.com/anomalyco/opencode/releases/download/v2.6.5/opencode-linux-x64.tar.gz
ARG OPENCODE_SHA256_AMD64=cf5c94301005eb2691aa526a1fb5f2295ad87cea960b8c10af1efa3e0857c668
ARG OPENCODE_URL_ARM64=https://github.com/anomalyco/opencode/releases/download/v2.6.5/opencode-linux-arm64.tar.gz
ARG OPENCODE_SHA256_ARM64=4e0eff937a94ea45a354ad91b8de361893e339b6dd8ee75551f2f4ced71bcb00

ENV DEBIAN_FRONTEND=noninteractive \
    HOME=/hull-home \
    OPENCODE_DISABLE_AUTOUPDATE=1

# Debian packages are fetched only over verified HTTPS, so builds need no outbound
# port 80. The slim base has no ca-certificates, so the pinned base's Node.js root
# certificates verify the fetches until Debian ca-certificates is installed. With
# host CA trust enabled, the selected bundle arrives as the optional build-ca
# secret (never stored in a layer) and is appended for TLS-intercepting networks.
# The temporary bundle stays readable by apt's _apt user and is removed in this step.
RUN --mount=type=secret,id=build-ca,required=false \
    node -e 'process.stdout.write(require("tls").rootCertificates.join("\n") + "\n")' \
        > /tmp/apt-bootstrap-ca.pem \
    && if [ -s /run/secrets/build-ca ]; then cat /run/secrets/build-ca >> /tmp/apt-bootstrap-ca.pem; fi \
    && sed -i 's|^URIs: http://|URIs: https://|' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::https::CAInfo=/tmp/apt-bootstrap-ca.pem update \
    && apt-get -o Acquire::https::CAInfo=/tmp/apt-bootstrap-ca.pem install --no-install-recommends -y \
        bash \
        bubblewrap \
        bzip2 \
        ca-certificates \
        coreutils \
        curl \
        diffutils \
        file \
        findutils \
        gawk \
        git \
        grep \
        jq \
        less \
        nano \
        patch \
        podman \
        procps \
        python3 \
        ripgrep \
        sed \
        tar \
        unzip \
        util-linux \
        xz-utils \
        zip \
    && rm -f /tmp/apt-bootstrap-ca.pem \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* /root/.npm /root/.cache /hull-home \
    && mkdir -m 1777 /hull-home \
    && mkdir -p /workspace

# Install the recorded official OpenCode release archive for this architecture
# after verifying its SHA-256. The download verifies TLS against the image roots
# plus the optional build-ca secret (host CA trust); the combined bundle lives in
# /tmp/opencode-install and is removed with it. Recreate /hull-home empty after
# opencode --version so no root-owned log file remains in the image layer.
RUN --mount=type=secret,id=build-ca,required=false \
    case "$(uname -m)" in \
        x86_64|amd64) opencode_url="$OPENCODE_URL_AMD64"; opencode_sha256="$OPENCODE_SHA256_AMD64" ;; \
        aarch64|arm64) opencode_url="$OPENCODE_URL_ARM64"; opencode_sha256="$OPENCODE_SHA256_ARM64" ;; \
        *) echo "Unsupported architecture for opencode: $(uname -m)" >&2; exit 1 ;; \
    esac \
    && mkdir /tmp/opencode-install \
    && cat /etc/ssl/certs/ca-certificates.crt > /tmp/opencode-install/ca.pem \
    && if [ -s /run/secrets/build-ca ]; then cat /run/secrets/build-ca >> /tmp/opencode-install/ca.pem; fi \
    && curl --fail --show-error --silent --location --proto-redir '=https' --cacert /tmp/opencode-install/ca.pem "$opencode_url" -o /tmp/opencode-install/opencode.tar.gz \
    && printf '%s  /tmp/opencode-install/opencode.tar.gz\n' "$opencode_sha256" | sha256sum --check --strict - \
    && tar -xzf /tmp/opencode-install/opencode.tar.gz -C /tmp/opencode-install opencode \
    && install -m 0755 /tmp/opencode-install/opencode /usr/local/bin/opencode \
    && rm -rf /tmp/opencode-install \
    && test "$(opencode --version)" = "opencode v${OPENCODE_VERSION}" \
    && file /usr/local/bin/opencode \
    && rm -rf /hull-home \
    && mkdir -m 1777 /hull-home

# Agent-side relay for restricted sessions; the guard is mounted from the
# protected installation at launch, never baked into this image.
COPY network/relay.py network/mux.py network/revisions.py /opt/hull-egress/

# /workspace is created in the package step above: a WORKDIR missing from every
# layer is created and chowned by the engine at each container start, which
# fails for large domain UIDs under --userns=keep-id.
WORKDIR /workspace
ENTRYPOINT ["opencode"]
