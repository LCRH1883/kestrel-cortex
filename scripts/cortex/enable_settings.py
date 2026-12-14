"""One-time trusted TrueNAS provisioning, invoked only by a confirmed local installer."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

FILES = {'server_agent.py', 'installer.py', 'nas_connection.py', 'package.py', 'nas.sh', 'publisher.pem'}
UNIT = 'cortex-case-settings'


def provision(config, files):
    if (not re.fullmatch(r'/mnt/[a-zA-Z0-9_./-]+', str(config)) or config.resolve() != config
            or config.stat().st_uid != 0 or config.stat().st_mode & 0o022 or set(files) != FILES):
        raise ValueError('Expected private site configuration and trusted installer files.')
    folder = config / 'settings-updater'
    folder.mkdir(exist_ok=True, mode=0o700)
    if folder.is_symlink() or folder.stat().st_uid != 0 or folder.stat().st_mode & 0o077:
        raise ValueError('Untrusted service path.')
    key = folder / 'publisher.pem'
    if key.exists() and key.read_text() != files[key.name]:
        raise ValueError('The trusted publisher has changed.')
    for name in FILES:
        with tempfile.NamedTemporaryFile(dir=folder, mode='w', delete=False) as tmp:
            tmp.write(files[name])
        os.replace(tmp.name, folder / name)
    command = ['systemd-run', '--collect', '--unit=' + UNIT, '--property=Restart=on-failure',
               '/usr/bin/python3', '-EB', str(folder / 'server_agent.py')]
    task = dict(type='COMMAND', command=' '.join(command), when='POSTINIT', enabled=True)
    tasks = json.loads(subprocess.check_output(['midclt', 'call', 'initshutdownscript.query']))
    if not any(all(row.get(k) == v for k, v in task.items()) for row in tasks):
        subprocess.check_output(['midclt', 'call', 'initshutdownscript.create', json.dumps(task)])
    if subprocess.run(['systemctl', 'is-active', '--quiet', UNIT]).returncode == 0:
        subprocess.run(['systemctl', 'restart', UNIT], check=True)
    else:
        subprocess.run(command, check=True)
    for _ in range(15):
        time.sleep(1)
        if subprocess.run(['docker', 'exec', 'ix-cortex-case-app-1', 'test', '-S',
                           '/backups/.cortex-update.sock']).returncode == 0:
            subprocess.run(['systemctl', 'is-active', '--quiet', UNIT], check=True)
            return
    raise RuntimeError('Settings updater failed to start.')


if __name__ == '__main__':
    provision(Path(os.environ['CORTEX_CONFIG_DIR']), json.load(sys.stdin))
