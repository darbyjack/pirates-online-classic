#!/usr/bin/env python3
"""Experiment: python-build-standalone (PBS) bundle candidate.

Assembles a Linux desktop bundle from:
  * an official astral python-build-standalone ``install_only`` tarball
    (CPython 3.12; relocatable prefix, no system Python needed),
  * the game's runtime dependencies copied from a prepared venv
    (panda3d/direct + requests/semidbm closure, *not* nuitka/pandac),
  * the game client closure from ``build/collect_modules.py`` compiled to
    sourceless ``.pyc`` (optimisation level 0, so ``__debug__`` semantics
    match an unoptimised CPython run exactly like the source/dev layout),
    with config .prc and .dc files on disk in the game folder,
  * phase multifiles produced by the existing ``lay_out_resources``,
  * a tiny POSIX shell launcher (no Rust/C launcher proven necessary).

This is an experiment harness, not a release builder: it reuses the
Nuitka build's closure and resource layout so the *only* variables are
the packaging architecture.  Server-only modules excluded by
``collect_modules`` are not shipped.
"""
import argparse
import compileall
import os
import py_compile
import shutil
import sys
import tarfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
BUILD_DIR = os.path.join(REPO_ROOT, 'build')
sys.path.insert(0, BUILD_DIR)

# Third-party runtime packages copied from the prepared venv's
# site-packages (see requirements.txt): everything the client imports at
# runtime that is not part of the game closure itself.
DEP_PACKAGES = ('panda3d', 'direct', 'pandac', 'requests', 'urllib3',
                'certifi', 'idna', 'charset_normalizer', 'semidbm')



def log(msg):
    print('[pbs_bundle]', msg, flush=True)


def module_file_map():
    """dotted module name -> source path, for the local game packages."""
    import collect_modules
    mapping = {}
    for pkg in collect_modules.LOCAL_PACKAGES:
        pkg_dir = os.path.join(REPO_ROOT, pkg)
        if not os.path.isdir(pkg_dir):
            continue
        for dirpath, dirnames, filenames in os.walk(pkg_dir):
            dirnames[:] = [d for d in dirnames
                           if d not in ('__pycache__',) and not d.startswith('.')]
            for name in filenames:
                if not name.endswith('.py'):
                    continue
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, REPO_ROOT)
                parts = rel[:-3].split(os.sep)
                if parts[-1] == '__init__':
                    parts = parts[:-1]
                mapping['.'.join(parts)] = full
    return mapping


def closure_modules():
    import collect_modules
    info = collect_modules.collect(REPO_ROOT)
    names = set(info['client_closure'])
    names.update(info.get('dc_client_modules', ()))
    names.update(info.get('localizer_modules', ()))
    names.update(info.get('direct_dynamic', ()))
    # Island/world data is loaded on demand at travel time, so it is not
    # in the static startup closure; ship it (minus the level-editor
    # tools collect_modules excludes) or islands fail to load.
    names.update(info.get('world_data_modules', ()))
    names.difference_update(
        getattr(collect_modules, 'WORLD_DATA_SKIP', ()))
    names.discard('__main__')
    return names, info


