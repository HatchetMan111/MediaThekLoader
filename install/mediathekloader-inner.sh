#!/usr/bin/env bash
# MediathekLoader - inneres Installationsskript, laeuft im LXC.
# Versions-Marker: MEDIATHEKLOADER-INNER-VERSION 2
set -Eeuo pipefail

export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
APP_DIR="${APP_DIR:-/opt/mediathekloader}"
APP_USER="${APP_USER:-mediathekloader}"
APP_PORT="${APP_PORT:-8780}"
TZ_NAME="${TZ:-Europe/Berlin}"
SRC_DIR="/root/mediathekloader-src"

msg_info()  { printf ' [i] %s\n' "$*"; }
msg_ok()    { printf ' [+] %s\n' "$*"; }
msg_warn()  { printf ' [!] %s\n' "$*" >&2; }
msg_error() { printf ' [x] %s\n' "$*" >&2; }

on_error() {
  local rc=$1 line=$2
  msg_error "Fehler im Inner-Skript (Exit ${rc}, Zeile ${line}): ${BASH_COMMAND}"
  exit "$rc"
}
trap 'on_error "$?" "$LINENO"' ERR

# Zeitzone frueh setzen, damit Zeitstempel in DB/Logs stimmen.
if [ -n "$TZ_NAME" ] && [ -f "/usr/share/zoneinfo/${TZ_NAME}" ]; then
  ln -snf "/usr/share/zoneinfo/${TZ_NAME}" /etc/localtime 2>/dev/null || true
  echo "$TZ_NAME" > /etc/timezone 2>/dev/null || true
fi

msg_info "Stelle sicher, dass DNS funktioniert"
for _ in 1 2 3; do
  if getent hosts deb.debian.org >/dev/null 2>&1; then break; fi
  sleep 2
done

# apt-Warteschlange (apt-daily/unattended-upgrades) und Netz-Haker: 5 Versuche.
apt_retry() {
  local attempt=1
  until "$@" >/dev/null 2>&1; do
    if (( attempt >= 5 )); then
      msg_error "apt-Aufruf fehlgeschlagen: $*"
      return 1
    fi
    msg_info "apt-Versuch ${attempt} fehlgeschlagen (evtl. Lock) - warte 10 s"
    attempt=$((attempt + 1))
    sleep 10
  done
}

msg_info "Installiere Pakete (Python, Node, ffmpeg, yt-dlp)"
export DEBIAN_FRONTEND=noninteractive
apt_retry apt-get update -qq -o Acquire::Retries=3
apt_retry apt-get install -y -qq --no-install-recommends \
  python3 python3-venv python3-pip sqlite3 curl ca-certificates \
  ffmpeg nodejs npm
apt-get check >/dev/null
for pkg in python3 python3-venv ffmpeg nodejs npm curl; do
  dpkg -s "$pkg" >/dev/null 2>&1 || msg_warn "Paket ${pkg} nicht als installiert gemeldet - pruefe Build-Ausgabe."
done

msg_info "Lege Nutzer ${APP_USER} an"
if ! id "$APP_USER" >/dev/null 2>&1; then
  useradd --system --create-home --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
fi

msg_info "App-Dateien nach ${APP_DIR}"
mkdir -p "${APP_DIR}"/data/downloads
# Daten (DB/Downloads) bleiben bei Updates unberuehrt: Tarball enthaelt nur Code.
cp -r "${SRC_DIR}/." "$APP_DIR/"

msg_info "Python-Umgebung"
python3 -m venv "${APP_DIR}/venv"
"${APP_DIR}/venv/bin/pip" install --quiet --upgrade pip >/dev/null
"${APP_DIR}/venv/bin/pip" install --quiet -r "${APP_DIR}/requirements.txt"
# yt-dlp aus den Debian-Paketen ist oft alt; pip holt die aktuelle Version.
# YouTube/Mediathek-Extraktion bricht mit alten Versionen (HTTP 500) -> immer aktuell.
"${APP_DIR}/venv/bin/pip" install --quiet --upgrade "yt-dlp"

if [ -f "${APP_DIR}/web/package.json" ]; then
  msg_info "Baue Web-Oberflaeche (React + Vite)"
  cd "$APP_DIR/web"
  npm ci --silent || npm install --silent
  npm run build --silent
  cd "$APP_DIR"
fi

