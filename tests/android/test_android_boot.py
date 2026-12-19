"""Host tests for the Android boot asset extraction (android_game_boot).

The boot code runs inside the frozen APK, but its extraction logic is
platform-independent Python driven by a fake VFS, so the upgrade and
crash-safety contracts can be regression-tested on the host:

- fresh install extracts everything and records the manifest
  content_id in the state file,
- a second boot keeps every file (no rewrites),
- an APK upgrade refreshes changed bundled files, prunes removed
  bundle files from the resource/dclass trees, and never touches
  player files in config/ (personal.prc),
- a crash mid-extraction (leftover .poc-tmp / truncated file) is
  repaired on the next boot,
- the CA bundle is refreshed only when its content changed.
"""

import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    'android_game_boot', REPO / 'android' / 'android_game_boot.py')
boot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(boot)


class FakeVFS:
    def __init__(self, files):
        self.files = dict(files)

    def readFile(self, filename, tryRead=False):
        return self.files.get(str(filename))

    def isRegularFile(self, filename):
        return str(filename) in self.files


def make_manifest(assets):
    """Build a manifest the way prepare_game.py does, from planted assets.

    assets: {'resources': {relpath: bytes}, 'config': {...}, 'dclass': {...}}
    """
    sections = {}
    for section, files in assets.items():
        sections[section] = [{'path': rel, 'size': len(data),
                              'sha256': hashlib.sha256(data).hexdigest()}
                             for rel, data in sorted(files.items())]
    digest = hashlib.sha256()
    for section in sorted(sections):
        for entry in sections[section]:
            digest.update(('%s/%s:%s\n' % (section, entry['path'],
                                           entry['sha256'])).encode())
    return {'version': 1, 'content_id': digest.hexdigest(),
            'sections': sections}


def asset_files(assets, cacert=b'CA-v1'):
    files = {}
    for section, prefix in (('resources', '/resources'),
                            ('config', '/config'),
                            ('dclass', '/astron/dclass')):
        for rel, data in assets.get(section, {}).items():
            files['/android_asset%s/%s' % (prefix, rel)] = data
    files['/android_asset/cacert.pem'] = cacert
    return files


BASE_ASSETS = {
    'resources': {'phase_2/etc/a.txt': b'alpha', 'phase_3/b.txt': b'beta!'},
    'config': {'general.prc': b'load-display pandagles2\n',
               'android_client.json': b'{"server": "10.0.2.2"}\n'},
    'dclass': {'pirates.dc': b'// dc\n'},
}


class BootTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'files'
        self.game_dir = self.root / 'PiratesOnlineClassic'
        self.resources_dir = self.root / 'resources'
        (self.game_dir / 'config').mkdir(parents=True)
        self.state_path = self.root / boot.EXTRACT_STATE

    def run_ensure(self, assets, cacert=b'CA-v1'):
        manifest = make_manifest(assets)
        vfs = FakeVFS(asset_files(assets, cacert))
        boot.ensure_extracted(vfs, manifest, str(self.resources_dir),
                              str(self.game_dir), str(self.state_path))
        return manifest, vfs


