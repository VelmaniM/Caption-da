#!/usr/bin/env sh
set -eu

rm -rf public
mkdir -p public
cp -r static fonts public/
cp static/index.html public/index.html

# Inject Render backend URL if configured via Vercel Environment Variables
API_BASE="${API_BASE_URL:-${CAPTION_DA_API_BASE:-}}"
API_BASE="$(printf '%s' "$API_BASE" | sed 's:/*$::')"

if [ -n "$API_BASE" ]; then
  cat > public/static/config.js <<EOF
window.CAPTION_DA_API_BASE = "${API_BASE}";
EOF
  echo "Configured API base: ${API_BASE}"
else
  cat > public/static/config.js <<EOF
window.CAPTION_DA_API_BASE = "";
EOF
  echo "Warning: API_BASE_URL is not set; using same-origin API base."
fi
