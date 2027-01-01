"""Run with `python -B -m unittest discover -s tests -p test_csv.py` (no ComfyUI required)."""

import ast
import asyncio
import csv
import hashlib
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch


ROOT = Path(__file__).resolve().parents[1]
FILE = '用户 #1.csv'


def csv_api():
    # Load the actual class and route bodies, never the plugin singleton, migrations or services.
    def response(body, *, status, headers):
        return SimpleNamespace(body=body, status=status, headers=headers)

    ns = dict(web=SimpleNamespace(json_response=response), ERROR_PREFIX='test', asyncio=asyncio, csv=csv)
    manager = ast.parse((ROOT / 'config_manager.py').read_text(encoding='utf-8'))
    manager.body = [node for node in manager.body if isinstance(node, ast.ClassDef)
                    or isinstance(node, ast.Import) and node.names[0].name != 'folder_paths'
                    or isinstance(node, ast.ImportFrom) and node.module == 'copy']
    exec(compile(manager, 'config_manager.py', 'exec'), ns)
    cls = ns['ConfigManager']
    ns['config_manager'] = object.__new__(cls)
    routes = ast.parse((ROOT / 'server.py').read_text(encoding='utf-8'))
    names = {'_csv_response', '_csv_error', 'get_tags_files', 'get_tags_csv', 'save_tags_csv',
             'get_tags_selection', 'save_tags_selection'}
    routes.body = [node for node in routes.body if getattr(node, 'name', None) in names]
    for node in routes.body:
        node.decorator_list = []
    exec(compile(routes, 'server.py', 'exec'), ns)
    return SimpleNamespace(**ns)


class CsvTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = csv_api()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.manager = self.api.config_manager
        self.manager.tags_dir = directory.name
        self.manager.tags_selection_path = str(Path(directory.name) / 'selection.json')
        self.manager._log = lambda msg: None
        self.path = Path(directory.name) / FILE
        self.initial = '标签名,标签值,一级分类\r\n月亮,moon,夜晚\r\n'.encode('gbk')
        self.path.write_bytes(self.initial)

    async def call(self, route, body=None, *, filename=FILE, status=200):
        request = SimpleNamespace(match_info={'filename': filename}, json=AsyncMock(return_value=body))
        response = await route(request)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertEqual(response.status, status, response.body)
        self.assertEqual(response.body['success'], status == 200)
        return response.body

    async def test_roundtrip_and_selection(self):
        self.assertEqual((await self.call(self.api.get_tags_files))['files'], [FILE])
        selection = {'selected_file': FILE}
        await self.call(self.api.save_tags_selection, selection)
        self.assertEqual((await self.call(self.api.get_tags_selection))['selection'], selection)
        snapshot = await self.call(self.api.get_tags_csv)
        self.assertEqual(snapshot['data'], {'夜晚': {'月亮': 'moon'}})
        self.assertEqual(snapshot['version'], hashlib.sha256(self.initial).hexdigest())
        nested = {'根': 'root', '分-类': {'空分类': {}, '引号': 'a,"b"\nc', '下层': {'🌟': ''}}, '尾': 'end'}
        for tags in (nested, {}):
            saved = await self.call(self.api.save_tags_csv, {'version': snapshot['version'], 'data': tags})
            snapshot = await self.call(self.api.get_tags_csv)
            self.assertEqual(snapshot['data'], tags)
            self.assertEqual(snapshot['version'], saved['version'])
            self.assertTrue(self.path.read_bytes().startswith(b'\xef\xbb\xbf'))
        self.assertEqual(self.path.read_text('utf-8-sig'), '标签名,标签值\n')

    async def test_snapshot_matches_bytes_even_if_file_changes_during_parse(self):
        parse = self.manager._parse_tags_csv

        def replace_and_parse(raw):
            self.path.write_text('标签名,标签值\n外部,修改\n', encoding='utf-8')
            return parse(raw)

        with patch.object(self.manager, '_parse_tags_csv', side_effect=replace_and_parse):
            old = await self.call(self.api.get_tags_csv)
        self.assertEqual(old['data'], {'夜晚': {'月亮': 'moon'}})
        self.assertEqual(old['version'], hashlib.sha256(self.initial).hexdigest())
        current = self.path.read_bytes()
        await self.call(self.api.save_tags_csv, old, status=409)
        self.assertEqual(self.path.read_bytes(), current)

    async def test_concurrent_pages_and_unversioned_clients(self):
        version = (await self.call(self.api.get_tags_csv))['version']

        async def save(label):
            request = SimpleNamespace(match_info={'filename': FILE}, json=AsyncMock(
                return_value={'data': {label: label}, 'version': version}))
            return await self.api.save_tags_csv(request)

        a, b = await asyncio.gather(save('A'), save('B'))
        self.assertEqual(sorted([a.status, b.status]), [200, 409])
        winner = 'A' if a.status == 200 else 'B'
        for payload in ({'data': {}}, {'data': {}, 'version': version}, {'data': {}, 'version': None}):
            conflict = await self.call(self.api.save_tags_csv, payload, status=409)
            self.assertEqual(conflict['code'], 'CSV_CONFLICT')
            self.assertNotIn('version', conflict)
        self.assertEqual(self.manager.load_tags_csv(FILE), {winner: winner})
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    async def test_unreadable_files_are_not_empty_snapshots(self):
        for raw in (b'', b'\xff', b'one-column', b'a,b\n"unterminated', b'a,b\nx',
                    b'a,b\nx,1\nx,2', b'a,b\nx,1\ny,2,x'):
            self.path.write_bytes(raw)
            failed = await self.call(self.api.get_tags_csv, status=400)
            self.assertEqual(failed['code'], 'CSV_INVALID')
            self.assertNotIn('data', failed)
            self.assertNotIn('version', failed)
        await self.call(self.api.get_tags_csv, filename='../outside.csv', status=400)
        await self.call(self.api.get_tags_csv, filename='missing.csv', status=404)
        await self.call(self.api.save_tags_csv, {'version': 'old', 'data': {}}, filename='missing.csv', status=409)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    async def test_invalid_or_missing_data_never_truncates(self):
        version = (await self.call(self.api.get_tags_csv))['version']
        await self.call(self.api.save_tags_csv, {'version': version}, status=400)
        for data in (None, [], {'x': [1]}, {'a': {'n': False}}, {'': 'x'}, {'__empty__': ''},
                     {'__placeholder__': 'x'}, {'x': ' a'}, {'x': '\0'}, {'x': 'a' * (csv.field_size_limit() + 1)}):
            failed = await self.call(self.api.save_tags_csv, {'version': version, 'data': data}, status=400)
            self.assertEqual(failed['code'], 'CSV_INVALID')
            self.assertEqual(self.path.read_bytes(), self.initial)

    async def test_failed_flush_or_replace_preserves_original_and_cleans_temp(self):
        version = (await self.call(self.api.get_tags_csv))['version']
        for operation in ('fsync', 'replace'):
            with patch.object(os, operation, side_effect=OSError('simulated disk error')):
                with patch('builtins.print'):
                    await self.call(self.api.save_tags_csv, {'version': version, 'data': {}}, status=500)
            self.assertEqual(self.path.read_bytes(), self.initial)
            self.assertEqual(list(self.path.parent.iterdir()), [self.path])


if __name__ == '__main__':
    unittest.main()
