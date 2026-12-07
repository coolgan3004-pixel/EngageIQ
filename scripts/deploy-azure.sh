#!/usr/bin/env bash
# Deploys EngageIQ to Azure App Service on the FREE F1 plan. Made for Azure Cloud Shell (Bash),
# which already has az, python3, node and git and is signed in to your account.
#
#   bash scripts/deploy-azure.sh <app-name> <admin-email> [--reset-admin-password]
#
# Optional environment: RESOURCE_GROUP (rg-engageiq), LOCATION (centralindia), SKU (F1),
# ALLOWED_DOMAINS (relevantz.com). Safe to re-run after code changes: secrets, the admin password,
# users and data are kept.
set -euo pipefail

APP_NAME="${1:-}"
ADMIN_EMAIL="${2:-}"
RESET_ADMIN="${3:-}"
if [[ ! "$APP_NAME" =~ ^[a-z0-9-]{3,40}$ || ! "$ADMIN_EMAIL" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]]; then
  echo "Usage: bash scripts/deploy-azure.sh <app-name> <admin-email> [--reset-admin-password]" >&2
  echo "  app-name: 3-40 lowercase letters, digits or dashes; becomes https://<app-name>.azurewebsites.net" >&2
  exit 1
fi

RG="${RESOURCE_GROUP:-rg-engageiq}"
LOCATION="${LOCATION:-centralindia}"
SKU="${SKU:-F1}"
DOMAINS="${ALLOWED_DOMAINS:-relevantz.com}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLAN="$APP_NAME-plan"
WEB="$APP_NAME"
API="$APP_NAME-api"
WEB_URL="https://$WEB.azurewebsites.net"
API_URL="https://$API.azurewebsites.net"

