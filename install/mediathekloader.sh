#!/usr/bin/env bash
# =============================================================================
#  MediathekLoader - Proxmox VE One-Click-Installer
#  Repo: https://github.com/HatchetMan111/MediaThekLoader
#
#  Lokaler Downloader fuer die oeffentliche Mediathek (ARD, ZDF, Arte, ...):
#  Mediathek durchsuchen oder direkte URL einfuegen, Film fuer Film / Folge
#  fuer Folge herunterladen - per yt-dlp + ffmpeg, vollstaendig lokal auf dem LXC.
#  Fertige Dateien lassen sich ueber die Web-UI erneut auf den eigenen PC laden.
#
#  Architektur im Container: Python 3 (FastAPI + uvicorn) + SQLite +
#  React/Vite-Frontend (Build beim Install, danach statisch) + ein
#  systemd-Service fuer API + Download-Worker. Kein Docker noetig.
#
#  Installation (auf dem Proxmox-Host als root):
#    bash -c "$(wget --no-cache --no-cookies -qLO - https://raw.githubusercontent.com/HatchetMan111/MediaThekLoader/master/install/mediathekloader.sh)"
#
#  Mit Optionen (direkt hinter dem schliessenden Anfuehrungszeichen):
#    ... " --id 250 --memory 2048 --cores 2 --non-interactive
#
#  Update / Status / Deinstall / Debug:
#    ... " --update | --status | --uninstall | --debug
#
#  Hinweis: Die Web-UI bindet an 0.0.0.0 und hat KEINE Authentifizierung.
#  Nicht aus dem Internet erreichbar machen - nur im LAN hinter Firewall.
# =============================================================================

set -Eeuo pipefail

# Muss AUF DEM PROXMOX-HOST laufen, nicht im Container.
if [ -f /run/systemd/container ] || [ -f /.dockerenv ] || grep -q "container=lxc" /proc/1/environ 2>/dev/null; then
    echo "FEHLER: Dieser Installer muss AUF DEM PROXMOX-HOST laufen, NICHT im Container!" >&2
    echo "  Du bist gerade in einem Container (LXC/Docker)." >&2
    echo "  Fuehre den Installer auf dem Proxmox-Host aus (siehe --help)." >&2
    exit 1
fi

# ---- Konstanten -------------------------------------------------------------
APP_NAME="MediathekLoader"
APP_SLUG="mediathekloader"
REPO_OWNER="HatchetMan111"
REPO_NAME="MediaThekLoader"
REPO_URL="https://github.com/${REPO_OWNER}/${REPO_NAME}.git"
REPO_BRANCH="master"
RAW_ROOT="https://raw.githubusercontent.com/${REPO_OWNER}/${REPO_NAME}/${REPO_BRANCH}"
RAW_URL="${RAW_ROOT}/install/mediathekloader.sh"
APP_PORT_DEFAULT="8780"
INSTALL_DIR="/opt/mediathekloader"
SERVICE_NAME="mediathekloader"
DEFAULT_CORES=2
DEFAULT_RAM=2048
DEFAULT_SWAP=512
DEFAULT_DISK=16
DEFAULT_OS="debian"
DEFAULT_OS_VERSION="13"
LOG_FILE="/tmp/mediathekloader-install.log"

# ---- Zustand ----------------------------------------------------------------
CTID="${CTID:-}"
CT_HOSTNAME="${CT_HOSTNAME:-$APP_SLUG}"
CPU="${CPU:-$DEFAULT_CORES}"
RAM="${RAM:-$DEFAULT_RAM}"
SWAP="${SWAP:-$DEFAULT_SWAP}"
DISK="${DISK:-$DEFAULT_DISK}"
UNPRIV="${UNPRIV:-1}"
BRIDGE="${BRIDGE:-vmbr0}"
STATIC_IP="${STATIC_IP:-}"
GATEWAY="${GATEWAY:-}"
CT_PASSWORD="${CT_PASSWORD:-}"
STORAGE="${STORAGE:-}"
TEMPLATE_STORAGE="${TEMPLATE_STORAGE:-}"
WEB_PORT="${APP_PORT:-$APP_PORT_DEFAULT}"
TZ_NAME="${TZ:-Europe/Berlin}"
ACTION="install"
NON_INTERACTIVE=0
ASSUME_YES=0
FORCE=0
DEBUG=0
CURRENT_STAGE="Initialisierung"
CT_IP=""
TEMPLATE_VOLID=""
STAGE_DIR=""
WORK_DIR=""

# ---- Ausgabe / Logging ------------------------------------------------------
if [ -t 1 ]; then
  C_RESET=$'\033[0m'; C_INFO=$'\033[34m'; C_OK=$'\033[32m'
  C_WARN=$'\033[33m'; C_ERR=$'\033[31m'; C_BOLD=$'\033[1m'
else
  C_RESET=""; C_INFO=""; C_OK=""; C_WARN=""; C_ERR=""; C_BOLD=""
fi

# Nur Klartext ins Log (ohne Farbcodes), damit Fehlerberichte lesbar bleiben.
_log() {
  printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG_FILE" 2>/dev/null || true
}

msg_info() { echo "${C_INFO}i${C_RESET} $*"; _log "[INFO] $*"; }
msg_ok()   { echo "${C_OK}+${C_RESET} $*"; _log "[ OK ] $*"; }
# Warnungen/Fehler IMMER auf stderr - sonst verschmutzen sie $(...)-Captures.
msg_warn() { echo "${C_WARN}!${C_RESET} $*" >&2; _log "[WARN] $*"; }
msg_error(){ echo "${C_ERR}x${C_RESET} $*" >&2; _log "[FAIL] $*"; }
die()      { msg_error "$*"; exit 1; }

header() {
  echo
  echo "${C_BOLD}${C_INFO}  ${APP_NAME} - Proxmox VE Installer${C_RESET}"
  echo "${C_INFO}  Lokaler Downloader fuer die oeffentliche Mediathek${C_RESET}"
  echo
}

