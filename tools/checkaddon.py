#!/usr/bin/env python3
"""Check the add-on's config.yaml against itself before it reaches anybody.

The Supervisor validates a user's saved options against `schema:`, so an
option that appears under `options:` and not under `schema:` does not merely
go unused -- the add-on refuses to start, with "Unknown option". It was shipped
once, on `browser:`, and there is no way to notice it from a Python test or
from `esphome config`: it is a rule about one YAML file's two halves.

The reverse is worth saying too. A key in `schema:` with no default under
`options:` is legal, but a required one (no trailing `?`) that nobody can have
set is an add-on nobody can start either.

It also checks the two things about the image that a Python test cannot see:
that every local module run.py imports is actually copied into it, and that
the version in config.yaml matches the Dockerfile's ARG BUNDLE.

    python3 tools/checkaddon.py portall/config.yaml
"""
import ast
import json
import os
import tempfile
import pathlib
import re
import subprocess
import sys

import yaml


def check(path):
    doc = yaml.safe_load(pathlib.Path(path).read_text())
    faults = []
    options = doc.get("options") or {}
    schema = doc.get("schema") or {}

    missing = [k for k in options if k not in schema]
    if missing:
        faults.append(
            f"under options: but not under schema: {', '.join(sorted(missing))}"
            f" -- the Supervisor will refuse these as unknown options"
        )

    # A list of dictionaries -- panels -- is described by one specimen entry,
    # so the same rule applies one level down.
    for key, value in options.items():
        entries = value if isinstance(value, list) else []
        spec = schema.get(key)
        if not entries or not isinstance(spec, list) or not spec:
            continue
        allowed = set(spec[0])
        used = set().union(*(set(e) for e in entries if isinstance(e, dict)))
        unknown = used - allowed
        if unknown:
            faults.append(
                f"in the {key} example but not in its schema: "
                f"{', '.join(sorted(unknown))}"
            )

    required = [
        k for k, v in schema.items()
        if isinstance(v, str) and not v.endswith("?") and k not in options
    ]
    if required:
        faults.append(
            f"required by schema: with no default under options: "
            f"{', '.join(sorted(required))}"
        )

    if faults:
        print(f"  ECHEC  {path}")
        for fault in faults:
            print(f"         {fault}")
        return 1
    print(f"  ok     {path}  ({len(options)} options, version "
          f"{doc.get('version')})")
    return 0


