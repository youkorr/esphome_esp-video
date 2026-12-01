"""Retired layouts remain upgrade-compatible, not selectable."""
import json
import pathlib
import tempfile
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "portall"))
import appearance
import launcher

assert appearance.VALS["layout"] == ("classic","dashboard","prism")
for old in ("aurora","nexus"):
    assert appearance.configured({"layout":old})["layout"]=="prism"
    try:
        appearance._validated({"layout":old})
        raise AssertionError("retired layout accepted by editor")
    except ValueError:
        pass
    with tempfile.TemporaryDirectory() as tmp:
        path=pathlib.Path(tmp)/"look.json"
        path.write_text(json.dumps({"layout":old,"columns":5,"avatar":True}))
        pref=appearance.Preferences(appearance.DEFAULTS,path)
        assert pref.snapshot()["layout"]=="prism"
        assert pref.snapshot()["columns"]==5 and pref.snapshot()["avatar"]
    page=launcher.render([{"name":"TV","url":"switch.tv"}],layout=old,settings=True,avatar=True)
    assert 'id="prism-grid"' in page and 'id="av"' in page
    assert 'id="quick-panel"' not in page
options={"launcher":{"layout":"nexus","avatar":True},"launchers":[{"layout":"aurora","links":[{"token":"!secret test"}]},{"layout":"classic"},{"name":"inherited"}]}
assert appearance.migrate_options(options)==2
assert options["launcher"]=={"layout":"prism","avatar":True}
assert options["launchers"]==[{"layout":"prism","links":[{"token":"!secret test"}]},{"layout":"classic"},{"name":"inherited"}]
assert appearance.migrate_options(options)==0
print("Retired layout migration passed")