cleanup() {
  rm -rf "${STAGE_DIR:-}" "${WORK_DIR:-}" 2>/dev/null || true
}
trap cleanup EXIT

on_error() {
  local ec=$1 line=$2 cmd=$3
  {
    echo
    echo "==================== FEHLER ===================="
    printf 'Exit-Code : %s\n' "$ec"
    printf 'Zeile     : %s\n' "$line"
    printf 'Befehl    : %s\n' "$cmd"
    printf 'Phase     : %s\n' "$CURRENT_STAGE"
    printf 'CTID      : %s\n' "${CTID:-<noch nicht gesetzt>}"
    echo "================================================"
  } >&2
  _log "[FAIL] Exit $ec in Zeile $line: $cmd (Phase: $CURRENT_STAGE, CTID: ${CTID:-})"
  if [ -f "$LOG_FILE" ]; then
    echo "Letzte Logzeilen (${LOG_FILE}):" >&2
    tail -n 20 "$LOG_FILE" | sed 's/^/    /' >&2 || true
  fi
  if [ -n "${CTID:-}" ] && command -v pct >/dev/null 2>&1 && pct status "$CTID" &>/dev/null; then
    echo "Container-Logs (Setup + Service):" >&2
    pct exec "$CTID" -- sh -c '
        tail -n 40 /var/log/mediathekloader-setup.log 2>/dev/null || true
        echo "--- systemctl status mediathekloader ---"
        systemctl status mediathekloader --no-pager 2>/dev/null | head -n 12 || true
        echo "--- journalctl -u mediathekloader ---"
        journalctl -u mediathekloader --no-pager 2>/dev/null | tail -n 20 || true
    ' 2>/dev/null | sed 's/^/    /' >&2 || true
    msg_info "Container ${CTID} wurde NICHT geloescht - Inspektion: pct enter ${CTID}"
    msg_info "Aufraeumen: pct stop ${CTID} && pct destroy ${CTID} --purge"
  fi
  msg_info "Vollstaendiges Log: ${LOG_FILE}"
  msg_info "Erneut mit vollem Trace:  bash -c \"\$(wget --no-cache --no-cookies -qLO - ${RAW_URL})\" -- --debug"
  exit "$ec"
}
trap 'on_error "$?" "$LINENO" "$BASH_COMMAND"' ERR

usage() {
  cat <<EOF
${APP_NAME}-Installer fuer Proxmox VE

Aufruf (auf dem Proxmox-Host als root):
  bash -c "\$(wget --no-cache --no-cookies -qLO - ${RAW_URL})" -- [Optionen]

Optionen:
  --id <id>, -ctid <id>   Container-ID (Default: naechste freie ID)
  --hostname <name>       Hostname (Default: ${APP_SLUG})
  --cores <n>             vCPU-Kerne (Default: ${DEFAULT_CORES})
  --memory <mb>           RAM in MB (Default: ${DEFAULT_RAM})
  --swap <mb>             Swap in MB (Default: ${DEFAULT_SWAP})
  --rootfs <gb>           Disk-Groesse in GB (Default: ${DEFAULT_DISK})
  --bridge <br>           Netzwerk-Bridge (Default: vmbr0)
  --ip <cidr>             Statische IP inkl. Praefixlaenge (z. B. 192.168.1.50/24)
  --port <port>           Web-Port im Container (Default: ${APP_PORT_DEFAULT})
  --storage <name>        Ziel-Storage fuer das Rootfs
  --template-storage <s>  Storage fuer das Debian-Template
  --update                Vorhandene Installation aktualisieren
  --status                Zustand der Installation anzeigen
  --uninstall             Container inkl. Downloads loeschen (fragt nach)
  --force                 Bestehenden Container ignorieren und neu anlegen
  --non-interactive       Keine Rueckfragen, Defaults/Umgebungsvariablen nutzen
  --yes, -y               Rueckfragen automatisch mit ja beantworten
  --debug                 Bash-Trace (set -x) bei Fehlern
  -h, --help              Diese Hilfe

Umgebungsvariablen: CTID CPU RAM SWAP DISK UNPRIV BRIDGE STATIC_IP GATEWAY
                    STORAGE TEMPLATE_STORAGE CT_PASSWORD APP_PORT TZ
EOF
}

# ---- Argumente --------------------------------------------------------------
# `bash -c "$(wget ...)" --id 150` setzt $0 auf "--id" (und $1 auf "150").
# `bash -c "$(wget ...)" -- --update` setzt $0 auf "--" und $1 auf "--update".
# Copy-Paste kann Anfuehrungszeichen hinterlassen - die werden uebergangen.
parse_args() {
  local -a args=()
  if [[ "$0" == -* && "$0" != "--" ]]; then
    args+=("$0")
  fi
  args+=("$@")

  local i=0 arg val
  while (( i < ${#args[@]} )); do
    arg="${args[$i]}"
    case "$arg" in
      ""|"--"|'"'|"'"|'\"') i=$((i+1)); continue ;;
      --id|-ctid|--hostname|--cores|--memory|--swap|--rootfs|--bridge|--ip|\
      --port|--storage|--template-storage)
        if (( i + 1 >= ${#args[@]} )); then
          die "Option ${arg} braucht einen Wert (--help fuer Hilfe)."
        fi
        val="${args[$((i+1))]}"
        case "$arg" in
          --id|-ctid)        CTID="$val" ;;
          --hostname)        CT_HOSTNAME="$val" ;;
          --cores)           CPU="$val" ;;
          --memory)          RAM="$val" ;;
          --swap)            SWAP="$val" ;;
          --rootfs)          DISK="$val" ;;
          --bridge)          BRIDGE="$val" ;;
          --ip)              STATIC_IP="$val" ;;
          --port)            WEB_PORT="$val" ;;
          --storage)         STORAGE="$val" ;;
          --template-storage) TEMPLATE_STORAGE="$val" ;;
        esac
        i=$((i+2)) ;;
      --update)          ACTION="update"; i=$((i+1)) ;;
      --uninstall)       ACTION="uninstall"; i=$((i+1)) ;;
      --status)          ACTION="status"; i=$((i+1)) ;;
      --yes|-y)          ASSUME_YES=1; i=$((i+1)) ;;
      --non-interactive) NON_INTERACTIVE=1; i=$((i+1)) ;;
      --force)           FORCE=1; i=$((i+1)) ;;
      --debug|-x)        DEBUG=1; set -x; i=$((i+1)) ;;
      --help|-h)         usage; exit 0 ;;
      *)                 msg_error "Unbekannte Option: ${arg}"; usage; exit 1 ;;
    esac
  done
}

