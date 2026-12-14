#!/usr/bin/env bash
# =============================================================================
#  🎬 MediathekLoader – One-Click-Installer (Proxmox VE)
#  https://github.com/HatchetMan111/MediathekLoader
#
#  Lokaler Downloader für die öffentliche Mediathek (ARD, ZDF, Arte, …):
#  Mediathek durchsuchen oder direkte URL einfügen, Film für Film / Folge für
#  Folge herunterladen – per yt-dlp + ffmpeg, vollständig lokal auf dem LXC.
#  Fertige Dateien lassen sich über die Web-UI erneut auf den eigenen PC laden.
#
#  Architektur im Container: natives Python 3 (FastAPI + uvicorn) + SQLite +
#  React/Vite-Frontend (Build einmalig beim Install, danach statisch) +
#  ein systemd-Service für API + Download-Worker. Kein Docker nötig.
#
#  Installation (auf dem Proxmox-Host als root):
#    bash -c "$(wget -qLO - https://raw.githubusercontent.com/HatchetMan111/MediathekLoader/main/install/mediathekloader.sh)"
#
#  Mit Optionen (direkt hinter dem schließenden Anführungszeichen):
#    ... " --id 250 --memory 2048 --cores 2
#
#  Update / Status / Deinstall / Debug:
#    ... " --update | --status | --uninstall | --debug
#
#  Hinweis: Die Web-UI bindet an 0.0.0.0 und hat KEINE Authentifizierung.
#  Wer den Port aus dem LAN erreichbar macht, legt eine öffentliche
#  Download-Schnittstelle frei. Hinter Firewall belassen.
# =============================================================================

set -Eeuo pipefail

# ⚠️ PRÜFUNG: Muss AUF DEM PROXMOX-HOST laufen, nicht im Container!
if [ -f /run/systemd/container ] || [ -f /.dockerenv ] || grep -q "container=lxc" /proc/1/environ 2>/dev/null; then
    echo "✗ FEHLER: Dieser Installer muss AUF DEM PROXMOX-HOST laufen, NICHT im Container!" >&2
    echo "  Du bist gerade in einem Container (LXC/Docker)." >&2
    echo "  Führe den Installer auf dem Proxmox-Host aus:" >&2
    echo "    bash -c \"\$(wget -qLO - https://raw.githubusercontent.com/HatchetMan111/MediathekLoader/main/install/mediathekloader.sh)\"" >&2
    exit 1
fi

# ── Defaults ────────────────────────────────────────────────────────────────
APP_NAME="mediathekloader"
CT_HOSTNAME="mediathekloader"
REPO_URL="https://github.com/HatchetMan111/MediathekLoader.git"
RAW_URL="https://raw.githubusercontent.com/HatchetMan111/MediathekLoader/main/install/mediathekloader.sh"
ONE_LINER="bash -c \"\$(wget -qLO - ${RAW_URL})\""
APP_PORT="8780"
DEFAULT_CORES=2
DEFAULT_RAM=2048
DEFAULT_SWAP=512
DEFAULT_DISK=16

CT_ID=""
CT_STORAGE=""
CT_BRIDGE="vmbr0"
CT_IP=""
CT_TEMPLATE=""
WEB_PORT="$APP_PORT"
MODE="install"
DEBUG=0
ASSUME_YES=0

CT_CORES="${CT_CORES:-$DEFAULT_CORES}"
CT_MEMORY="${CT_MEMORY:-$DEFAULT_RAM}"
CT_SWAP="${CT_SWAP:-$DEFAULT_SWAP}"
CT_ROOTFS="${CT_ROOTFS:-$DEFAULT_DISK}"
UNPRIVILEGED="${UNPRIVILEGED:-1}"
TZ_NAME="${TZ:-Europe/Berlin}"
LOG_FILE="/tmp/${APP_NAME}-install.log"
STAGE_DIR=""

if [ -t 1 ]; then
  C_RESET=$'\033[0m'; C_INFO=$'\033[34m'; C_OK=$'\033[32m'
  C_WARN=$'\033[33m'; C_ERR=$'\033[31m'; C_BOLD=$'\033[1m'
