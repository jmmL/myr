"""python organic/test_summarise_333.py: summarise_333 on small made-up xctrace exports (ids, refs, a missing table)."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

d = Path(tempfile.mkdtemp())
w = lambda name, body: (d / name).write_text(f"<trace-query-result><node>{body}</node></trace-query-result>")   # noqa: E731
w("cpu.time-profile.xml", '<row><thread id="1" fmt="Main Thread 0x1a"><tid id="2">7</tid></thread><weight id="3" fmt="1.00 ms">1000000</weight></row>'
  '<row><thread ref="1"/><weight ref="3"/></row>')
w("gpu.metal-gpu-state-intervals.xml", '<row><duration id="1" fmt="3 us">3000</duration><gpu-state id="2" fmt="Idle">Idle</gpu-state></row>'
  '<row><duration id="3" fmt="2 ms">2000000</duration><gpu-state ref="2"/></row><row><duration ref="3"/><gpu-state id="4" fmt="Active">Active</gpu-state></row>')
out = json.loads(subprocess.run([sys.executable, str(Path(__file__).with_name("summarise_333.py")), str(d)], capture_output=True, text=True, check=True).stdout)
assert out["cpu_seconds_by_thread"] == {"Main Thread": 0.002}, out
assert out["gpu_states"]["seconds"] == {"Idle": 0.002, "Active": 0.002}, out
assert out["gpu_states"]["idle_gaps_count_seconds"]["under 5 us"] == [1, 0.0] and out["gpu_states"]["idle_gaps_count_seconds"]["over 1 ms"] == [1, 0.002], out
assert "error" in out["gpu_seconds_by_label"], out
print("PASS")
