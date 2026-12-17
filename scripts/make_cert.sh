#!/bin/bash
# Generate a self-signed certificate for local HTTPS (v1.3).
# The cert is for localhost only and must NOT be used to claim public
# trust — for public exposure, use a real certificate behind a reverse
# proxy instead. Output goes to certs/ (gitignored).
# Usage: bash scripts/make_cert.sh
# Then:  python3 run.py --ssl-cert certs/cert.pem --ssl-key certs/key.pem
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p certs
openssl req -x509 -newkey rsa:2048 -keyout certs/key.pem -out certs/cert.pem \
    -days 365 -nodes -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"
chmod 600 certs/key.pem
echo "Wrote certs/cert.pem and certs/key.pem (localhost, 365 days)."
