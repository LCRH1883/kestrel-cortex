#!/bin/bash
# Admin-only. Sent over SSH. Never print environment or private command output.
set -euo pipefail
umask 077
action=${1:?Missing action}
case "$action" in status|package-status|backup|restart|stop|deploy|stage-registry|deploy-registry|stage-package|deploy-package) ;; *) exit 2 ;; esac
load_package=no
if [[ $action == package-status && ${2:-} == --load ]]; then
  test "$#" = 7
  # The installer uses bash -c for this operation. Reserve the binary stream
  # for docker load so middleware and preflight commands cannot consume it.
  exec 8<&0 </dev/null
  load_package=yes
fi
test "$(id -u)" = 0 || { echo 'NAS administrator privileges required'; exit 1; }
cd "${CORTEX_CONFIG_DIR:?Missing TrueNAS configuration directory}"
app=ix-cortex-case
if [[ -f site.json ]]; then
  base=$(jq -er .public_url site.json)
  data_dataset=$(jq -er .data_dataset site.json)
  config_dataset=$(jq -er .config_dataset site.json)
  [[ $base =~ ^https://[[:alnum:]][[:alnum:].-]*(:[0-9]+)?$ ]]
else
  # Legacy private sites have no external HTTPS endpoint. Check the web
  # container over its own loopback only, never follow a URL from an upload.
  base=''
  config_dataset=${PWD#/mnt/}
  data_dataset=$(sed -n 's|^STORAGE_ROOT=/mnt/||p' .env)
  [[ -n $data_dataset && $data_dataset != *..* ]]
fi
endpoint() {
  if [[ -n $base ]]; then
    curl -fsS --max-time 10 "$base$1"
  else
    docker exec "$app-web-1" wget -T 10 -qO- "http://127.0.0.1$1"
  fi
}
for ds in "$data_dataset" "$config_dataset"; do
  [[ $ds =~ ^[[:alnum:]][[:alnum:]_.-]*(/[[:alnum:]][[:alnum:]_.-]*)+$ ]]
done
[[ $data_dataset != "$config_dataset" ]]
test "$PWD" = "/mnt/$config_dataset"
backup=/mnt/$data_dataset/backups
# Retry only read-only middleware queries. Never repeat lifecycle operations.
query() {
  local attempt result
  for attempt in 1 2 3; do
    if result=$(midclt call "$@") && jq -e 'type=="array"' <<<"$result" >/dev/null; then
      printf '%s\n' "$result"
      return 0
    fi
    sleep 2
  done
  return 1
}
state() { query app.query '[["id","=","cortex-case"]]' | jq -er '.[0].state'; }
idle() {
  query core.get_jobs | jq -e '[.[]|select(.state=="RUNNING" and (.method|startswith("app.")))]|length==0' >/dev/null
}
sql() { docker exec "$app-db-1" sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "$1"' sh "$1"; }
paired() { sql "select id,replica_uuid from sync_syncdevice where revoked_at is null order by id" | sha256sum | cut -d' ' -f1; }
image() { docker inspect -f '{{.Image}}' "$app-$1-1"; }
live() {
  if [[ -z $base ]]; then
    test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/backups"}}{{.Source}}{{end}}{{end}}' "$app-app-1")" = "$backup"
  fi
  test "$(state)" = RUNNING
  test "$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$app-migrate-1")" = 'exited 0'
  for s in app db backup-export; do
    test "$(docker inspect -f '{{.State.Health.Status}}' "$app-$s-1")" = healthy
  done
  for s in worker web; do test "$(docker inspect -f '{{.State.Status}}' "$app-$s-1")" = running; done
  for s in app worker migrate backup-export; do test "$(image "$s")" = "$(image app)"; done
  for s in app web; do
    key=SERVER_IMAGE
    if [[ $s == web ]]; then key=WEB_IMAGE; fi
    ref=$(docker inspect -f '{{.Config.Image}}' "$app-$s-1")
    grep -Fxq "$key=$ref" .env
    test "$(docker image inspect --format '{{.Id}}' "$ref")" = "$(image "$s")"
  done
  test "$(sql "select count(*) from django_migrations where app='documents' and name='0015_evidence_links'")" = 1
}
progress() {
  if [[ $action == *-package || $action == *-registry ]]; then
    echo "NAS progress $1"
  fi
}
metadata() {
  endpoint / >/dev/null || return 1
  endpoint /api/health/ready | jq -e '.ok==true' >/dev/null || return 1
  endpoint /api/meta | jq -er --arg sha "$1" '
    select(.version | test("^[0-9]+[.][0-9]+[.][0-9]+$")) |
    (.version | split(".") | map(tonumber)) as $v |
    select(.schema.status=="up_to_date" and
      .schema.fingerprint==(if $v >= [0,18,0] then "s-294-66e156"
        elif $v >= [0,17,0] then "s-293-b43721"
        elif $v >= [0,16,0] then "s-291-fcb17d"
        elif $v >= [0,15,0] then "s-269-755172"
        elif $v >= [0,14,0] then "s-258-94e2b7"
        elif $v >= [0,13,0] then "s-257-e17704"
        elif $v >= [0,12,0] then "s-256-282bf7"
        elif $v >= [0,11,0] then "s-254-d5c132"
        elif $v >= [0,10,10] then "s-244-3b3441"
        elif $v >= [0,10,7] then "s-215-a87087"
        elif $v >= [0,10,4] then "s-206-8f0532"
        elif $v >= [0,10,3] then "s-205-95f6ee"
        elif $v >= [0,10,2] then "s-204-c47d46"
        elif $v >= [0,9,26] then "s-203-1eab82"
        elif $v >= [0,9,25] then "s-196-2e0dcd"
        elif $v >= [0,9,24] then "s-192-f6361c"
        elif $v >= [0,9,23] then "s-187-921f36" else "s-181-cb41c5" end)
      and .sync_protocol==2 and ($sha=="restart" or $sha=="status" or .commit==$sha)) |
    if $sha=="status" then
      select((.commit|test("^[a-f0-9]{40}$")) and (.version|test("^[0-9]+[.][0-9]+[.][0-9]+$"))) |
      [.version,.commit] | join(" ")
    else .version end'
}
verify() {
  live
  for command in 'setup_db_hardening --check' 'sync_identity --check' 'verify_vault --quick' 'verify_binder_maps'; do
    docker exec "$app-app-1" python manage.py $command >>"$log/checks.log" 2>&1
  done
  actual_version=$(metadata "$sha")
  test "$actual_version" = "$version"
  test "$(paired)" = "$devices"
}
save_logs() {
  for svc in migrate app worker; do
    docker logs "$app-$svc-1" >"$log/$1-$svc.log" 2>&1 || true
  done
}
# Called only after deployment verification and snapshot rotation, under the site lock.
retain_images() {
  [[ -f .cortex-image-retention ]] || return 0
  python3 -I - "$config_dataset" apply <<'IMAGE_RETENTION' || echo 'Image cleanup incomplete. Check the NAS image inventory.' >&2
from pathlib import Path
import re, subprocess, sys

def output(*args):
    return subprocess.check_output(args, text=True).strip()

def revisions(path):
    if path.is_symlink() or not path.is_file():
        sys.exit('Missing site configuration')
    refs = re.findall(r'^(SERVER|WEB)_IMAGE=cortex-case/(server|web):([0-9a-f]{12})$',
                      path.read_text(), re.M)
    if len(refs) != 2 or {(k,v) for k,v,_ in refs} != {('SERVER','server'),('WEB','web')}:
        sys.exit('Unrecognized image configuration')
    return {tag for _,_,tag in refs}

def identity(ref):
    return output('docker','image','inspect','--format',
                  '{{.Id}} {{.Created}} {{index .Config.Labels "org.opencontainers.image.revision"}}',ref)

config, mode = sys.argv[1:]
keep = revisions(Path('.env'))
snapshots = output('zfs','list','-H','-t','snapshot','-d','1','-o','name',config).splitlines()
if len(snapshots) < 2:
    sys.exit('Expected recovery snapshots')
for name in snapshots:
    dataset, tag = name.split('@')
    if dataset != config or not re.fullmatch(r'[A-Za-z0-9_.:-]+',tag):
        sys.exit('Unexpected snapshot')
    keep.update(revisions(Path('.zfs/snapshot')/tag/'.env'))
refs = set(output('docker','image','ls','--format','{{.Repository}}:{{.Tag}}').splitlines())
required = {f'cortex-case/{role}:{tag}' for tag in keep for role in ('web','server')}
if not required <= refs:
    sys.exit('Missing recovery images')
cutoff = min(identity(ref).split()[1] for ref in required)
print('Protected revisions:', *sorted(keep), flush=True)
for ref in sorted(refs - required):
    match = re.fullmatch(r'cortex-case/(?:server|web):([0-9a-f]{12})',ref)
    if not match:
        continue
    record = identity(ref)
    fields = record.split()
    if len(fields) != 3 or fields[1] >= cutoff or not re.fullmatch(match[1]+r'[0-9a-f]{28}',fields[2]):
        continue
    if output('docker','ps','-aq','--filter','ancestor='+ref):
        continue
    if mode == 'apply' and identity(ref) == record:
        output('docker','image','rm','--no-prune',ref)
        print('Removed',ref,flush=True)
    elif mode == 'preview':
        print('Candidate',ref)
IMAGE_RETENTION
}
# Opt in per site. Only successful operations rotate their own recovery files.
retain_two() {
  [[ -f .cortex-keep-two ]] || return 0
  python3 -I - "$data_dataset" "$config_dataset" "$path" "${snap:-}" <<'RETENTION' || echo 'Retention incomplete. Check the NAS recovery files.' >&2
from pathlib import Path
import re, subprocess, sys

data, config, latest, snapshot = sys.argv[1:]
folder = Path('/mnt') / data / 'backups'
if folder.resolve() != folder or config == data:
    sys.exit('Unexpected backup location')
dumps = sorted(p for p in folder.iterdir() if re.fullmatch(r'cortex-\d{8}T\d{6}Z-[A-Za-z0-9]{6}\.dump', p.name))
if not dumps or str(dumps[-1]) != latest or any(p.is_symlink() or not p.is_file() for p in dumps):
    sys.exit('Unexpected dump sequence')
if len(dumps) > 2:
    for p in dumps[-2:]:
        with p.open('rb') as stream:
            subprocess.run(['docker','exec','-i','ix-cortex-case-db-1','pg_restore','--file=/dev/null'],
                           stdin=stream, check=True)
if snapshot:
    datasets = {data, config, *(data+'/'+s for s in ('backups','imports','postgres','vault'))}
    rows = subprocess.check_output(['zfs','list','-Hp','-r','-t','snapshot','-o',
                                    'name,userrefs,clones',data,config], text=True)
    groups = {}
    protected = set()
    for row in rows.splitlines():
        name, holds, clones = row.split('\t')
        ds, tag = name.split('@')
        if not re.fullmatch(r'pre-update-\d{8}T\d{6}Z-[0-9a-f]{12}',tag):
            continue
        groups.setdefault(tag,set()).add(ds)
        if holds != '0' or clones != '-':
            protected.add(tag)
    tags = sorted(groups)
    if not tags or tags[-1] != snapshot or any(group != datasets for group in groups.values()):
        sys.exit('Incomplete or unexpected snapshot group')
    for tag in tags[:-2]:
        if tag in protected:
            continue
        targets = [ds+'@'+tag for ds in sorted(datasets)]
        for target in targets:
            subprocess.run(['zfs','destroy','-n',target],check=True)
        for target in targets:
            subprocess.run(['zfs','destroy',target],check=True)
for p in dumps[:-2]:
    p.unlink()
RETENTION
}
dump() {
  path=$(mktemp "$backup/cortex-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX.dump")
  docker exec "$app-db-1" sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >"$path"
  docker exec -i "$app-db-1" pg_restore --list <"$path" >/dev/null
  echo "Verified NAS database backup $path"
}
# Keep compatibility checks on the NAS. Pulling a digest verifies the manifest;
# the container runs its config ID, which need not equal that manifest digest.
pinned_id() {
  local ref=$1 digest id
  digest=${ref#*@}
  if [[ $action == stage-registry ]]; then
    docker pull --platform linux/amd64 "$ref" >>"$log/pull.log" 2>&1 || return 1
  fi
  id=$(docker image inspect --format '{{.Id}}' "$ref")
  [[ $id =~ ^sha256:[a-f0-9]{64}$ ]] || return 1
  docker image inspect --format '{{json .RepoDigests}}' "$ref" |
    jq -e --arg digest "@$digest" 'any(.[]; endswith($digest))' >/dev/null || return 1
  printf '%s\n' "$id"
}
validate_release() {
  local ref current
  [[ $source_sha =~ ^[a-f0-9]{40}$ && $source_sha != "$sha" && $devices =~ ^[a-f0-9]{64}$ ]]
  if [[ $action == *-package ]]; then
    [[ $server == "cortex-case/server:$tag" && $web == "cortex-case/web:$tag" ]]
    [[ $server_id =~ ^sha256:[a-f0-9]{64}$ && $web_id =~ ^sha256:[a-f0-9]{64}$ && $server_id != "$web_id" ]]
  else
    [[ $server != "$web" && ${server%%/*} == "${web%%/*}" ]]
    for ref in "$server" "$web"; do
      [[ $ref =~ ^[a-z0-9][a-z0-9.-]*(:[0-9]+)?(/[a-z0-9][a-z0-9_.-]*)+@sha256:[a-f0-9]{64}$ ]]
    done
  fi
  current=$(metadata "$source_sha")
  # Convert numeric components instead of doing a lexicographic version comparison.
  jq -ne --arg old "$current" --arg new "$version" '
    def semver: select(test("^[0-9]+[.][0-9]+[.][0-9]+$")) | split(".") | map(tonumber);
    ($new|semver) >= [0,10,10] and ($new|semver) > ($old|semver)' >/dev/null
  for ds in "$config_dataset" "$data_dataset"; do
    test "$(zfs get -H -o value mountpoint "$ds")" = "/mnt/$ds"
  done
}
candidate_schema() {
  # Refuse unreviewed migrations or protocols before touching live data. Run the
  # exact candidate in isolation, with no data volumes, network or credentials.
  docker run --pull never --rm --network none --platform linux/amd64 --cap-drop ALL \
    --security-opt no-new-privileges -e DJANGO_SECRET_KEY=synthetic-preflight "$server" python -c '
import django,sys
django.setup()
from django.db.migrations.loader import MigrationLoader
from caseorg_core.platform.version import APP_VERSION,GIT_COMMIT,SYNC_PROTOCOL,fingerprint
state=fingerprint([".".join(k) for k in MigrationLoader(None,ignore_no_migrations=True).graph.nodes])
if (APP_VERSION,GIT_COMMIT,SYNC_PROTOCOL,state)!=(sys.argv[1],sys.argv[2],2,"s-294-66e156"):
    raise SystemExit("The candidate requires a reviewed rollout.")
' "$version" "$sha" >"$log/schema.log" 2>&1
}
check_targets() {
  local i expected
  for i in "$server" "$web"; do
    expected=$server_id
    if [[ $i == "$web" ]]; then expected=$web_id; fi
    test "$(docker image inspect -f '{{.Os}}/{{.Architecture}} {{.Id}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "$i")" = "linux/amd64 $expected $sha"
  done
}
if fuser -s .update.lock; then echo "Another update holds the NAS lock"; exit 1; fi
exec 9>>.update.lock
flock -n 9
idle
docker compose -f truenas-app.yaml config -q >/dev/null 2>&1
if [[ $action == status || $action == package-status ]]; then
  if [[ $(state) == STOPPED ]]; then
    [[ $load_package == no ]] || exit 1
    echo STOPPED
    exit 0
  fi
  live
  devices=$(paired)
  current_server=$(image app)
  current_web=$(image web)
  details=''
  if [[ $action == package-status ]]; then
    details=$(metadata status)
    [[ $details =~ ^[0-9]+[.][0-9]+[.][0-9]+[[:space:]][a-f0-9]{40}$ ]]
    if [[ $load_package == yes ]]; then
      # Recheck the reviewed identity while holding the same lock as deploy.
      [[ $details == "$3 $4" && $devices == "$5" && $current_server == "$6" && $current_web == "$7" ]] || exit 1
      docker load --quiet <&8 >/dev/null
      exit 0
    fi
    details=" $details"
  fi
  echo "RUNNING $current_server $current_web $devices$details"
  exit 0
fi
log=$(mktemp -d "$backup/update-logs-XXXXXX")
echo "NAS diagnostics $log"
armed=no
candidate=''
cleanup() {
  rc=$?
  trap - EXIT
  set +e
  if [[ $rc != 0 && $armed == yes ]]; then
    save_logs failed
    midclt call -j app.stop cortex-case >>"$log/stop.log" 2>&1
    if [[ $(state) == STOPPED ]]; then
      progress "TrueNAS confirmed the application is STOPPED."
      echo 'NAS verification failed. Current state STOPPED'
    else
      progress "Could not confirm the application stopped. Check TrueNAS immediately."
      echo 'NAS verification failed. Stop unconfirmed.'
    fi
  fi
  if [[ -n $candidate ]]; then rm -f "$candidate"; fi
  exit "$rc"
}
trap cleanup EXIT
trap 'echo "NAS $action failed at line $LINENO"' ERR
trap 'exit 1' HUP INT TERM
if [[ $action == stop ]]; then
  save_logs failed
  midclt call -j app.stop cortex-case >"$log/stop.log" 2>&1
  test "$(state)" = STOPPED
  exit
fi
if [[ $action == backup ]]; then live; dump; retain_two; exit; fi
sha=$2 version=$3 devices=$4
if [[ $action == restart ]]; then
  for role in SERVER WEB; do
    ref=$(sed -n "s/^${role}_IMAGE=//p" .env)
    expected=$5
    if [[ $role == WEB ]]; then expected=$6; fi
    test "$(docker image inspect -f "{{.Id}}" "$ref")" = "$expected"
  done
else
  progress "Checking the running services and paired devices."
  live
  test "$(paired)" = "$devices"
  test "$(image app)" = "$5" && test "$(image web)" = "$6" || exit 1
  [[ $sha =~ ^[0-9a-f]{40}$ ]]
  tag=${sha:0:12}
  if [[ $action == deploy ]]; then
    server=ghcr.io/lcrh1883/caseorg-legal-server:$tag
    web=ghcr.io/lcrh1883/caseorg-legal-web:$tag
    server_id=$7 web_id=$8
  else
    server=$7 web=$8 source_sha=$9
    if [[ $action == *-package ]]; then
      server_id=${10} web_id=${11}
      validate_release
    else
      validate_release
      server_id=$(pinned_id "$server")
      web_id=$(pinned_id "$web")
    fi
  fi
  check_targets
  progress "Checking release identity, database schema and sync protocol."
  candidate_schema
  candidate=$(mktemp .env.next.XXXXXXXX)
  awk -v server="$server" -v web="$web" '
    /^SERVER_IMAGE=/ {print "SERVER_IMAGE=" server; a++; next}
    /^WEB_IMAGE=/ {print "WEB_IMAGE=" web; b++; next}
    {print} END {if(a!=1 || b!=1)exit 1}' .env >"$candidate"
  docker compose --env-file "$candidate" -f compose.yaml config -q >"$log/compose.log" 2>&1
  if [[ $action == stage-* ]]; then
    echo "NAS staged $sha $server_id $web_id"
    exit 0
  fi
  progress "Creating and verifying the database backup."
  dump
fi
idle
current_state=$(state)
if [[ $current_state == RUNNING ]]; then
  test "$(paired)" = "$devices"
  test "$(image app)" = "$5" && test "$(image web)" = "$6" || exit 1
  progress "Saving logs and stopping the application."
  save_logs previous
  armed=yes
  midclt call -j app.stop cortex-case >>"$log/stop.log" 2>&1
else
  [[ $action == restart && $current_state == STOPPED ]]
fi
test "$(state)" = STOPPED
armed=yes
if [[ $action != restart ]]; then
  snap="pre-update-$(date -u +%Y%m%dT%H%M%SZ)-$tag"
  progress "Snapshotting data and configuration."
  zfs snapshot -r "$data_dataset@$snap"
  zfs snapshot "$config_dataset@$snap"
  zfs list -H -t snapshot -o name "$data_dataset@$snap" "$config_dataset@$snap"
  progress "Verified ZFS snapshots $data_dataset@$snap and $config_dataset@$snap."
  check_targets
  mv "$candidate" .env
fi
progress "Starting the migration and waiting for server readiness."
midclt call -j app.start cortex-case >"$log/start.log" 2>&1
for n in {1..45}; do
  if [[ $(state) == RUNNING ]] && [[ $(docker inspect -f '{{.State.Health.Status}}' "$app-app-1") == healthy ]] && endpoint /api/health/ready >/dev/null; then break; fi
  sleep 2
done
progress "Verifying the worker, backup service, vault and paired devices."
verify
if [[ $action != restart ]]; then test "$(image app)" = "$server_id"; test "$(image web)" = "$web_id"; fi
armed=no
if [[ $action != restart ]]; then retain_two; retain_images; fi
echo 'NAS ready. Migration, worker, backup service, vault, binders, sync identity and paired devices verified.'