def check_image(folder):
    """What the image will contain, against what run.py needs from it.

    The fault this exists for: launcher.py was added beside run.py and
    imported at the top of it, and the Dockerfile was never told to copy it.
    Everything validated -- the YAML, the Python, the launcher's own tests --
    and the add-on died on ModuleNotFoundError before serving a panel, because
    nothing anywhere compares one file's imports against another file's COPY
    lines.

    The version pair is here for the same reason: Docker caches a layer on its
    command string alone, so an add-on whose ARG BUNDLE did not move is an
    add-on that ships the previous build's senders and browser.
    """
    folder = pathlib.Path(folder)
    dockerfile = folder / "Dockerfile"
    entry = folder / "run.py"
    if not dockerfile.exists() or not entry.exists():
        return 0
    docker_text = dockerfile.read_text()
    faults = []

    # What lands in the image, whether copied from the build context or
    # fetched over the network.
    shipped = set()
    for line in docker_text.splitlines():
        words = line.split()
        if words and words[0].upper() in ("COPY", "ADD") and len(words) >= 3:
            shipped.update(pathlib.PurePosixPath(w).name for w in words[1:-1])

    # What run.py needs, and what THOSE need in turn. Only modules that exist
    # as files beside it: anything else is a package pip installed and not
    # this Dockerfile's business. Following the chain matters -- run.py
    # imports the launcher, and the launcher imports the logos, and the file
    # two steps out is exactly the one nobody thinks to add a COPY for.
    local, pending = set(), [entry]
    while pending:
        tree = ast.parse(pending.pop().read_text())
        needed = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                needed.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                needed.add(node.module.split(".")[0])
        for name in needed:
            if (folder / f"{name}.py").exists() and name not in local:
                local.add(name)
                pending.append(folder / f"{name}.py")
    missing = sorted(n for n in local if f"{n}.py" not in shipped)
    if missing:
        faults.append(
            f"the add-on needs {', '.join(missing)}, and the Dockerfile never "
            f"copies {', '.join(n + '.py' for n in missing)} -- the add-on "
            f"will die on ModuleNotFoundError before serving a panel"
        )

    # What the Supervisor shows, and what it will not show. The Documentation
    # tab reads DOCS.md; a README.md is for whoever is reading the repository
    # on GitHub and is never displayed in Home Assistant -- which is how this
    # add-on shipped with an empty Documentation tab and a perfectly good
    # README nobody could see from the panel they had just installed.
    for name, why in (("DOCS.md", "the Documentation tab is empty without it"),
                      ("CHANGELOG.md", "the Changelog tab is empty without it"),
                      ("icon.png", "the store shows a blank square without it"),
                      ("logo.png", "the add-on's page has no header without it")):
        if not (folder / name).exists():
            faults.append(f"no {name} -- {why}")

    # A relative image in DOCS.md is a broken image. The Supervisor hands that
    # file to the frontend as text and renders it there, with no base address
    # to resolve a path against, so ![Portall](logo.png) -- which GitHub draws
    # perfectly -- arrives on the Documentation tab as a broken-picture icon.
    # Shipped exactly that way and reported from the store.
    # Both of them: DOCS.md is the Documentation tab and README.md is the INFO
    # tab, which is the half that was got wrong twice -- a README is not only
    # for GitHub here, it is the first thing anybody sees after installing.
    for name, tab in (("DOCS.md", "Documentation"), ("README.md", "Info")):
        page = folder / name
        if not page.exists():
            continue
        text = page.read_text()
        pictures = [
            src for src in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text)
            if not src.startswith(("http://", "https://", "data:"))
        ]
        links = [
            src for src in re.findall(r"(?<!!)\[[^\]]*\]\(([^)]+)\)", text)
            if not src.startswith(("http://", "https://", "#", "mailto:"))
        ]
        if pictures:
            faults.append(
                f"{name} points at {', '.join(pictures)} for a picture, and a "
                f"relative path never resolves on the {tab} tab -- use a full "
                f"https:// address or drop the picture"
            )
        if links:
            faults.append(
                f"{name} links to {', '.join(links)}, which goes nowhere on the "
                f"{tab} tab: the file is rendered with no base address. Name "
                f"the tab in words instead"
            )

    config = folder / "config.yaml"
    if config.exists():
        version = str(yaml.safe_load(config.read_text()).get("version"))
        # docker_text and not text: a loop above reads DOCS.md and README.md
        # into a variable called text, and for several releases this line
        # searched a README for ARG BUNDLE, found nothing, and passed in
        # silence -- so the one check meant to stop a stale image never ran.
        bundle = re.search(r"^ARG BUNDLE=(\S+)", docker_text, re.M)
        if bundle and bundle.group(1) != version:
            faults.append(
                f"config.yaml is {version} and ARG BUNDLE is "
                f"{bundle.group(1)} -- Docker will reuse the cached layers and "
                f"ship the previous build's senders and browser"
            )

    if faults:
        print(f"  ECHEC  {dockerfile}")
        for fault in faults:
            print(f"         {fault}")
        return 1
    print(f"  ok     {dockerfile}  ({len(shipped)} files in the image)")
    return 0


