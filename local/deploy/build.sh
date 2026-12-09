#!/bin/bash
# Collects just the files the hosted site needs into deploy/space/ (no config.env, no training data, no keys).
set -euo pipefail
cd "$(dirname "$0")/.."
out=deploy/space
rm -rf "$out"; mkdir -p "$out/web"
cp live.py gbm.py cardtext.py extra.py features2.py export.py gbm_model.pkl "$out/"
sed -i '' -E 's/--user [A-Za-z0-9_.-]+/--user yourname/' "$out/live.py"   # keep the owner's username out of the public copy
cp -R web/static "$out/web/static"; cp web/server.py "$out/web/"
cp deploy/Dockerfile deploy/requirements.txt deploy/README.md "$out/"
echo "Built $out:"; du -sh "$out"; find "$out" -type f | sort
