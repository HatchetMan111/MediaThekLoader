#!/usr/bin/env bash
# MediathekLoader – inneres Installationsskript, läuft im LXC.
# Versions-Marker: MEDIATHEKLOADER-INNER-VERSION 1
set -Eeuo pipefail

APP_DIR="${APP_DIR:-/opt/mediathekloader}"
APP_USER="${APP_USER:-mediathekloader}"
APP_PORT="${APP_PORT:-8780}"
TZ_NAME="${TZ:-Europe/Berlin}"

msg_info() { echo -e " \033[34mℹ\033[0m $*"; }
msg_ok()   { echo -e " \033[32m✓\033[0m $*"; }
msg_error(){ echo -e " \033[31m✗\033[0m $*" >&2; }

on_error() {
  local rc=$1 line=$2
  msg_error "Fehler im Inner-Skript (Exit $rc, Zeile $line): $BASH_COMMAND"
  exit "$rc"
}
trap 'on_error $? $LINENO' ERR

msg_info "Stelle sicher, dass DNS funktioniert"
for _ in 1 2 3; do
  if getent hosts deb.debian.org >/dev/null 2>&1; then break; fi
  sleep 2
done

msg_info "Installiere Pakete (Python, Node, ffmpeg, yt-dlp)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  python3 python3-venv python3-pip sqlite3 curl ca-certificates \
  ffmpeg nodejs npm >/dev/null

# yt-dlp aus den Debian-Paketen ist oft alt; pip holt die aktuelle Version.
msg_info "Lege Nutzer $APP_USER an"
if ! id "$APP_USER" >/dev/null 2>&1; then
  useradd --system --create-home --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
fi

msg_info "App-Dateien nach $APP_DIR"
mkdir -p "$APP_DIR"/{data,downloads}
cp -r /root/mediathekloader-src/. "$APP_DIR"/
rm -rf "$APP_DIR"/.env

msg_info "Python-Umgebung"
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install --quiet --upgrade pip >/dev/null
"$APP_DIR/venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"
# yt-dlp aus den Debian-Paketen ist oft alt; pip holt die aktuelle Version.
# YouTube/Mediathek-Extraktion bricht mit alten Versionen (HTTP 500) → immer aktuell.
"$APP_DIR/venv/bin/pip" install --quiet --upgrade "yt-dlp"

if [ -f "$APP_DIR/web/package.json" ]; then
  msg_info "Baue Web-Oberfläche (React + Vite)"
  cd "$APP_DIR/web"
  npm ci --silent >/dev/null 2>&1 || npm install --silent >/dev/null
  npm run build --silent >/dev/null
  cd "$APP_DIR"
fi

msg_info "Konfiguration (.env)"
cat > "$APP_DIR/.env" <<EOF
MEDIATHEKLOADER_DB=$APP_DIR/data/mediathekloader.db
MEDIATHEKLOADER_PORT=$APP_PORT
MEDIATHEKLOADER_HOST=0.0.0.0
MEDIATHEKLOADER_WEB=$APP_DIR/web/dist
MEDIATHEKLOADER_DOWNLOAD_DIR=$APP_DIR/data/downloads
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
chmod 600 "$APP_DIR/.env"

msg_info "Berechtigungen"
chown -R "$APP_USER:$APP_USER" "$APP_DIR"

msg_info "Systemd-Einheit"
cp "$APP_DIR/systemd/mediathekloader.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable mediathekloader.service >/dev/null 2>&1 || true
# Wichtig: restart statt bloßem enable --now. Läuft der Service schon (Update),
# ist `--now` ein No-op und der alte Prozess mit altem Code bleibt im Speicher.
systemctl restart mediathekloader.service >/dev/null 2>&1 || true

# Kino-Import Script + Timer installieren (OPT-IN: wird NICHT automatisch gestartet,
# damit keine Downloads ohne Klick des Users passieren. Aktivierung manuell:
#   systemctl enable --now import_kino_de.timer)
msg_info "Kino-Import (mediathek.kino.de) Dateien bereitstellen (opt-in)"
mkdir -p "$APP_DIR/scripts"
# Dateien kommen aus dem Tarball (/root/mediathekloader-src), nicht aus $APP_DIR
if [ -f /root/mediathekloader-src/scripts/import_kino_de.py ]; then
  cp /root/mediathekloader-src/scripts/import_kino_de.py "$APP_DIR/scripts/import_kino_de.py" || true
  cp /root/mediathekloader-src/scripts/import_kino_de.service /etc/systemd/system/ || true
  cp /root/mediathekloader-src/scripts/import_kino_de.timer /etc/systemd/system/ || true
  systemctl daemon-reload || true
  # Bewusst NICHT starten/aktivieren – der User entscheidet selbst (s. README).
fi

msg_info "Warte auf API"
for _ in $(seq 1 40); do
  if curl -fs -m 2 "http://127.0.0.1:$APP_PORT/api/health" >/dev/null 2>&1; then
    msg_ok "API antwortet auf Port $APP_PORT"
    break
  fi
  sleep 1
done

# TZ setzen, damit Timercorrecte Zeiten gemeldet werden
if [ -n "${TZ_NAME:-}" ]; then
  ln -snf "/usr/share/zoneinfo/$TZ_NAME" /etc/localtime 2>/dev/null || true
  echo "$TZ_NAME" > /etc/timezone 2>/dev/null || true
fi

msg_ok "Installation abgeschlossen"