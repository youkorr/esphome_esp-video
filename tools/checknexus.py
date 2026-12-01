"""Regression checks for the experimental launcher and safe diagnostics."""
import pathlib
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "portall"))
import appearance
import diagnostics
import launcher

assert appearance.configured({"layout": "nexus"})["layout"] == "nexus"
links = [{"name":"YouTube","url":"https://www.youtube.com/tv"}, {"name":"TV","url":"switch.tv"}]
for layout in ("classic", "dashboard", "aurora", "nexus"):
    page = launcher.render(links, layout=layout, avatar=True, settings=True, speedtest=True)
    assert page.count('id="av"') == 1, layout
    assert 'id="appearance-open"' in page
    assert 'data-entity="switch.tv"' in page
    if layout == "nexus":
        assert 'id="quick-panel"' in page and 'id="q-network"' in page
        assert 'class="dashboard nexus' in page
        assert 'nexus-side' in page
        assert 'id="nexus-assistant"' in page and 'class="nexus-nav"' in page
    else:
        assert 'id="quick-open"' not in page, layout
        assert 'id="quick-panel"' not in page, layout
        assert "wheelSum" not in page, layout
assert 'id="quick-panel"' not in launcher.render(links, layout="nexus", saver=True, settings=True)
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
print("Nexus and diagnostics checks passed")
