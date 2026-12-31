#!/usr/bin/env bash
# =============================================================================
#  Mock-PVE-Harness für install/mediathekloader.sh
#  Testet den Installer ohne Proxmox-Host: Argumente, Storage-/Reserve-Wahl,
#  Template-Arch-Filter, ID-Kollision (CT/VM), Update-Idempotenz, Status,
#  Uninstall-Schutz, Summary-URLs und die One-Liner-Aufrufformen.
#  Aufruf: bash test/harness_installer.sh
# =============================================================================
set -Eeuo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SCRIPT="${1:-$ROOT/install/mediathekloader.sh}"
INNER="$ROOT/install/mediathekloader-inner.sh"
[[ -f "$SCRIPT" ]] || { echo "Installer nicht gefunden: $SCRIPT" >&2; exit 1; }

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
BIN="$TMP/bin"; STATE="$TMP/state"; mkdir -p "$BIN" "$STATE"
export MOCK_STATE="$STATE"

# ── Mocks ───────────────────────────────────────────────────────────────────
cat > "$BIN/pct" <<'MOCK'
#!/usr/bin/env bash
STATE="${MOCK_STATE:?}"
cmd="${1:-}"; shift || true
ctid="${1:-}"
case "$cmd" in
  list)
    echo "VMID       Status     Lock         Name"
    for d in "$STATE"/ct-*; do
      [[ -d "$d" ]] || continue
      id="${d##*/ct-}"
      st="stopped"; [[ -f "$d/running" ]] && st="running"
      echo "$id        $st"
    done ;;
  status)
    [[ -d "$STATE/ct-$ctid" ]] || { echo "Configuration file does not exist" >&2; exit 1; }
    if [[ -f "$STATE/ct-$ctid/running" ]]; then echo "status: running"; else echo "status: stopped"; fi
    exit 0 ;;
  config)
    d="$STATE/ct-$ctid"
    [[ -d "$d" ]] || { echo "Configuration file does not exist" >&2; exit 1; }
    echo "hostname: $(cat "$d/hostname" 2>/dev/null || echo app)"
    echo "onboot: $(cat "$d/onboot" 2>/dev/null || echo 1)"
    echo "unprivileged: $(cat "$d/unprivileged" 2>/dev/null || echo 1)"
    echo "rootfs: $(cat "$d/rootfs" 2>/dev/null || echo local:vm-${ctid}-disk-0,size=16G)"
    echo "net0: name=eth0,bridge=vmbr0,ip=dhcp"
    exit 0 ;;
  create)
    id="${1:-}"; shift || true
    d="$STATE/ct-$id"; mkdir -p "$d"
    printf '%s\n' "$*" > "$STATE/ct-$id-create.log"
    host="app"
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --hostname) host="${2:-app}"; shift 2 ;;
        --rootfs) printf '%s\n' "${2:-}" > "$d/rootfs"; shift 2 ;;
        --unprivileged) printf '%s\n' "${2:-}" > "$d/unprivileged"; shift 2 ;;
        --onboot) printf '%s\n' "${2:-}" > "$d/onboot"; shift 2 ;;
        --description) printf '%s\n' "${2:-}" > "$d/description"; shift 2 ;;
        *) shift ;;
      esac
    done
    printf '%s\n' "$host" > "$d/hostname"
    touch "$d/running"
    exit 0 ;;
  set)
    printf '%s\n' "$*" >> "$STATE/set.log"
    if [[ "$*" == *"--onboot 1"* ]]; then
      echo 1 > "$STATE/ct-$ctid/onboot"
    fi
    exit 0 ;;
  start) touch "$STATE/ct-$ctid/running"; exit 0 ;;
  stop) rm -f "$STATE/ct-$ctid/running"; exit 0 ;;
  destroy)
    printf '%s\n' "$*" >> "$STATE/destroy.log"
    rm -rf "$STATE/ct-$ctid"; exit 0 ;;
  push)
    printf '%s\n' "$*" >> "$STATE/push.log"; exit 0 ;;
  exec)
    id="${1:-}"; shift || true
    [[ "${1:-}" == "--" ]] && shift
    cmdline="$*"
    case "$cmdline" in
      *mediathekloader-inner.sh*)
        echo "MOCK inner ausgeführt (CT $id)"
        exit 0 ;;
      *chpasswd*)
        cat >/dev/null 2>&1 || true
        exit 0 ;;
      *"ip -4 -o addr"*)
        echo "2: eth0    inet 10.120.1.99/24 scope global eth0"
        exit 0 ;;
      *"hostname -I"*)
        echo "10.120.1.99"
        exit 0 ;;
      *"getent hosts"*) exit 0 ;;
      *"systemctl is-active --quiet"*) exit 0 ;;
      *"systemctl is-enabled --quiet"*) exit 0 ;;
      *"systemctl is-active"*) echo "active"; exit 0 ;;
      *"curl -s -o /dev/null -w"*) echo "200"; exit 0 ;;
      *"journalctl"*|*"systemctl status"*|*"ss -ltnp"*) exit 0 ;;
      *"rm -rf"*|*"mkdir"*|*"tar -xzf"*) exit 0 ;;
      *) [[ -t 0 ]] || cat >/dev/null 2>&1 || true; exit 0 ;;
    esac ;;
  *) exit 0 ;;