# .env: bei Neuinstallation anlegen, bei Update bestehende Werte erhalten und
# nur den Port nachziehen. Rechte: 600, Besitzer = Dienstuser.
ENV_FILE="${APP_DIR}/.env"
if [ -f "$ENV_FILE" ]; then
  msg_info "Konfiguration (.env) erhalten (Port ${APP_PORT})"
  if grep -q '^MEDIATHEKLOADER_PORT=' "$ENV_FILE"; then
    sed -i "s|^MEDIATHEKLOADER_PORT=.*|MEDIATHEKLOADER_PORT=${APP_PORT}|" "$ENV_FILE"
  else
    printf 'MEDIATHEKLOADER_PORT=%s\n' "$APP_PORT" >> "$ENV_FILE"
  fi
else
  msg_info "Konfiguration (.env) anlegen"
  cat > "$ENV_FILE" <<EOF
MEDIATHEKLOADER_DB=${APP_DIR}/data/mediathekloader.db
MEDIATHEKLOADER_PORT=${APP_PORT}
MEDIATHEKLOADER_HOST=0.0.0.0
MEDIATHEKLOADER_WEB=${APP_DIR}/web/dist
MEDIATHEKLOADER_DOWNLOAD_DIR=${APP_DIR}/data/downloads
MEDIATHEKLOADER_LIBRARY_MODE=jellyfin
MEDIATHEKLOADER_WRITE_THUMBNAILS=1
MEDIATHEKLOADER_EMBED_METADATA=1
MEDIATHEKLOADER_SERIES_DETECTION=1
MEDIATHEKLOADER_SERIES_FORMAT=jellyfin
MEDIATHEKLOADER_POSTER_PROVIDER=auto
MEDIATHEKLOADER_JELLYFIN_MOUNT_PATH=/media/mediathek
MEDIATHEKLOADER_MAX_PARALLEL=2
MEDIATHEKLOADER_MIN_FREE_MB=1024
MEDIATHEKLOADER_WATCH_INTERVAL_MIN=30
EOF
fi
chmod 600 "$ENV_FILE"

msg_info "Berechtigungen"
chown -R "${APP_USER}:${APP_USER}" "$APP_DIR"
chmod 600 "$ENV_FILE"

msg_info "Systemd-Einheit"
cp "${APP_DIR}/systemd/mediathekloader.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable mediathekloader.service >/dev/null 2>&1
# Wichtig: restart statt enable --now. Laeuft der Service schon (Update), ist
# --now ein No-op und der alte Prozess mit altem Code bleibt im Speicher.
if ! systemctl restart mediathekloader.service; then
  msg_error "Service mediathekloader startet nicht:"
  systemctl status mediathekloader --no-pager -l || true
  journalctl -u mediathekloader -n 60 --no-pager || true
  exit 1
fi

# Kino-Import Script + Timer installieren (OPT-IN: wird NICHT automatisch
# gestartet, damit keine Downloads ohne Klick des Users passieren).
msg_info "Kino-Import Dateien bereitstellen (opt-in, nicht aktiviert)"
mkdir -p "${APP_DIR}/scripts"
if [ -f "${SRC_DIR}/scripts/import_kino_de.py" ]; then
  cp "${SRC_DIR}/scripts/import_kino_de.py" "${APP_DIR}/scripts/import_kino_de.py"
  cp "${SRC_DIR}/scripts/import_kino_de.service" /etc/systemd/system/
  cp "${SRC_DIR}/scripts/import_kino_de.timer" /etc/systemd/system/
  systemctl daemon-reload
fi

msg_info "Warte auf API"
api_ok=0
for _ in $(seq 1 60); do
  if curl -fsS -m 2 "http://127.0.0.1:${APP_PORT}/api/health" >/dev/null 2>&1; then
    api_ok=1
    break
  fi
  sleep 1
done
if [ "$api_ok" -ne 1 ]; then
  msg_error "API antwortet nach 60 s nicht auf Port ${APP_PORT}"
  systemctl status mediathekloader --no-pager -l || true
  journalctl -u mediathekloader -n 60 --no-pager || true
  exit 1
fi
msg_ok "API antwortet auf Port ${APP_PORT}"

# Statische UI + PWA-Bausteine pruefen
for path in "/" "/manifest.webmanifest" "/sw.js"; do
  code="$(curl -s -o /dev/null -w '%{http_code}' -m 3 "http://127.0.0.1:${APP_PORT}${path}" || true)"
  if [ "$code" != "200" ]; then
    msg_warn "UI-Pfad ${path} antwortet mit HTTP ${code:-?}"
  fi
done

msg_ok "Installation abgeschlossen"
