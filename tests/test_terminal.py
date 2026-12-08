import base64
import importlib.util
import json
import os
from pathlib import Path
import secrets
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

spec = importlib.util.spec_from_file_location('terminal_agent', Path(__file__).parents[1] / 'agent/terminal_agent.py')
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)


@unittest.skipIf(os.name == 'nt', 'Linux integration tests; Windows requires pywinpty')
class TerminalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        agent.ROOT = Path(cls.temp.name)
        agent.TOKEN = secrets.token_urlsafe(32)
        agent.CLOUD = False
        cls.server = agent.ThreadingHTTPServer(('127.0.0.1', 0), agent.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = 'http://127.0.0.1:' + str(cls.server.server_port)

    @classmethod
    def tearDownClass(cls):
        for session in list(agent.SESSIONS.values()):
            session.close()
        cls.server.shutdown()
        cls.server.server_close()
        cls.temp.cleanup()

    def request(self, path, body=None, token=None, headers=None):
        req = urllib.request.Request(self.url + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={'Authorization': 'Bearer ' + (agent.TOKEN if token is None else token),
                     'Content-Type': 'application/json', **(headers or {})})
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    def session(self, name):
        return self.request('/api/session', {'name': name, 'shell': 'bash'})['id']

    def wait_output(self, sid, expected, timeout=6):
        deadline = time.monotonic() + timeout
        output = ''
        while time.monotonic() < deadline:
            output = self.request('/api/output?id=' + sid)['data']
            if expected in output:
                return output
            time.sleep(.05)
        self.fail('Expected output not found: ' + expected + '\n' + output[-2000:])

    def test_authentication_and_cors(self):
        self.assertEqual(self.request('/health', token='wrong')['status'], 'ok')
        for kwargs in ({'token': 'wrong'}, {'headers': {'Origin': 'https://untrusted.example'}}):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request('/api/state', **kwargs)
            self.assertEqual(error.exception.code, 401)

    def test_file_paths_and_binary_round_trip(self):
        content = bytes(range(256))
        self.request('/api/upload', {'files': [{'path': 'binary/data.bin', 'content': base64.b64encode(content).decode()}]})
        response = self.request('/api/file?path=binary/data.bin')
        self.assertEqual(base64.b64decode(response['content']), content)
        for name in ('../outside.txt', '/etc/passwd', 'C:/file.json'):
            with self.assertRaises(urllib.error.HTTPError):
                self.request('/api/save', {'path': name, 'content': ''})

    def test_python_with_adjacent_json_and_interactive_input(self):
        script = 'import json\nfrom pathlib import Path\nprint("CONFIG="+json.loads(Path("config.json").read_text())["message"],flush=True)\nname=input("NAME? ")\nprint("WELCOME="+name,flush=True)\nPath("saved.json").write_text(json.dumps({"name":name}))\n'
        self.request('/api/upload', {'files': [
            {'path': 'project space/main.py', 'content': base64.b64encode(script.encode()).decode()},
            {'path': 'project space/config.json', 'content': base64.b64encode(b'{"message":"JSON_OK"}').decode()}]})
        sid = self.session('Python JSON')
        self.request('/api/run', {'id': sid, 'path': 'project space/main.py'})
        self.wait_output(sid, 'CONFIG=JSON_OK')
        self.request('/api/input', {'id': sid, 'data': 'Carlos\r'})
        self.wait_output(sid, 'WELCOME=Carlos')
        self.assertEqual(json.loads((agent.ROOT/'project space/saved.json').read_text()), {'name': 'Carlos'})
        self.request('/api/close', {'id': sid})

    def test_parallel_sessions_are_independent_and_interruptible(self):
        first, second = self.session('First'), self.session('Second')
        self.request('/api/input', {'id': first, 'data': 'export STUDIO_TEST=FIRST; cd /tmp; echo FIRST_READY\r'})
        self.wait_output(first, 'FIRST_READY')
        self.request('/api/input', {'id': second, 'data': 'printf "VALUE=<%s>\\n" "$STUDIO_TEST"; pwd\r'})
        output = self.wait_output(second, 'VALUE=<>')
        self.assertIn(str(agent.ROOT), output)
        self.request('/api/input', {'id': first, 'data': 'sleep 30\r'})
        time.sleep(.1)
        self.request('/api/input', {'id': first, 'data': '\x03'})
        self.request('/api/input', {'id': first, 'data': "printf 'INTERRUPT_%s\\n' OK\r"})
        self.wait_output(first, 'INTERRUPT_OK')
        self.request('/api/resize', {'id': second, 'rows': 45, 'cols': 130})
        self.request('/api/close', {'id': first})
        self.request('/api/close', {'id': second})

    def test_output_cursor_does_not_duplicate(self):
        sid = self.session('Cursor')
        self.wait_output(sid, '$')
        output = self.request('/api/output?id=' + sid)
        later = self.request('/api/output?id=' + sid + '&after=' + str(output['cursor']))
        self.assertEqual(later['data'], '')
        self.request('/api/close', {'id': sid})


if __name__ == '__main__':
    unittest.main()
