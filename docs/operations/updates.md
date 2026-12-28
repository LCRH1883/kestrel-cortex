# Updating Cortex Case

How a running installation gets a new version, and what keeps the database and evidence safe while it does.

For a Docker Compose installation built from the Kestrel Cortex checkout, use the
[Compose update procedure](#manual-update-scriptsupdatesh). For preloaded images,
see [offline deployment](../../apps/legal/server/offline/README.md).

## Install from Settings (0.9.25 and later)

Save work, finish imports and sync, then open **Settings → General & updates → Upload update**.
The server owner selects one signed Linux AMD64 `.cortex` file. On an Apple silicon
Mac select one `.cortexmac` file, on Windows a `.cortexwin` file and on Linux a `.cortexlinux` file
(see [Windows and Linux desktop](#windows-and-linux-desktop)). Check the verified version, then choose **Install update**.
The server backs up and restarts. Keep the page open while it reconnects. The Mac
creates a local backup and restarts after replacing the application. Update both
editions during the same maintenance window. A repeated version is refused.

Nothing looks for updates online. The server's owner sees a notice once a paired desktop runs a newer version, and a
desktop once its server does: each side says its version at every sync (`SyncDevice.app_version`, `SyncPeer.hub_version`).

The server owner is a Django superuser. Only session-authenticated owners can send
chunks or confirm a verified package. The web service has no Docker socket. A host
service checks the signature against its independently installed key, checks the
current deployment again and applies the release. A failed deployment may leave the
site stopped. Preserve logs and backups and investigate before restarting.

### One-time host setup

The 0.9.24 Settings screen cannot upload files. On an existing TrueNAS custom app,
use the trusted **0.9.25** launcher below once. Leave **Enable future updates in
Settings** selected to provision the service and its POSTINIT startup task after
the verified upgrade. The host retains the publisher key and uses its existing
TrueNAS backup, snapshot and compatibility checks. Legacy sites with no site.json
use STORAGE_ROOT and checks inside the web container. When the sync protocol or
reviewed schema changes, refresh the trusted host tools with the reviewed release.

For the portable offline Compose stack on a Linux Docker host, the operator builds
the one-time kit with `scripts/cortex/release docker-kit` using the same publisher
as the server package. Copy the contents of **Docker setup** to the private directory
containing compose.yaml and .env. Verify the publisher key over a trusted channel.
Use a private backups directory owned by UID 1000, mode 0700, on a filesystem
supporting Unix sockets. Set CORTEX_PROJECT in .env to the existing application
project name from `docker compose ls`. In that directory run:

```sh
docker load -i updater.tar.gz
docker compose -p cortex-settings -f updates.compose.yaml up -d --pull never
```

The Docker CLI and Compose plugin run inside a dedicated, network-isolated container
to replace the app services even when the web server stops. The Docker socket grants
host-level control. Restrict this container and the configuration directory to trusted
operators. The app, worker and web containers must never receive that socket.
Use the supplied offline Compose layout, with SERVER_IMAGE and WEB_IMAGE in .env
and Docker that supports linux/amd64 images and platform-specific image export.
Source builds, Swarm and arbitrary third-party layouts require separate provisioning.

## Browser updates for existing TrueNAS installations

For an existing Cortex Case TrueNAS server, keep the trusted **Server Updater** folder and
**Open Server Updater.command** together on the administrator's Mac. After initial setup
you only need the new `.cortex` file for each update.

1. Double-click **Open Server Updater.command**. A local browser tab opens.
2. Drop the `.cortex` file onto the page. Check the destination, installed version and new version.
3. Save work and let sync finish. Select **Back up and install** once. Leave the Mac awake
   and the launcher open until the page confirms success. The site is briefly offline.

The upload stays on the administrator's computer until confirmation. The installer
verifies the publisher signature and file contents, rejects older and repeated versions,
then checks the server, paired devices and image identities again before updating.
TrueNAS verifies a database dump and takes data and config snapshots. If deployment
fails after stopping the site, keep it stopped and preserve the listed logs and backups.
Never downgrade or restore over the live database.

### First use

- Use a trusted copy of the launcher and its public key. Keep them between updates.
  A package cannot change who you trust. The launcher needs Python 3.9 or newer,
  OpenSSL, SSH and a browser. On Linux, run `bash "Open Server Updater.command"`.
- Set up SSH key access for the TrueNAS administrator and verify the host fingerprint
  independently. On the first launch, enter the host, local SSH identity path and existing
  config directory under `/mnt`. The launcher remembers them in
  `~/.config/cortex-release/site.json`. Private keys stay on the administrator's machine.
- The uploader updates a running Linux AMD64 site with compatible schema and sync protocol.
  Use a separate site and desktop profile for each group that must keep its cases private.
  Paired devices share the site's sync data. Revocation cannot erase offline copies.

### Build your own release

Start from a clean Git checkout with the intended higher version committed.
Use Python 3.9+, Bash, OpenSSL, tar, gzip and Docker with Buildx and platform-specific
save support. Run the following from the repository root.

```sh
scripts/cortex/release server
```

This creates one signed `.cortex` file and the browser launcher in `dist/cortex/`.
Use `CORTEX_ENGINE=podman` for a native AMD64 Podman builder. The first build generates
publisher keys under `~/.config/cortex-release/`. Back up private keys securely and
never distribute them. Provide the launcher and its public key once over a trusted
channel. Distribute just the package for subsequent releases. No hosted registry is
required. Use `scripts/cortex/release verify FILE` for a signature check,
`scripts/cortex/release images FILE` to load verified images into the active Docker
daemon for a fresh installation, or `scripts/cortex/release web` to open the uploader
from source. Set `CORTEX_OUTPUT` or `CORTEX_KEYS` for alternate directories.

### Desktop build caches and NAS images

On the build Mac, run `python3 scripts/cortex/desktop_cache.py --install` to install or
refresh the daily user LaunchAgent. It checks Docker Desktop at login and daily while
logged in. It skips checks when the local socket is unavailable. After 14 days of
inactivity it removes Cortex desktop Linux and Windows cross-build volumes and
toolchain tags, including the Windows check and updater test volumes. The clock
starts at first observation and resets on builds, container use or replacement.
The next build downloads and compiles dependencies again. Shared Docker build
cache and other projects are outside this policy.

The TrueNAS updater opts into image cleanup with `.cortex-image-retention` in its
private configuration directory. After a verified deployment and snapshot rotation,
it reads the current and snapshotted image references. It removes only older
revision-labelled Cortex server and web tags unused by any container. Missing
rollback images, unreadable settings or fewer than two configuration snapshots
stop image cleanup. Backup retention is independent.

### Mac desktop

On a Mac with Xcode command line tools, Node.js 22, Rust and the tools listed in
[desktop staging](../../scripts/stage-desktop-resources.sh), run
`scripts/cortex/release desktop-install`. It builds a DMG for first installation and
a signed `.app.tar.gz` with an adjacent `.sig` for future updates. Open the DMG and
drag Cortex Case to Applications for the first install or when switching from a build
without the publisher key. For later updates use the single signed `.cortexmac` file. The older archive and
signature pair remains supported by the built-in Mac picker. A desktop archive and
a server package are separate files. For public Mac distribution configure Developer ID
signing and a notary profile with `CORTEX_SIGN_ID` and `CORTEX_NOTARY_PROFILE`.
A local updater signature alone does not confer Apple notarization.

### Local build retention

After `release server` or `release desktop-install` completes the newest Mac and
NAS pair for the current commit, the release script keeps the two highest complete
versions and any version installed at `/Applications/Cortex Case.app`. A pair
includes a verified signed server package, arm64 DMG, desktop archive, signature
and matching update wrapper. Building just one half leaves the previous pair in place.

The policy covers the named release files directly under `dist/cortex/` and
directories such as `dist/cortex/0.17.0-9d881b93/` with the standard updater kit.
It skips custom output locations, incomplete sets and version directories with
unexpected files. Duplicate complete versions or failed server verification stop
cleanup. App backups, recovery folders, updater profiles and NAS storage stay untouched.

On the Mac, cleanup also removes unused older `cortex-case/server` and
`cortex-case/web` tags from local Docker Desktop. It checks revision labels, Git
history and both running and stopped containers. It skips remote Docker contexts.

Preview or apply the same policy from the repository root.

```sh
scripts/cortex/release cleanup
scripts/cortex/release cleanup --apply
```

### Windows and Linux desktop

There is no online update feed for these systems yet. The person chooses a signed file in
**Settings → General & updates → Upload update**. The app checks the signature with the publisher key built into
it, then the product, system, processor, package type and version, which are all part of what was signed. The name
of the file on disk does not matter. An older or equal version is refused. Before anything changes, the app makes a
backup in the same way as on the Mac.

| Installed as | What happens after **Install update** | If it is interrupted |
|---|---|---|
| Windows installer | The program folder is copied to `DATA_DIR\updates\previous\`, services stop, and the installer in the update starts by itself and reopens the app. | Open `cortex-case.exe` in that copy, or run the installer again. The copy goes once the new version has started its services. |
| AppImage | The new file is written beside the old one and takes its place in one step. The app restarts. | The AppImage is always a whole app, old or new. The old one stays beside it as `… (previous <version>).AppImage` until the new version has started its services. |
| `.deb` package | The checked package is saved in Downloads. **Close and open installer** hands it to the computer's software installer, which asks for the administrator's password. | The app never installs it as administrator. Open the saved package again, or run `sudo apt install` with its path. |

A copy that no package installed, such as a development build, takes no update file. If the app cannot start after
an update, the recovery screen names the kept version. A version that already upgraded the database is not rolled
back: restore the data from before the update on that screen first, then open the kept version.

To make an update file, build the package with the publisher's public key in `TAURI_UPDATER_PUBKEY`. A build
without it can neither check nor install updates. Then, on macOS or Linux with the publisher's keys, run:

```sh
scripts/cortex/release desktop-update "dist/linux/amd64/Cortex Case_<version>_amd64.deb"
```

It accepts a `.deb`, an `.AppImage` or a `…-setup.exe` with the version in `apps/legal/VERSION`, and writes a
`.cortexlinux` or `.cortexwin` file to `CORTEX_OUTPUT` (`dist/cortex` by default). Check the result with the app it
contains, on a computer with that system and processor: `cortex-case --check-update-package FILE`. On Linux without
a screen put `xvfb-run` in front.

A Windows update signature is not a Microsoft code signature. Windows may still warn about the first installation.

## Upgrading to 0.18.0

Update the NAS and Mac together before resuming sync. One legislation migration moves both copies
from `s-293-b43721` to `s-294-66e156` on sync protocol 2. Sections kept for a pin or note can now
record that a later import omitted them. Existing sections default to false. The Mac build is 18000.

## Upgrading to 0.17.0

Update the server and Mac together before resuming sync. The two migrations move both copies from
`s-291-fcb17d` to `s-293-b43721` on sync protocol 2. Claims gain the **Struck out** status.
Paragraphs gain optional amendment marks and a **Leave out** flag that defaults to false in the database.
Existing paragraphs stay included. Run **Find paragraphs in the document** again to read the marks on
an existing amended pleading. The Mac build is 17000. Save hosted AI keys again in Settings after updating.

## Upgrading to 0.16.0

Update the server and Mac together before resuming sync. Twenty-two migrations move both copies from `s-269-755172` to
`s-291-fcb17d`. They add tables, columns with defaults and allowed words. Two also write rows: each case gets a matching
row in the new workspace table, under the identifier its files already use, and AI profiles that named a retired local
model name Qwen 3.5 instead. Nothing else that exists changes. Sync protocol 2 is unchanged. On the Mac, save each hosted
AI key again in **Settings** after the update. The Mac build is 16000.

## Upgrading to 0.15.0

Update the server and Mac together before resuming sync. Eleven migrations move both copies from `s-258-94e2b7` to
`s-269-755172`. They only add tables, columns with defaults and allowed words, so no existing rows change. Sync
protocol 2 is unchanged. A new background check looks for items that share one source every ten minutes, so the first
one on a large case takes a while. Chat exports already filed keep their reading until someone reads them again. On
the Mac, save each hosted AI key again in **Settings** after the update. The Mac build is 15000.

A copy made inside a case before 0.15.0 did not take over the privilege tag or restrictions of its original, and the
update does not change such copies. Check them once.

## Upgrading to 0.14.0

Update the server and Mac together before resuming sync. One migration moves both copies from `s-257-e17704` to
`s-258-94e2b7`. It adds two columns and one table for continued agent runs, all kept on the installation that ran them,
so no existing rows change. Sync protocol 2 is unchanged. On the Mac, hosted AI keys now live in the login keychain:
save each key again in **Settings** after this update and after each later one. The Mac build is 14000.

## Upgrading to 0.13.0

Update the server and Mac together before resuming sync. One migration moves both copies from `s-256-282bf7` to
`s-257-e17704`. It only adds columns and one table, so earlier comparisons and links are unchanged. Sync protocol 2 is
unchanged. An installation on 0.11.0 can go straight to 0.13.0; the 0.12.0 notes below still apply. The Mac build is
13000.

## Upgrading to 0.12.0

Update the server and Mac together before resuming sync. Two migrations move both copies from `s-254-d5c132` to
`s-256-282bf7`. Sync protocol 2 is unchanged. Each evidence item now belongs to one case, with its own numbers, and
sending it to another case makes a copy. An item two cases already share stays shared, owned by the case that had it
first. Stored files are not moved by the upgrade. `manage.py migrate_case_vaults` moves them into per-case folders on
an installation that does not sync with another, and refuses on a paired one. The Mac build is 12000.

## Upgrading to 0.10.10

Update the server and Mac together before resuming sync. Twenty-nine migrations move
both copies from `s-215-a87087` to `s-244-3b3441`. Sync protocol 2 is unchanged.
List screens gain view tabs and a filter bar, Evidence and Correspondence gain tabs,
claim templates show a "Proposed" status and reports are fixed. Review migration 0008
groups older files into uploads by case, person and import day. If files arrive later
without an upload, for example synced from a copy that was not yet upgraded, run
`manage.py backfill_upload_batches` on that copy. It only links files that have no
upload and is safe to run again. The Mac build is 10010.

## Upgrading to 0.10.9

Update the server and Mac together. The issue matrix now displays propositions
created from passages before they have an allegation. You can review the visible
sources and link the proposition to an allegation or element. The schema remains
`s-215-a87087`, sync protocol 2 is unchanged and the Mac build is 10009.

## Upgrading to 0.10.8

Update the server and Mac together so both resolve synced chat citations by message key
in the saved reading. This release also fixes allegation selection for chat events and
reopening sources from claims. The schema remains `s-215-a87087` and sync protocol 2
is unchanged. The Mac build is 10008.

## Upgrading to 0.10.7

Update the server and Mac together before resuming sync. Nine migrations move both
copies from `s-206-8f0532` to `s-215-a87087`. Sync protocol 2 is unchanged.
Six AI migrations extend questions and proposals. Three new tables store attachment
letter choices, evidence importance and list preferences. The Mac build is 10007.

## Upgrading to 0.10.6

No migrations: schema stays `s-206-8f0532` and sync protocol 2. People & colours no longer locks its boxes while a
large side-by-side view reloads, and a sender can be linked to a new case person from the person box. The Mac
build number is 10006.

## Upgrading to 0.10.5

No migrations: schema stays `s-206-8f0532` and sync protocol 2. It adds the Chat tab to the side-by-side
timeline (people, details and settings of the chat picked from its column). The Mac build number is 10005.

## Upgrading to 0.10.4

This release has one migration, `chats.0028_named_marks_and_filed_sections`. Mac and server move from
schema `s-205-95f6ee` to `s-206-8f0532`; sync protocol stays 2. It adds three columns, each with a
database default so older code keeps working: a name on not-for-court chat marks and on their log
(`ChatPrivilegeMark` SAFETY and `ChatPrivilegeMarkLog` IMMUTABLE; an older peer ignores the field), and
the evidence label on private-import section log entries (LOCAL). No existing rows change. The Mac build
number is 10004. Update both installations together.

## Upgrading to 0.10.3

This release has one migration, `chats.0027_chat_scopes`. Mac and server move from schema
`s-204-c47d46` to `s-205-95f6ee`; sync protocol stays 2. It adds case scope windows (Included /
Excluded stretches of time across every chat of a case) and their append-only log. Windows are case
data shared between the Mac and the NAS (`ChatScope` MUTABLE, `ChatScopeLog` IMMUTABLE). No existing
rows change and nothing is out of scope until a window is added. The Mac build number is 10003.
Update both installations together.

## Upgrading to 0.10.2

This release has one migration, `chats.0026_review_sections`. Mac and server move from schema
`s-203-1eab82` to `s-204-c47d46`; sync protocol stays 2. It adds named Confidential / Ignored
sections to private chat imports, with an append-only log. Both tables stay on the installation
that holds the import (sync class LOCAL). The migration groups each import's existing marks into
unnamed sections and turns the former "Restricted" (Attorney–client privilege) mark into
Confidential. No message text changes. The Mac build number is 10002. Update both installations
together.

## Upgrading to 0.10.1

This release has no migrations. Mac and server stay on schema `s-203-1eab82` and sync
protocol 2. Private chat imports open in the side-by-side timeline again, with synced
scrolling, search and the message right-click menu, and **Search across chats** results get
a right-click menu. The Mac build number is 10001. Update both installations together.

## Upgrading to 0.10.0

This release has no migrations. Mac and server stay on schema `s-203-1eab82` and sync
protocol 2. It lets you drag the details panel wider and keeps panel options, dialogs and
**Move to case** in view at any window size. It also stops the desktop's database check from
logging a failed sign-in at every start. The Mac build number is 10000. Update both
installations together with **Update Everything**, as for 0.9.26.

## Upgrading to 0.9.26

The seven migrations add private chat review, participant colours, evidence bookmarks
and record links. A single evidence item can reference several private chats. Mac
and server use schema `s-203-1eab82` and sync protocol 2. Finish sync and back up
both installations first. Use the 0.9.26 Server Updater with the existing publisher
key to refresh the host tools and upgrade both editions during one maintenance window.

## Upgrading to 0.9.25

The four migrations add tables for PDF previews, search embeddings, reviewed invoices
and payment allocations, plus two nullable task references. Both editions use schema
`s-196-2e0dcd` and sync protocol 2. Finish sync and back up both installations before
upgrading them together. For offline updates use the 0.9.25 Server Updater kit with
the existing publisher key. For paired updates refresh the operator using
`scripts/cortex/install.sh`. Earlier tools only recognize the previous schema.

## Upgrading to 0.9.24

This release adds five reviewed migrations. Each only adds tables, or a column with a
default: saved evidence views, names ruled out for a person, workbook review, and names
and dates found in documents. Both editions move to schema `s-192-f6361c` and keep sync
protocol 2. An installation still on 0.9.21 or 0.9.22 also applies the 0.9.23 migrations
in the same upgrade. Upgrade both during one maintenance window. For the paired Mac
operator, refresh its scripts from the release (`scripts/cortex/install.sh`) before
checking for updates.

## Upgrading to 0.9.23

This release includes six reviewed migrations. Both editions move from schema
`s-181-cb41c5` to `s-187-921f36` and keep sync protocol 2. Upgrade both during
one maintenance window. For the paired Mac operator, refresh its scripts from the
release before checking for updates. For offline installs use the updated launcher
from a trusted build and verify its public key matches your existing publisher.

## Existing paired Mac and TrueNAS operator

In Cortex Case choose **Cortex Case → Check for Updates…** in the Mac menu bar, or go to
**Settings → General & updates → Check for updates**. The built-in panel checks this Mac,
TrueNAS, sync and the published release. **Update Everything** becomes available after
a successful check finds a newer approved release. Save your work and finish imports before
confirming. A changed release requires another check. When later commits keep the same
version, a matching, verified Mac and server pair remains current. Installation requires
a higher version.

Keep the Mac awake and on the LAN. The local updater continues when Cortex Case closes,
reopens the updated app and verifies a fresh sync. **Create Backup** makes verified PostgreSQL
dumps on both hosts and a local vault copy. **Restart Server** restarts the recorded images
after confirmation. **View History** shows recent operations and recovery paths inside the app.
Private deployment diagnostics stay under the NAS backups directory.

The paired controls appear on the Mac with the local operator installed. Only the bundled
updates panel can start an operation. Browsers and other windows have no access to those
commands. If the desktop cannot open, use **Cortex Case Updater** in Applications for recovery.
The recovery window checks again when brought forward. Its install button stays disabled
until a check finds an approved update. Confirmation names the version and pins that exact
commit. After a successful update, the desktop reopens and checks both installations.

This installation uses the custom TrueNAS app and its existing Compose services. Never run
the checkout-based production updater on this host. The operator verifies the two exact legacy
image IDs on the first update, then requires the recorded image checksums and Git ancestry.
It checks a fresh dump, stops the app, snapshots the data hierarchy and config, and changes
only the two image references. On a failed rollout preserve the logs and stopped state.
Review the failure before restarting. Never restore over the live database or downgrade.

### Release automation

Pushing reviewed changes to `main` runs `checks.yml` for source verification only.
For an authorized release build, push the higher shared version, then manually run
**Cortex Case release checks** (`cortex.yml`) on `main` in Forgejo Actions. This repeats
the source checks and builds the web application. Both workflows run
in a repository-scoped Docker runner labelled `cortex-isolated` with a temporary PostgreSQL
service and no host mounts. Its local image `cortex-ci:1` is built from
`scripts/cortex/Dockerfile.ci` after building the development image in `build/legal/Dockerfile`.
The Mac runner and Docker Desktop must be online. The signed updater is installed with
`scripts/cortex/install.sh` on the configured Mac. Run that installer again after operator changes.

Before installing or refreshing the Mac operator, set up `~/.config/cortex-release/site.json`
outside the checkout with mode 0600. Keep the installer's `host`, optional `identity` (path to
the SSH key) and `config_dir`. Add `public_url` for the HTTPS server origin and `repository`
for the trusted Forgejo HTTPS clone URL ending in `.git`. Store Git credentials in the system
credential helper.

Existing paired installations also require a private server-side `site.json` in the
configured directory. Set `public_url` to the same HTTPS origin and `data_dataset` and
`config_dataset` to the existing ZFS dataset names without the `/mnt/` prefix.
Test with **Check** before a deployment.
The operator stops if configuration is missing or the Git origin differs.

Every five minutes the Mac build agent checks whether local main matches a successful
`cortex.yml` run for a newer version. It prepares the AMD64 images and Developer ID signed Apple silicon app from
that Git archive. It never deploys unattended. Build receipts, hashes, signed ZIPs, previous
app bundles and logs live under `~/Library/Application Support/Cortex Case Updater/`.
The workstation needs its existing Git credential, NAS SSH key, signing identity, Rust, Node,
Python, Docker and the desktop build prerequisites. This is a local distribution channel.
A migration or protocol change requires reviewing and updating the compatibility checks and
rehearsing both copies before enabling that release.

## Recovery checks for paired installations

Before a schema or protocol change, rehearse both directions with synthetic data. Record each
copy's build, schema fingerprint and pairing. Finish imports and edits, drain background jobs
and check the final sync for errors, integrity alerts and conflicts. Take [verified backups](backup-restore.md)
of both databases, their vaults and connected drives. Test the restores in isolation.

### Maintenance window

Keep both copies closed to edits during the upgrade. Use the paired updater described above
for the custom TrueNAS installation. Keep the existing pairing and data directories.

1. Check `/api/health/ready` and `/api/meta` on both copies. Require `up_to_date`, matching
   schema fingerprints and compatible sync protocols. Check the server runtime role with
   `python manage.py setup_db_hardening --check`. Run `python manage.py sync_identity --check`
   and `python manage.py verify_vault` in each installation.
2. Run `python manage.py verify_binder_maps` on each copy to check manifest hashes, leaf counts
   and placements. Stop on a mismatch. Preserve the affected copy and recover from a verified
   complete copy in isolation. Never unlock an incomplete frozen edition.
3. If earlier syncs missed mail links or draft revisions, run `python manage.py sync_replay_links`
   on the originating copy for a count. Add `--queue` to resend locally authored links and
   revisions through normal policy. Run **Sync now** and compare the results. Replay cannot
   restore frozen maps or overwrite nonempty references.
4. In a shared synthetic case, link two permitted items, sync and follow the reverse link on
   the other copy. Unlink, sync twice and check that both files remain and the link stays absent.
   Repeat in the other direction. Review sync results before reopening access.
5. If files synced from a copy that was not yet upgraded show no upload in Evidence › Files, run
   `python manage.py backfill_upload_batches` on either copy, then **Sync now**. It groups files
   with no upload by case, person and import day, and is safe to run again on both copies.

If a check fails, pause writes and sync. Preserve logs and both copies. Review the upgrade result
and [exit codes](#exit-codes) before attempting recovery. A startup failure can follow a successful
migration. Preserve and reconcile any new writes before restoring a backup in isolation.

## Manual update (`scripts/update.sh`)

Run the examples from the repository root. For a checkout that uses the root `.env`,
set `COMPOSE_ENV_FILES="$PWD/.env"` in the environment of the script so Compose can
resolve the variables in the nested Compose files.

```sh
export COMPOSE_ENV_FILES="$PWD/.env"

# Production stack (apps/legal/server/compose.prod.yaml)
scripts/update.sh --pull                # git pull --ff-only, rebuild, upgrade DB safely, restart
scripts/update.sh                       # same, without git pull (after fetching code/images yourself)
scripts/update.sh --check               # read-only check: is a database upgrade needed?
scripts/update.sh -p <project>          # target another compose project (e.g. a rehearsal copy)

# Local development stack (apps/legal/server/compose.yaml)
scripts/update.sh --dev --pull          # git pull --ff-only, rebuild, upgrade DB with restore point, restart
scripts/update.sh --dev --check         # read-only check on the dev stack
```

`scripts/update.sh` runs these steps in order:
1. Optionally runs `git pull --ff-only` (when `--pull` is passed; refuses if the working tree is dirty).
2. Pulls published images and rebuilds locally built images.
3. **Stops `app` and `worker`,** so nothing writes during the upgrade.
4. Runs `python manage.py upgrade` (via the one-shot **`migrate`** service in production, or directly before restarting in `--dev`). `app` and `worker` only start after it **succeeds**, so new code never runs on an old database.
5. Prints the upgrade log and the running version from `/api/meta`.
6. Exits non-zero if the update fails. Check the migration log and [exit codes](#exit-codes) before restarting.

Plain `docker compose --env-file .env -f apps/legal/server/compose.prod.yaml up -d --build` also runs `migrate` first. `scripts/update.sh` is preferred because it stops the old app before the upgrade.

## What `manage.py upgrade` does

1. Takes a database lock, so only one upgrade runs at a time.
2. **Guard:** if the database was used by a *newer* version, it stops and changes nothing (exit 3).
3. **Only if needed:** if no database changes are pending, it finishes in seconds with no restore point.
4. Otherwise it takes a **restore point**: `pg_dump` plus a manifest with versions, row counts, the vault
   file list, schema access rules and the dump's SHA-256. The whole dump is read back before anything
   changes; a dump that is truncated or unreadable stops the upgrade with nothing changed (exit 4).
   Every vault file must be present, and free disk space is checked again, before migrating.
5. Marks the restore point `PENDING` just before migrating. If the upgrade is killed or fails, the next
   run reuses that verified restore point instead of dumping the half-migrated database, and resumes the
   remaining migrations. Pruning never removes a `PENDING` restore point.
6. Applies the migrations, creates the cache table, and re-applies the non-superuser database role and
   row-level security when `POSTGRES_APP_USER` is set.
7. **Verifies:**
   - Django checks;
   - row counts are not lower than at the restore point;
   - row-level security is on for every sensitive table and the runtime role is unprivileged;
   - every vault file exists with the right size.
8. If migration or verification fails, normal startup stops with exit 6 and preserves the restore point and diagnostics. Only isolated recovery tests opt into automatic restore. Run `python manage.py upgrade --restore-pending` to restore the pending restore point without manual SQL; the dump is verified before the schema is replaced.
9. Records successful upgrades in `AppUpgrade` and saves `result.json` in the restore-point folder. A failed migration writes diagnostics without changing the partial database.

The vault is never rewritten. Evidence files are write-once and content-addressed, so the restore point
lists them rather than copying them.

### Exit codes

| Code | Meaning | What to do |
|---|---|---|
| 0 | Up to date, or upgraded | Nothing |
| 1 | (`--check` only) an upgrade is needed | Run `update.sh` |
| 2 | The upgrade failed; the database was **restored**, nothing lost | Keep using the previous version; report the log |
| 3 | The database is from a **newer** version; nothing changed | Install the latest version |
| 4 | Failed before changing anything (e.g. not enough disk space for the restore point) | Fix the cause and run again |
| 5 | The upgrade failed **and** the automatic restore failed | Don't start the app. Restore by hand from the folder named in the message (below) |
| 6 | Migration or verification failed | Keep the site stopped. Preserve the database, logs and restore point for review. Starting again resumes from the same restore point; `upgrade --restore-pending` restores it instead. |

`upgrade --restore-pending` returns 2 when it restored the pending restore point, 4 when no upgrade is
pending, and 5 when the restore point fails verification (the database is left as it is).

### Useful commands

```sh
# Is an upgrade needed? (changes nothing)
COMPOSE_ENV_FILES="$PWD/.env" scripts/update.sh --check

# Version, edition and schema state (no sign-in needed)
docker compose --env-file .env -f apps/legal/server/compose.prod.yaml exec app curl -fsS http://localhost:8000/api/meta

# Quick vault check: every file present with the right size (no hashing). Drop --quick for full SHA-256.
docker compose --env-file .env -f apps/legal/server/compose.prod.yaml exec app python manage.py verify_vault --quick
```

## Restore points

- **Where:** `/vault/restore-points/<UTC stamp>_<from>_to_<to>/` inside the vault volume, or wherever
  `RESTORE_POINT_DIR` points.
- **Contents:**
  - `db.dump` (PostgreSQL custom format);
  - `manifest.json` (versions, schema fingerprint, row counts, vault blob list, `public` schema owner and
    grants);
  - `result.json` (what the upgrade did).
- The app keeps the two newest upgrade restore points and protects pending restores.
- **Not a backup.** They protect the upgrade only. Keep taking regular backups with `scripts/backup.sh` or
  **Settings → Backups**; see [backup-restore.md](backup-restore.md).

**Manual restore after exit 5:** stop `app` and `worker`, then restore `db.dump` into the database as its
owner role (`pg_restore --single-transaction` into an empty `public` schema), then run
`python manage.py verify_vault`. If unsure, restore the last full backup with `scripts/restore.sh` instead.

## Versions

- `apps/legal/VERSION` holds the version shared by the server and desktop app.
- `GET /api/meta` returns `version`, `edition`, `api_version`, `sync_protocol`, `commit` and
  `schema {fingerprint, status}`.
- The schema status is `up_to_date`, `needs_upgrade` or `newer_database`.

## Desktop updates (Tauri 2)

The Cortex Case desktop app (`apps/legal/desktop`) uses `tauri-plugin-updater`
and reads its per-product update manifest at:

```
https://github.com/lcrh1883/kestrel-cortex/releases/latest/download/stable.json
```

- **In-app updates:** open **Settings → General & updates** to check for updates, inspect release notes,
  and install signed updates with **Install and restart**. Signature verification cannot be disabled;
  unsigned updates are refused, and development builds without a configured release public key report
  that updates are disabled.
- **Database safety on launch:** before starting Django (`manage.py serve_desktop --port 0`) and
  `qcluster`, the desktop supervisor runs `manage.py upgrade`. Exit `3` (`newer_database`) or any failed
  upgrade stops startup with a plain-language message and a link to GitHub Releases without touching
  your data folder. After resolving the cause, choose **Restart Cortex Case** on the recovery screen.
  This also works if the local services failed on their first start.
- **Restore after a failed database upgrade:** when `manage.py upgrade` exits 6, the recovery screen
  also shows **Restore data from before the update**. It runs only after a second, confirming click and
  runs `upgrade --restore-pending` against the bundled database. If the updater kept the previous app,
  the result names its location so you can reopen it. Evidence files are not touched.
- **Interrupted replacement:** before replacing the app, the updater checks free space on the app and
  profile volumes, then copies the current app to `DATA_DIR/updates/previous/` and records each step in
  `DATA_DIR/updates/replacement.json`. On the next launch it finishes or rolls back a replacement that
  was cut off. The retained copy is deleted only after the new version's services start. On volumes
  other than APFS, a crash between the two renames can leave the install location empty; open the
  retained copy in `DATA_DIR/updates/previous/` to recover. A version that has already started is not
  rolled back automatically, because it may have upgraded the database; keep the copy and the backup.
- The desktop supervisor disables Python bytecode writes so imports preserve the signature of the
  macOS application bundle.
- **Support bundles:** **Settings → General & updates → Create support bundle** (or the splash screen
  on startup failure) writes `DATA_DIR/logs/support-bundle-<stamp>.zip` containing only desktop logs,
  `/api/meta` (if reachable), and OS/app version metadata — never evidence, vault files, database dumps,
  `.env`, or `desktop-secrets.json`.

### Signing key setup (`TAURI_SIGNING_PRIVATE_KEY`)

1. Generate the per-product updater keypair once:
   ```sh
   npx --prefix apps/legal/desktop tauri signer generate -w ~/.tauri/cortex-case-legal.key
   ```
2. Store the private key in GitHub Actions secret `TAURI_SIGNING_PRIVATE_KEY` (and optional passphrase
   in `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`), plus an offline backup in a password manager. **If the
   private key is lost, installed desktop apps cannot verify future updates.**
3. Set the matching public key in GitHub Actions variable `TAURI_UPDATER_PUBKEY` (and/or
   `apps/legal/desktop/src-tauri/tauri.conf.json` → `plugins.updater.pubkey`).

### Release workflow (`.github/workflows/release-legal.yml`)

The standalone GitHub channel uses `legal/v<VERSION>` tags. It builds the web app and
checks Rust on all three operating systems. The Apple silicon job stages the web app,
backend, Python, PostgreSQL and tools, then exercises the packaged runtime on temporary
data. Windows and Linux run shell builds only until they have runtime packaging.

A tag release requires signing keys and successful server image builds. It publishes
the Mac installer, signed updater, `stable.json` and `SHA256SUMS.txt` on the GitHub Release.
The standalone updater reads the manifest from the latest release. Older installations
configured for GitHub Pages need a manual upgrade to switch channels. Manual
`workflow_dispatch` runs build checks without publishing a release or images.

### Qualifying an upgrade between Mac bundles

Run the packaged runtime test on Apple silicon with two extracted apps, earlier version first.
It uses a temporary profile and local database port. Leave vault, backup, agent and restore-point
directory overrides unset. Neither app needs to be installed.

```sh
CASEORG_UPGRADE_TEST_FROM="/path/to/previous/Cortex Case.app" \
CASEORG_UPGRADE_TEST_TO="/path/to/candidate/Cortex Case.app" \
cargo test --locked --manifest-path apps/legal/desktop/src-tauri/Cargo.toml \
  --test desktop_upgrade -- --ignored --nocapture
```

The test starts the previous bundle's backend and PostgreSQL, seeds synthetic cases and files, then
starts the candidate on the same profile. It checks the replica and case UUIDs, case data, vault
verification, web entry point, readiness and applied schema. Set `CASEORG_UPGRADE_TEST_STAGED` to
a separate temporary app layout to exercise an additional staged backend after the two bundles.
Record that phase separately from the packaged results. This test starts the runtime directly. Interactive desktop startup needs a separate check.

### Rehearsing signed Mac replacement

Use a trusted extracted previous app, the new signed package and the public key distributed for that
publisher. Leave `CASEORG_UPGRADE_TEST_TO` and `CASEORG_UPGRADE_TEST_STAGED` unset. Run from the repository
root using the desktop crate’s default debug target directory.

```sh
manifest=apps/legal/desktop/src-tauri/Cargo.toml
cargo build --locked --manifest-path "$manifest" --example signed_desktop_swap
CASEORG_UPGRADE_TEST_FROM="/path/to/previous/Cortex Case.app" \
CASEORG_UPGRADE_TEST_PACKAGE="/path/to/CORTEX-CASE-0.10.8.cortexmac" \
CASEORG_UPGRADE_TEST_PUBKEY="/path/to/desktop.key.pub" \
cargo test --locked --manifest-path "$manifest" --test desktop_upgrade -- --ignored --nocapture
```

The rehearsal creates a backup of the synthetic profile and verifies it with a dry-run restore.
It stops the old runtime, copies the prior app to a private temporary directory, and uses the same
offline signature and version checks and Tauri installation code as Settings. It checks the replaced
bundle with `codesign`, runs the new app's package preflight and checks the existing profile on restart.
The example refuses targets outside a child of the user's macOS temporary directory. The publisher
signature on the update package is separate from Apple Developer ID signing and notarization.

If replacement and automatic rollback both fail, keep the previous app at the recovery path shown by
the updater. Quit Cortex Case and restore that bundle before restarting. Preserve the data backup.

## Development stack

The dev stack (`compose.yaml`) still runs plain `migrate` on start and takes no restore points. Use
`python manage.py upgrade --no-restore-point` only in development; it refuses unless `DJANGO_DEBUG=1`.