else
  C_RESET=""; C_INFO=""; C_OK=""; C_WARN=""; C_ERR=""; C_BOLD=""
fi

msg_info() { echo "${C_INFO}ℹ${C_RESET} $*"; }
msg_ok()   { echo "${C_OK}✓${C_RESET} $*"; }
# Warnungen/Fehler IMMER auf stderr – sonst verschmutzen sie $(...)-Captures
# (z. B. existing="$(find_ct_by_hostname)" / storage="$(pick_storage)").
msg_warn() { echo "${C_WARN}!${C_RESET} $*" >&2; }
msg_error(){ echo "${C_ERR}✗${C_RESET} $*" >&2; }
die()      { msg_error "$*"; exit 1; }

header() {
  local line="────────────────────────────────────────────────────────────"
  echo "${C_BOLD}${C_INFO}╭${line:0:58}╮${C_RESET}"
  echo "${C_BOLD}${C_INFO}│ 🎬  ${APP_NAME} – Proxmox VE Installer                  │${C_RESET}"
  echo "${C_BOLD}${C_INFO}│     Lokaler Downloader für die öffentliche Mediathek   │${C_RESET}"
  echo "${C_BOLD}${C_INFO}╰${line:0:58}╯${C_RESET}"
  echo
}

on_error() {
  local ec=$1 line=$2 cmd=$3 f=1
  msg_error "Installationsfehler – Exit-Code ${ec} in Zeile ${line}"
  msg_error "Fehlgeschlagener Befehl: ${cmd}"
  while (( f < ${#FUNCNAME[@]} )); do
    msg_error "  ↳ ${FUNCNAME[$f]}() @ ${BASH_SOURCE[$((f-1))]:-?}:${BASH_LINENO[$((f-1))]:-?}"
    f=$((f+1))
  done
  if [ -f "$LOG_FILE" ]; then
    msg_info "Letzte Logzeilen (${LOG_FILE}):"
    tail -n 15 "$LOG_FILE" | sed 's/^/    /' >&2 || true
  fi
  if [ -n "${CT_ID:-}" ] && pct status "$CT_ID" &>/dev/null; then
    msg_info "Container-Logs (Setup + Service):"
    pct exec "$CT_ID" -- sh -c '
        tail -n 40 /var/log/mediathekloader-setup.log 2>/dev/null
        echo "--- systemctl status mediathekloader ---"
        systemctl status mediathekloader --no-pager 2>/dev/null | head -n 12
        echo "--- journalctl -u mediathekloader ---"
        journalctl -u mediathekloader --no-pager 2>/dev/null | tail -n 20
    ' 2>/dev/null | sed 's/^/    /' >&2 || true
    msg_info "Container ${CT_ID} wurde NICHT gelöscht – Inspektion: pct enter ${CT_ID}"
    msg_info "Aufräumen: pct stop ${CT_ID} && pct destroy ${CT_ID} --purge"
  fi
  msg_info "Vollständiges Log: ${LOG_FILE}"
  msg_info "Neu ausführen mit vollem bash -x-Trace:  ${ONE_LINER} --debug"
  exit "$ec"
}

usage() {
  sed -n '2,33p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
}

parse_args() {
  local -a args=("$@")
  if [[ "${0:0:1}" == "-" ]]; then
    args=("$0" "$@")
  fi
  if [[ "${args[0]:-}" == "--" ]]; then
    args=("${args[@]:1}")
  fi

  while [[ ${#args[@]} -gt 0 ]]; do
    case "${args[0]}" in
      --id|-ctid)   CT_ID="${args[1]}"; args=("${args[@]:2}") ;;
      --hostname)   CT_HOSTNAME="${args[1]}"; args=("${args[@]:2}") ;;
      --storage)    CT_STORAGE="${args[1]}"; args=("${args[@]:2}") ;;
      --cores)      CT_CORES="${args[1]}"; args=("${args[@]:2}") ;;
      --memory)     CT_MEMORY="${args[1]}"; args=("${args[@]:2}") ;;
      --swap)       CT_SWAP="${args[1]}"; args=("${args[@]:2}") ;;
      --rootfs)     CT_ROOTFS="${args[1]}"; args=("${args[@]:2}") ;;
      --bridge)     CT_BRIDGE="${args[1]}"; args=("${args[@]:2}") ;;
      --ip)         CT_IP="${args[1]}"; args=("${args[@]:2}") ;;
      --port)       WEB_PORT="${args[1]}"; args=("${args[@]:2}") ;;
      --update)     MODE="update"; args=("${args[@]:1}") ;;
      --uninstall)  MODE="uninstall"; args=("${args[@]:1}") ;;
      --status)     MODE="status"; args=("${args[@]:1}") ;;
      --yes|-y)     ASSUME_YES=1; args=("${args[@]:1}") ;;
      --debug)      DEBUG=1; args=("${args[@]:1}") ;;
      --help|-h)    usage ;;
      *)            die "Unbekannte Option: ${args[0]} (--help für Hilfe)" ;;
    esac
  done

  if [ "$DEBUG" -eq 1 ]; then
    set -x
  fi
}

