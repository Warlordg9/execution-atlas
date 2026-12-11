#!/usr/bin/env bash
set -euo pipefail
tmp="$(mktemp -d)"
export ATLAS_UID="$(id -u)" ATLAS_GID="$(id -g)" ATLAS_TOKEN_FILE="$tmp/token"
compose=(docker compose --project-name "atlas-ci-$$" -f deploy/compose.yaml)
cleanup() {
  "${compose[@]}" down --timeout 5 --remove-orphans
  rm -f "$ATLAS_TOKEN_FILE"
  rmdir "$tmp"
}
trap cleanup EXIT
umask 077
python3 -c 'import secrets; print(secrets.token_hex(32))' > "$ATLAS_TOKEN_FILE"
"${compose[@]}" build
docker run --rm --read-only --network none --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 64 --memory 768m --tmpfs /tmp:rw,noexec,nosuid,nodev,size=128m,mode=1777 \
  execution-atlas:0.2.0 python scripts/qualify.py
"${compose[@]}" up -d --wait --wait-timeout 75
python3 - <<'PY'
import os
from pathlib import Path
from urllib.request import urlopen,Request
from urllib.error import HTTPError
import json
url="http://127.0.0.1:8092/v1/pilot"
source=Path("examples/pilot/day-2")
body=json.dumps({f.stem:f.read_text() for f in source.iterdir() if f.suffix in (".csv",".json")}).encode()
req=Request(url,body,{"Content-Type":"application/json"})
try:
    urlopen(req, timeout=5)
except HTTPError as err:
    assert err.code==401
else:
    raise RuntimeError("anonymous access")
req.add_header("Authorization","Bearer "+Path(os.environ["ATLAS_TOKEN_FILE"]).read_text().strip())
data=json.load(urlopen(req, timeout=5))
assert data["acceptance"]["verdict"]=="PASS" and data["acceptance"]["order_count"]==3
print("PASS: internal gateway")
PY
