# Windows onedir spec; native TLS backend and generated product identity.
import json
import os
from pathlib import Path
from runpy import run_path
from PyInstaller.utils.hooks import copy_metadata

project=Path(SPECPATH).parent
if os.name != 'nt':
    raise RuntimeError('Build this spec on Windows with a Windows Python environment.')
store_build = os.environ.get('CURVE_WINDOWS_STORE') == '1'
write_version = run_path(str(project/'tools/windows_version.py'))['write_version_resource']
if store_build:
    from PyInstaller.config import CONF
    store_work = Path(CONF['workpath'])
    version_resource = write_version(project, store=True, destination=store_work/'windows_store_version.txt')
else:
    version_resource = write_version(project)
run_path(str(project/'src/tailor/windows_branding.py'))['write_windows_ico'](
    project/'src/tailor/resources/curve-light.png', project/'packaging/Curve.ico')
# The editable installation in the build environment can point to another
# checkout. Collect resources from the same source directory used by Analysis.
resources = project / 'src/tailor/resources'
template_directory = resources / 'drawing-templates'
presets = json.loads((template_directory / 'presets.json').read_text(encoding='utf-8'))
if not (template_directory / 'palettes.json').is_file():
    raise FileNotFoundError(template_directory / 'palettes.json')
for preset in presets:
    preview = template_directory / (preset['id'] + '.png')
    if not preview.is_file():
        raise FileNotFoundError(preview)
data = copy_metadata('tailor')
data += [
    (str(path), str(Path('tailor/resources') / path.parent.relative_to(resources)))
    for path in sorted(resources.rglob('*'))
    if path.is_file() and path.suffix not in {'.py', '.pyc', '.pyo'}
]
for name,dest in [('LICENSE','licenses'),('packaging/Curve.ico','.'),('output/pdf/Curve-置信带与预测带指南-0.5.pdf','docs'),('output/pdf/Curve-功能手册-alpha.27.pdf','docs'),('docs/physicsplot/TRIAL.md','docs'),('docs/physicsplot/Curve-功能手册-alpha.27.md','docs')]:
    data.append((str(project/name),dest))
excludes = ['tkinter','PyQt5','PyQt6','PySide2','IPython','pytest','briefcase']
if store_build:
    identity = run_path(str(project/'src/tailor/version.py'))
    marker = store_work / identity['STORE_BUILD_MARKER']
    marker.touch()
    data.append((str(marker), '.'))
    excludes.append('tailor.update_check')
else:
    excludes.append('tailor.store_update')
a=Analysis([str(project/'tools/windows_entry.py')],pathex=[str(project/'src')],binaries=[],datas=data,hiddenimports=['matplotlib.backends.backend_pdf','matplotlib.backends.backend_svg','openpyxl','xlrd','mpl_toolkits.mplot3d'],hookspath=[],hooksconfig={'matplotlib':{'backends':['Agg','QtAgg']}},runtime_hooks=[],excludes=excludes,noarchive=False)
# Qt's OpenSSL hook searches the builder's PATH. The Windows app deliberately
# uses Schannel, so do not ship an unrelated PATH-discovered OpenSSL runtime.
# CPython's own libssl-3.dll/libcrypto-3.dll remain available to Python ssl.
a.binaries = [entry for entry in a.binaries if Path(entry[0]).name.lower() not in
              {'qopensslbackend.dll', 'libssl-3-x64.dll', 'libcrypto-3-x64.dll'}]
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='Curve',debug=False,strip=False,upx=False,console=os.environ.get('CURVE_WIN_CONSOLE')=='1',icon=str(project/'packaging/Curve.ico'),version=str(version_resource))
mcp=EXE(pyz,a.scripts,[],exclude_binaries=True,name='curveplot-mcp',debug=False,strip=False,upx=False,console=True,icon=str(project/'packaging/Curve.ico'),version=str(version_resource))
coll=COLLECT(exe,mcp,a.binaries,a.datas,strip=False,upx=False,name='Curve')