class ExtractionTests(BootTestCase):
    def test_fresh_extract_then_state_matches_manifest(self):
        manifest, _ = self.run_ensure(BASE_ASSETS)
        self.assertEqual(
            (self.resources_dir / 'phase_2/etc/a.txt').read_bytes(), b'alpha')
        self.assertEqual(
            (self.game_dir / 'config/general.prc').read_bytes(),
            b'load-display pandagles2\n')
        self.assertEqual(
            (self.game_dir / 'astron/dclass/pirates.dc').read_bytes(), b'// dc\n')
        state = json.loads(self.state_path.read_text())
        self.assertEqual(state['content_id'], manifest['content_id'])
        # Boot recomputes the same id prepare_game.py baked in.
        self.assertEqual(boot.manifest_content_id(manifest),
                         manifest['content_id'])

    def test_second_boot_keeps_everything(self):
        self.run_ensure(BASE_ASSETS)
        manifest = make_manifest(BASE_ASSETS)
        vfs = FakeVFS(asset_files(BASE_ASSETS))

        class NoReadVFS(FakeVFS):
            def readFile(self, filename, tryRead=False):
                raise AssertionError('unchanged tree must not re-read assets')

        for section, dst, prune in (
                ('resources', str(self.resources_dir), True),
                ('config', str(self.game_dir / 'config'), False),
                ('dclass', str(self.game_dir / 'astron' / 'dclass'), True)):
            written, kept, pruned = boot.extract_tree(
                NoReadVFS(vfs.files), '/android_asset/' +
                {'resources': 'resources', 'config': 'config',
                 'dclass': 'astron/dclass'}[section],
                boot.manifest_entries(manifest, section), dst, prune=prune)
            self.assertEqual((written, pruned), (0, 0), section)
            self.assertGreater(kept, 0, section)

    def test_upgrade_refreshes_prunes_and_preserves_personal_prc(self):
        self.run_ensure(BASE_ASSETS)
        personal = self.game_dir / 'config/personal.prc'
        personal.write_text('win-size 800 600  # player pref\n')

        upgraded = {
            'resources': {'phase_2/etc/a.txt': b'alpha-v2-longer',
                          'phase_4/new.txt': b'new file'},
            'config': {'general.prc': b'load-display pandagles2\n# v2\n',
                       'android_client.json': b'{"server": "192.168.1.5"}\n'},
            'dclass': {'pirates.dc': b'// dc v2\n'},
        }
        self.run_ensure(upgraded, cacert=b'CA-v2')

        # Changed bundled files refreshed.
        self.assertEqual(
            (self.resources_dir / 'phase_2/etc/a.txt').read_bytes(),
            b'alpha-v2-longer')
        self.assertTrue((self.resources_dir / 'phase_4/new.txt').is_file())
        self.assertEqual(
            (self.game_dir / 'config/general.prc').read_bytes(),
            b'load-display pandagles2\n# v2\n')
        self.assertEqual(
            (self.game_dir / 'astron/dclass/pirates.dc').read_bytes(),
            b'// dc v2\n')
        # Removed bundle file pruned from the resource tree...
        self.assertFalse((self.resources_dir / 'phase_3/b.txt').exists())
        # ...but player preferences in config/ survive untouched.
        self.assertEqual(personal.read_text(),
                         'win-size 800 600  # player pref\n')
        state = json.loads(self.state_path.read_text())
        self.assertEqual(state['content_id'],
                         make_manifest(upgraded)['content_id'])

    def test_crash_mid_write_is_repaired_next_boot(self):
        self.run_ensure(BASE_ASSETS)
        target = self.resources_dir / 'phase_2/etc/a.txt'
        # Simulate a crash: truncated real file + orphan temp sibling.
        target.write_bytes(b'al')
        tmp = Path(str(target) + boot.TMP_SUFFIX)
        tmp.write_bytes(b'partial')
        self.run_ensure(BASE_ASSETS)
        self.assertEqual(target.read_bytes(), b'alpha')
        self.assertFalse(tmp.exists())

    def test_same_size_content_change_is_refreshed(self):
        # 'skip-tutorial #t' -> '#f' across builds: identical size,
        # different content.  Size-only verification would keep the
        # stale file; hash verification must refresh it.
        assets = dict(BASE_ASSETS)
        assets['config'] = dict(BASE_ASSETS['config'])
        assets['config']['general.prc'] = b'skip-tutorial #t\n'
        self.run_ensure(assets)
        assets['config']['general.prc'] = b'skip-tutorial #f\n'
        self.run_ensure(assets)
        self.assertEqual(
            (self.game_dir / 'config/general.prc').read_bytes(),
            b'skip-tutorial #f\n')

    def test_corrupted_config_default_is_restored(self):
        self.run_ensure(BASE_ASSETS)
        cfg = self.game_dir / 'config/general.prc'
        cfg.write_bytes(b'garbage-garbage-garbage')
        self.run_ensure(BASE_ASSETS)
        self.assertEqual(cfg.read_bytes(), b'load-display pandagles2\n')


class CacertTests(BootTestCase):
    def test_install_noop_and_refresh(self):
        dst = self.root / 'cacert.pem'
        vfs = FakeVFS({'/android_asset/cacert.pem': b'CA-v1'})
        self.assertTrue(boot.install_cacert(vfs, str(dst)))
        self.assertEqual(dst.read_bytes(), b'CA-v1')
        # Unchanged bundle: not rewritten.
        mtime = os.path.getmtime(dst)
        self.assertFalse(boot.install_cacert(vfs, str(dst)))
        self.assertEqual(os.path.getmtime(dst), mtime)
        # Upgraded bundle: refreshed.
        vfs2 = FakeVFS({'/android_asset/cacert.pem': b'CA-v2'})
        self.assertTrue(boot.install_cacert(vfs2, str(dst)))
        self.assertEqual(dst.read_bytes(), b'CA-v2')


if __name__ == '__main__':
    unittest.main()
