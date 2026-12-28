"""Local Mac operator for a paired Cortex installation. Never print raw subprocess output."""
import base64, datetime, fcntl, hashlib, json, os, pathlib, plistlib, re
import subprocess, sys, time, urllib.request

from nas_connection import remote_command

Path = pathlib.Path
HERE = Path(__file__).resolve().parent
HOME = Path.home()
SUPPORT = HOME / 'Library/Application Support'
ROOT = SUPPORT / 'Cortex Case Updater'
DATA = SUPPORT / 'Cortex Case'
APP = Path('/Applications/Cortex Case.app')
SITE = HOME/'.config/cortex-release/site.json'
SSH, BASE, REPO = [], '', ''
LEGACY = ['sha256:aa25f5dcc82214c15a7a8a4cf4516e7692da8669cf67d1354747533cf2531d9a',
          'sha256:adc787cd931fb0ef258743e5b3f136e7d45ade15339e26422142aad7b89f91c8']
# Reviewed schema for each release line, newest first. Add a row with every reviewed migration set.
SCHEMAS = [((0,18,0),'s-294-66e156'), ((0,17,0),'s-293-b43721'), ((0,16,0),'s-291-fcb17d'), ((0,15,0),'s-269-755172'), ((0,14,0),'s-258-94e2b7'), ((0,13,0),'s-257-e17704'), ((0,12,0),'s-256-282bf7'), ((0,11,0),'s-254-d5c132'), ((0,10,10),'s-244-3b3441'), ((0,10,7),'s-215-a87087'), ((0,10,4),'s-206-8f0532'), ((0,10,3),'s-205-95f6ee'), ((0,10,2),'s-204-c47d46'), ((0,9,26),'s-203-1eab82'), ((0,9,25),'s-196-2e0dcd'), ((0,9,24),'s-192-f6361c'), ((0,9,23),'s-187-921f36'), ((0,0,0),'s-181-cb41c5')]
SCHEMA = {'status':'up_to_date','fingerprint':SCHEMAS[0][1]}
REVIEWED_MIGRATIONS = '255f4a30f0585b2ef783cdda7160c72c258f4c97'
STAMP = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
LOG = ROOT/'history.log'
os.umask(0o077)

# Only operator-authored status goes to the embedded Mac panel. No command output,
# credentials, sync identifiers or case records are included.
panel = None
panel_file = 'panel.json'

def report(**fields):
    if panel is None: return
    panel.update(fields)
    tmp = ROOT / ('panel-%s.tmp' % os.getpid())
    try:
        tmp.write_text(json.dumps(panel))
        tmp.replace(ROOT / panel_file)
    except OSError:
        # Loss of progress reporting must never interrupt a deployment.
        pass

def note(msg):
    print(msg,flush=True)
    report(message=msg)
    with LOG.open('a') as stream:
        print(STAMP,msg,file=stream)

def require(ok, message):
    if not ok:
        raise RuntimeError(message)

def configure(path):
    """Pin the trusted origin independently of the checkout before looking up credentials."""
    global SSH, BASE, REPO
    try:
        site = json.loads(path.read_text())
        ssh = remote_command(site)
        base = site['public_url']
        repo = site['repository']
        origin = r'https://[a-zA-Z0-9][a-zA-Z0-9.-]*(?::[0-9]+)?'
        project = r'/[a-zA-Z0-9_][a-zA-Z0-9_.-]*'
        if not re.fullmatch(origin, base) or not re.fullmatch(origin + project * 2 + r'\.git', repo):
            raise ValueError()
    except (OSError, ValueError, KeyError, TypeError):
        raise RuntimeError('Check the local updater settings in ~/.config/cortex-release/site.json.') from None
    SSH, BASE, REPO = ssh, base, repo


def run(*args, data=None, env=None, timeout=180):
    p = subprocess.run(args,input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,timeout=timeout)
    require(p.returncode==0, f'{Path(args[0]).name} failed (exit {p.returncode}).')
    return p.stdout.decode().strip()

def git(*args):
    return run('git',*args)

