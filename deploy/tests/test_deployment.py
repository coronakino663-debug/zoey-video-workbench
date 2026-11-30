import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY))
from common import sha256, fetch, extract_zip, copy_checked
from check_public import check
from export_public import export
from install import require_managed, safe_link
from manage import configuration, resource_checks, start
from resources import bind


class DeploymentTest(unittest.TestCase):
    def test_existing_workbench_can_restart_only_its_missing_model_service(self):
        spec = json.loads((DEPLOY/'runtime.lock.json').read_text())['ollama']
        exe = self.write('models/ollama-runtime/Ollama.app/Contents/Resources/ollama')
        tags = {'models':[{'name':spec['model'],'digest':spec['manifest_sha256']}]}
        with patch('manage.ROOT',self.root), patch('manage.configuration',return_value={}), \
                patch('manage.occupied',side_effect=[True,False,True]), \
                patch('manage.process_matches',return_value=True), patch('manage.api',return_value=tags) as api, \
                patch('manage.subprocess.Popen') as launch:
            launch.return_value.pid = 42
            launch.return_value.poll.return_value = None
            start(no_open=True)
        self.assertEqual(launch.call_count,1)
        self.assertEqual(launch.call_args.args[0],[str(exe),'serve'])
        api.assert_called_once_with(11434,'/api/tags')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='zoey 测试 ')
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, content='hello'):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        return p

    def test_production_install_is_refused(self):
        self.write('data/workbench.sqlite3', 'private')
        with self.assertRaises(ValueError):
            require_managed(self.root)
        self.assertEqual((self.root / 'data/workbench.sqlite3').read_text(), 'private')

    def test_existing_resource_is_not_overwritten(self):
        source = self.write('source', 'wanted')
        target = self.write('target', 'existing user resource')
        with self.assertRaises(ValueError):
            copy_checked(source, target, sha256(source))
        self.assertEqual(target.read_text(), 'existing user resource')

    def test_download_reuse_does_not_call_network(self):
        path = self.write('model', 'verified model')
        with patch('common.urllib.request.urlopen', side_effect=AssertionError('network')):
            self.assertEqual(fetch('https://example.invalid/model', path, sha256(path)), path)

    def test_corrupt_cached_file_is_not_overwritten(self):
        path = self.write('model', 'user file')
        with patch('common.urllib.request.urlopen', side_effect=AssertionError('network')):
            with self.assertRaises(ValueError):
                fetch('https://example.invalid/model', path, '0' * 64)
        self.assertEqual(path.read_text(), 'user file')

    def test_failed_download_never_becomes_cache(self):
        import io
        path = self.root / 'missing-model'
        with patch('common.urllib.request.urlopen', return_value=io.BytesIO(b'bad model')):
            with self.assertRaises(ValueError):
                fetch('https://example.invalid/model', path, '0' * 64)
        self.assertFalse(path.exists())
        self.assertFalse(path.with_name(path.name + '.partial').exists())

    def test_zip_traversal_rejected(self):
        archive = self.root / 'bad.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('../outside.txt', 'bad')
        with self.assertRaises(ValueError):
            extract_zip(archive, self.root / 'extract')
        self.assertFalse((self.root / 'outside.txt').exists())

    def test_zip_symlink_escape_rejected(self):
        archive = self.root / 'bad-link.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            info = zipfile.ZipInfo('link')
            info.create_system = 3
            info.external_attr = 0o120777 << 16
            z.writestr(info, '../../outside')
        with self.assertRaises(ValueError):
            extract_zip(archive, self.root / 'extract')

    def test_existing_tool_link_preserved(self):
        a = self.write('a')
        b = self.write('b')
        target = self.root / 'tool'
        target.symlink_to(a)
        safe_link(a, target)
        with self.assertRaises(ValueError):
            safe_link(b, target)
        self.assertEqual(target.resolve(), a.resolve())

    def test_config_is_data_not_shell(self):
        self.write('config.local.json', json.dumps({'COMMAND': 'do something'}))
        with self.assertRaises(ValueError):
            configuration(self.root)
        self.write('config.local.json', json.dumps({'WORKBENCH_ASR_PROMPT': 'literal $(echo test)'}))
        self.assertEqual(configuration(self.root)['WORKBENCH_ASR_PROMPT'], 'literal $(echo test)')

    def test_public_scan_rejects_private_assets_and_credentials(self):
        self.write('data/task.sqlite3', 'private')
        self.write('key.txt', 'sk-' + 'a' * 40)
        self.write('photo.txt', 'data:image/png;base64,' + 'a' * 120)
        problems = check(self.root)
        self.assertEqual(len(problems), 3)
        self.assertFalse(any('a' * 40 in p for p in problems))

    def test_resource_binding_is_idempotent_and_preserves_inputs(self):
        spec_dir = self.root / 'spec'
        source = self.write('supplied/font.ttf', 'licensed test font')
        risk = self.write('risk.ttf', 'risk test font')
        spec = {'fonts': [{'name': 'font', 'resourceId': '123', 'sha256': sha256(source)}],
                'risk_font': {'name': 'risk', 'path': str(risk), 'sha256': sha256(risk)},
                'sounds': [], 'native': []}
        self.write('spec/resources.lock.json', json.dumps(spec))
        clone = self.root / 'clone'
        clone.mkdir()
        original = source.read_bytes()
        with patch('resources.DEPLOY', spec_dir):
            first = bind(root=clone, home=self.root / 'home', extra=source.parent)
            manifest = clone / 'review_engine/font-provenance.json'
            before = manifest.stat().st_mtime_ns
            second = bind(root=clone, home=self.root / 'home', extra=source.parent)
        self.assertEqual(first, second)
        self.assertEqual(before, manifest.stat().st_mtime_ns)
        self.assertEqual(original, source.read_bytes())

    def test_plan_does_not_mutate_checkout(self):
        def snapshot():
            return {str(p.relative_to(DEPLOY.parent)): (p.stat().st_size, p.stat().st_mtime_ns)
                    for p in DEPLOY.parent.rglob('*') if p.is_file()}
        before = snapshot()
        result = subprocess.run(['bash', str(DEPLOY.parent / 'setup.command'), '--plan'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('只读', result.stdout)
        self.assertEqual(before, snapshot())

    def test_native_resource_uses_jianying_artist_cache(self):
        home = self.root / 'home'
        resource = self.write('home/Movies/JianyingPro/User Data/Cache/artistEffect/123/version/material/effect.material', 'material')
        risk = self.write('risk.ttf', 'font')
        spec = {'fonts': [], 'sounds': [],
                'risk_font': {'name': 'risk', 'path': str(risk), 'sha256': sha256(risk)},
                'native': [{'resourceId': '123', 'name': 'test effect',
                            'files': {'material/effect.material': sha256(resource)}}]}
        self.write('spec/resources.lock.json', json.dumps(spec))
        clone = self.root / 'clone'
        with patch('resources.DEPLOY', self.root / 'spec'):
            report = bind(root=clone, home=home)
        self.assertTrue(all(row['ready'] for row in report))
        target = clone / 'review_engine/native-resources/123/material/effect.material'
        self.assertEqual(target.read_bytes(), resource.read_bytes())

    def test_public_export_has_only_authorized_application_path_change(self):
        destination = self.root / 'public'
        export(DEPLOY.parent, destination)
        self.assertEqual(check(destination), [])
        self.assertFalse((destination / '.git').exists())
        self.assertFalse((destination / 'review_engine/font-provenance.json').exists())
        self.assertNotIn('xwechat_files', (destination / 'review_engine/reference_styles.py').read_text())
        for folder in ('pipeline', 'review_engine', 'server', 'web'):
            for p in (destination / folder).rglob('*'):
                if not p.is_file() or p.suffix not in ('.py', '.js', '.css'):
                    continue
                original = DEPLOY.parent / p.relative_to(destination)
                if p.name == 'reference_styles.py':
                    continue
                self.assertEqual(p.read_bytes(), original.read_bytes(), str(p))


if __name__ == '__main__':
    unittest.main()
