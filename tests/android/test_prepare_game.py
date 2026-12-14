"""Host tests for android/prepare_game.py packaging transformations.

Locks in the Android staging contracts:
- general.prc/dev.prc transforms (GLES2 display, verified TLS,
  tutorial skip for dev builds, missing-decor tolerance flag),
- the extraction manifest: per-file sizes plus a content_id that
  android_game_boot recomputes identically and that changes when
  any bundled file changes (the APK-upgrade detection signal).
"""

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prepare = _load('prepare_game', REPO / 'android' / 'prepare_game.py')
boot = _load('android_game_boot', REPO / 'android' / 'android_game_boot.py')


class TransformTests(unittest.TestCase):
    def test_general_transform(self):
        text = ('load-display pandagl\nverify-ssl 0\n'
                'want-discord-rich-presence #t\nfullscreen #f\n'
                'skip-tutorial #f\nforce-tutorial #t\n')
        out = prepare.transform_general(text)
        self.assertIn('load-display pandagles2', out)
        self.assertIn('verify-ssl 1', out)
        self.assertNotIn('verify-ssl 0', out)
        self.assertIn('want-discord-rich-presence #f', out)
        self.assertIn('fullscreen #t', out)
        self.assertIn('skip-tutorial #t', out)
        self.assertIn('force-tutorial #f', out)
        self.assertIn('win-size 1280 720', out)
        self.assertIn('poc-allow-missing-decor-models #t', out)

    def test_general_transform_is_idempotent(self):
        text = 'load-display pandagl\nskip-tutorial #f\nforce-tutorial #t\n'
        once = prepare.transform_general(text)
        twice = prepare.transform_general(once)
        self.assertEqual(once, twice)
        self.assertEqual(once.count('poc-allow-missing-decor-models'), 1)

    def test_dev_transform(self):
        text = ('skip-tutorial #f\nforce-tutorial #t\n'
                'want-dev #f\nwant-dev-access #f\nverify-ssl 0\n')
        out = prepare.transform_dev(text)
        self.assertIn('skip-tutorial #t', out)
        self.assertIn('force-tutorial #f', out)
        self.assertIn('want-dev #t', out)
        self.assertIn('want-dev-access #t', out)
        self.assertIn('verify-ssl 1', out)
        self.assertNotIn('skip-tutorial #f', out)
        self.assertNotIn('want-dev #f', out)
        self.assertNotIn('want-dev-access #f', out)
        self.assertNotIn('verify-ssl 0', out)


class StagingManifestTests(unittest.TestCase):
    def _stage(self, resources_files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        resources = base / 'resources'
        for phase in ('phase_2', 'phase_3', 'phase_4', 'phase_5'):
            (resources / phase).mkdir(parents=True)
        (resources / 'phase_2/etc').mkdir(parents=True)
        (resources / 'phase_2/etc/WeaponGlobals.pkl').write_bytes(b'PKL')
        for rel, data in resources_files.items():
            path = resources / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        work = base / 'work'
        prepare.stage(work, resources, '10.0.2.2', 'android-dev')
        return work / 'stage'

    def test_manifest_content_id_agrees_with_boot(self):
        stage = self._stage({'phase_2/models/x.bam': b'BAMDATA',
                             'phase_3/y.txt': b'hello'})
        manifest = json.loads((stage / 'extract-manifest.json').read_text())
        self.assertEqual(set(manifest['sections']),
                         {'resources', 'config', 'dclass'})
        # Every entry size matches the staged file, and the id that
        # prepare_game baked in is the id boot recomputes.
        for section, entries in manifest['sections'].items():
            root = {'resources': stage / 'resources',
                    'config': stage / 'config',
                    'dclass': stage / 'astron/dclass'}[section]
            for entry in entries:
                staged = root / entry['path']
                self.assertTrue(staged.is_file(), entry)
                self.assertEqual(staged.stat().st_size, entry['size'])
        self.assertEqual(boot.manifest_content_id(manifest),
                         manifest['content_id'])
        # Staged config is transformed, not copied verbatim.
        general = (stage / 'config/general.prc').read_text()
        self.assertIn('load-display pandagles2', general)
        self.assertIn('poc-allow-missing-decor-models #t', general)
        client = json.loads(
            (stage / 'config/android_client.json').read_text())
        self.assertEqual(client, {'server': '10.0.2.2',
                                  'username': 'android-dev'})

    def test_content_id_changes_with_bundle_content(self):
        stage_a = self._stage({'phase_2/models/x.bam': b'AAAA'})
        manifest_a = json.loads(
            (stage_a / 'extract-manifest.json').read_text())
        stage_b = self._stage({'phase_2/models/x.bam': b'BBBBBB'})
        manifest_b = json.loads(
            (stage_b / 'extract-manifest.json').read_text())
        self.assertNotEqual(manifest_a['content_id'],
                            manifest_b['content_id'])
        digest = hashlib.sha256()
        for section in sorted(manifest_a['sections']):
            for entry in manifest_a['sections'][section]:
                digest.update(('%s/%s:%s\n' % (section, entry['path'],
                                               entry['sha256'])).encode())
        self.assertEqual(digest.hexdigest(), manifest_a['content_id'])
        # Same-size content change must change the entry hash (and id):
        # 'skip-tutorial #t' -> '#f' is the motivating case.
        stage_c = self._stage({'phase_2/models/x.bam': b'BBBBBB'})
        entry_a = [e for e in manifest_a['sections']['resources']
                   if e['path'] == 'phase_2/models/x.bam'][0]
        manifest_c = json.loads(
            (stage_c / 'extract-manifest.json').read_text())
        entry_c = [e for e in manifest_c['sections']['resources']
                   if e['path'] == 'phase_2/models/x.bam'][0]
        self.assertEqual(entry_a['size'], entry_c['size'])
        self.assertNotEqual(entry_a['sha256'], entry_c['sha256'])


if __name__ == '__main__':
    unittest.main()
