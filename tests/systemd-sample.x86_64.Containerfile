# Systemd sample of the runtime tests (support-nested-systemd-containers, design D6).
# Rocky Linux 9's init image already starts systemd: the recipe has no build step,
# so it builds without network from an empty context, and the systemd cases repeat
# on any host that holds the pinned base. Pin the base by digest through the
# maintenance procedure in docs/validation.md.
FROM docker.io/rockylinux/rockylinux:9-ubi-init@sha256:0e02ee0d20517b17de815092208d45182effb57465f5bb918e1b2c3a39bd208d
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
