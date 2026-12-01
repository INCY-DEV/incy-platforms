import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from sync_latest import plan, verify
from update_manifest import DESKTOP

ARM64_ASSETS = {
    'incy-windows-arm64-setup.exe',
    'incy-windows-arm64-portable.zip',
    'incy-linux-arm64.pkg.tar.zst',
}


class LatestTest(unittest.TestCase):
    def fixture(self):
        manifest = {'desktop': {'version': '3.9.0'}, 'android': {'version': '3.7.9'}}
        desktop = {n for group in DESKTOP.values() for n in group.values()}
        releases = {tag: {'tag_name': tag, 'assets': [{'name': n, 'size': 3} for n in names]}
                    for tag, names in [('desktop-v3.9.0', desktop), ('android-v3.7.9', {'Incy.apk'})]}
        return manifest, releases

    def test_combines_complete_independent_channels(self):
        manifest, releases = self.fixture()
        result = plan(manifest, releases.__getitem__)
        self.assertEqual([tag for tag, _ in result], ['desktop-v3.9.0', 'android-v3.7.9'])
        self.assertEqual(len(result[0][1]), 11)
        self.assertEqual(set(result[1][1]), {'Incy.apk'})

    def test_mirrors_all_native_arm64_assets_with_android(self):
        manifest, releases = self.fixture()
        release = releases['desktop-v3.9.0']
        for name in ARM64_ASSETS:
            release['assets'].append({'name': name, 'size': 3})

        result = plan(manifest, releases.__getitem__)
        self.assertEqual(set(result[0][1]), {a['name'] for a in release['assets']})
        self.assertEqual(set(result[1][1]), {'Incy.apk'})

    def test_android_mirrors_apk_from_url_when_announcement_is_pinned(self):
        manifest, releases = self.fixture()
        tag = 'android-v4.0.0'
        manifest['android']['download'] = f'https://github.com/INCY-DEV/incy-platforms/releases/download/{tag}/Incy.apk'
        releases[tag] = {'tag_name': tag, 'assets': [{'name': 'Incy.apk', 'size': 4}]}
        self.assertEqual((tag, {'Incy.apk': releases[tag]['assets'][0]}), plan(manifest, releases.__getitem__)[1])

    def test_rejects_partial_draft_and_prerelease_before_publication(self):
        for kind in ['missing', 'draft', 'prerelease']:
            manifest, releases = self.fixture()
            release = releases['desktop-v3.9.0']
            if kind == 'missing':
                release['assets'].pop()
            else:
                release[kind] = True
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                plan(manifest, releases.__getitem__)

    def test_asset_integrity(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, 'Incy.apk')
            path.write_bytes(b'apk')
            digest = hashlib.sha256(b'apk').hexdigest()
            self.assertEqual(verify(path, {'size': 3, 'digest': 'sha256:' + digest}), digest)
            for asset in [{'size': 4}, {'size': 3, 'digest': 'sha256:incorrect'}]:
                with self.assertRaises(ValueError):
                    verify(path, asset)

    def test_manifest_stays_pinned_but_readme_stays_latest_after_updates(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            root.joinpath('RELEASE.json').write_text('{"desktop":{"version":"3.9.0"}}')
            root.joinpath('README.md').write_text('[APK](https://github.com/INCY-DEV/incy-platforms/releases/download/android-v3.7.0/Incy.apk)')
            release = root / 'event.json'
            for version in ['3.7.9', '3.8.0']:
                release.write_text(json.dumps({'tag_name': f'android-v{version}', 'assets': [{'name': 'Incy.apk', 'size': 3}]}))
                subprocess.run([sys.executable, str(ROOT / 'scripts/update_manifest.py'), str(release)], cwd=root, check=True)
                self.assertIn('/download/latest/Incy.apk', root.joinpath('README.md').read_text())
                manifest = json.loads(root.joinpath('RELEASE.json').read_text())
                self.assertIn(f'/android-v{version}/', manifest['android']['download'])
                self.assertEqual(manifest['desktop']['version'], '3.9.0')

    def test_new_desktop_assets_update_download_table_and_preserve_android(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = root / 'RELEASE.json'
            readme = root / 'README.md'
            original = json.loads((ROOT / manifest.name).read_text())
            manifest.write_text(json.dumps(original))
            readme.write_text((ROOT / readme.name).read_text())
            names = {n for group in DESKTOP.values() for n in group.values()}
            release = root / 'event.json'
            tag = f"desktop-v{original['desktop']['version']}"

            def refresh(assets):
                release.write_text(json.dumps({
                    'tag_name': tag, 'assets': [{'name': name, 'size': 3} for name in assets],
                }))
                subprocess.run([sys.executable, str(ROOT / 'scripts/update_manifest.py'), str(release)],
                               cwd=root, check=True)
                return json.loads(manifest.read_text()), readme.read_text()

            old, legacy_readme = refresh(names)
            self.assertEqual(original['android'], old['android'])
            legacy_windows = old['desktop']['windows']
            self.assertEqual(legacy_windows['x64'], legacy_windows['arm64'])
            self.assertEqual(legacy_windows['x64_portable'], legacy_windows['arm64_portable'])
            self.assertNotIn('arm64_arch', old['desktop']['linux'])
            self.assertIn('| Windows (x64 / ARM64) |', legacy_readme)
            self.assertTrue(all(name not in legacy_readme for name in ARM64_ASSETS))

            new, native_readme = refresh(names | ARM64_ASSETS)
            self.assertEqual(original['android'], new['android'])
            self.assertEqual(original['desktop']['windows']['x64'], new['desktop']['windows']['x64'])
            self.assertTrue(new['desktop']['windows']['arm64'].endswith(f'/{tag}/incy-windows-arm64-setup.exe'))
            self.assertTrue(new['desktop']['windows']['arm64_portable'].endswith(f'/{tag}/incy-windows-arm64-portable.zip'))
            self.assertTrue(new['desktop']['linux']['arm64_arch'].endswith(f'/{tag}/incy-linux-arm64.pkg.tar.zst'))
            self.assertIn('| Windows (x64) |', native_readme)
            self.assertIn('| Windows (ARM64) |', native_readme)
            for name in ARM64_ASSETS:
                self.assertIn(f'/download/latest/{name}', native_readme)
                self.assertNotIn(f'/download/{tag}/{name}', native_readme)
            self.assertEqual((new, native_readme), refresh(names | ARM64_ASSETS))
            self.assertEqual((old, legacy_readme), refresh(names))


if __name__ == '__main__':
    unittest.main()
