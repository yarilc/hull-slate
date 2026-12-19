FROM docker.io/library/alpine@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e

# With host CA trust enabled, the selected bundle arrives as the optional build-ca
# secret (never stored in a layer) and is appended to Alpine's own roots so apk
# verifies on TLS-intercepting networks. The temporary bundle is removed in this step.
RUN --mount=type=secret,id=build-ca,required=false \
    cat /etc/ssl/certs/ca-certificates.crt > /tmp/apk-bootstrap-ca.pem \
    && if [ -s /run/secrets/build-ca ]; then cat /run/secrets/build-ca >> /tmp/apk-bootstrap-ca.pem; fi \
    && SSL_CERT_FILE=/tmp/apk-bootstrap-ca.pem apk add --no-cache gcc=15.2.0-r9 musl-dev=1.2.6-r7 binutils=2.45.1-r1 \
    && rm -f /tmp/apk-bootstrap-ca.pem

ENV LC_ALL=C SOURCE_DATE_EPOCH=0
ENTRYPOINT ["gcc"]