def nas(*args):
    require(SSH, "Configure the NAS connection before running an operation.")
    p = subprocess.run([*SSH,'bash','-s','--',*args],input=(HERE/'nas.sh').read_bytes(),
                       stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if p.returncode==255 and b'No route to host' in p.stderr:
        raise RuntimeError('Cannot reach TrueNAS. Check your connection and allow Local Network access for Cortex Case in System Settings.')
    lines = p.stdout.decode().strip()
    if args[0]!='status' or p.returncode:
        for line in lines.splitlines():
            if line.startswith(('NAS ','Verified NAS','Another update')):
                note(line)
    require(p.returncode==0, f'NAS {args[0]} failed (exit {p.returncode}). Check state, lock, services and private diagnostics.')
    return lines.split()

def version(v):
    require(re.fullmatch(r'\d+\.\d+\.\d+',v),'Invalid release version.')
    return tuple(map(int,v.split('.')))

def published():
    require(git('remote','get-url','origin').removesuffix('/')==REPO,'Unexpected Git origin.')
    sha = git('ls-remote','--exit-code','origin','refs/heads/main').split()[0]
    require(re.fullmatch('[0-9a-f]{40}',sha),'Invalid main revision.')
    if subprocess.call(['git','cat-file','-e',sha+'^{commit}'],stderr=subprocess.DEVNULL):
        git('fetch','--no-tags','origin',sha)
    return sha,git('show',sha+':apps/legal/VERSION')

def approved(sha):
    host, project = REPO.removeprefix('https://').removesuffix('.git').split('/', 1)
    cred = run('git','credential','fill',data=f'url={REPO}\n\n'.encode())
    f=dict(line.split('=',1) for line in cred.splitlines() if '=' in line)
    auth=base64.b64encode((f['username']+':'+f['password']).encode()).decode()
    req=urllib.request.Request(f'https://{host}/api/v1/repos/{project}/actions/runs',
                               headers={'Authorization':'Basic '+auth})
    with urllib.request.urlopen(req,timeout=20) as resp:
        runs=json.load(resp)['workflow_runs']
    return next((r['status'] for r in runs if r['workflow_id']=='cortex.yml' and
                 r['commit_sha']==sha and r['prettyref'] in ('main','refs/heads/main')),'pending')

def expected_schema(release):
    v = version(release)
    return {'status':'up_to_date','fingerprint':next(f for first,f in SCHEMAS if v >= first)}

def metadata(base):
    with urllib.request.urlopen(base+'/api/health/ready',timeout=6) as r:
        require(r.status==200 and json.load(r)['ok'],'Readiness failed.')
    with urllib.request.urlopen(base+'/api/meta',timeout=6) as r:
        m=json.load(r)
    expected = expected_schema(m['version'])
    require(m['schema']==expected and m['sync_protocol']==2,'Schema or protocol requires a reviewed migration.')
    return m

def local():
    pid=(DATA/'django.pid').read_text().strip()
    require(pid.isdigit(),'Invalid desktop process.')
    line=run('lsof','-nP','-a','-p',pid,'-iTCP','-sTCP:LISTEN','-Fn')
    port=re.search(r'n127\.0\.0\.1:(\d+)',line)
    require(port,'Desktop API unavailable.')
    return metadata('http://127.0.0.1:'+port[1])

def wait_mac():
    for i in range(90):
        try: return local()
        except (OSError,RuntimeError,ValueError): time.sleep(2)
    raise RuntimeError('Desktop did not become ready. Check Cortex Case logs.')

def db(tool,*args):
    env=dict(os.environ,PGPASSWORD=json.loads((DATA/'desktop-secrets.json').read_text())['postgres_password'])
    return run(APP/'Contents/Resources/postgres/bin'/tool,'-h','127.0.0.1','-p','54329',
               '-U','caseorg','-d','caseorg_legal',*args,env=env,timeout=600)

def paired():
    return db('psql','-AtXc',"select status,extract(epoch from last_synced_at)::bigint from sync_syncpeer where id=1").split('|')

def day(moment):
    """'2026-12-26T16:00:00+00:00' as this Mac's date and time."""
    return datetime.datetime.fromisoformat(moment).astimezone().strftime('%d %b %Y, %H:%M')

def sync_pause():
    """The pause a person set in Settings > Sync as [since, until, by], or None. Older apps have no such columns."""
    raw = db('psql','-AtXc',"select to_jsonb(p)->>'paused_at',to_jsonb(p)->>'paused_until',to_jsonb(p)->>'paused_by_id' "
             "from sync_syncpeer p where id=1 and to_jsonb(p)->>'paused_at' is not null "
             "and coalesce((to_jsonb(p)->>'paused_until')::timestamptz > now(), true)")
    if not raw: return None
    pause = raw.split('|')
    moment = r'\d{4}-\d\d-\d\dT[\d:.]+[+-]\d\d:\d\d'
    require(len(pause)==3 and re.fullmatch(moment,pause[0]) and re.fullmatch(moment+'|',pause[1])
            and re.fullmatch(r'\d*',pause[2]),'Unexpected sync pause. Resume sync in Settings and run the check again.')
    return pause

def pause_words(pause):
    return 'Sync is paused until '+(day(pause[1]) if pause[1] else 'someone resumes it')+'.'

def agreed(pause):
    """Whether the last check already told the person that updating lifts this pause for a while."""
    seen = ROOT/'pause-seen'
    return pause is None or (seen.exists() and seen.read_text()==pause[0])

def resume_sync():
    db('psql','-v','ON_ERROR_STOP=1','-AtXc',
       'update sync_syncpeer set paused_at=null,paused_until=null,paused_by_id=null where id=1')

def pause_again(pause):
    """Put the person's pause back as it was, unless its time has passed or they chose something else meanwhile."""
    since,until,by = pause
    values = "paused_at='%s',paused_until=%s,paused_by_id=%s" % (since, "'%s'"%until if until else 'null', by or 'null')
    try:
        db('psql','-v','ON_ERROR_STOP=1','-AtXc','update sync_syncpeer set '+values+' where id=1 and paused_at is null'
           +(" and '%s'::timestamptz > now()"%until if until else ''))
        if sync_pause(): note('Sync is paused again, as it was before the update.')
    except Exception:
        # The app may be closed after a failed update. Never hide that failure behind this one.
        note('Sync could not be paused again. Open Cortex Case and pause it in Settings, Sync.')

def fresh_sync(start, message):
    for _ in range(110):
        status,when=paired()
        if status=='synced' and when and int(when)>=int(start): return
        time.sleep(2)
    raise RuntimeError(message)

def retain_desktop_backups(latest):
    """Only rotate the paired updater's complete dump and vault directories."""
    import shutil
    folder = DATA / 'backups'
    if folder.is_symlink():
        return
    copies = sorted(p for p in folder.iterdir() if re.fullmatch(r'before-update-\d{8}T\d{6}Z', p.name))
    if len(copies) <= 2 or copies[-1] != latest:
        return
    for p in copies:
        if (p.is_symlink() or not p.is_dir() or {x.name for x in p.iterdir()} != {'desktop.dump','vault'}
                or any(x.is_symlink() for x in p.iterdir()) or not (p/'vault').is_dir()
                or not (p/'desktop.dump').is_file()):
            return
    for p in copies[-2:]:
        run(APP/'Contents/Resources/postgres/bin/pg_restore','--file=/dev/null',p/'desktop.dump',timeout=600)
    def members(p):
        vault = p/'vault'
        return {(f.relative_to(vault), f.stat().st_size) for f in vault.rglob('*') if f.is_file()}
    covered = members(copies[-1]) | members(copies[-2])
    for p in copies[:-2]:
        if members(p) <= covered:
            shutil.rmtree(p)

def backup():
    path=DATA/'backups'/('before-update-'+STAMP)
    path.mkdir(mode=0o700,parents=True)
    dump=path/'desktop.dump'
    db('pg_dump','-Fc','-f',str(dump))
    run(APP/'Contents/Resources/postgres/bin/pg_restore','--list',dump)
    run('cp','-cR',DATA/'vault',path/'vault',timeout=900)
    note('Verified Mac dump and copied vault to '+str(path))
    try:
        retain_desktop_backups(path)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        note('Older backups kept. Check the Mac backup folder.')

def check_source(sha):
    protocol=git('show',sha+':core/caseorg_core/platform/version.py')
    require(re.search(r'^SYNC_PROTOCOL = 2\b',protocol,re.M),'Protocol change needs review.')
    git('cat-file','-e',sha+':core/caseorg_core/documents/migrations/0015_evidence_links.py')
    diff=git('diff','--name-only',REVIEWED_MIGRATIONS,sha,'--','**/migrations/*.py')
    require(not diff,'New migrations require a reviewed rollout.')

def guard(server,desktop,ids,sha,target):
    check_source(sha)
    require(server['edition']=='server' and desktop['edition']=='desktop','Wrong installation.')
    require(version(target)>=max(version(server['version']),version(desktop['version'])),'Refusing a downgrade.')
    if ids==LEGACY:
        require(server['version']=='0.9.17' and version(target)>version('0.9.17'),'Unexpected legacy version.')
        ancestor='de2413612f54ead63c5a26d3d8c9392d5ad36351'
    else:
        ancestor=server['commit']
        require(re.fullmatch('[0-9a-f]{40}',ancestor),'Unknown server revision.')
        receipt=ROOT/ancestor/'release.json'
        require(receipt.exists() and json.loads(receipt.read_text())['images']==ids,'Installed images differ from the release receipt.')
    git('merge-base','--is-ancestor',ancestor,sha)
    if ancestor!=sha:
        require(version(target)>version(server['version']),'Publish a newer version before updating.')
    if desktop['commit']!=sha and desktop['version']!='0.9.17':
        require(re.fullmatch('[0-9a-f]{40}',desktop['commit']),'Unknown Mac revision.')
        git('merge-base','--is-ancestor',desktop['commit'],sha)
        require(version(target)>version(desktop['version']),'Mac already has this version from a different commit.')

def refs(sha):
    return ['ghcr.io/lcrh1883/caseorg-legal-'+role+':'+sha[:12] for role in ('server','web')]

def docker_ready():
    def running():
        return subprocess.call(['docker','info'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)==0
    if running(): return
    note('Starting Docker Desktop…')
    run('open','-g','-a','Docker')
    for _ in range(60):
        time.sleep(2)
        if running(): return
    raise RuntimeError('Docker Desktop did not become ready.')

def prepare(sha,target):
    docker_ready()
    folder=ROOT/sha
    receipt=folder/'release.json'
    app=folder/APP.name
    if not receipt.exists():
        git('merge-base','--is-ancestor',git('rev-parse','refs/heads/main'),sha)
        note('Building signed Mac app and AMD64 images for '+target+'. This may take several minutes.')
        if folder.exists(): folder.rename(ROOT/(sha+'.incomplete-'+STAMP))
        with (ROOT/'build.log').open('w') as out:
            p=subprocess.run(['bash',HERE/'build.sh',sha,folder],stdout=out,stderr=subprocess.STDOUT)
        require(p.returncode==0,'Build failed. See private build.log. Installed apps are unchanged.')
        images=[(folder/(role+'.id')).read_text().strip() for role in ('server','web')]
        receipt.write_text(json.dumps(dict(version=target,commit=sha,images=images,local_ids=[(folder/(r+".local")).read_text().strip() for r in ("server","web")],schema=SCHEMA,protocol=2,
            mac_sha256=(folder/'SHA256SUMS').read_text().split()[0]),indent=2))
    record=json.loads(receipt.read_text())
    require(record['version']==target and record['commit']==sha,'Release receipt mismatch.')
    with (folder/'Cortex Case.zip').open('rb') as f:
        require(hashlib.file_digest(f,'sha256').hexdigest()==record['mac_sha256'],'Archive checksum mismatch.')
    run('codesign','--verify','--deep','--strict','-R=anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists',app)
    require(plistlib.loads((app/'Contents/Info.plist').read_bytes())['CFBundleShortVersionString']==target,'Mac version mismatch.')
    for ref,expected in zip(refs(sha),record['local_ids'],strict=True):
        ident=run('docker','image','inspect','--format','{{.Id}} {{.Architecture}} {{index .Config.Labels "org.opencontainers.image.revision"}}',ref)
        require(ident==expected+' amd64 '+sha,'Image checksum or revision mismatch.')
    return app,record['images']

def quit_mac():
    run('osascript','-e','tell application id "com.kestrelcortex.case" to quit')
    for _ in range(60):
        if subprocess.call(['pgrep','-x','cortex-case'],stdout=subprocess.DEVNULL)==1 and not (DATA/'db/postmaster.pid').exists(): return
        time.sleep(1)
    raise RuntimeError('Desktop has not finished quitting. NAS unchanged.')

def update(sha,target,info,server,desktop):
    pause=sync_pause()
    if pause is None:
        return install(sha,target,info,server,desktop)
    require(agreed(pause),'Sync was paused after the last check. Check for updates again.')
    # Both copies must be in step before and after. What waited here goes up first, before the backups.
    note('Resuming sync for the update. It is paused again afterwards.')
    start=time.time()
    resume_sync()
    try:
        fresh_sync(start,'Sync was resumed for the update but did not finish. No installation changed. '
                         'Look at Settings, Sync.')
        install(sha,target,info,server,desktop)
    finally:
        pause_again(pause)

def install(sha,target,info,server,desktop):
    app,images=prepare(sha,target)
    if server['commit']!=sha:
        note('Sending verified images to TrueNAS.')
        # Share the TrueNAS update lock with browser installs during image transfer.
        import shlex
        load = shlex.join(['bash','-c',(HERE/'nas.sh').read_text(),'--','package-status','--load',
                          server['version'],server['commit'],info[3],*info[1:3]])
        with subprocess.Popen(['docker','save','--platform','linux/amd64',*refs(sha)],stdout=subprocess.PIPE) as p:
            q=subprocess.run([*SSH,load],stdin=p.stdout,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            p.stdout.close()
            require(p.wait()==0 and q.returncode==0,'Image transfer failed.')
    require(published()==(sha,target) and approved(sha)=='success','Published release changed. Check again.')
    require(nas('status')==info and local()==desktop and metadata(BASE)==server,'Installation changed. Check again.')
    for _ in range(25):
        if paired()[0]=='synced': break
        time.sleep(2)
    else: raise RuntimeError('Wait for a successful sync before updating.')
    backup()
    require(paired()[0]=='synced','Sync changed while backing up. Run the update again when it finishes.')
    stage=ROOT/('install-'+STAMP)
    stage.mkdir()
    run('ditto',app,stage/APP.name)
    run('codesign','--verify','--strict','--deep',stage/APP.name)
    require(published()==(sha,target),'Published release changed. Run the check again.')
    note('Quitting Cortex Case and starting the maintenance window.')
    quit_mac()
    if server['commit']!=sha:
        nas('deploy',sha,target,info[3],*info[1:3],*images)
    try:
        require(metadata(BASE)['commit']==sha,'Server revision does not match.')
        APP.rename(stage/'previous.app')
        (stage/APP.name).rename(APP)
        note('Launching the updated Mac app and waiting for a new sync.')
        start=time.time()
        run('open','-g',APP,*(['--args','--show-updates'] if panel is not None else []))
        after=wait_mac()
        require(after['version']==target and after['commit']==sha,'Desktop revision does not match.')
        fresh_sync(start,'No successful fresh sync after installation.')
        require(nas('status')==['RUNNING',*images,info[3]],'Final pairing or image mismatch.')
    except Exception:
        try:
            nas('stop')
        finally:
            if (DATA/'django.pid').exists():
                quit_mac()
        raise
    note('Both installations verified at '+target+'. Fresh sync completed and pairing preserved.')

def main(action, expected=None):
    ROOT.mkdir(mode=0o700,exist_ok=True)
    with (ROOT/'operator.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise RuntimeError('An update or build is in progress. See the update log.')
        return locked_operation(action,expected)

def locked_operation(action,expected):
    saved=ROOT/'last-good.json'
    if action=='auto':
        sha,target=published()
        if (ROOT/sha/'release.json').exists() or git('rev-parse','refs/heads/main')!=sha: return
        installed=plistlib.loads((APP/'Contents/Info.plist').read_bytes())['CFBundleShortVersionString']
        if version(target)<=version(installed) or approved(sha)!='success': return
        check_source(sha)
        if (ROOT/(sha+'.failed')).exists(): return
        try: prepare(sha,target)
        except Exception:
            (ROOT/(sha+'.failed')).touch()
            raise
        note('Signed build ready for installation. '+target)
        return
    info=nas('status')
    if info==['STOPPED']:
        report(stopped=True)
        require(action=='restart' and saved.exists(),'NAS stopped. Check the last update log before restarting.')
        state=json.loads(saved.read_text())
        nas('restart','restart',state['version'],*state['expected'])
        info=nas('status')
        require(info[1:]==state['expected'][1:]+state['expected'][:1],'Restarted images changed.')
        report(stopped=False)
        note('NAS restarted and verified.')
        return
    require(len(info)==4 and info[0]=='RUNNING','Unexpected NAS status.')
    server=metadata(BASE)
    report(server=server['version'])
    note('NAS   '+server['version']+'   •   Ready   •   Database up to date')
    state=dict(version=server['version'],expected=[info[3],*info[1:3]])
    if action=='restart':
        nas('restart','restart',state['version'],*state['expected'])
        require(nas('status')==info,'Server changed on restart.')
        report(stopped=False)
        note('NAS restarted and verified.')
        return
    if not (DATA/'django.pid').exists() and action in ('backup','update'):
        run('open','-g',APP)
    if action=='backup':
        wait_mac()
        backup()
        nas('backup')
        note('Both backups verified. See update history for the saved locations.')
        return
    sha,target=published()
    version(target)
    if expected is not None:
        require(sha==expected,'The published release changed. Check for updates again.')
    status=approved(sha)
    report(target=target,sha=sha,ci=status)
    note('Published   '+target+'   •   '+sha[:12]+'   •   CI '+status)
    if action=='check' and not (DATA/'django.pid').exists():
        v=plistlib.loads((APP/'Contents/Info.plist').read_bytes())['CFBundleShortVersionString']
        report(desktop=v)
        note('Desktop   '+v+'   •   Closed')
        if status=='success' and version(target)>version(v) and version(target)>=version(server['version']):
            # The live desktop revision and pairing are checked after opening
            # the app, before an update can reach backups or maintenance.
            check_source(sha)
            report(available=True)
            note('A newer release is available. The Mac will open to verify sync before installation.')
        return
    desktop=wait_mac()
    sync=paired()[0]
    pause=sync_pause()
    report(desktop=desktop['version'],sync='paused' if pause else sync)
    note('Desktop   '+desktop['version']+'   •   Sync '+sync+'   •   Protocol 2')
    # A push to main doesn't publish another release of an installed version.
    # This read-only case still verifies the installed pair and its ancestry.
    installed=server['commit']
    if (action=='check' and installed==desktop['commit'] and installed!=sha
            and server['version']==desktop['version']==target):
        guard(server,desktop,info[1:3],installed,target)
        git('merge-base','--is-ancestor',installed,sha)
        saved.write_text(json.dumps(state))
        report(current=True,available=False,sha=installed,ci='No newer release')
        note('Both installations are current at '+target+' ('+installed[:12]+'). No newer version published.')
        return
    guard(server,desktop,info[1:3],sha,target)
    saved.write_text(json.dumps(state))
    if server['commit']==desktop['commit']==sha:
        require(server['version']==desktop['version']==target,'Installed version mismatch.')
        report(current=True)
        note('Both installations are current.')
        return
    require(status=='success','Waiting for successful Forgejo checks. No installation changed.')
    if action=='check':
        report(available=True)
        if pause:
            (ROOT/'pause-seen').write_text(pause[0])
            note('Update available. '+pause_words(pause)+' Updating resumes sync for the update, sends what is waiting, '
                 'and pauses it again afterwards. Save your work before updating.')
        else:
            note('Update available. Save your work before updating.')
        return
    require(action=='update','Unknown action.')
    update(sha,target,info,server,desktop)
    report(desktop=target,server=target,sync='paused' if sync_pause() else 'synced',current=True)
    saved.write_text(json.dumps(dict(version=target,expected=[info[3],*nas('status')[1:3]])))

def run_panel(action, expected):
    global panel
    panel = dict(action=action, started=STAMP, status='running')
    report(message='Checking the installation…')
    require(action in ('check','backup','restart','update'),'Unsupported operation.')
    if action=='update':
        require(re.fullmatch(r'[0-9a-f]{40}',expected or ''),'Check for updates before installing.')
    main(action,expected)
    report(status='done')

if __name__=='__main__':
    try:
        configure(SITE)
    except RuntimeError as exc:
        sys.exit(str(exc))
    if sys.argv[1:] == ['--check-config']:
        sys.exit(0)
    try:
        if sys.argv[1]=='--recovery-check':
            panel_file='recovery.json'
            run_panel('check',None)
        elif sys.argv[1]=='--panel':
            run_panel(sys.argv[2],sys.argv[3] if len(sys.argv)>3 else None)
        else:
            main(sys.argv[1])
    except Exception as exc:
        note(str(exc) if type(exc) is RuntimeError else 'Operation failed ('+type(exc).__name__+'). Check the connection and update logs.')
        report(status='failed')
        sys.exit(1)
