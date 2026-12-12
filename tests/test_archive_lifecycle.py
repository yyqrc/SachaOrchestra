"""Isolated lifecycle persistence and process coordination regression tests."""
import json
import multiprocessing
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/sacha-orchestra/scripts"))
try:
    from archive_lifecycle import ArchiveLifecycle
finally:
    del sys.path[0]


def _complete_thread(path, tid, barrier):
    store = ArchiveLifecycle(Path(path))
    with store.lock(tid):
        generation = store.begin(tid, requested=True, inherit=False)
        barrier.wait(10)
        store.complete(tid, generation, "turn-" + tid, 100, 30)


def _hold_thread(path, ready, release):
    store = ArchiveLifecycle(Path(path))
    with store.lock("T"):
        ready.set()
        release.wait(15)


def _late_completion(path, ready, release, result):
    store = ArchiveLifecycle(Path(path))
    with store.lock("T"):
        generation = store.begin("T", requested=True, inherit=False)
    ready.set()
    if not release.wait(10):
        raise RuntimeError("completion was not released")
    with store.lock("T"):
        result.put(store.complete("T", generation, "old", 100, 30))
    store.abandon("T", generation, [])


def _migrate(path, barrier):
    store = ArchiveLifecycle(Path(path))
    barrier.wait(10)
    store.migrate([])


class ArchiveLifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.legacy = Path(tmp.name) / "archive.json"
        self.store = ArchiveLifecycle(self.legacy)
        self.ctx = multiprocessing.get_context("spawn")

    def start(self, target, *args):
        proc = self.ctx.Process(target=target, args=(str(self.legacy), *args))
        proc.start()
        self.addCleanup(self.stop, proc)
        return proc

    @staticmethod
    def stop(proc):
        if proc.is_alive():
            proc.terminate()
        proc.join(5)
        proc.close()

    def joined(self, proc):
        proc.join(15)
        self.assertEqual(proc.exitcode, 0)

    def test_independent_threads_write_concurrently(self):
        barrier = self.ctx.Barrier(2)
        a = self.start(_complete_thread, "A", barrier)
        b = self.start(_complete_thread, "B", barrier)
        self.joined(a)
        self.joined(b)
        self.assertEqual([e["thread_id"] for e in self.store.pending([])], ["A", "B"])

    def test_same_thread_exclusion_and_release_after_process_exit(self):
        ready, release = self.ctx.Event(), self.ctx.Event()
        proc = self.start(_hold_thread, ready, release)
        self.assertTrue(ready.wait(10))
        with self.store.lock("unrelated", timeout=0.1):
            pass
        with self.assertRaises(TimeoutError):
            with self.store.lock("T", timeout=0.1):
                self.fail("same-thread lock was not exclusive")
        proc.terminate()
        proc.join(5)
        self.assertFalse(proc.is_alive())
        with self.store.lock("T", timeout=1):
            pass

    def test_cancelled_running_intent_cannot_reappear(self):
        ready, release = self.ctx.Event(), self.ctx.Event()
        result = self.ctx.Queue()
        self.addCleanup(result.close)
        proc = self.start(_late_completion, ready, release, result)
        self.assertTrue(ready.wait(10))
        with self.store.lock("T"):
            self.store.clear("T")
        release.set()
        self.assertIsNone(result.get(timeout=10))
        self.joined(proc)
        self.assertIsNone(self.store.read("T"))

    def test_older_generation_cannot_overwrite_or_delete_newer_pending_record(self):
        ready, release = self.ctx.Event(), self.ctx.Event()
        result = self.ctx.Queue()
        self.addCleanup(result.close)
        proc = self.start(_late_completion, ready, release, result)
        self.assertTrue(ready.wait(10))
        with self.store.lock("T"):
            generation = self.store.begin("T", requested=True, inherit=False)
            self.store.complete("T", generation, "new", 200, 30)
        release.set()
        self.assertIsNone(result.get(timeout=10))
        self.joined(proc)
        self.assertEqual(self.store.read("T")["turn_id"], "new")
        self.assertEqual(self.store.read("T")["archive_after"], 230)

    def test_migration_is_concurrent_safe_and_preserves_original(self):
        original = json.dumps({"version": 1, "entries": [
            {"thread_id": "A", "turn_id": "old", "archive_after": 20, "completed_at": 10},
            {"thread_id": "B", "turn_id": "old-b", "archive_after": 40, "completed_at": 30},
        ]})
        self.legacy.write_text(original, encoding="utf-8")
        barrier = self.ctx.Barrier(2)
        a = self.start(_migrate, barrier)
        b = self.start(_migrate, barrier)
        self.joined(a)
        self.joined(b)
        self.assertFalse(self.legacy.exists())
        backups = list(self.legacy.parent.glob("archive.json.migrated-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), original)
        with self.store.lock("A"):
            self.store.clear("A")
        self.store.migrate([])
        self.assertEqual([e["thread_id"] for e in self.store.pending([])], ["B"])

    def test_resume_inherits_pending_and_running_is_never_swept(self):
        with self.store.lock("T"):
            first = self.store.begin("T", requested=True, inherit=False)
            self.store.complete("T", first, "old", 100, 30)
            second = self.store.begin("T", requested=False, inherit=True)
            self.assertNotEqual(first, second)
            self.assertEqual(self.store.pending([]), [])
            self.store.complete("T", second, "new", 200, 30)
            self.assertIsNone(self.store.begin("T", requested=False, inherit=False))
        self.assertEqual(self.store.pending([]), [])

    def test_corruption_is_isolated_and_clear_failure_is_not_success(self):
        with self.store.lock("T"):
            self.store.begin("T", requested=True, inherit=False)
        path = self.store._path("T")
        path.write_text("{broken", encoding="utf-8")
        warnings = []
        self.assertEqual(self.store.pending(warnings), [])
        self.assertTrue(warnings)
        with self.store.lock("T"):
            with self.assertRaises(ValueError):
                self.store.begin("T", requested=False, inherit=True)
            path.unlink()
            path.mkdir()
            with self.assertRaises(OSError):
                self.store.clear("T")


if __name__ == "__main__":
    unittest.main()
