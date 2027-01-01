"""The browser must replay exactly what the server decided. Runs physics.js in macOS's
built-in JavaScript shell, or in Node, and compares full-precision results."""
import json
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from server.game.physics import PHYSICS, simulate

JSC = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc"
ENGINE = JSC if Path(JSC).exists() else shutil.which("node")
SOURCE = Path(__file__).parent.parent / "web/js/physics.js"


@unittest.skipUnless(ENGINE, "needs jsc or node")
class Parity(unittest.TestCase):
    def test_same_path_in_both_languages(self):
        seeds = [0, 1, 2**31, 2**32 - 1] + [random.Random(7).getrandbits(32) for _ in range(1500)]
        code = SOURCE.read_text().replace("export ", "") + f"""
        const p = {json.dumps(PHYSICS)}, out = [];
        for (const seed of {json.dumps(seeds)}) {{
          const s = new BallSim(seed, p), hits = [];
          while (!s.done) {{ const h = s.step(); if (h >= 0) hits.push(h); }}
          out.push([s.steps, s.bucket, s.x, hits]);
        }}
        (typeof print === 'function' ? print : console.log)(JSON.stringify(out));"""
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "parity.js"
            script.write_text(code)
            done = subprocess.run([ENGINE, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout[:500])
        for seed, theirs in zip(seeds, json.loads(done.stdout), strict=True):
            ours = simulate(seed)
            self.assertEqual([ours["steps"], ours["bucket"], ours["x"], ours["hits"]], theirs, f"seed {seed}")


if __name__ == "__main__":
    unittest.main()