# ---- Interaktion ------------------------------------------------------------
# Eingaben kommen vom Terminal (/dev/tty), nicht vom Skript-Strom - so
# funktioniert es auch bei `bash -c "$(wget ...)"`.
_tty_read() {
  local prompt=$1 __var=$2 secret=${3:-0}
  local line=""
  if [ -r /dev/tty ]; then
    if [ "$secret" -eq 1 ]; then
      printf '%s' "$prompt" >&2
      IFS= read -rs line < /dev/tty || line=""
      printf '\n' >&2
    else
      printf '%s' "$prompt" >&2
      IFS= read -r line < /dev/tty || line=""
    fi
  else
    printf '%s' "$prompt" >&2
    IFS= read -r line || line=""
  fi
  printf -v "$__var" '%s' "$line"
}

ask() { # <prompt> <default> <zielvariable>
  local prompt=$1 default=$2 __var=$3 answer=""
  if (( NON_INTERACTIVE )) || [ ! -r /dev/tty ]; then
    printf -v "$__var" '%s' "$default"
    return 0
  fi
  if [ -n "$default" ]; then
    _tty_read "${prompt} [${default}]: " answer
  else
    _tty_read "${prompt}: " answer
  fi
  printf -v "$__var" '%s' "${answer:-$default}"
}

ask_yes_no() { # <prompt> <default: y|n>
  local prompt=$1 default=${2:-n} answer=""
  if (( NON_INTERACTIVE )) || [ ! -r /dev/tty ]; then
    [[ "$default" == "y" ]]
    return
  fi
  _tty_read "${prompt} [j/N]: " answer
  answer=${answer:-$default}
  [[ "$answer" =~ ^[jJyY]$ ]]
}

gen_password() {
  openssl rand -hex 12 2>/dev/null || printf '%s%s' "$(date +%s%N)" "$RANDOM" | sha256sum | cut -c1-24
}

# ---- Validierung ------------------------------------------------------------
is_uint() { [[ "${1:-}" =~ ^[0-9]+$ ]]; }