def compile_closure(game_dir):
    """Write sourceless .pyc for every closure module into game_dir."""
    names, _info = closure_modules()
    files = module_file_map()
    missing = []
    count = 0
    for name in sorted(names):
        src = files.get(name)
        if src is None:
            missing.append(name)
            continue
        if os.path.basename(src) == '__init__.py':
            dest = os.path.join(game_dir, *name.split('.'), '__init__.pyc')
        else:
            dest = os.path.join(game_dir, *name.split('.')) + '.pyc'
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        py_compile.compile(src, cfile=dest, doraise=True, optimize=0)
        count += 1
    if missing:
        log('WARNING: %d closure modules had no source file: %s'
            % (len(missing), ', '.join(missing[:10])))
    log('compiled %d closure modules to .pyc' % count)
    # .dc files are data read by path at runtime; ship them verbatim.
    for dirpath, _dirs, filenames in os.walk(REPO_ROOT):
        if '.git' in dirpath:
            continue
        for name in filenames:
            if name.endswith('.dc'):
                src = os.path.join(dirpath, name)
                rel = os.path.relpath(src, REPO_ROOT)
                dest = os.path.join(game_dir, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copy2(src, dest)
    return count


def lay_out_config(game_dir):
    cfg = os.path.join(game_dir, 'config')
    os.makedirs(cfg, exist_ok=True)
    for name in os.listdir(os.path.join(REPO_ROOT, 'config')):
        if name.endswith('.prc'):
            shutil.copy2(os.path.join(REPO_ROOT, 'config', name),
                         os.path.join(cfg, name))


LAUNCHER = """#!/bin/sh
# Minimal launcher: resolve our own directory, then run the bundled
# interpreter on the sourceless client entry point.  argv[0] reaching
# Python is <bundle>/game/client_main.pyc, whose directory is the game
# folder client_main.find_game_dir() looks for config/general.prc in.
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "$DIR/python/bin/python3.12" "$DIR/game/client_main.pyc" "$@"
"""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True, help='bundle output directory')
    ap.add_argument('--pbs-tarball', required=True,
                    help='python-build-standalone install_only .tar.gz')
    ap.add_argument('--venv-site-packages', required=True,
                    help='site-packages of a venv with panda3d installed')
    ap.add_argument('--resources-dir',
                    default=os.path.join(os.path.dirname(REPO_ROOT),
                                         'resources'),
                    help='resources checkout to pack into multifiles')
    ap.add_argument('--skip-resources', action='store_true')
    ap.add_argument('--deps', default=','.join(DEP_PACKAGES),
                    help='comma-separated site-packages to copy')
    args = ap.parse_args(argv)
    t0 = time.time()

    out = args.out
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(out)
    game_dir = os.path.join(out, 'game')
    os.makedirs(game_dir)

    log('extracting PBS tarball')
    with tarfile.open(args.pbs_tarball) as tf:
        tf.extractall(out)
    # PBS tarballs contain a top-level python/ prefix directory.
    if os.path.isdir(os.path.join(out, 'python', 'bin')):
        pass
    elif os.path.isdir(os.path.join(out, 'bin')):
        os.rename(os.path.join(out, 'bin'), os.path.join(out, 'python', 'bin'))

    # Prune development-only parts of the stdlib to bound bundle size.
    for junk in ('test', 'idlelib', 'turtledemo', '__pycache__'):
        p = os.path.join(out, 'python', 'lib', 'python3.12', junk)
        if os.path.isdir(p):
            shutil.rmtree(p)

    log('copying runtime dependencies')
    site = args.venv_site_packages
    dest_site = os.path.join(out, 'python', 'lib', 'python3.12',
                             'site-packages')
    os.makedirs(dest_site, exist_ok=True)
    for pkg in args.deps.split(','):
        pkg = pkg.strip()
        if not pkg:
            continue
        src = os.path.join(site, pkg)
        if not os.path.isdir(src):
            raise SystemExit('dependency package not found: %s' % src)
        shutil.copytree(src, os.path.join(dest_site, pkg),
                        ignore=shutil.ignore_patterns('__pycache__'))

    log('compiling game closure to sourceless .pyc')
    compile_closure(game_dir)
    main_pyc = os.path.join(game_dir, 'client_main.pyc')
    py_compile.compile(os.path.join(BUILD_DIR, 'client_main.py'),
                       cfile=main_pyc, doraise=True, optimize=0)
    lay_out_config(game_dir)

    if not args.skip_resources:
        import nuitka_build
        from types import SimpleNamespace
        nuitka_build.lay_out_resources(
            os.path.join(out, 'resources'),
            SimpleNamespace(resources_dir=args.resources_dir))

    launcher = os.path.join(out, 'PiratesOnlineClassic')
    with open(launcher, 'w') as fh:
        fh.write(LAUNCHER)
    os.chmod(launcher, 0o755)
    log('bundle ready at %s (%.1fs)' % (out, time.time() - t0))
    return 0


if __name__ == '__main__':
    sys.exit(main())
