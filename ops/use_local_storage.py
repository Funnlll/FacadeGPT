"""Apply the local-only storage configuration on the Hong Kong server."""
from pathlib import Path
import subprocess

env_path = Path('/etc/facadegpt/facadegpt.env')
lines = env_path.read_text().splitlines()
overrides = {'OSS_BUCKET': '""', 'OSS_DB_SYNC_ON_WRITE': '"0"'}
lines = [line for line in lines if line.partition('=')[0] not in overrides]
env_path.write_text('\n'.join(lines + [f'{key}={value}' for key, value in overrides.items()]) + '\n')
root = Path('/opt/facadegpt/current').resolve()
store = root / 'backend/services/oss_store.py'
text = store.read_text()
needle = 'def _get_bucket():\n    global _bucket\n'
guarded = needle + '    if not OSS_ENABLED:\n        return None\n'
if guarded not in text:
    if needle not in text:
        raise RuntimeError('OSS entry point changed; refusing an unexpected edit')
    store.write_text(text.replace(needle, guarded, 1))
deploy = root / 'ops/deploy_release.sh'
text = deploy.read_text()
text = text.replace('sudo systemctl enable --now facadegpt-backup.timer', 'sudo systemctl disable --now facadegpt-backup.timer')
deploy.write_text(text)
subprocess.run(['systemctl', 'disable', '--now', 'facadegpt-backup.timer'], check=True)
subprocess.run(['systemctl', 'stop', 'facadegpt-backup.service'], check=True)
print('OSS_BUCKET cleared; OSS access disabled; backup timer disabled', flush=True)