validate_number() { # <name> <wert> <min> <max>
  local name=$1 val=$2 min=$3 max=$4
  is_uint "$val" || die "${name} muss eine ganze Zahl sein (erhalten: '${val}')."
  val=$((10#$val))   # fuehrende Nullen (z. B. 08) als Dezimalzahl behandeln
  if (( val < min || val > max )); then
    die "${name} muss zwischen ${min} und ${max} liegen (erhalten: ${val})."
  fi
}

validate_inputs() {
  if [ -n "$CTID" ]; then
    is_uint "$CTID" || die "Container-ID muss numerisch sein."
    CTID=$((10#$CTID))
    if (( CTID < 100 || CTID > 999999999 )); then
      die "Container-ID muss zwischen 100 und 999999999 liegen."
    fi
  fi
  [[ "$CT_HOSTNAME" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ ]] \
    || die "Ungueltiger Hostname '${CT_HOSTNAME}' (nur a-z, 0-9, Bindestriche)."
  validate_number "CPU-Kerne" "$CPU" 1 64
  validate_number "RAM (MB)" "$RAM" 256 1048576
  validate_number "Swap (MB)" "$SWAP" 0 65536
  validate_number "Disk (GB)" "$DISK" 2 2048
  validate_number "Port" "$WEB_PORT" 1 65535
  CPU=$((10#$CPU)); RAM=$((10#$RAM)); SWAP=$((10#$SWAP))
  DISK=$((10#$DISK)); WEB_PORT=$((10#$WEB_PORT))
  case "$UNPRIV" in 0|1) ;; *) die "UNPRIV muss 0 oder 1 sein." ;; esac
  if [ -n "$STATIC_IP" ]; then
    [[ "$STATIC_IP" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}/[0-9]{1,2}$ ]] \
      || die "Statische IP bitte als CIDR angeben (z. B. 192.168.1.50/24)."
    if [ -n "$GATEWAY" ] && ! [[ "$GATEWAY" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
      die "Gateway bitte als IPv4-Adresse angeben (z. B. 192.168.1.1)."
    fi
  fi
}

require_host_prereqs() {
  if [ "${EUID:-$(id -u)}" -ne 0 ]; then
    die "Bitte als root auf dem Proxmox-Host ausfuehren."
  fi
  local missing=() tool
  for tool in pct pveam pvesm pvesh; do
    command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
  done
  if (( ${#missing[@]} > 0 )); then
    msg_error "Fehlende Proxmox-Werkzeuge: ${missing[*]}"
    die "Dieser Installer muss AUF DEM PROXMOX-HOST laufen (nicht im Container)."
  fi
  command -v qm >/dev/null 2>&1 || msg_warn "qm nicht gefunden - VM-ID-Kollisionen werden nicht geprueft."
}

# ---- Proxmox-Helfer ---------------------------------------------------------
id_in_use() {
  local id=$1
  pct status "$id" &>/dev/null && return 0
  if command -v qm >/dev/null 2>&1; then
    qm status "$id" &>/dev/null && return 0
  fi
  return 1
}

next_free_id() {
  local id
  id=$(pvesh get /cluster/nextid 2>/dev/null | tr -d '"[:space:]' || true)
  [[ "$id" =~ ^[0-9]+$ ]] || id=100
  id=$((10#$id))
  while id_in_use "$id"; do
    id=$((id + 1))
  done
  printf '%s\n' "$id"
}

validate_ctid_free() {
  local id=$1
  if id_in_use "$id"; then
    die "ID ${id} ist bereits belegt (Container oder VM). Bitte andere ID waehlen."
  fi
}

find_ct_by_hostname() {
  # `pct list` enthaelt KEINEN Hostnamen - deshalb ueber `pct config` pruefen.
  # Bei mehreren Treffern (Altlasten aus Fehlversuchen) den NEUESTEN (hoechste ID).
  # Kein `grep | ...` unter pipefail ohne Absicherung.
  local id found="" count=0
  for id in $(pct list 2>/dev/null | awk 'NR>1 {print $1}' | sort -n); do
    if pct config "$id" 2>/dev/null | awk -F': ' '/^hostname:/{print $2}' | grep -qx "$CT_HOSTNAME"; then
      found="$id"
      count=$((count + 1))
    fi
  done
  if [ "$count" -gt 1 ]; then
    msg_warn "Mehrere Container mit Hostname '${CT_HOSTNAME}' gefunden - nutze den neuesten (CT ${found})."
  fi
  echo "$found"
}

# ---- Storage-Auswahl: Thin-Pools zuerst, aber nur mit Reserve ---------------
# Gibt NUR den gewaehlten Namen auf stdout zurueck; Menue/Infos auf stderr.
pick_storage() {
  if [ -n "$STORAGE" ]; then
    if ! pvesm status --content rootdir 2>/dev/null | awk 'NR>1 {print $1}' | grep -qx "$STORAGE"; then
      die "Storage '${STORAGE}' existiert nicht oder unterstuetzt kein rootdir."
    fi
    msg_warn "Storage '${STORAGE}' explizit vorgegeben - Platz/Reserve bitte selbst pruefen."
    echo "$STORAGE"
    return 0
  fi

  # pvesm status: Name Type Status Total Used Available %. Header nennt Einheit
  # (KiB oder Bytes) - danach umrechnen. Inaktive Storages ueberspringen.
  local -a rows=()
  mapfile -t rows < <(pvesm status --content rootdir 2>/dev/null | LC_ALL=C awk '
    NR==1 {
      kib = ($0 ~ /KiB/) ? 1 : 0
      next
    }
    $3 != "active" { next }
    {
      total = $4 + 0
      avail = $(NF-1) + 0
      div = kib ? 1048576 : 1073741824
      printf "%s|%s|%.1f|%.1f\n", $1, $2, total / div, avail / div
    }')
  if (( ${#rows[@]} == 0 )); then
    pvesm status 2>/dev/null | sed 's/^/    /' >&2 || true
    die "Kein aktiver Storage gefunden. Bitte explizit angeben: --storage <name>"
  fi

  local recommended="" recommended_type="" recommended_avail=""
  local row name type total_gb avail_gb reserve fits
  local -A row_fits
  for row in "${rows[@]}"; do
    IFS='|' read -r name type total_gb avail_gb <<< "$row"
    reserve=$(LC_ALL=C awk -v t="$total_gb" 'BEGIN { r=t*0.25; if (r<5) r=5; printf "%.1f", r }')
    case "$type" in
      lvmthin|thin|zfspool|btrfs)
        fits=$(LC_ALL=C awk -v a="$avail_gb" -v d="$DISK" -v r="$reserve" \
          'BEGIN { print (a - d >= r) ? 1 : 0 }')
        row_fits["$name"]="$fits"
        if [[ "$fits" == "1" ]] && { [ -z "$recommended" ] || (( $(LC_ALL=C awk -v a="$avail_gb" -v b="$recommended_avail" 'BEGIN{print (a>b)?1:0}') )); }; then
          recommended="$name"; recommended_type="$type"
          recommended_avail="$avail_gb"
        fi
        ;;
      dir|lvm)
        fits=$(LC_ALL=C awk -v a="$avail_gb" -v d="$DISK" 'BEGIN { print (a >= d) ? 1 : 0 }')
        row_fits["$name"]="$fits"
        if [[ "$fits" == "1" ]] && [ -z "$recommended" ]; then
          recommended="$name"; recommended_type="$type"
          recommended_avail="$avail_gb"
        fi
        ;;
    esac
  done

  if [ -z "$recommended" ]; then
    msg_error "Kein Storage hat genug freien Platz fuer ${DISK} GB (Thin-Pool zusaetzlich mit 25 %/min. 5 GB Reserve)."
    pvesm status --content rootdir 2>/dev/null | sed 's/^/    /' >&2 || true
    die "Bitte Platz schaffen, kleineres Disk waehlen (--rootfs) oder --storage <name> setzen."
  fi

  # Interaktives Menue nur bei Terminal; sonst Empfehlung.
  if [ -t 0 ] && [ -r /dev/tty ] && (( ! NON_INTERACTIVE )) && (( ${#rows[@]} > 1 )); then
    local -a names=()
    echo >&2
    msg_info "Verfuegbare Storages fuer den Container (Rootfs: ${DISK} GB):" >&2
    local i idx=0 choice tries=0
    for row in "${rows[@]}"; do
      IFS='|' read -r name type total_gb avail_gb <<< "$row"
      idx=$((idx + 1))
      names+=("$name")
      local warn="" mark="  "
      if [ "${row_fits[$name]:-0}" != "1" ]; then
        if [[ "$type" =~ ^(lvmthin|thin|zfspool|btrfs)$ ]]; then
          warn=" ! zu wenig Platz/Reserve"
        else
          warn=" ! zu wenig Platz"
        fi
      fi
      if [ "$name" = "$recommended" ]; then
        mark="* "
      fi
      printf '  %s%d) %-16s (%-8s) %6sG frei%s%s\n' \
        "$mark" "$idx" "$name" "$type" "$avail_gb" "$warn" \
        "$([ "$name" = "$recommended" ] && echo '  <- empfohlen')" >&2
    done
    local def_idx=1
    for i in "${!names[@]}"; do
      if [ "${names[$i]}" = "$recommended" ]; then def_idx=$((i + 1)); fi
    done
    while (( tries < 3 )); do
      tries=$((tries + 1))
      _tty_read "Auswahl [1-${#names[@]}] (Enter = ${def_idx}, Standard '${recommended}'): " choice
      if [ -z "$choice" ]; then
        echo "$recommended"; return 0
      fi
      if is_uint "$choice" && (( choice >= 1 && choice <= ${#names[@]} )); then
        name="${names[$((choice - 1))]}"
      else
        name="$choice"
      fi
      for i in "${!names[@]}"; do
        if [ "${names[$i]}" = "$name" ]; then
          if [ "${row_fits[$name]:-0}" != "1" ]; then
            msg_warn "Storage '${name}' hat nicht genug freien Platz (oder Reserve) fuer ${DISK} GB - bitte anderen waehlen."
            continue 2
          fi
          echo "$name"; return 0
        fi
      done
      msg_warn "'${choice}' ist keine gueltige Auswahl - bitte Nummer oder Name eingeben."
    done
    msg_warn "Keine gueltige Auswahl - nutze Empfehlung '${recommended}'."
  fi

  if [[ "$recommended_type" =~ ^(lvmthin|thin|zfspool|btrfs)$ ]]; then
    msg_info "Storage automatisch gewaehlt: ${recommended} (${recommended_type}, ${recommended_avail} GB frei)" >&2
  else
    msg_info "Storage automatisch gewaehlt: ${recommended} (${recommended_type}, ${recommended_avail} GB frei)" >&2
  fi
  echo "$recommended"
}

# ---- Template-Auswahl -------------------------------------------------------
pick_template_storage() {
  if [ -n "$TEMPLATE_STORAGE" ]; then
    echo "$TEMPLATE_STORAGE"; return 0
  fi
  local st
  st=$(pvesm status --content vztmpl 2>/dev/null \
    | awk 'NR>1 && $3=="active" {print $1; exit}')
  [ -n "$st" ] || st="local"
  echo "$st"
}

pick_template() {
  local arch tpl tpl_storage volid
  CURRENT_STAGE="Template-Auswahl"
  msg_info "Aktualisiere Template-Liste (pveam update)"
  pveam update >/dev/null 2>&1 || msg_warn "pveam update fehlgeschlagen - nutze vorhandene Liste"
  arch="$(dpkg --print-architecture 2>/dev/null || echo amd64)"

  local version
  tpl=""
  for version in "$DEFAULT_OS_VERSION" 12; do
    tpl=$(pveam available --section system 2>/dev/null \
      | LC_ALL=C awk -v p="^${DEFAULT_OS}-${version}-standard_" -v a="_${arch}.tar" \
          '$2 ~ p && index($2, a) {print $2}' \
      | sort -V | tail -n1)
    [ -n "$tpl" ] && break
  done
  [ -n "$tpl" ] || die "Kein Debian-Template (${arch}) verfuegbar (pveam available --section system)."

  tpl_storage="$(pick_template_storage)"
  msg_info "Template: ${tpl} (Storage: ${tpl_storage})"

  volid="$(pveam list "$tpl_storage" 2>/dev/null | LC_ALL=C awk -v b="$tpl" '
    {
      line = $0
      sub(/^.*\//, "", line)
      sub(/[[:space:]].*$/, "", line)
      if (line == b) { print $1; exit }
    }')" || true
  if [ -z "$volid" ]; then
    msg_info "Lade Template ${tpl} nach ${tpl_storage}"
    if ! pveam download "$tpl_storage" "$tpl" >/dev/null 2>&1; then
      msg_warn "pveam download meldete einen Fehler - pruefe, ob das Template bereits vorhanden ist."
    fi
    volid="$(pveam list "$tpl_storage" 2>/dev/null | LC_ALL=C awk -v b="$tpl" '
      {
        line = $0
        sub(/^.*\//, "", line)
        sub(/[[:space:]].*$/, "", line)
        if (line == b) { print $1; exit }
      }')" || true
  fi
  [ -n "$volid" ] || die "Template ${tpl} nicht in '${tpl_storage}' gefunden (pveam list ${tpl_storage})."
  # Kein doppeltes vztmpl:-Prefix: pveam list liefert bereits die Vol-ID.
  case "$volid" in
    *:vztmpl/*) ;;
    vztmpl/*) volid="${tpl_storage}:${volid}" ;;
    *) volid="${tpl_storage}:vztmpl/${volid}" ;;
  esac
  TEMPLATE_VOLID="$volid"
  msg_ok "Template bereit: ${TEMPLATE_VOLID}"
}

# ---- Container-Start / Netz -------------------------------------------------
container_running() {
  local id="${1:-$CTID}" st
  st=$(pct status "$id" 2>/dev/null) || return 1
  [[ "$st" == *running* ]]
}

wait_for_container() {
  local i
  CURRENT_STAGE="Container-Start"
  for ((i = 1; i <= 60; i++)); do
    container_running && break
    sleep 1
  done
  container_running || die "Container ${CTID} laeuft nach 60 s nicht."

  for ((i = 1; i <= 90; i++)); do
    CT_IP=$(pct exec "$CTID" -- ip -4 -o addr show dev eth0 2>/dev/null \
      | awk '{print $4}' | cut -d/ -f1 | head -n1 || true)
    if [ -z "$CT_IP" ]; then
      CT_IP=$(pct exec "$CTID" -- hostname -I 2>/dev/null | awk '{print $1}' || true)
    fi
    [ -n "$CT_IP" ] && break
    sleep 1
  done
  [ -n "$CT_IP" ] || die "Container ${CTID} hat keine IPv4-Adresse erhalten (DHCP/Netz pruefen)."
  msg_ok "Container ${CTID} laeuft (IP: ${CT_IP})"
}

wait_ct_network() {
  local i
  for i in $(seq 1 60); do
    if pct exec "$CTID" -- getent hosts deb.debian.org >/dev/null 2>&1; then
      msg_ok "Netz im Container erreichbar"
      return 0
    fi
    sleep 2
  done
  die "Container ${CTID} bekommt keinen Netzwerkzugang (DNS/DHCP pruefen)."
}

# ---- Quellen in den Container bringen --------------------------------------
push_sources() {
  CURRENT_STAGE="Quellen laden"
  STAGE_DIR="$(mktemp -d)"

  msg_info "Lade Installer-Skript"
  local ok=0 base
  for base in "$RAW_ROOT" \
              "https://cdn.jsdelivr.net/gh/${REPO_OWNER}/${REPO_NAME}@${REPO_BRANCH}"; do
    if wget --no-cache --no-cookies -qLO "$STAGE_DIR/inner.sh" "$base/install/mediathekloader-inner.sh" 2>/dev/null; then
      ok=1; break
    fi
  done
  [ "$ok" -eq 1 ] || die "Konnte mediathekloader-inner.sh nicht von GitHub laden."
  grep -q "MEDIATHEKLOADER-INNER-VERSION" "$STAGE_DIR/inner.sh" \
    || die "Inner-Skript ohne Versions-Marker - CDN-Lag? Bitte erneut versuchen."

  msg_info "Lade Quellcode (${REPO_BRANCH})"
  local tarball="$STAGE_DIR/src.tar.gz"
  ok=0
  for base in "https://codeload.github.com/${REPO_OWNER}/${REPO_NAME}/tar.gz/refs/heads/${REPO_BRANCH}" \
              "https://github.com/${REPO_OWNER}/${REPO_NAME}/archive/refs/heads/${REPO_BRANCH}.tar.gz"; do
    if wget --no-cache --no-cookies -qO "$tarball" "$base" 2>/dev/null; then ok=1; break; fi
  done
  [ "$ok" -eq 1 ] || die "Konnte Quellcode nicht von GitHub laden."

  WORK_DIR="$(mktemp -d)"
  tar -xzf "$tarball" -C "$WORK_DIR" --strip-components=1 || die "Entpacken fehlgeschlagen."
  rm -rf "$WORK_DIR/.git"
  [ -d "$WORK_DIR/src" ] || die "Entpackter Tarball ohne src/ - falsches Repo/Branch?"

  msg_info "Uebertrage Dateien in Container ${CTID}"
  local app_tar="$STAGE_DIR/app.tar.gz"
  tar -czf "$app_tar" -C "$WORK_DIR" src web systemd scripts requirements.txt \
    || die "App-Tarball fehlgeschlagen."
  pct push "$CTID" "$app_tar" /root/mediathekloader-app.tar.gz --perms 0644 >/dev/null
  pct exec "$CTID" -- mkdir -p /root/mediathekloader-src >/dev/null
  pct exec "$CTID" -- rm -rf /root/mediathekloader-src/* >/dev/null 2>&1 || true
  pct exec "$CTID" -- tar -xzf /root/mediathekloader-app.tar.gz -C /root/mediathekloader-src >/dev/null
  pct push "$CTID" "$STAGE_DIR/inner.sh" /root/mediathekloader-inner.sh --perms 0700 >/dev/null
}

run_inner() {
  CURRENT_STAGE="App-Installation"
  msg_info "Fuehre Installation im Container aus"
  if ! pct exec "$CTID" -- env \
      APP_DIR="$INSTALL_DIR" \
      APP_PORT="$WEB_PORT" \
      TZ="$TZ_NAME" \
      bash -c "set -o pipefail; bash /root/mediathekloader-inner.sh 2>&1 | tee /var/log/mediathekloader-setup.log" \
      2>&1 | tee -a "$LOG_FILE"; then
    msg_error "Inneres Skript fehlgeschlagen - Details siehe Ausgabe oben."
    [ "$DEBUG" -eq 1 ] || msg_error "Erneut mit --debug starten fuer bash -x."
    exit 1
  fi
}

# ---- Verifikation -----------------------------------------------------------
verify_installation() {
  local id=$1 i code=""
  CURRENT_STAGE="Verifikation"
  msg_info "Verifiziere Installation"

  local active=0
  for ((i = 1; i <= 30; i++)); do
    if pct exec "$id" -- systemctl is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
      active=1; break
    fi
    sleep 2
  done
  if (( active )); then
    msg_ok "Service ${SERVICE_NAME} ist aktiv"
  else
    msg_error "Service ${SERVICE_NAME} laeuft nicht"
    pct exec "$id" -- journalctl -u "$SERVICE_NAME" -n 50 --no-pager >&2 || true
    die "Verifikation fehlgeschlagen"
  fi

  for ((i = 1; i <= 60; i++)); do
    code="$(pct exec "$id" -- curl -s -o /dev/null -w '%{http_code}' -m 4 "http://127.0.0.1:${WEB_PORT}/api/health" 2>/dev/null || true)"
    [ "$code" = "200" ] && break
    sleep 2
  done
  if [ "$code" = "200" ]; then
    msg_ok "Web-UI antwortet (HTTP 200 auf Port ${WEB_PORT})"
  else
    msg_error "Web-UI antwortet nicht (HTTP ${code:-keine Antwort})"
    pct exec "$id" -- systemctl status "$SERVICE_NAME" --no-pager -l >&2 || true
    pct exec "$id" -- journalctl -u "$SERVICE_NAME" -n 100 --no-pager >&2 || true
    pct exec "$id" -- ss -ltnp >&2 || true
    die "Verifikation fehlgeschlagen"
  fi

  if pct exec "$id" -- systemctl is-enabled --quiet "$SERVICE_NAME" 2>/dev/null; then
    msg_ok "Service ist fuer Autostart aktiviert (reboot-sicher)"
  else
    msg_warn "Service ist NICHT fuer Autostart aktiviert"
  fi
}

print_summary() {
  local id=$1 mode=${2:-install} ip rootfs storage_info disk_info
  ip="$(pct exec "$id" -- hostname -I 2>/dev/null | awk '{print $1}' || true)"
  [ -n "$ip" ] && CT_IP="$ip"
  rootfs=$(pct config "$id" 2>/dev/null | LC_ALL=C awk -F': ' '/^rootfs/ {print $2; exit}' || true)
  storage_info="${STORAGE:-}"
  if [ -z "$storage_info" ] && [ -n "$rootfs" ]; then
    storage_info="${rootfs%%:*}"
  fi
  disk_info=$(printf '%s\n' "$rootfs" | sed -n 's/.*size=\([^,]*\).*/\1/p')
  [ -n "$disk_info" ] || disk_info="${DISK}G"

  echo
  if [ "$mode" = "update" ]; then
    echo "${C_OK}${C_BOLD}=== UPDATE ABGESCHLOSSEN ===${C_RESET}"
  else
    echo "${C_OK}${C_BOLD}=== INSTALLATION ERFOLGREICH ===${C_RESET}"
  fi
  echo "  Web-UI    : http://${CT_IP}:${WEB_PORT}"
  echo "  API/Health: http://${CT_IP}:${WEB_PORT}/api/health"
  echo "  Container : ${id} (${CT_HOSTNAME})"
  echo "  Ressourcen: ${CPU} vCPU, ${RAM} MB RAM, ${disk_info} Disk (${storage_info:-?})"
  echo "  Projekt   : https://github.com/${REPO_OWNER}/${REPO_NAME}"
  echo "  Logs      : pct exec ${id} -- journalctl -u ${SERVICE_NAME} -n 30"
  if [ -n "$CT_PASSWORD" ]; then
    echo "  Root-PW   : ${CT_PASSWORD} (einmalig angezeigt - danach aendern: pct exec ${id} -- passwd)"
  fi
  echo
  echo "  Tabs in der UI:"
  echo "    - Downloads    : Suche + URL-Queue"
  echo "    - Top Aktuell  : kuratierte Filme (mediathekkino.de)"
  echo "    - Vorschauliste: fertige Downloads mit Postern"
  echo "    - Dateien      : Download-Box (laden/loeschen)"
  echo "    - Abos         : Serien automatisch abonnieren"
  echo "    - Einstellungen: Zielordner, Jellyfin, Poster, Worker"
  echo
  echo "  Update    : bash -c \"\$(wget --no-cache --no-cookies -qLO - ${RAW_URL})\" -- --update"
  echo "  Status    : bash -c \"\$(wget --no-cache --no-cookies -qLO - ${RAW_URL})\" -- --status"
  echo "  Entfernen : bash -c \"\$(wget --no-cache --no-cookies -qLO - ${RAW_URL})\" -- --uninstall"
  echo
  msg_warn "Die Web-UI hat KEINE Authentifizierung und bindet an 0.0.0.0."
  msg_warn "Nicht aus dem Internet erreichbar machen - nur im LAN hinter Firewall."
  echo
}

# ---- Aktionen ---------------------------------------------------------------
do_status() {
  CURRENT_STAGE="Status"
  local id="${CTID:-}"
  [ -n "$id" ] || id="$(find_ct_by_hostname)"
  if [ -z "$id" ]; then
    msg_warn "Kein Container '${CT_HOSTNAME}' vorhanden."
    exit 0
  fi
  local state="stopped" svc="inactive" ip="" code="000"
  container_running "$id" && state="running"
  if [ "$state" = "running" ]; then
    if pct exec "$id" -- systemctl is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
      svc="active"
    fi
    ip=$(pct exec "$id" -- hostname -I 2>/dev/null | awk '{print $1}' || true)
    if [ -n "$ip" ]; then
      code=$(pct exec "$id" -- curl -s -o /dev/null -w '%{http_code}' -m 5 \
        "http://127.0.0.1:${WEB_PORT}/api/health" 2>/dev/null || true)
      [ -n "$code" ] || code="000"
    fi
  fi
  echo "  Container : ${id} (${CT_HOSTNAME})"
  echo "  Zustand   : ${state}"
  echo "  Service   : ${svc} (${SERVICE_NAME})"
  echo "  IP        : ${ip:-<keine>}"
  echo "  HTTP      : ${code} -> http://${ip:-<ip>}:${WEB_PORT}/"
  echo "  Update    : bash -c \"\$(wget --no-cache --no-cookies -qLO - ${RAW_URL})\" -- --update"
  echo "  Logs      : pct exec ${id} -- journalctl -u ${SERVICE_NAME} -n 50"
}

do_uninstall() {
  CURRENT_STAGE="Uninstall"
  local id="${CTID:-}"
  [ -n "$id" ] || id="$(find_ct_by_hostname)"
  [ -n "$id" ] || die "Kein Container '${CT_HOSTNAME}' vorhanden."
  pct status "$id" &>/dev/null || die "Container ${id} existiert nicht."
  if [ "$ASSUME_YES" -ne 1 ]; then
    if (( NON_INTERACTIVE )) || [ ! -r /dev/tty ]; then
      die "Uninstall im non-interactive Modus braucht --yes."
    fi
    if ! ask_yes_no "Container ${id} (${APP_NAME}) inklusive aller Downloads unwiderruflich loeschen?" n; then
      echo "Abbruch."; exit 0
    fi
  fi
  if container_running "$id"; then
    pct stop "$id" --timeout 60 >/dev/null 2>&1 || pct stop "$id" >/dev/null 2>&1 || true
  fi
  pct destroy "$id" --purge || die "Container ${id} konnte nicht geloescht werden."
  msg_ok "Container ${id} entfernt."
}

update_installation() {
  CURRENT_STAGE="Update"
  local id=$1
  pct status "$id" &>/dev/null || die "Container ${id} existiert nicht."
  CTID="$id"
  if ! container_running "$id"; then
    msg_info "Starte gestoppten Container ${id}"
    pct start "$id" >/dev/null
  fi
  wait_for_container
  wait_ct_network
  push_sources
  run_inner
  verify_installation "$CTID"
  print_summary "$CTID" update
  msg_ok "Update abgeschlossen."
}

interactive_setup() {
  (( NON_INTERACTIVE )) && return 0
  [ -r /dev/tty ] || { msg_warn "Kein Terminal - nutze Defaults."; return 0; }

  local input
  if [ -z "$CTID" ]; then
    CTID="$(next_free_id)"
    ask "Container-ID" "$CTID" input
    while true; do
      if is_uint "$input" && (( 10#$input >= 100 && 10#$input <= 999999999 )); then
        input=$((10#$input))
        if id_in_use "$input"; then
          msg_warn "ID ${input} ist bereits belegt."
        else
          CTID="$input"; break
        fi
      else
        msg_warn "Bitte eine Zahl zwischen 100 und 999999999 eingeben."
      fi
      ask "Container-ID" "$CTID" input
    done
  fi

  local def_cpu="$CPU" def_ram="$RAM" def_disk="$DISK"
  while true; do
    ask "CPU-Kerne" "$def_cpu" CPU
    if is_uint "$CPU" && (( 10#$CPU >= 1 && 10#$CPU <= 64 )); then CPU=$((10#$CPU)); break; fi
    msg_warn "Bitte 1-64 eingeben."
  done
  while true; do
    ask "RAM in MB" "$def_ram" RAM
    if is_uint "$RAM" && (( 10#$RAM >= 256 && 10#$RAM <= 1048576 )); then RAM=$((10#$RAM)); break; fi
    msg_warn "Bitte 256-1048576 eingeben."
  done
  while true; do
    ask "Disk in GB" "$def_disk" DISK
    if is_uint "$DISK" && (( 10#$DISK >= 2 && 10#$DISK <= 2048 )); then DISK=$((10#$DISK)); break; fi
    msg_warn "Bitte 2-2048 eingeben."
  done

  if ask_yes_no "Unprivileged Container (empfohlen)?" y; then
    UNPRIV=1
  else
    UNPRIV=0
    msg_warn "Privileged Container: mehr Rechte im Host-Kernel. Nur wenn noetig."
  fi

  ask "Statische IP (CIDR, leer = DHCP)" "$STATIC_IP" STATIC_IP
  if [ -n "$STATIC_IP" ]; then
    ask "Gateway" "$GATEWAY" GATEWAY
  fi
  if [ -z "$CT_PASSWORD" ]; then
    _tty_read "Root-Passwort im Container (leer = zufaellig generieren): " CT_PASSWORD 1
  fi
}

do_install() {
  CURRENT_STAGE="Installation"
  local existing=""
  if (( ! FORCE )); then
    existing="$(find_ct_by_hostname)"
  fi
  if [ -n "$existing" ]; then
    msg_info "Container '${CT_HOSTNAME}' existiert bereits (CT ${existing})."
    if (( ! NON_INTERACTIVE )) && [ -r /dev/tty ]; then
      if ! ask_yes_no "Update von ${APP_NAME} in CT ${existing} durchfuehren?" y; then
        echo "Abbruch."; exit 0
      fi
    fi
    update_installation "$existing"
    return 0
  fi

  validate_inputs
  interactive_setup
  validate_inputs

  if [ -z "$CTID" ]; then
    CTID="$(next_free_id)"
  fi
  validate_ctid_free "$CTID"
  [ -n "$CT_PASSWORD" ] || CT_PASSWORD="$(gen_password)"

  local storage template
  storage="$(pick_storage)"
  [ -n "$storage" ] || die "Storage-Erkennung lieferte leeren Namen - bitte --storage <name> setzen."
  STORAGE="$storage"
  pick_template
  template="$TEMPLATE_VOLID"
  [ -n "$template" ] || die "Kein Template gefunden."

  CURRENT_STAGE="Container-Erstellung"
  local net="name=eth0,bridge=${BRIDGE},ip=${STATIC_IP:-dhcp},firewall=0"
  if [ -n "$STATIC_IP" ] && [ -n "$GATEWAY" ]; then
    net="name=eth0,bridge=${BRIDGE},ip=${STATIC_IP},gw=${GATEWAY},firewall=0"
  fi
  msg_info "Erstelle Container ${CTID}: ${CPU} vCPU, ${RAM} MB RAM, ${DISK} GB Disk, ${STORAGE}"
  pct create "$CTID" "$template" \
    --hostname "$CT_HOSTNAME" \
    --cores "$CPU" \
    --memory "$RAM" \
    --swap "$SWAP" \
    --rootfs "${STORAGE}:${DISK}" \
    --net0 "$net" \
    --features "nesting=1,keyctl=1" \
    --unprivileged "$UNPRIV" \
    --onboot 1 \
    --start 1 \
    --description "${APP_SLUG} - Downloader fuer die oeffentliche Mediathek (${REPO_URL})" \
    --tags "${APP_SLUG}" || die "pct create fehlgeschlagen"
  # PVE 9 setzt onboot aus --onboot nicht immer zuverlaessig -> explizit setzen.
  pct set "$CTID" --onboot 1 >/dev/null
  msg_ok "Container ${CTID} erstellt"

  wait_for_container
  wait_ct_network

  # Root-Passwort ueber stdin setzen (nicht ueber Prozessargumente).
  printf 'root:%s\n' "$CT_PASSWORD" | pct exec "$CTID" -- chpasswd >/dev/null 2>&1 \
    || msg_warn "Root-Passwort konnte nicht gesetzt werden (pct enter funktioniert trotzdem)."

  push_sources
  run_inner
  verify_installation "$CTID"
  print_summary "$CTID" install
}

main() {
  : > "$LOG_FILE" 2>/dev/null || LOG_FILE="/tmp/mediathekloader-install-$$.log"
  _log "Start: $ACTION (Branch ${REPO_BRANCH})"
  parse_args "$@"
  header
  require_host_prereqs

  case "$ACTION" in
    status)    do_status; exit 0 ;;
    uninstall) do_uninstall; exit 0 ;;
    update)
      local id="${CTID:-}"
      [ -n "$id" ] || id="$(find_ct_by_hostname)"
      [ -n "$id" ] || die "Kein Container '${CT_HOSTNAME}' gefunden. Mit --id <id> angeben."
      update_installation "$id"
      exit 0 ;;
  esac

  do_install
}

main "$@"