step() { printf '\n\033[36m==> %s\033[0m\n' "$*"; }
fail() { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

for cmd in az python3 node npm; do
  command -v "$cmd" >/dev/null || fail "$cmd not found - run this in Azure Cloud Shell (Bash)."
done
[[ "$(node -p 'process.versions.node.split(".")[0]')" -ge 20 ]] || fail "Node 20 or newer is needed."
az account show -o none 2>/dev/null || fail "Not signed in to Azure - run: az login"
echo "Subscription: $(az account show --query name -o tsv)  (signed in as $(az account show --query user.name -o tsv))"
[[ "$SKU" == "F1" ]] && echo "Plan: F1 (Free) - no charges."

step "Enable App Service on the subscription (first time only)"
if [[ "$(az provider show -n Microsoft.Web --query registrationState -o tsv)" != "Registered" ]]; then
  az provider register -n Microsoft.Web --wait -o none
fi

step "Resource group, $SKU Linux plan and the two web apps"
az group create -n "$RG" -l "$LOCATION" -o none
az appservice plan create -g "$RG" -n "$PLAN" --is-linux --sku "$SKU" -o none
az webapp show -g "$RG" -n "$API" -o none 2>/dev/null \
  || az webapp create -g "$RG" -p "$PLAN" -n "$API" --runtime "PYTHON:3.12" -o none
az webapp show -g "$RG" -n "$WEB" -o none 2>/dev/null \
  || az webapp create -g "$RG" -p "$PLAN" -n "$WEB" --runtime "NODE:22-lts" -o none
az webapp update -g "$RG" -n "$API" --https-only true -o none
az webapp update -g "$RG" -n "$WEB" --https-only true -o none

existing() { az webapp config appsettings list -g "$RG" -n "$1" --query "[?name=='$2'].value | [0]" -o tsv 2>/dev/null || true; }
new_secret() { python3 -c "import secrets; print(secrets.token_urlsafe(48))"; }
admin_hash() {
  local pw pw2
  while true; do
    read -rsp "Choose the admin password for $ADMIN_EMAIL (10+ characters, letters and numbers): " pw; echo >&2
    read -rsp "Repeat it: " pw2; echo >&2
    if [[ "$pw" != "$pw2" ]]; then echo "The passwords don't match - try again." >&2; continue; fi
    if (( ${#pw} < 10 )) || [[ ! "$pw" =~ [A-Za-z] || ! "$pw" =~ [0-9] ]]; then
      echo "Use at least 10 characters with letters and numbers." >&2; continue
    fi
    printf '%s' "$pw" | (cd "$ROOT" && python3 -c \
      'import sys; from app.infrastructure.security.passwords import ScryptPasswordHasher as H; print(H().hash(sys.stdin.read()))')
    return
  done
}

step "Secrets (reused when the apps already have them)"
API_KEY="$(existing "$API" ENGAGEIQ_API_KEY)"; [[ -n "$API_KEY" ]] || API_KEY="$(new_secret)"
IDENTITY="$(existing "$API" ENGAGEIQ_IDENTITY_SECRET)"; [[ -n "$IDENTITY" ]] || IDENTITY="$(new_secret)"
SESSION="$(existing "$WEB" AUTH_SECRET)"; [[ -n "$SESSION" ]] || SESSION="$(new_secret)"
ADMIN_HASH=""
[[ "$RESET_ADMIN" == "--reset-admin-password" ]] || ADMIN_HASH="$(existing "$API" ENGAGEIQ_ADMIN_PASSWORD_HASH)"
if [[ -z "$ADMIN_HASH" ]]; then ADMIN_HASH="$(admin_hash)"; else echo "Admin password unchanged (add --reset-admin-password to set a new one)."; fi

step "API settings ($API)"
api_settings=(
  "ENGAGEIQ_API_KEY=$API_KEY" "ENGAGEIQ_IDENTITY_SECRET=$IDENTITY"
  "ENGAGEIQ_ADMIN_EMAILS=$ADMIN_EMAIL" "ENGAGEIQ_ADMIN_PASSWORD_HASH=$ADMIN_HASH"
  "ENGAGEIQ_ALLOWED_DOMAINS=$DOMAINS" "ENGAGEIQ_ALLOW_LOCAL_IDENTITY=false"
  "ENGAGEIQ_DATA_DIR=/home/data" "ENGAGEIQ_LOG_DIR=/home/logs"
  "ENGAGEIQ_DATABASE_URL=sqlite:////home/data/engageiq.db" "ENGAGEIQ_SQLITE_JOURNAL_MODE=DELETE"
  "ENGAGEIQ_UPLOAD_MAX_MB=50" "ENGAGEIQ_UPLOAD_MAX_EXTRACTED_MB=300" "ENGAGEIQ_UPLOAD_KEEP=1"
  "ENGAGEIQ_SYNC_TIMEZONE=Asia/Kolkata" "SCM_DO_BUILD_DURING_DEPLOYMENT=true"
)
az webapp config appsettings set -g "$RG" -n "$API" --settings "${api_settings[@]}" -o none
az webapp config set -g "$RG" -n "$API" -o none \
  --startup-file "python -m uvicorn app.presentation.api.main:app --host 0.0.0.0 --port 8000 --proxy-headers"

step "Dashboard settings ($WEB)"
web_settings=(
  "ENGAGEIQ_API_URL=$API_URL" "ENGAGEIQ_API_KEY=$API_KEY" "ENGAGEIQ_IDENTITY_SECRET=$IDENTITY"
  "AUTH_MODE=password" "AUTH_SECRET=$SESSION" "AUTH_URL=$WEB_URL" "AUTH_ALLOWED_DOMAINS=$DOMAINS"
  "AUTH_SESSION_HOURS=8" "SCM_DO_BUILD_DURING_DEPLOYMENT=false" "NODE_ENV=production"
)
az webapp config appsettings set -g "$RG" -n "$WEB" --settings "${web_settings[@]}" -o none
az webapp config set -g "$RG" -n "$WEB" --startup-file "node start.js" -o none

step "Restrict the API to the dashboard's outbound IP addresses (best effort)"
priority=100
for ip in $(az webapp show -g "$RG" -n "$WEB" --query possibleOutboundIpAddresses -o tsv | tr ',' '\n' | sort -u); do
  az webapp config access-restriction add -g "$RG" -n "$API" --rule-name "dashboard-${ip//./-}" --action Allow \
    --ip-address "$ip/32" --priority "$priority" -o none 2>/dev/null || true
  priority=$((priority + 1))
done

BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT

step "Package and deploy the API"
python3 "$ROOT/scripts/make_zip.py" api "$BUILD/api.zip"
az webapp deploy -g "$RG" -n "$API" --src-path "$BUILD/api.zip" --type zip -o none

step "Build and deploy the dashboard"
(cd "$ROOT/web" && npm ci --no-audit --no-fund && NEXT_OUTPUT=standalone NEXT_TELEMETRY_DISABLED=1 npm run build)
python3 "$ROOT/scripts/make_zip.py" web "$BUILD/web.zip"
az webapp deploy -g "$RG" -n "$WEB" --src-path "$BUILD/web.zip" --type zip -o none

step "Waiting for the API to start"
for _ in $(seq 1 18); do
  if curl -fsS "$API_URL/api/health" >/dev/null 2>&1; then echo "API is up."; break; fi
  sleep 10
done

step "Done"
echo "Dashboard:  $WEB_URL"
echo "API health: $API_URL/api/health"
echo "Sign in with $ADMIN_EMAIL and the admin password you chose, then Settings -> Data source -> Upload a ZIP."
echo "People request access on the sign-in page; approve them under Users & access."
echo "On F1 the first request after ~20 idle minutes takes 30-60 s (the app wakes up)."
