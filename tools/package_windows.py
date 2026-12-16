"""Build/archive the Windows bundle, preserving source and dependency notices."""
import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import subprocess
import sys
import zipfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--build', action='store_true')
    parser.add_argument('--archive', action='store_true')
    parser.add_argument('--iscc', type=Path)
    args = parser.parse_args()
    if sys.platform != 'win32':
        parser.error('Build with Windows Python')
    root = Path(__file__).resolve().parents[1]
    identity = runpy.run_path(str(root/'src/tailor/version.py'))
    version, label = identity['VERSION'], identity['version_label']()
    work, output = args.work_dir.resolve(), args.output_dir.resolve()
    work.mkdir(parents=True, exist_ok=True); output.mkdir(parents=True, exist_ok=True)
    bundle = work/'dist/Curve'
    if args.build:
        cmd = [sys.executable, '-m', 'PyInstaller', '--noconfirm',
               '--workpath', str(work/'pyinstaller'), '--distpath', str(work/'dist'),
               str(root/'packaging/PhysicsPlot-win.spec')]
        env = os.environ.copy()
        env.pop('CURVE_WINDOWS_STORE', None)
        env.update(QT_API='pyside6', MPLBACKEND='Agg', PYTHONUTF8='1')
        with (work/'build.log').open('w',encoding='utf-8') as log:
            subprocess.run(cmd,cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    if not (bundle/'Curve.exe').exists():
        raise RuntimeError('Missing onedir bundle; use --build first')
    if (bundle / '_internal' / identity['STORE_BUILD_MARKER']).is_file():
        raise RuntimeError('This bundle is a Microsoft Store build; use a separate directory for the Windows EXE.')
    notices = bundle/'_internal/licenses'
    notices.mkdir(parents=True,exist_ok=True)
    shutil.copy2(root/'LICENSE',notices/'CurvePlot-GPL-3.0.txt')
    shutil.copy2(root/'UPSTREAM.md',notices/'UPSTREAM.md')
    python_license = Path(sys.base_prefix)/'LICENSE.txt'
    if python_license.is_file():
        shutil.copy2(python_license, notices/'Python-LICENSE.txt')
    excluded = {'pip','pytest','pytest-qt','pytest-mock','pyinstaller','pyinstaller-hooks-contrib','setuptools'}
    packages = sorted((d for d in metadata.distributions() if d.metadata['Name'].lower() not in excluded),
                      key=lambda d:d.metadata['Name'].lower())
    text = [f'CurvePlot {label}\nBased on Tailor by David Fokkema and contributors. GPL-3.0-or-later.\n'
            'Third-party texts below are copied unchanged from installed distributions.\n'
            'Lucide icons and their ISC license are included in tailor/resources/lucide.\n']
    for dist in packages:
        name = dist.metadata['Name']; text.append(f'{name} {dist.version}')
        for item in dist.files or []:
            if any(token in item.name.lower() for token in ('license','copying','copyright','notice')):
                src = dist.locate_file(item)
                if src.is_file():
                    dest = notices/'third-party'/name/str(item).replace('../','_/').replace('..\\','_\\')
                    dest.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(src,dest)
    (bundle/'THIRD-PARTY-NOTICES.txt').write_text('\n'.join(text),encoding='utf-8')
    (bundle/'使用说明.txt').write_text(
        f'CurvePlot {label} · Windows x64\n\n'
        '双击 Curve.exe 启动。便携版必须保留整个 Curve 文件夹。\n'
        '工程使用 .cur 格式。建议先备份重要工程后更新。\n'
        '此包未使用代码签名证书；没有自动下载安装更新。\n'
        'GPL 源码、署名和依赖许可见随附源代码包与 licenses。\n',encoding='utf-8')
    manifest = {'version':version,'label':label,'windows_version':identity['windows_version'](),
        'platform':platform.platform(),'python':sys.version,
        'packages':{d.metadata['Name']:d.version for d in packages},
        'source_hashes':{p.relative_to(root).as_posix():digest(p) for p in (root/'src/tailor').rglob('*.py')},
        'bundle_hashes':{p.relative_to(bundle).as_posix():digest(p) for p in bundle.rglob('*') if p.is_file()},
        'signed':False,'published':False}
    (work/'build-manifest.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False),encoding='utf-8')
    artifacts = []
    if args.archive:
        path = output/f'CurvePlot-{version}-Windows-x64.zip'
        with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
            for source in sorted(bundle.rglob('*')):
                if source.is_file():archive.write(source,'Curve/'+source.relative_to(bundle).as_posix())
        artifacts.append(path)
    if args.iscc:
        cmd=[str(args.iscc.resolve()),'/Qp',f'/DAppSource={bundle}',f'/DOutputPath={output}',
             f'/DProductVersion={version}',f'/DProductLabel={label}',
             '/DFileVersion='+'.'.join(map(str,identity['windows_version']())),str(root/'packaging/Curve-Windows.iss')]
        with (work/'installer.log').open('w',encoding='utf-8') as log:
            subprocess.run(cmd,cwd=root,stdout=log,stderr=subprocess.STDOUT,check=True)
        artifacts.append(output/f'CurvePlot-{version}-Windows-x64-Setup.exe')
    for path in artifacts:
        sha=digest(path)
        path.with_name(path.name+'.sha256').write_text(f'{sha}  {path.name}\n',encoding='ascii')
        print(json.dumps({'artifact':str(path),'bytes':path.stat().st_size,'sha256':sha}),flush=True)
    print('Bundle:',bundle,flush=True)


if __name__ == '__main__':
    main()