def check_reaches_sender(folder):
    """Does every option in the form actually reach ha_send.py?

    The fault this exists for, found the same day it was written: `locale` was
    added to config.yaml, to its schema and to run.py's SHARED_KEYS, and still
    never reached a panel -- command_for() emits from its OWN list of keys, and
    that list had not been touched. Nothing failed. The form offered a setting
    that did nothing at all, which is worse than not offering it.

    It is the launcher.py fault again in a different pair of lists, so it is
    checked the same way: by running the thing rather than by reading it.
    """
    folder = pathlib.Path(folder)
    doc = yaml.safe_load((folder / "config.yaml").read_text())
    schema = doc.get("schema") or {}
    sys.path.insert(0, str(folder))
    try:
        import run  # noqa: PLC0415 - the point is to import the shipped file
    except Exception as err:  # noqa: BLE001 - any failure is the answer
        print(f"  ECHEC  {folder}/run.py could not be imported: {err}")
        return 1

    # The ones that are the add-on's own business rather than the sender's.
    ITS_OWN = {
        "name", "token", "kiosk_pin",  # passed only in the sender environment
        # Consumed by the local launcher speedtest service, never a sender flag.
        # tools/checkspeedtest.py checks target selection and HTTP request handling.
        "speedtest_key", "speedtest_port",
        # Not a flag of its own: it decides whether there is a --profile at
        # all, and what directory it names.
        "keep_profile",
        # A folder copied into that profile once, by this file, before any
        # sender starts.
        "import_profile",
        # A switch that WITHHOLDS the links' tokens rather than adding a flag.
        "home_assistant",
        # Read HERE, by PanelStatus, which asks Home Assistant for the screen's
        # Wi-Fi and Bluetooth for the launcher; the sender never needs it.
        "esphome_device",
        # This one starts a HomeKit accessory HERE; what it adds to the
        # sender's line is --control, which is wider than the option and so
        # is not named after it. tools/checkhomekit.py runs command_for and
        # requires that flag, so it is checked somewhere rather than nowhere.
        "homekit",
        # A link's other names for voice_links: read by run.py into the
        # automation it writes in Home Assistant, and never a sender's flag.
        # tools/checkvoicelinks.py checks it reaches the automation.
        "voice",
        # Whether the panel is served at all: read in main() before any
        # sender exists. tools/checkpanels.py checks a switched-off panel
        # gets no sender and keeps its profile.
        "enabled",
        # On unless false, so it emits a flag only when turned OFF
        # (--no-refine). tools/checksharp.py runs command_for both ways.
        "sharp",
        # On unless false, so it too emits a flag only when turned OFF
        # (--no-jpeg-optimize). tools/checkjpegopt.py runs command_for both ways.
        "jpeg_optimize",
        # The telephone "envoie ça sur mon téléphone" sends to: read HERE,
        # when a sender hands its page over, and never a sender's flag.
        # tools/checknotices.py sends a page to a stand-in phone service.
        "phone",
    }

    def leaves(spec, path=()):
        """Every setting in the schema, as (path, spec), groups walked into.

        Lists too, and that is not a detail: an add-on schema spells a list of
        objects as a one-element list, so panels: and links: are lists rather
        than dicts. Walking only dicts examined eight of this form's
        twenty-seven settings and passed -- with a panel's whole advanced:
        group, the newest and least proven part of it, never looked at once.
        """
        if isinstance(spec, str):
            yield path, spec
        elif isinstance(spec, dict):
            for name, inner in spec.items():
                yield from leaves(inner, path + (name,))
        elif isinstance(spec, list) and spec:
            yield from leaves(spec[0], path)

    def nest(path, value):
        out = value
        for step in reversed(path):
            out = {step: out}
        return out

    def probe_for(spec):
        if spec.startswith("bool"):
            return True
        if spec.startswith(("int", "float", "port")):
            return 7
        if spec.startswith("list("):
            return spec[spec.index("(") + 1:spec.rindex(")")].split("|")[0]
        return "probe"

    def emitted(options):
        """The command line the add-on really builds, through its own loader.

        Through a file and load_panels() rather than command_for() alone,
        because since 4.0.0 the form is grouped and regroup() sits between the
        two. Checking the far end only would have gone on passing while the
        group in the middle dropped everything -- which is the shape of every
        fault this check exists for.
        """
        handle, path = tempfile.mkstemp(suffix=".json")
        os.close(handle)
        pathlib.Path(path).write_text(json.dumps(options))
        previous = os.environ.get("UDISP_CONFIG")
        os.environ["UDISP_CONFIG"] = path
        try:
            run._config = {}
            panels = run.load_panels()
            # Assistant Home selection is resolved by route_to_launcher().
            # Test the actual sender flag after normal launcher routing.
            if panels and options.get("panels", [{}])[0].get("url") == "launcher":
                run.route_to_launcher(panels, "http://127.0.0.1:8124/")
            return run.command_for(panels[0]) if panels else []
        finally:
            os.unlink(path)
            if previous is None:
                os.environ.pop("UDISP_CONFIG", None)
            else:
                os.environ["UDISP_CONFIG"] = previous

    def flat_name(path):
        """The name the sender knows a grouped setting by.

        Read out of run.py's own tables rather than restated, because a group
        that renames -- touch.mirror_x is touch_mirror_x on the command line --
        would otherwise be checked against a flag that never existed, and the
        check would report a fault in working code.
        """
        plan = run._PANEL_GROUPED if path[0] == "panels" else run._GROUPED
        for step in path[1:]:
            if not isinstance(plan, dict) or step not in plan:
                return path[-1]
            plan = plan[step]
        return plan if isinstance(plan, str) else path[-1]

    panel = {"name": "probe", "host": "1.2.3.4", "url": "http://x/",
             "width": 800, "height": 1280, "rotate": "0",
             "touch": {"rotate": "0"}}
    faults = []
    # AirPlay is an add-on receiver, not an ESP32 sender option. Verify its
    # actual configuration route instead of inventing --bind/--peer flags.
    if "airplay_lab" in schema:
        from unittest.mock import patch
        try:
            lab = {"enabled": True, "panel": "probe", "name": "Portall Lab"}
            emitted({"panels": [panel], "airplay_lab": lab})
            actual = run.launcher.airplay_lab.options(run._config.get("airplay_lab"))
            expected = {"panel": lab["panel"], "name": lab["name"], "bind": "", "peer": ""}
            if actual != expected:
                faults.append("airplay_lab options lost in configuration loader")
            for invalid in ({**lab, "enabled": False}, {**lab, "bind": "0.0.0.0"},
                            {**lab, "peer": "8.8.8.8"}, {**lab, "panel": ""}):
                if run.launcher.airplay_lab.options(invalid) is not None:
                    faults.append("airplay_lab accepted invalid or disabled configuration")
            # Exercise the real launcher provisioning without opening sockets
            # or writing private keys; the browser CI tests the real listener.
            config = {"links": [{"name": "Test", "url": "https://example.test/"}],
                      "airplay_lab": lab}
            import native_airplay
            from portall_audio import sink_name
            selected = {**panel, "host": "192.168.1.15"}
            with patch.dict(run._SCREENS, {"probe": selected}, clear=True), \
                    patch.object(native_airplay, "Receiver") as receiver, \
                    patch.object(run.launcher, "start", return_value="http://127.0.0.1:8124/") as start:
                run.start_launcher(config, screens=("probe",))
                if receiver.call_count != 1 or receiver.call_args.args != (
                        expected, selected["host"], sink_name(selected["host"])):
                    faults.append("airplay_lab config or selected audio sink did not reach native receiver")
                if start.call_args.kwargs.get("airplay_receiver") is not receiver.return_value:
                    faults.append("airplay_lab receiver did not reach launcher")
                if not selected.get("_native_airplay"):
                    faults.append("selected panel did not receive native navigation marker")
                argv=run.command_for({**selected, "url": "http://127.0.0.1:8124/?panel=probe"})
                if ("--native-airplay-home" not in argv or
                        argv[argv.index("--native-airplay-home")+1]!="http://127.0.0.1:8124/"):
                    faults.append("selected panel did not receive canonical native navigation URL")
                receiver.reset_mock()
                run.start_launcher(config, screens=("other",))
                run.start_launcher(config, screens=("probe", "other"))
                run.start_launcher({**config, "airplay_lab": {**lab, "enabled": False}},
                                   screens=("probe",))
                if receiver.called:
                    faults.append("airplay_lab provisioned an unauthorized launcher")
        except Exception as err:
            faults.append(f"airplay_lab configuration routing: {type(err).__name__}: {err}")
    if "carplay" in schema:
        from unittest.mock import patch
        try:
            cp={"enabled":True,"panel":"probe","name":"Portall CarPlay"}
            emitted({"panels":[panel],"carplay":cp})
            assert run.launcher.receiver_settings.carplay_options(run._config.get("carplay"))=={"panel":"probe","name":"Portall CarPlay"}
            with patch.object(run.launcher,"start",return_value="http://127.0.0.1:8124/") as start:
                config={"links":[{"name":"Test","url":"https://example.test/"}],"carplay":cp}
                for screens,allowed in [(("probe",),True),(("other",),False),(("probe","other"),False)]:
                    run.start_launcher(config,screens=screens)
                    assert bool(start.call_args.kwargs.get("carplay"))==allowed
                    assert any(link.get("url")=="/carplay" for link in start.call_args.args[0])==allowed
        except Exception as err:
            faults.append(f"carplay configuration routing: {type(err).__name__}: {err}")
    for path, spec in leaves(schema):
        # The launcher's appearance is the PAGE's, built here and served from
        # 127.0.0.1; no sender ever sees it. links: and a panel's identity are
        # this file's business too, and so is a panel's own launcher under
        # launchers: -- tools/checkpanels.py opens those pages and reads them.
        # Security camera entities are consumed by launcher.start(), not
        # ha_send.py; checkprism_browser.py exercises their real camera routes.
        # alerts: are run.py's as well: it follows their sensors and hands a
        # sender an `alert` line, never a flag -- tools/checkalerts.py drives
        # that from the form's own shape to the camera on a fake panel.
        if path[0] in ("launcher", "links", "launchers", "alerts", "security_cameras", "secondary_display", "airplay_lab", "carplay") \
                or path[-1] in ITS_OWN:
            continue
        flag = "--" + flat_name(path).replace("_", "-")
        value = probe_for(spec)
        if path == ("panels", "advanced", "assistant_home"):
            # Check both directions through the real grouped config loader,
            # launcher routing and command line, including explicit opt-out.
            for enabled in (True, False):
                options = {"panels": [{**panel, "url": "launcher",
                                      "advanced": {"assistant_home": enabled}}]}
                if ("--assistant-home" in emitted(options)) != enabled:
                    faults.append(f"assistant_home: {enabled} did not reach launcher routing")
            continue
        if path[0] == "panels":
            # The leaf lives inside a panel, under touch: or advanced: or at
            # its own level. Its path here starts panels -> <group?> -> key.
            # Everything after "panels" is the shape inside one panel, group
            # and all -- so it is nested rather than flattened, which is what
            # puts advanced: through regroup() the way a real form does.
            where = {**panel}
            where.update(nest(path[1:], value))
            options = {"panels": [where]}
        else:
            options = {"panels": [panel], **nest(path, value)}
        if flag not in emitted(options):
            faults.append(
                f"{'.'.join(path)} is in the form but the add-on never emits "
                f"{flag}, so setting it does nothing"
            )
    if faults:
        print(f"  ECHEC  {folder}/run.py")
        for fault in faults:
            print(f"         {fault}")
        return 1
    print(f"  ok     {folder}/run.py  (sender options and AirPlay receiver routing verified)")
    return 0