esac
MOCK

cat > "$BIN/pvesm" <<'MOCK'
#!/usr/bin/env bash
content=""
for a in "$@"; do
  [[ "$prev" == "--content" ]] && content="$a"
  prev="$a"
done
if [[ "$content" == "vztmpl" ]]; then
  echo "Name             Type     Status     Total (KiB)      Used (KiB) Available (KiB)        %"
  echo "local             dir     active        71126168        43867428        23599988   61.68%"
  exit 0
fi
case "${MOCK_PVESM:-host}" in
  thin)
    echo "Name             Type     Status     Total (KiB)      Used (KiB) Available (KiB)        %"
    echo "local             dir     active        71126168        43867428        23599988   61.68%"
    echo "local-lvm     lvmthin     active       165195776        20000000       145195776   12.00%" ;;
  full)
    echo "Name             Type     Status     Total (KiB)      Used (KiB) Available (KiB)        %"
    echo "local             dir     active        71126168        70000000         1126168   98.42%"
    echo "local-lvm     lvmthin     active       165195776       164000000         1195776   99.28%" ;;
  bytes)
    # Kein KiB im Header -> Werte in Bytes (ältere PVE-Versionen)
    echo "Name             Type     Status            Total             Used        Available        %"
    echo "inactive          dir     inactive   100000000000      1000000000    99000000000     1.00%"
    echo "local-lvm     lvmthin     active     165195776000    164000000000     1195776000    99.28%"
    echo "local             dir     active      71126168000     43867428000    27258740000    61.68%" ;;
  *)
    echo "Name             Type     Status     Total (KiB)      Used (KiB) Available (KiB)        %"
    echo "local             dir     active        71126168        43867428        23599988   61.68%"
    echo "local-lvm     lvmthin     active       165195776       152508740        12687035   92.32%" ;;
esac
MOCK

cat > "$BIN/pveam" <<'MOCK'
#!/usr/bin/env bash
case "${1:-}" in
  update) exit 0 ;;
  available)
    printf 'system          debian-12-standard_12.12-1_amd64.tar.zst\n'
    printf 'system          debian-13-standard_13.6-1_amd64.tar.zst\n'
    printf 'system          debian-13-standard_13.6-1_arm64.tar.zst\n' ;;
  list)
    echo "NAME                                                         SIZE"
    echo 'local:vztmpl/debian-13-standard_13.6-1_amd64.tar.zst    118.00MB' ;;
  download) exit 0 ;;
  *) exit 0 ;;
esac
MOCK

cat > "$BIN/pvesh" <<'MOCK'
#!/usr/bin/env bash
if [[ "${1:-} ${2:-}" == "get /cluster/nextid" ]]; then
  if [[ -n "${MOCK_NEXTID:-}" ]]; then echo "\"${MOCK_NEXTID}\""; else echo '"125"'; fi
fi
exit 0
MOCK

cat > "$BIN/qm" <<'MOCK'
#!/usr/bin/env bash
STATE="${MOCK_STATE:?}"
cmd="${1:-}"; id="${2:-}"
case "$cmd" in
  status|config)
    [[ -n "${MOCK_VM_ID:-}" && "$id" == "${MOCK_VM_ID:-}" ]] && exit 0
    exit 1 ;;
  *) exit 1 ;;
esac
MOCK

cat > "$BIN/wget" <<'MOCK'
#!/usr/bin/env bash
# Letztes Argument ist die URL, das davor ist der Ausgabepfad.
args=("$@")
url="${args[${#args[@]}-1]}"
out="${args[${#args[@]}-2]}"
[[ "$out" == -* ]] && out=""
if [[ "$url" == *"mediathekloader-inner.sh"* ]]; then
  printf '#!/usr/bin/env bash\n# MEDIATHEKLOADER-INNER-VERSION mock\necho mock-inner\n' > "$out"
  exit 0
