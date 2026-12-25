"""Spawn real child interpreters so non-daemon/atexit hangs are observable."""
from pathlib import Path
import subprocess
import sys
import time
import unittest

NODE = Path(__file__).resolve().parents[1] / 'node'
CHILD = r'''
import _thread, json, signal, socket, sys, threading, time
sys.path.insert(0, sys.argv[1])
import node
mode = sys.argv[2]
entered = threading.Event()

class FakeClient:
    def __init__(self, config): pass
    def register(self):
        if mode == 'register':
            entered.set()
            threading.Event().wait(60)
        return {'collectors': {'system': {'ttl': 60}} if mode == 'collector' else {}}
    def poll(self):
        if mode == 'poll':
            entered.set()
            threading.Event().wait(60)
        return {'collectors': {}}
    def report_many(self, entries): return {'collectors': {}}
    def close(self):
        if mode == 'close': threading.Event().wait(60)

class SlowCollector:
    def __init__(self, config): pass
    def safe_collect(self):
        entered.set()
        threading.Event().wait(60)
        return {'data': {}}

config = {'key':'a'*64, 'node_id':'test', 'node_name':'test', 'poll_interval':1,
          'collectors':{'system':{'enabled':True,'interval':2}}}
if mode == 'http':
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    listener.listen()
    config['server'] = 'http://127.0.0.1:' + str(listener.getsockname()[1]) + '/api'
    def accept_stalled_http():
        connection, _ = listener.accept()
        connection.recv(4096)
        entered.set()
        threading.Event().wait(60)
    threading.Thread(target=accept_stalled_http, daemon=True).start()
else:
    node.NodeClient = FakeClient
node.COLLECTOR_REGISTRY['system'] = SlowCollector
if mode == 'close': entered.set()
def interrupt():
    if not entered.wait(4):
        print('signal condition not reached', flush=True)
        return
    time.sleep(0.1)
    _thread.interrupt_main(signal.SIGINT)
threading.Thread(target=interrupt, daemon=True).start()
code = node.run(config)
assert code == 0, code
assert signal.getsignal(signal.SIGINT) == signal.default_int_handler
print('stopped cleanly', flush=True)
'''


class ShutdownTests(unittest.TestCase):
    def test_ctrl_c_exits_even_with_blocked_work(self):
        for mode in ['register', 'poll', 'collector', 'close', 'http']:
            with self.subTest(mode=mode):
                started = time.monotonic()
                child = subprocess.run([sys.executable, '-c', CHILD, str(NODE), mode], capture_output=True, timeout=6)
                self.assertEqual(child.returncode, 0, child.stderr.decode(errors='replace'))
                self.assertIn(b'stopped cleanly', child.stdout)
                self.assertLess(time.monotonic() - started, 5)


if __name__ == '__main__':
    unittest.main()