def check_version_moved(folder):
    """Has anything the image ships changed since the version last moved?

    The fault this exists for reached a user, who asked the only question that
    could have found it: "il ya pas de mise a de addon?" -- there was no
    update offered, because the version had been bumped and then more work had
    been done on top of it. Home Assistant offers an update when the version
    in config.yaml is newer than the installed one, so work that lands after a
    bump is invisible until the NEXT bump. Nothing compared the two: the check
    above only holds config.yaml and ARG BUNDLE against each other, and they
    agreed perfectly while shipping nothing.

    Asked of git, because that is the only thing that knows when the version
    last changed. Outside a repository it says so and passes -- a check that
    cannot run is not a failure.
    """
    folder = pathlib.Path(folder)
    doc = yaml.safe_load((folder / "config.yaml").read_text())
    version = str(doc.get("version", ""))
    root = folder.parent

    def git(*args):
        try:
            out = subprocess.run(("git",) + args, cwd=root, text=True,
                                 capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
        return out.stdout.strip() if out.returncode == 0 else None

    if git("rev-parse", "--git-dir") is None:
        print(f"  --     {folder}/config.yaml  (not a git checkout, version "
              f"{version} not checked against what changed)")
        return 0
    rel = f"{folder.name}/config.yaml"

    # Walked rather than searched. `git log -S<string>` matches the commit that
    # REMOVED a string as readily as the one that added it, so asking for the
    # current version found the NEXT bump when there was one and reported that
    # nothing had changed since -- a check that passed on exactly the state it
    # was written to catch.
    bump = None
    for commit in (git("log", "--format=%H", "--", rel) or "").splitlines():
        blob = git("show", f"{commit}:{rel}")
        if blob is None:
            break
        found = re.search(r'^version:\s*"?([^"\s]+)"?', blob, re.M)
        if found and found.group(1) == version:
            bump = commit          # keep walking back for the FIRST one
        else:
            break                  # the version changed here, so stop
    if not bump:
        print(f"  --     {folder}/config.yaml  (version {version} is not "
              f"committed yet, so there is nothing to compare)")
        return 0

    # What the image actually carries, read off the Dockerfile rather than
    # assumed: the files COPY'd from the build context, the senders ADD'd by
    # URL, and config.yaml, whose options the Supervisor only offers on a new
    # version. Deliberately NOT the whole folder -- DOCS.md, README.md and
    # CHANGELOG.md are read by the Supervisor from the repository itself, so
    # making a correction to them force a version bump would mean every reader
    # of the documentation re-downloading a browser for nothing.
    shipped = [rel]
    # The settings page's translations are the other thing an INSTALLED
    # add-on only picks up on a new version: the Supervisor keeps the copy it
    # took at install or update (apps/data.py, system[slug] = app.data), so a
    # corrected name would reach nobody until the next bump.
    if (folder / "translations").is_dir():
        shipped.append(f"{folder.name}/translations")
    for line in (folder / "Dockerfile").read_text().splitlines():
        words = line.split()
        if not words or words[0].upper() not in ("COPY", "ADD"):
            continue
        for word in words[1:-1]:
            name = pathlib.PurePosixPath(word).name
            if not name.endswith(".py"):
                continue
            # A COPY names a file beside run.py; an ADD names one by URL, and
            # the senders it fetches live under components/portall.
            if (folder / name).exists():
                shipped.append(f"{folder.name}/{name}")
            elif (root / "components" / "portall" / name).exists():
                shipped.append(f"components/portall/{name}")
    after = git("log", "--format=%h %s", f"{bump}..HEAD", "--", *shipped)
    changed = [l for l in (after or "").splitlines() if l.strip()]
    # The bump commit itself usually carries a CHANGELOG entry and nothing
    # else needs to follow it; what matters is work landing AFTER it.
    if changed:
        print(f"  ECHEC  {folder}/config.yaml")
        print(f"         version is still {version}, but {len(changed)} "
              f"commit(s) have changed what the image ships since it moved:")
        for line in changed[:6]:
            print(f"           {line}")
        print(f"         Home Assistant offers an update on the version alone, "
              f"so none of this reaches a panel until it is bumped.")
        return 1
    print(f"  ok     {folder}/config.yaml  (version {version} is newer than "
          f"everything the image ships)")
    return 0


def check_translations(folder):
    """Every setting has a name in every language, and no name is for nothing.

    The settings page shows a translation's `name` in place of the key, and
    falls back to the raw key for anything missing -- so a field left out is a
    word like `blank_after` in the middle of a French form, and a name for a
    key the schema dropped is one nobody will ever see. Both are silent in
    Home Assistant, which is why they are checked here. The shape is the
    Supervisor's own, SCHEMA_TRANSLATION_CONFIGURATION: a `name` that is a
    string, an optional `description`, and `fields` for what sits inside.
    """
    here = folder / "translations"
    if not here.is_dir():
        print(f"  ECHEC  {here}  (missing: the settings page shows raw keys)")
        return 1
    schema = yaml.safe_load((folder / "config.yaml").read_text())["schema"]

    def inner(spec):
        if isinstance(spec, list) and spec and isinstance(spec[0], dict):
            return spec[0]
        return spec if isinstance(spec, dict) else None

    def walk(spec, words, where, faults):
        for key, sub in spec.items():
            entry = (words or {}).get(key)
            at = ".".join(where + [key])
            if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) \
                    or not entry["name"].strip():
                faults.append(f"{at} has no name")
                continue
            if not isinstance(entry.get("description", ""), (str, type(None))):
                faults.append(f"{at} has a description that is not text")
            children = inner(sub)
            if children:
                walk(children, entry.get("fields"), where + [key], faults)
        for key in set(words or {}) - set(spec):
            faults.append(f"{'.'.join(where + [key])} is named but is no setting")

    bad = 0
    files = sorted(here.glob("*.yaml"))
    for lang in ("en", "fr"):
        if not (here / f"{lang}.yaml").exists():
            print(f"  ECHEC  {here}/{lang}.yaml  (missing)")
            bad += 1
    for path in files:
        faults = []
        words = (yaml.safe_load(path.read_text()) or {}).get("configuration")
        walk(schema, words, [], faults)
        if faults:
            print(f"  ECHEC  {path}")
            for fault in faults[:12]:
                print(f"         {fault}")
            bad += 1
        else:
            print(f"  ok     {path}  (every setting has a name)")
    return bad