fi
if [[ "$url" == *".tar.gz"* ]]; then
  src="$MOCK_STATE/mock-src"
  top="$src/MediaThekLoader-master"
  if [[ ! -d "$top" ]]; then
    mkdir -p "$top"/{src/mediathekloader,web,systemd,scripts}
    echo '__version__ = "mock"' > "$top/src/mediathekloader/__init__.py"
    echo '{}' > "$top/web/package.json"
    echo '[Unit]' > "$top/systemd/mediathekloader.service"
    echo 'print("mock")' > "$top/scripts/import_kino_de.py"
    echo '' > "$top/requirements.txt"
  fi
  tar -czf "$out" -C "$src" "MediaThekLoader-master"
  exit 0
fi
exit 1
MOCK

cat > "$BIN/dpkg" <<'MOCK'
#!/usr/bin/env bash
[[ "${1:-}" == "--print-architecture" ]] && echo amd64
exit 0
MOCK

cat > "$BIN/curl" <<'MOCK'
#!/usr/bin/env bash
printf '200'
exit 0
MOCK

chmod +x "$BIN"/*
export PATH="$BIN:$PATH"

# Root-/Container-Check im Test überspringen (Harness läuft nicht als root).
sed -e '/^if \[ -f \/run\/systemd\/container \]/,/^fi$/c\if false; then :; fi' \
    -e 's/^require_host_prereqs() {$/require_host_prereqs() { return 0/' \
    "$SCRIPT" > "$TMP/install-under-test.sh"
UNDER_TEST="$TMP/install-under-test.sh"
CODE=$(cat "$UNDER_TEST")

FAILED=0
LAST_OUT=""
run_case() { # <name> <erwarteter_exit> <befehl...>
  local name="$1" expected="$2"; shift 2
  local out rc
  set +e
  out=$("$@" 2>&1); rc=$?
  set -e
  if [[ "$rc" -ne "$expected" ]]; then
    echo "FAIL: $name (exit $rc, erwartet $expected)"
    printf '%s\n' "$out" | tail -n 30
    FAILED=1
  else
    echo "PASS: $name (exit $rc)"
  fi
  LAST_OUT="$out"
}
expect_contains() { # <name> <haystack> <needle>
  if [[ "$2" == *"$3"* ]]; then echo "PASS: $1"; else echo "FAIL: $1 – fehlt: $3"; FAILED=1; fi
}
expect_not_contains() { # <name> <haystack> <needle>
  if [[ "$2" != *"$3"* ]]; then echo "PASS: $1"; else echo "FAIL: $1 – unerwartet: $3"; FAILED=1; fi
}
reset_state() { rm -rf "${STATE:?}"/*; unset MOCK_VM_ID MOCK_NEXTID MOCK_PVESM MOCK_ROOTFS_STORAGE; }

# 0) Basis: Syntax + Hilfe auch als One-Liner
bash -n "$SCRIPT" && echo "PASS: bash -n outer"
bash -n "$INNER" && echo "PASS: bash -n inner"
reset_state
run_case "help direkt" 0 bash "$UNDER_TEST" --help
expect_contains "help nennt --non-interactive" "$LAST_OUT" "--non-interactive"
expect_contains "help nennt --update" "$LAST_OUT" "--update"
run_case "help via bash -c (ohne \$0-Datei)" 0 bash -c "$CODE" -- --help
expect_contains "help via bash -c" "$LAST_OUT" "--update"

run_case "unbekannte Option" 1 bash "$UNDER_TEST" --gibtsnicht
expect_contains "Fehlermeldung unbekannte Option" "$LAST_OUT" "Unbekannte Option"
run_case "Option ohne Wert" 1 bash "$UNDER_TEST" --id
expect_contains "Fehlermeldung Wert fehlt" "$LAST_OUT" "braucht einen Wert"
run_case "ungültige ID" 1 bash "$UNDER_TEST" --id abc --non-interactive
expect_contains "Fehlermeldung ID numerisch" "$LAST_OUT" "numerisch"

# 1) Install: Host-Storage (Thin-Pool voll -> Fallback dir local), One-Liner-Args
reset_state
export MOCK_PVESM=host MOCK_ROOTFS_STORAGE=local
run_case "install (thin voll, Fallback local)" 0 env CT_PASSWORD=TestPasswort123 \
  bash -c "$CODE" -- --non-interactive --id 125 --port 8780
expect_contains "Fallback local" "$LAST_OUT" "local (dir, 22.5 GB frei)"
expect_contains "Summary-URL" "$LAST_OUT" "http://10.120.1.99:8780"
expect_contains "Update-Kommando mit RAW_URL" "$LAST_OUT" "raw.githubusercontent.com/HatchetMan111/MediaThekLoader/master/install/mediathekloader.sh"
expect_contains "Update-Kommando --update" "$LAST_OUT" "--update"
create_args=$(cat "$STATE/ct-125-create.log" 2>/dev/null || true)
expect_contains "pct create hostname" "$create_args" "--hostname mediathekloader"
expect_contains "pct create unprivileged 1" "$create_args" "--unprivileged 1"
expect_contains "pct create rootfs auf local" "$create_args" "--rootfs local:16"
expect_contains "pct create Debian-13-Template amd64" "$create_args" "local:vztmpl/debian-13-standard_13.6-1_amd64.tar.zst"
expect_not_contains "kein arm64-Template" "$create_args" "arm64"
expect_contains "onboot explizit gesetzt" "$(cat "$STATE/set.log" 2>/dev/null || true)" "--onboot 1"
desc=$(cat "$STATE/ct-125/description" 2>/dev/null || true)
if LC_ALL=C grep -q '[^ -~]' <<< "$desc"; then echo "FAIL: description nicht ASCII"; FAILED=1; else echo "PASS: description ASCII"; fi
expect_contains "Inner-Skript lief" "$LAST_OUT" "MOCK inner ausgeführt"
expect_contains "Root-PW in Summary" "$LAST_OUT" "TestPasswort123"

# 2) Gesunder Thin-Pool -> local-lvm
reset_state
export MOCK_PVESM=thin MOCK_ROOTFS_STORAGE=local-lvm
run_case "install (Thin-Pool frei)" 0 bash "$UNDER_TEST" --non-interactive --id 125
expect_contains "Thin-Pool gewählt" "$LAST_OUT" "local-lvm (lvmthin, 138.5 GB frei)"
expect_contains "rootfs local-lvm" "$(cat "$STATE/ct-125-create.log")" "--rootfs local-lvm:16"

# 3) Alles voll -> Abbruch vor pct create
reset_state
export MOCK_PVESM=full
run_case "install (alles voll)" 1 bash "$UNDER_TEST" --non-interactive --id 125
expect_contains "Abbruchmeldung" "$LAST_OUT" "Kein Storage hat genug freien Platz"
[[ ! -f "$STATE/ct-125-create.log" ]] && echo "PASS: kein pct create bei vollem Storage" || { echo "FAIL: pct create trotz vollem Storage"; FAILED=1; }

# 4) Bytes-Header + inaktive Storage überspringen
reset_state
export MOCK_PVESM=bytes
run_case "install (Bytes-Header, inaktive übersprungen)" 0 bash "$UNDER_TEST" --non-interactive --id 125
expect_contains "Bytes-Parsing wählt local" "$LAST_OUT" "local (dir, 25.4 GB frei)"

# 5) ID-Kollision mit VM
reset_state
export MOCK_PVESM=thin MOCK_VM_ID=125 MOCK_ROOTFS_STORAGE=local-lvm
run_case "ID-Kollision mit VM" 1 bash "$UNDER_TEST" --non-interactive --id 125
expect_contains "Kollisionsmeldung" "$LAST_OUT" "bereits belegt"
[[ ! -f "$STATE/ct-125-create.log" ]] && echo "PASS: kein pct create bei belegter VM-ID" || { echo "FAIL: pct create trotz belegter ID"; FAILED=1; }

# 6) Nächste freie ID überspringt belegte IDs
reset_state
export MOCK_PVESM=thin MOCK_ROOTFS_STORAGE=local-lvm MOCK_VM_ID=125 MOCK_NEXTID=125
run_case "nächste freie ID (125 belegt → 126)" 0 bash "$UNDER_TEST" --non-interactive
expect_contains "ID 126 verwendet" "$(cat "$STATE/ct-126-create.log" 2>/dev/null || true)" "--hostname mediathekloader"
[[ ! -f "$STATE/ct-125-create.log" ]] && echo "PASS: 125 nicht angefasst" || { echo "FAIL: 125 angelegt"; FAILED=1; }

# 7) Bestehender Container → Update; Update braucht keinen Storage (alles voll)
reset_state
mkdir -p "$STATE/ct-125"; echo 1 > "$STATE/ct-125/running"
echo mediathekloader > "$STATE/ct-125/hostname"
export MOCK_PVESM=full
run_case "Update bestehender CT (Storage voll egal)" 0 bash "$UNDER_TEST" --non-interactive
expect_contains "Update abgeschlossen" "$LAST_OUT" "Update abgeschlossen"
expect_contains "Inner lief beim Update" "$LAST_OUT" "MOCK inner ausgeführt"
[[ ! -f "$STATE/ct-125-create.log" ]] && echo "PASS: Update legt keinen neuen CT an" || { echo "FAIL: Update rief pct create"; FAILED=1; }
expect_contains "Update pusht Code" "$(cat "$STATE/push.log" 2>/dev/null || true)" "mediathekloader-app.tar.gz"

# 8) Update über One-Liner-Formen
run_case "Update via bash -c -- --update" 0 bash -c "$CODE" -- --update
expect_contains "Update via -- erkannt" "$LAST_OUT" "Update abgeschlossen"
run_case "Update via \$0=--update" 0 bash -c "$CODE" --update
expect_contains "Update via \$0 erkannt" "$LAST_OUT" "Update abgeschlossen"
run_case "Copy-Paste-Anführungszeichen toleriert" 0 bash -c "$CODE" -- --update '"'
expect_contains "Quote-Toleranz" "$LAST_OUT" "Update abgeschlossen"

# 9) Status
run_case "status" 0 bash "$UNDER_TEST" --status
expect_contains "Status Service" "$LAST_OUT" "Service"
expect_contains "Status active" "$LAST_OUT" "active"
expect_contains "Status URL" "$LAST_OUT" "http://10.120.1.99:8780/"
expect_contains "Status Update-Kommando" "$LAST_OUT" "--update"

# 10) Uninstall-Schutz + --yes
reset_state
mkdir -p "$STATE/ct-125"; echo 1 > "$STATE/ct-125/running"
echo mediathekloader > "$STATE/ct-125/hostname"
run_case "Uninstall non-interactive ohne --yes" 1 bash "$UNDER_TEST" --uninstall --non-interactive
expect_contains "Uninstall braucht --yes" "$LAST_OUT" "--yes"
[[ -d "$STATE/ct-125" ]] && echo "PASS: CT nicht gelöscht ohne --yes" || { echo "FAIL: CT gelöscht"; FAILED=1; }
run_case "Uninstall mit --yes" 0 bash "$UNDER_TEST" --uninstall --yes
expect_contains "destroy --purge aufgerufen" "$(cat "$STATE/destroy.log" 2>/dev/null || true)" "125 --purge"
[[ ! -d "$STATE/ct-125" ]] && echo "PASS: CT entfernt" || { echo "FAIL: CT noch da"; FAILED=1; }

# 11) Argument-Validierung + Ressourcen-Optionen
reset_state
export MOCK_PVESM=thin MOCK_ROOTFS_STORAGE=local-lvm
run_case "Optionen --cores/--memory/--rootfs/--port" 0 bash "$UNDER_TEST" --non-interactive --id 130 --cores 4 --memory 4096 --rootfs 8 --port 9001
create_args=$(cat "$STATE/ct-130-create.log" 2>/dev/null || true)
expect_contains "cores übernommen" "$create_args" "--cores 4"
expect_contains "memory übernommen" "$create_args" "--memory 4096"
expect_contains "rootfs übernommen" "$create_args" "--rootfs local-lvm:8"
expect_contains "Summary nutzt Port 9001" "$LAST_OUT" "http://10.120.1.99:9001"
reset_state
export MOCK_PVESM=thin MOCK_ROOTFS_STORAGE=local-lvm
run_case "ungültige CPU" 1 bash "$UNDER_TEST" --non-interactive --id 131 --cores 0
expect_contains "CPU-Fehler" "$LAST_OUT" "CPU-Kerne muss zwischen"
run_case "ungültiger Port" 1 bash "$UNDER_TEST" --non-interactive --id 131 --port 70000
expect_contains "Port-Fehler" "$LAST_OUT" "Port muss zwischen"

if (( FAILED )); then
  echo "ERGEBNIS: FEHLGESCHLAGEN"
  exit 1
fi
echo "ERGEBNIS: ALLE CASES GRÜN"
