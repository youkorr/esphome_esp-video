"""Independent diagnostics regression checks."""
import pathlib
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "portall"))
import diagnostics

diagnostics.configure(["Salon"])
diagnostics.lifecycle("Salon","starting")
diagnostics.record("Salon","secret token ignored")
for i in range(125):
    diagnostics.record("Salon","29.1 pictures/s, 30.0 made/s, 200.0 KiB/s, panel wait 3%, 2 skipped, worst gap 50 ms, loop 70.0 Hz, quality 60-80, rtt 18.0 ms, 1 unstuck, SECRET")
p = diagnostics.snapshot()["panels"][0]
assert len(p["samples"]) == 120 and p["samples"][-1]["fps"] == 29.1
assert p["samples"][-1]["quality_max"] == 80
assert "SECRET" not in repr(p)
diagnostics.lifecycle("Salon","starting")
assert not diagnostics.snapshot()["panels"][0]["samples"]
print("Diagnostics checks passed")
