"""Future-compatible daemon workers; shutdown never joins stuck external IO."""
from concurrent.futures import Future
import queue
import threading


class NodeStopped(Exception):
    pass


class DaemonExecutor:
    def __init__(self, max_workers, thread_name_prefix='worker'):
        self.queue = queue.Queue()
        self.lock = threading.Lock()
        self.closed = False
        self.threads = []
        for index in range(max_workers):
            thread = threading.Thread(target=self._work, name=f'{thread_name_prefix}-{index}', daemon=True)
            thread.start()
            self.threads.append(thread)

    def _work(self):
        while True:
            item = self.queue.get()
            try:
                if item is None:
                    return
                future, function, args, kwargs = item
                if future.set_running_or_notify_cancel():
                    try:
                        result = function(*args, **kwargs)
                    except BaseException as exc:
                        future.set_exception(exc)
                    else:
                        future.set_result(result)
            finally:
                self.queue.task_done()

    def submit(self, function, *args, **kwargs):
        with self.lock:
            if self.closed:
                raise RuntimeError('Executor is shut down')
            future = Future()
            self.queue.put((future, function, args, kwargs))
            return future

    def shutdown(self, wait=True, cancel_futures=False):
        with self.lock:
            if not self.closed:
                self.closed = True
                if cancel_futures:
                    while True:
                        try:
                            item = self.queue.get_nowait()
                        except queue.Empty:
                            break
                        item[0].cancel()
                        self.queue.task_done()
                for _ in self.threads:
                    self.queue.put(None)
        if wait:
            for thread in self.threads:
                thread.join()


class InterruptibleClient:
    """Serialize requests off the main thread and check cancellation every 50 ms."""
    def __init__(self, client, stop):
        self.client = client
        self.stop = stop
        self.executor = DaemonExecutor(1, 'http')

    def _invoke(self, method, *args):
        if self.stop.is_set():
            raise NodeStopped()
        future = self.executor.submit(getattr(self.client, method), *args)
        while not future.done():
            if self.stop.wait(0.05):
                raise NodeStopped()
        if self.stop.is_set():
            raise NodeStopped()
        return future.result()

    def register(self):
        return self._invoke('register')

    def poll(self):
        return self._invoke('poll')

    def report_many(self, entries):
        return self._invoke('report_many', entries)

    def close(self):
        # Queue cleanup after any current request to avoid closing a connection
        # underneath another thread. A stalled close cannot hold up process exit.
        future = self.executor.submit(self.client.close)
        try:
            future.result(timeout=0.2)
        except Exception:
            pass
        finally:
            self.executor.shutdown(wait=False)