def check_icons(folder):
    """Every `icon:` a document offers is an icon the launcher has.

    A name that is not in the list is drawn as the word itself, which on a
    tile is a typo nobody can explain. 4.36.0's own example offered `icon:
    dossier`, which did not exist -- reported from a panel within the hour.
    """
    import importlib.util
    import re
    spec = importlib.util.spec_from_file_location(
        "launcher_for_icons", folder / "launcher.py")
    sys.path.insert(0, str(folder))
    try:
        launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launcher)
    finally:
        sys.path.remove(str(folder))
    bad = []
    for name in ("DOCS.md", "README.md", "CHANGELOG.md"):
        path = folder / name
        if not path.exists():
            continue
        for match in re.finditer(r"^\s*(?:-\s*)?icon:\s*([^\s#]+)\s*$",
                                 path.read_text(), re.M):
            word = match.group(1).strip("'\"")
            if len(word) > 2 and launcher.icon_for(word) == word \
                    and not launcher.logo_markup(word, True):
                bad.append(f"{name}: icon: {word}")
    if bad:
        print(f"  ECHEC  icons offered that the launcher does not have: "
              + ", ".join(bad))
        return 1
    print("  ok     every icon a document offers is one the launcher has")
    return 0


if __name__ == "__main__":
    files = sys.argv[1:] or ["portall/config.yaml"]
    bad = sum(check(f) for f in files)
    bad += sum(check_image(pathlib.Path(f).parent) for f in files)
    bad += sum(check_reaches_sender(pathlib.Path(f).parent) for f in files)
    bad += sum(check_translations(pathlib.Path(f).parent) for f in files)
    bad += sum(check_version_moved(pathlib.Path(f).parent) for f in files)
    bad += sum(check_icons(pathlib.Path(f).parent) for f in files)
    sys.exit(bad)
