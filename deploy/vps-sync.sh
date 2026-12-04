#!/usr/bin/env bash
set -euo pipefail

APP_ROOT="/opt/studypilot"
REPO_DIR="$APP_ROOT/repo"
LOCK_FILE="/tmp/studypilot-deploy.lock"
FORCE=0

if [[ "${1:-}" == "--force" ]]; then
  FORCE=1
fi

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "Another deployment is already running."
  exit 0
fi

cd "$REPO_DIR"
for attempt in 1 2 3; do
  if GIT_TERMINAL_PROMPT=0 git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=30 fetch origin main; then
    break
  fi
  if [[ "$attempt" -eq 3 ]]; then
    echo "Failed to fetch origin main after 3 attempts." >&2
    exit 1
  fi
  sleep 5
done

OLD_REV="$(git rev-parse HEAD)"
NEW_REV="$(git rev-parse origin/main)"

if [[ "$OLD_REV" == "$NEW_REV" && "$FORCE" -ne 1 ]]; then
  echo "Already up to date ($NEW_REV)."
  exit 0
fi

echo "Syncing $OLD_REV -> $NEW_REV (force=$FORCE)"
git reset --hard "$NEW_REV"

CHANGED_FILES=""
if [[ "$FORCE" -ne 1 && "$OLD_REV" != "$NEW_REV" ]]; then
  CHANGED_FILES="$(git diff --name-only "$OLD_REV" "$NEW_REV")"
fi

needs_build() {
  local prefix="$1"
  local artifact="$2"
  if [[ "$FORCE" -eq 1 ]]; then return 0; fi
  if [[ -n "$artifact" && ! -e "$artifact" ]]; then return 0; fi
  echo "$CHANGED_FILES" | grep -q "^${prefix}"
}

RESTARTED=0

if needs_build "web/" "$APP_ROOT/web/dist/index.html"; then
  echo "=== Building web ==="
  cd "$REPO_DIR/web"
  if [[ ! -d node_modules ]] || echo "$CHANGED_FILES" | grep -q "^web/package-lock.json"; then
    npm ci
  fi
  VITE_API_BASE_URL="" VITE_AGENT_API_BASE="/agent/v1" VITE_AGENT_GATEWAY="http" npm run build
  mkdir -p "$APP_ROOT/web/dist"
  rsync -a --delete "$REPO_DIR/web/dist/" "$APP_ROOT/web/dist/"
fi

if needs_build "backend/" "$APP_ROOT/backend/studypilot-backend-0.0.1-SNAPSHOT.jar"; then
  echo "=== Building backend ==="
  cd "$REPO_DIR/backend"
  chmod +x ./mvnw
  ./mvnw -DskipTests package
  mkdir -p "$APP_ROOT/backend"
  cp "$REPO_DIR/backend/target/studypilot-backend-0.0.1-SNAPSHOT.jar" "$APP_ROOT/backend/studypilot-backend-0.0.1-SNAPSHOT.jar"
  sudo systemctl restart studypilot-backend
  RESTARTED=1
fi

if needs_build "ai-service/" "$APP_ROOT/ai-service/.venv/bin/python"; then
  echo "=== Updating ai-service ==="
  mkdir -p "$APP_ROOT/ai-service"
  rsync -a --delete --exclude '.venv' --exclude '__pycache__' --exclude 'data' "$REPO_DIR/ai-service/" "$APP_ROOT/ai-service/"
  if [[ ! -x "$APP_ROOT/ai-service/.venv/bin/python" ]]; then
    python3 -m venv "$APP_ROOT/ai-service/.venv"
    "$APP_ROOT/ai-service/.venv/bin/pip" install --upgrade pip
    "$APP_ROOT/ai-service/.venv/bin/pip" install -r "$APP_ROOT/ai-service/requirements.txt"
  elif [[ "$FORCE" -eq 1 ]] || echo "$CHANGED_FILES" | grep -q "^ai-service/requirements.txt"; then
    "$APP_ROOT/ai-service/.venv/bin/pip" install -r "$APP_ROOT/ai-service/requirements.txt"
  fi
  sudo systemctl restart studypilot-ai
  RESTARTED=1
fi

if needs_build "agent-service/" "$APP_ROOT/agent-service/.venv/bin/python"; then
  echo "=== Updating agent-service ==="
  mkdir -p "$APP_ROOT/agent-service"
  rsync -a --delete --exclude '.venv' --exclude '__pycache__' --exclude '.agent-state' --exclude '.runtime' "$REPO_DIR/agent-service/" "$APP_ROOT/agent-service/"
  if [[ ! -x "$APP_ROOT/agent-service/.venv/bin/python" ]]; then
    python3 -m venv "$APP_ROOT/agent-service/.venv"
    "$APP_ROOT/agent-service/.venv/bin/pip" install --upgrade pip
    "$APP_ROOT/agent-service/.venv/bin/pip" install -r "$APP_ROOT/agent-service/requirements.txt"
  elif [[ "$FORCE" -eq 1 ]] || echo "$CHANGED_FILES" | grep -q "^agent-service/requirements.txt"; then
    "$APP_ROOT/agent-service/.venv/bin/pip" install -r "$APP_ROOT/agent-service/requirements.txt"
  fi
  sudo systemctl restart studypilot-agent
  RESTARTED=1
fi

if [[ "$RESTARTED" -eq 1 || "$FORCE" -eq 1 ]]; then
  echo "=== Verifying service health ==="
  check_url() {
    local url="$1"
    local attempts="${2:-30}"
    for ((i=1; i<=attempts; i++)); do
      code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 3 "$url" || true)"
      if [[ "$code" == "200" ]]; then
        echo "OK $url -> $code"
        return 0
      fi
      sleep 2
    done
    echo "FAILED $url (last code=$code)"
    return 1
  }
  check_url "http://127.0.0.1:18081/actuator/health" 45
  check_url "http://127.0.0.1:8000/health" 20
  check_url "http://127.0.0.1:18100/agent/v1/health" 20
  check_url "http://127.0.0.1:8101/" 10
fi

echo "Deploy complete at $(git rev-parse --short HEAD)."
