"""write_json is safe when several threads save the same file at once."""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tracker import skills  # noqa: E402


class WriteJsonTests(unittest.TestCase):
    def test_parallel_writes_to_one_file(self):
        with tempfile.TemporaryDirectory() as d:
            path, errors = Path(d) / "cache" / "SPY-5m-live.json", []

            def save(i):
                try:
                    for k in range(40):
                        skills.write_json(path, {"writer": i, "k": k, "rows": list(range(200))})
                except Exception as e:  # noqa: BLE001 - collected for the assertion
                    errors.append(e)
            threads = [threading.Thread(target=save, args=(i,)) for i in range(8)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            self.assertEqual(errors, [])
            self.assertEqual(json.loads(path.read_text())["k"], 39)
            self.assertEqual([p.name for p in path.parent.iterdir()], ["SPY-5m-live.json"])   # no temp files left


if __name__ == "__main__":
    unittest.main()
