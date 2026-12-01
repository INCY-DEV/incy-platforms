import copy
import importlib.util
import unittest
from pathlib import Path
spec = importlib.util.spec_from_file_location('manifest', Path(__file__).parents[1] / 'scripts/update_manifest.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class ManifestTest(unittest.TestCase):
    def release(self, tag, names):
        return {'tag_name':tag, 'assets':[{'name':n,'size':1} for n in names]}
    def test_android_leaves_desktop_and_ios_unchanged(self):
        data = {'desktop':{'version':'3.8.8'},'ios':{'version':'2.6.2'}}
        original = copy.deepcopy(data)
        m.update(data, self.release('android-v3.7.0', ['Incy.apk']))
        self.assertEqual(original['desktop'], data['desktop'])
        self.assertEqual(original['ios'], data['ios'])
        self.assertIn('/android-v3.7.0/Incy.apk', data['android']['download'])
    def test_android_announcement_stays_pinned_for_same_apk(self):
        data = {}
        release = self.release('android-v4.0.0', ['Incy.apk'])
        m.update(data, release)
        data['android']['version'] = '3.9.9'

        m.update(data, release)
        self.assertEqual('3.9.9', data['android']['version'])
        self.assertIn('/android-v4.0.0/', data['android']['download'])
        self.assertEqual('INCY Android 4.0.0', data['android']['name'])

        self.assertEqual({}, m.update(data, self.release('android-v3.9.9', ['Incy.apk'])))
        self.assertIn('/android-v4.0.0/', data['android']['download'])

        m.update(data, self.release('android-v4.0.1', ['Incy.apk']))
        self.assertEqual('4.0.1', data['android']['version'])

    def test_desktop_leaves_android_unchanged(self):
        data = {'android':{'version':'3.7.0','download':'kept'}}
        names = {n for group in m.DESKTOP.values() for n in group.values()}
        m.update(data, self.release('desktop-v3.8.8', names))
        self.assertEqual('kept', data['android']['download'])
        windows = data['desktop']['windows']
        self.assertIn('/desktop-v3.8.8/', windows['x64'])
        self.assertEqual(windows['x64'], windows['arm64'])
        self.assertEqual(windows['x64_portable'], windows['arm64_portable'])
        self.assertNotIn('arm64_arch', data['desktop']['linux'])
    def test_partial_windows_arm64_pair_does_not_update_manifest(self):
        names = {n for group in m.DESKTOP.values() for n in group.values()}
        data = {}
        release = self.release('desktop-v3.9.1', names | {'incy-windows-arm64-setup.exe'})
        with self.assertRaisesRegex(ValueError, 'incy-windows-arm64-portable.zip'):
            m.update(data, release)
        self.assertEqual({}, data)
    def test_incomplete_and_wrong_platform_releases_are_rejected(self):
        for tag,names in [('android-v3.7.0',['setup.exe']), ('desktop-v3.8.8',['Incy.apk']), ('v3.7.0',['Incy.apk'])]:
            data = {}
            with self.assertRaises(ValueError):m.update(data,self.release(tag,names))
            self.assertEqual({},data)
    def test_old_release_cannot_downgrade(self):
        data={'android':{'version':'3.8.0'}}
        self.assertEqual({},m.update(data,self.release('android-v3.7.0',['Incy.apk'])))
        self.assertEqual('3.8.0',data['android']['version'])

if __name__ == '__main__':unittest.main()
