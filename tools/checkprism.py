"""Unit regression: persistence, known links, no effect on existing layouts."""
import pathlib
import tempfile
import sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"portall"))
import appearance
import launcher
import prism_ui
import base64
import xml.etree.ElementTree as ET

mime, encoded, badge = launcher.logos.PICTURES['stremio']
assert mime == 'image/svg+xml' and not badge
svg = ET.fromstring(base64.b64decode(encoded))
assert svg.tag.endswith('svg') and svg.find('.//{http://www.w3.org/2000/svg}linearGradient') is not None
for layout in ('classic','dashboard','prism'):
    page = launcher.render([{'name':'Stremio','url':'https://example.test/stremio','icon':'stremio'}],layout=layout,settings=True)
    assert 'data:image/svg+xml;base64,'+encoded in page, layout
links=[{"name":"Jellyfin","url":"https://example.test/one","icon":"jellyfin","token":"SECRET"},
       {"name":"TV","url":"switch.tv"}]
assert appearance.configured({"layout":"prism"})["layout"]=="prism"
assert all(not t["home"] for t in prism_ui.defaults(links)["tiles"])
assert prism_ui.ha_shortcut(links)==prism_ui.entries(links)[0][0]  # existing token marker
assert prism_ui.ha_shortcut([{"url":"switch.tv"}]) is None
with tempfile.TemporaryDirectory() as tmp:
    path=str(pathlib.Path(tmp)/"studio.json")
    store=prism_ui.Store(links,path)
    value=store.snapshot()
    value["palette"]="dusk"
    value["tiles"][0]["size"]="2x2"
    value["tiles"].reverse()
    assert store.save(value)==value
    assert prism_ui.Store(links,path).snapshot()==value
    assert "SECRET" not in pathlib.Path(path).read_text()
    for finish in prism_ui.CRYSTAL:
        crystal={**value,"palette":finish}
        assert store.save(crystal)==crystal
        assert prism_ui.Store(links,path).snapshot()==crystal
        page=launcher.render(links,layout="prism",avatar=True,settings=True,prism_state=crystal)
        assert "prism-"+finish+" prism-crystal" in page
        assert 'id="crystal-rail"' in page
        assert 'id="quick-panel"' not in page
    store.save(value)
    legacy={**value,"tiles":[{"id":"assistant","size":"2x1","color":1,"home":True,"frame":True}]+value["tiles"]}
    assert prism_ui.normalize(links,legacy)==value
    old={"palette":"dusk","tiles":[{k:v for k,v in t.items() if k not in ("home","frame")} for t in value["tiles"]]}
    assert prism_ui.normalize(links,old)==value
    expanded=prism_ui.Store(links+[{"url":"https://example.test/new"}],path).snapshot()["tiles"]
    assert len(expanded)==3 and not expanded[-1]["home"]
    chosen=store.snapshot()
    chosen["tiles"][0]["home"]=True
    assert store.save(chosen)==chosen
    assert prism_ui.Store(links,path).snapshot()==chosen
    store.save(value)
    invalid=store.snapshot()
    invalid["tiles"][0]["color"]=9
    try:
        store.save(invalid)
        raise AssertionError("invalid color accepted")
    except ValueError:
        pass
    assert store.snapshot()==value
for layout in ("classic","dashboard","prism"):
    page=launcher.render(links,layout=layout,avatar=True,settings=True,prism_state=value)
    assert page.count('id="av"')==1,layout
    assert page.count('id="appearance-open"')==1
    assert ('id="prism-grid"' in page)==(layout=="prism")
    assert 'id="quick-panel"' not in page
    if layout=="prism":
        assert page.count('id="prism-edit"')==1
        assert 'id="prism-head"' not in page and 'id="prism-empty"' not in page
        assert 'data-crystal-nav="assistant"' not in page
        assert 'data-key="assistant"' not in page
        assert 'data-crystal-nav="settings" id="appearance-open"' in page
        assert 'data-crystal-nav="studio" id="prism-edit"' in page
        assert 'prism-dusk' in page and 'data-entity="switch.tv"' in page
        assert 'data-size="2x2"' in page
assert 'id="prism-grid"' not in launcher.render(links,layout="prism",saver=True,settings=True)
cams=[{"entity":"camera.porch_fluide","name":"Porche"},{"entity":"camera.garden","name":"Jardin"},{"entity":"camera.garden"},{"entity":"camera.x/../secret"}]
assert len(prism_ui.cameras(cams))==2
page=launcher.render(links,layout="prism",avatar=True,settings=True,security_cameras=prism_ui.cameras(cams))
assert 'data-crystal-nav="security"' in page and 'data-camera="camera.porch_fluide"' in page
assert 'data-camera="camera.garden"' in page and 'data-crystal-nav="assistant"' not in page
assert 'data-crystal-nav="security"' not in launcher.render(links,layout="prism",settings=True)
print("Prism composition, migration and security checks passed")