trap 'on_error $? $LINENO "$BASH_COMMAND"' ERR

require_host_prereqs() {
  local missing=()
  for tool in pct pveam pvesm pvesh; do
    command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
  done
  if (( ${#missing[@]} > 0 )); then
    msg_error "Fehlende Proxmox-Werkzeuge: ${missing[*]}"
    msg_error "Dieser Installer muss AUF DEM PROXMOX-HOST als root ausgeführt werden."
    msg_error "Nicht im Container, nicht per SSH im Container!"
    die "Installiere auf dem Proxmox-Host: bash -c \"\$(wget -qLO - ${RAW_URL})\""
  fi
  [ "$EUID" -eq 0 ] || die "Bitte als root auf dem Proxmox-Host ausführen."
}

find_ct_by_hostname() {
  # `pct list` enthält KEINEN Hostnamen (Spalte 2 = Status) – deshalb über
  # `pct config` pro Container den Hostnamen prüfen.
  # Bei mehreren Treffern (Altlasten aus Fehlversuchen) den NEUESTEN (höchste ID)
  # zurückgeben – sonst aktualisiert man einen alten Container, während der
  # Nutzer den neuen ansieht (UI bleibt alt!).
  # Wichtig: kein `grep ... && echo` in Schleifen/Pipelines – mit
  # `set -Eeuo pipefail` würde ein No-Match (Exit 1) das Skript abbrechen.
  local id found="" count=0
  for id in $(pct list 2>/dev/null | awk 'NR>1 {print $1}' | sort -n); do
    if pct config "$id" 2>/dev/null | awk -F': ' '/^hostname:/{print $2}' | grep -qx "$CT_HOSTNAME"; then
      found="$id"          # letzter = höchste ID (aufsteigend sortiert)
      count=$((count + 1))
    fi
  done
  if [ "$count" -gt 1 ]; then
    msg_warn "Mehrere Container mit Hostname '$CT_HOSTNAME' gefunden – nutze den neuesten (CT $found)."
    msg_warn "Tipp: alte aufräumen: pct list | grep $CT_HOSTNAME"
  fi
  echo "$found"
}

next_free_ctid() {
  if [ -n "$CT_ID" ]; then echo "$CT_ID"; return; fi
  pvesh get /cluster/nextid 2>/dev/null || {
    local max
    max=$(pct list 2>/dev/null | awk 'NR>1 {print $1}' | sort -n | tail -1)
    echo $(( ${max:-100} + 1 ))
  }
}

# Bevorzugt Thin-Pools (lvmthin) statt dir-Storages: neue Container landen
# automatisch auf dem großen Pool, nie auf der Host-Root-Platte.
# WICHTIG: Der pvesm-Typ heißt "lvmthin" (nicht "thin")! Deshalb hier beide.
# Interaktiv (TTY): Auswahlmenü mit freiem Speicher. Ohne TTY: Auto-Empfehlung.
pick_storage() {
  if [ -n "$CT_STORAGE" ]; then echo "$CT_STORAGE"; return; fi
  # Wichtig: KEIN -F'[[:space:]]+' – pvesm status rückt mit führenden Leerzeichen
  # ein, wodurch ein explizites -F ein leeres erstes Feld erzeugt und alle
  # Spalten verschiebt. Der Default-Modus von awk trimmt führenden Whitespace:
  # $1=Name  $2=Typ (lvmthin|dir|…)  $3=Status (active|…)  $6=Available(KiB)
  local recommended avail_kib
  recommended="$(pvesm status 2>/dev/null | awk 'NR>1 && $3=="active" && ($2=="lvmthin"||$2=="thin") {print $1; exit}')"
  [ -n "$recommended" ] || recommended="$(pvesm status 2>/dev/null | awk 'NR>1 && $3=="active" && $2=="dir" {print $1; exit}')"
  if [ -z "$recommended" ]; then
    msg_error "Kein aktiver Storage (Typ lvmthin/dir) gefunden. Verfügbare Storages:"
    pvesm status 2>/dev/null | sed 's/^/    /' >&2 || true
    die "Bitte Storage explizit angeben: --storage <name>"
  fi

  # Interaktive Auswahl nur bei Terminal (Eingabe von /dev/tty, da stdin
  # bei `bash -c "$(wget ...)"` der Script-Strom sein kann).
  if [ -t 0 ] && [ -r /dev/tty ]; then
    local entries=() names=() types=() frees=()
    local line n t a
    while IFS='|' read -r n t a; do
      [ -n "$n" ] || continue
      names+=("$n"); types+=("$t"); frees+=("$a")
    done < <(pvesm status 2>/dev/null | awk 'NR>1 && $3=="active" && ($2=="lvmthin"||$2=="thin"||$2=="dir"||$2=="lvm"||$2=="zfs"||$2=="btrfs") {print $1"|"$2"|"$6}')
    if (( ${#names[@]} > 1 )); then
      # ALLE Anzeige-Ausgaben auf stderr – stdout wird vom Aufrufer per
      # $(pick_storage) eingefangen, nur der gewählte Name darf dort landen!
      echo >&2
      msg_info "Verfügbare Storages für den Container (Rootfs: ${CT_ROOTFS} GB):" >&2
      local i free_gb warn
      for i in "${!names[@]}"; do
        free_gb=$(( frees[i] / 1048576 ))
        warn=""
        [ "$free_gb" -lt "$CT_ROOTFS" ] && warn=" ⚠ zu wenig Platz!"
        if [ "${names[i]}" = "$recommended" ]; then
          printf "  %d) %-16s (%-8s) ★ empfohlen   %sG frei%s\n" $((i+1)) "${names[i]}" "${types[i]}" "$free_gb" "$warn" >&2
        else
          printf "  %d) %-16s (%-8s)                  %sG frei%s\n" $((i+1)) "${names[i]}" "${types[i]}" "$free_gb" "$warn" >&2
        fi
      done
      local def_idx=1 choice tries=0
      for i in "${!names[@]}"; do [ "${names[i]}" = "$recommended" ] && def_idx=$((i+1)); done
      while (( tries < 3 )); do
        tries=$((tries+1))
        read -r -p "Auswahl [1-${#names[@]}] (Enter = $def_idx, Standard '$recommended'): " choice < /dev/tty || choice=""
        if [ -z "$choice" ]; then
          echo "$recommended"; return
        fi
        # Zahl?
        if [[ "$choice" =~ ^[0-9]+$ ]] && (( choice >= 1 && choice <= ${#names[@]} )); then
          echo "${names[choice-1]}"; return
        fi
        # Name direkt?
        for i in "${!names[@]}"; do
          if [ "${names[i]}" = "$choice" ]; then echo "$choice"; return; fi
        done
        msg_warn "'$choice' ist keine gültige Auswahl – bitte Nummer oder Name eingeben."
      done
      msg_warn "Keine gültige Auswahl – nutze Empfehlung '$recommended'."
    elif (( ${#names[@]} == 1 )); then
      # Nur ein Storage: kurz anzeigen, ohne Prompt
      free_gb=$(( frees[0] / 1048576 ))
      msg_info "Storage: ${names[0]} (${types[0]}, ${free_gb}G frei)" >&2
    fi
  fi
  echo "$recommended"
}

pick_template() {
  local arch ref
  arch="$(dpkg --print-architecture 2>/dev/null || echo amd64)"
  ref="$(pveam list local 2>/dev/null \
        | grep -oE "vztmpl/debian-1[23]-standard[^ ]*_${arch}\.tar\.zst" \
        | sort -rV | head -1 || true)"
  if [ -z "$ref" ]; then
    msg_info "Kein passendes Debian-Template vorhanden – lade herunter"
    pveam download local "debian-13-standard_${arch}.tar.zst" >/dev/null 2>&1 || true
    ref="$(pveam list local 2>/dev/null \
          | grep -oE "vztmpl/debian-1[23]-standard[^ ]*_${arch}\.tar\.zst" \
          | sort -rV | head -1 || true)"
  fi
  [ -n "$ref" ] || die "Kein Debian-Template gefunden (pveam download local …)"
  echo "local:$ref"
}

verify_ct_started() {
  local id=$1 status
  status="$(pct status "$id" 2>/dev/null | awk '{print $2}')"
  [ "$status" = "running" ] || die "Container $id läuft nicht (Status: ${status:-unbekannt})"
  msg_ok "Container $id läuft"
}

wait_ct_network() {
  local id=$1
  for _ in $(seq 1 30); do
    if pct exec "$id" -- getent hosts deb.debian.org >/dev/null 2>&1; then
      msg_ok "Netz im Container erreichbar"
      return 0
    fi
    sleep 2
  done
  die "Container $id bekommt keinen Netzwerkzugang (DNS/DHCP prüfen)"
}

do_status() {
  local id ip
  id="$(find_ct_by_hostname)"
  if [ -z "$id" ]; then msg_warn "Kein Container '$CT_HOSTNAME' vorhanden"; exit 0; fi
  echo "Container: $id"
  pct status "$id" || true
  ip="$(pct exec "$id" -- hostname -I 2>/dev/null | awk '{print $1}')"
  echo "IP: ${ip:-unbekannt}"
  echo "Web-UI: http://${ip:-<ip>}:$WEB_PORT"
  pct exec "$id" -- systemctl is-active mediathekloader 2>/dev/null || true
}

do_uninstall() {
  local id
  id="$(find_ct_by_hostname)"
  [ -n "$id" ] || die "Kein Container '$CT_HOSTNAME' vorhanden"
  if [ "$ASSUME_YES" -ne 1 ]; then
    read -r -p "Container $id ($APP_NAME) wirklich löschen? [j/N] " reply
    case "$reply" in j|ja|J|Ja|YES|yes|y) ;; *) echo "Abbruch."; exit 0 ;; esac
  fi
  pct stop "$id" >/dev/null 2>&1 || true
  pct destroy "$id" || die "Container $id konnte nicht gelöscht werden"
  msg_ok "Container $id gelöscht"
}

do_install() {
  local existing ctid storage template
  existing="$(find_ct_by_hostname)"
  if [ -n "$existing" ]; then
    msg_info "Container '$CT_HOSTNAME' existiert bereits ($existing) – Update-Modus"
    MODE="update"
    CT_ID="$existing"
  fi

  ctid="${CT_ID:-$(next_free_ctid)}"
  CT_ID="$ctid"
  storage="$(pick_storage)"
  [ -n "$storage" ] || die "Storage-Erkennung lieferte leeren Namen – bitte --storage <name> setzen"
  template="${CT_TEMPLATE:-$(pick_template)}"

  if [ "$MODE" = "update" ]; then
    msg_info "Aktualisiere Container $ctid"
  else
    msg_info "Erstelle Container $ctid (Storage: $storage)"
    pct create "$ctid" "$template" \
      --hostname "$CT_HOSTNAME" \
      --cores "$CT_CORES" \
      --memory "$CT_MEMORY" \
      --swap "$CT_SWAP" \
      --rootfs "${storage}:${CT_ROOTFS}" \
      --net0 "name=eth0,bridge=${CT_BRIDGE},ip=${CT_IP:-dhcp},firewall=0" \
      --features "nesting=1,keyctl=1" \
      --unprivileged "$UNPRIVILEGED" \
      --onboot 1 \
      --start 1 \
      --description "${APP_NAME} – Downloader für die öffentliche Mediathek (Web-UI auf Port ${WEB_PORT})" \
      --tags "mediathekloader" || die "pct create fehlgeschlagen"
    msg_ok "Container $ctid erstellt"
  fi

  verify_ct_started "$ctid"
  wait_ct_network "$ctid"

  msg_info "Lade Skripte"
  STAGE_DIR="$(mktemp -d)"
  stage="$STAGE_DIR"
  trap 'rm -rf "${STAGE_DIR:-}"' EXIT

  local ok=0
  for base in "https://raw.githubusercontent.com/HatchetMan111/MediathekLoader/main" \
              "https://cdn.jsdelivr.net/gh/HatchetMan111/MediathekLoader@main"; do
    if wget -qLO "$stage/inner.sh" "$base/install/mediathekloader-inner.sh" 2>/dev/null; then
      ok=1; break
    fi
  done
  [ "$ok" -eq 1 ] || die "Konnte mediathekloader-inner.sh nicht von GitHub laden"
  grep -q "MEDIATHEKLOADER-INNER-VERSION" "$stage/inner.sh" \
    || die "Inner-Skript ohne Versions-Marker – CDN-Lag? Bitte erneut versuchen."

  local tarball="$stage/src.tar.gz"
  ok=0
  for base in "https://codeload.github.com/HatchetMan111/MediathekLoader/tar.gz/refs/heads/main" \
              "https://github.com/HatchetMan111/MediathekLoader/archive/refs/heads/main.tar.gz"; do
    if wget -qO "$tarball" "$base" 2>/dev/null; then ok=1; break; fi
  done
  [ "$ok" -eq 1 ] || die "Konnte Quellcode nicht von GitHub laden"

  msg_info "Übertrage Dateien in Container $ctid"
  local work
  work="$(mktemp -d)"
  tar -xzf "$tarball" -C "$work" --strip-components=1 || die "Entpacken fehlgeschlagen"
  rm -rf "$work/.git"
  [ -d "$work/src" ] || die "Entpackter Tarball ohne src/ – falsches Repo/Branch?"

  # Alles als EINEN Tarball in den Container schieben und dort entpacken.
  # (Einzel-`pct push` von Verzeichnissen legt diese teils als Dateien ab,
  # was `cp` im Inner-Skript zerschiesst.)
  local app_tar="$stage/app.tar.gz"
  tar -czf "$app_tar" -C "$work" src web systemd scripts requirements.txt || die "App-Tarball fehlgeschlagen"
  pct push "$ctid" "$app_tar" /root/mediathekloader-app.tar.gz --perms 0644 >/dev/null
  pct exec "$ctid" -- mkdir -p /root/mediathekloader-src >/dev/null
  pct exec "$ctid" -- tar -xzf /root/mediathekloader-app.tar.gz -C /root/mediathekloader-src >/dev/null
  pct push "$ctid" "$stage/inner.sh" /root/mediathekloader-inner.sh --perms 0700 >/dev/null

  msg_info "Führe Installation im Container aus"
  LOG_FILE="${LOG_FILE:-/tmp/mediathekloader-install.log}"
  if ! pct exec "$ctid" -- env \
      APP_PORT="$WEB_PORT" \
      TZ="$TZ_NAME" \
      bash -c "set -o pipefail; bash /root/mediathekloader-inner.sh 2>&1 | tee /var/log/mediathekloader-setup.log"
  then
    msg_error "Inneres Skript fehlgeschlagen – Details siehe oben"
    [ "$DEBUG" -eq 1 ] || msg_error "Erneut mit --debug starten für bash -x"
    exit 1
  fi

  verify_installation "$ctid"

  local ip
  ip="$(pct exec "$ctid" -- hostname -I 2>/dev/null | awk '{print $1}')"
  local url="http://${ip:-<container-ip>}:$WEB_PORT"
  echo
  local bar="──────────────────────────────────────────────────────────────"
  echo "${C_OK}${C_BOLD}╭${bar:0:62}╮${C_RESET}"
  echo "${C_OK}${C_BOLD}│ ✅  INSTALLATION ERFOLGREICH                            │${C_RESET}"
  echo "${C_OK}├${bar:0:62}┤${C_RESET}"
  printf "${C_OK}│${C_RESET}  ${C_BOLD}Web-UI:${C_RESET}    %-44s ${C_OK}│${C_RESET}\n" "$url"
  printf "${C_OK}│${C_RESET}  ${C_BOLD}API:${C_RESET}       %-44s ${C_OK}│${C_RESET}\n" "${url}/api/health"
  printf "${C_OK}│${C_RESET}  ${C_BOLD}Container:${C_RESET} %-44s ${C_OK}│${C_RESET}\n" "$ctid ($CT_HOSTNAME)"
  printf "${C_OK}│${C_RESET}  ${C_BOLD}Projekt:${C_RESET}   %-44s ${C_OK}│${C_RESET}\n" "github.com/HatchetMan111/MediaThekLoader"
  echo "${C_OK}├${bar:0:62}┤${C_RESET}"
  printf "${C_OK}│${C_RESET}  ${C_BOLD}Logs:${C_RESET}      %-44s ${C_OK}│${C_RESET}\n" "pct exec $ctid -- journalctl -u mediathekloader -n 30"
  echo "${C_OK}${C_BOLD}╰${bar:0:62}╯${C_RESET}"
  echo
  echo "  ${C_BOLD}Tabs in der UI:${C_RESET}"
  echo "    • Downloads    – Suche + URL-Queue"
  echo "    • Top Aktuell  – kuratierte Filme (mediathekkino.de)"
  echo "    • Vorschauliste– deine fertigen Downloads mit Postern"
  echo "    • Dateien      – Download-Box (laden/löschen)"
  echo "    • Abos         – Serien automatisch abonnieren"
  echo
  msg_warn "Die Web-UI hat KEINE Authentifizierung und bindet an 0.0.0.0."
  msg_warn "Nicht aus dem Internet erreichbar machen."
  echo
}

verify_installation() {
  local id=$1
  msg_info "Verifiziere Installation"

  if ! pct exec "$id" -- systemctl is-active --quiet mediathekloader; then
    msg_error "Service mediathekloader läuft nicht"
    pct exec "$id" -- journalctl -u mediathekloader -n 30 --no-pager >&2 || true
    die "Verifikation fehlgeschlagen"
  fi
  msg_ok "Service mediathekloader ist aktiv"

  local code="" _
  for _ in $(seq 1 20); do
    code="$(pct exec "$id" -- curl -s -o /dev/null -w '%{http_code}' -m 4 "http://127.0.0.1:$WEB_PORT/api/health" 2>/dev/null || true)"
    [ "$code" = "200" ] && break
    sleep 1
  done

  if [ "$code" = "200" ]; then
    msg_ok "Web-UI antwortet (HTTP 200 auf Port $WEB_PORT)"
  else
    msg_error "Web-UI antwortet nicht (HTTP ${code:-keine Antwort})"
    pct exec "$id" -- journalctl -u mediathekloader -n 30 --no-pager >&2 || true
    die "Verifikation fehlgeschlagen"
  fi

  if pct exec "$id" -- systemctl is-enabled --quiet mediathekloader 2>/dev/null; then
    msg_ok "Service ist für Autostart aktiviert (reboot-sicher)"
  else
    msg_warn "Service ist NICHT für Autostart aktiviert"
  fi
}

main() {
  header
  parse_args "$@"
  require_host_prereqs

  case "$MODE" in
    status)    do_status; exit 0 ;;
    uninstall) do_uninstall; exit 0 ;;
  esac

  do_install
}

main "$@"