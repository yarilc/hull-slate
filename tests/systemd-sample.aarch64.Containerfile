# Systemd sample of the runtime tests (support-nested-systemd-containers, design D6).
# Rocky Linux 9's init image already starts systemd: the recipe has no build step,
# so it builds without network from an empty context, and the systemd cases repeat
# on any host that holds the pinned base. Pin the base by digest through the
# maintenance procedure in docs/validation.md.
FROM docker.io/rockylinux/rockylinux:9-ubi-init@sha256:583f3198533de8d7550f78a2670519af5c4f821441721fff4309da5283a6fc25
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
