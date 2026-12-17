"""Build the desktop zipapp from an explicit list of runtime files."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

root = Path(__file__).resolve().parent
modules = ('calibration orbit packages3d pcb_view machine grbl machine_jobs machine_controls machine_link machine_view toolbar context_menu main panel bom assembly storage comparison revisions '
           'cam fabrication board boardview connectivity dialogs project drawing workspace')
files = [root / (name+'.py') for name in modules.split()]
files += [root/'style.qss', root/'LICENSE', root/'icons/LICENSE']
files += sorted((root/'icons').glob('*.svg'))
target = root/'PCB-Workshop.pyz'
with target.open('wb') as stream:
    stream.write(b'#!/usr/bin/python3\n')
    with ZipFile(stream, 'w') as bundle:
        bundle.writestr(ZipInfo('__main__.py'), 'from main import run\nrun()\n')
        for path in files:
            bundle.writestr(ZipInfo(path.relative_to(root).as_posix()),
                            path.read_bytes(), compress_type=ZIP_DEFLATED)
target.chmod(0o755)
