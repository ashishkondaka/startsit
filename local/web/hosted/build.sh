#!/bin/bash
# Assembles the folder Vercel deploys: deploy/vercel/ = this folder + the page files from web/static.
set -euo pipefail
cd "$(dirname "$0")/../.."
out=deploy/vercel
rm -rf "$out/api" "$out/data" "$out/public"; mkdir -p "$out/api" "$out/data" "$out/public"   # keeps .vercel (the project link)
cp web/hosted/api/index.py "$out/api/"
cp web/hosted/vercel.json "$out/"
cp web/hosted/data/scores.json "$out/data/"
cp web/static/index.html web/static/app.css web/static/app.js web/static/icon.svg "$out/public/"
find "$out" -type f | sort; du -sh "$out"
