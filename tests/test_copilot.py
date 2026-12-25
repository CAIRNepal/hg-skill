"""The contributor copilot: the "done when" criteria of docs/proposals/contributor-copilot-plan.md."""
import io
import json
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import rdflib

REPO = Path(__file__).resolve().parents[1]
for d in (REPO / "src", REPO / "skills" / "common", REPO / "skills" / "01_heritage-extract" / "scripts",
          REPO / "skills" / "02_heritage-entity-resolution" / "scripts",
          REPO / "skills" / "06_heritage-contribute" / "scripts"):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))

from run_workspace import RunWorkspace
from hg import checks, cli, explore, ingest, matching, mcp_server, remote_mirror, review, safety, ui
from hg import decisions as dl
from hg.mirror import OxigraphMirror

API = "https://api.heritagegraph.cair-nepal.org/structure/72"
NT = f"""<{API}> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <https://cair-nepal.org/heritagegraph/ArchitecturalStructure> .
<{API}> <http://www.w3.org/2000/01/rdf-schema#label> "Taleju Bhavānī Mandira" .
"""
QUOTE = "The golden image of Taleju stands in Mulchowk."
CONTAINER = {
    "id": "heritageGraph:batch-copilot",
    "structures": [
        {"id": "heritageGraph:struct-taleju", "name": "Taleju Bhavānī Mandira"},
        {"id": "heritageGraph:struct-narayan-a", "name": "Narayan Mandir", "note": "Hadigaun"},
        {"id": "heritageGraph:struct-narayan-b", "name": "Narayan Mandir", "note": "Patan"},
    ],
    "places": [{"id": "heritageGraph:place-mulchowk", "name": "Mulchowk",
                "place_coordinates": "POINT(85.3079 27.7049)"}],
    "iconographic_objects": [{"id": "heritageGraph:object-idol", "name": "Golden Taleju image",
                              "note": "Kept in Mulchowk", "has_current_location": "heritageGraph:place-mulchowk"}],
}
CHUNKS = {"items": [{"chunk_id": "chunk-001", "text": QUOTE, "evidence_span": {"page_number": 4},
                     "sensitivity": "public", "license": None}]}
LINKS = {"links": {e: [{"chunk_id": "chunk-001", "quote": QUOTE, "field": "name"}] for e in (
    "heritageGraph:struct-taleju", "heritageGraph:struct-narayan-a", "heritageGraph:struct-narayan-b",
    "heritageGraph:place-mulchowk", "heritageGraph:object-idol")}}


def script(stage: str, name: str, *args, ok=(0,)):
    path = REPO / "skills" / stage / "scripts" / name
    done = subprocess.run([sys.executable, str(path), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    assert done.returncode in ok, done.stdout + done.stderr
    return done


def pipeline(run: Path, mirror: Path, ok=(0,)):
    script("02_heritage-entity-resolution", "resolve_entities.py", "--run-dir", run, "--mirror", mirror,
           "--gazetteers", run / "gazetteers", "--no-network")
    script("03_heritage-rdf-mapper", "map_to_rdf.py", "--run-dir", run)
    script("04_heritage-shacl-validate", "validate.py", "--run-dir", run, ok=ok)
    return script("05_heritage-diff", "diff_graph.py", "--run-dir", run, "--mirror", mirror, ok=(0, 1))


def make_run(tmp_path: Path, container=CONTAINER, links=LINKS, chunks=CHUNKS) -> Path:
    source = tmp_path / "source.txt"
    source.write_text(QUOTE, encoding="utf-8")
    ws = RunWorkspace.init(source, run_dir=tmp_path / "run")
    ws.artifact_path(0).write_text(json.dumps(chunks), encoding="utf-8")
    ws.artifact_path(1).write_text(json.dumps(container), encoding="utf-8")
    (ws.run_dir / "01_evidence.json").write_text(json.dumps(links), encoding="utf-8")
    (ws.run_dir / "gazetteers").mkdir()
    return ws.run_dir


def resolved(run: Path) -> dict:
    data = json.loads((run / "02_resolved.json").read_text(encoding="utf-8"))
    return {e["name"] + "|" + e.get("note", ""): e for c in data.values() if isinstance(c, list)
            for e in c if "name" in e}


def bundle_text(run: Path) -> str:
    # a fresh process, as a contributor runs it: no import paths set up by this test
    script("06_heritage-contribute", "package_bundle.py", run)
    out = run / "06_contribution_bundle"
    return "".join((out / f).read_text(encoding="utf-8") for f in (
        "contribution-graph.nq", "evidence.json", "review_summary.json"))


@pytest.mark.parametrize("name", ["तलेजु भवानी मन्दिर", "Taleju Bhawani Mandir", "Taleju Bhavani Mandira (1564 CE)"])
def test_mirror_finds_other_spellings_and_scripts_without_linking_them(tmp_path, name):
    (tmp_path / "m.nt").write_text(NT, encoding="utf-8")
    hit = OxigraphMirror(tmp_path / "m.nt").find_candidate_entities(name, "structure")[0]
    assert hit["uri"] == API and hit["key_match"]
    assert matching.match_key(name) == matching.match_key("Taleju Bhavānī Mandira")


def test_full_loop_reuse_ask_decide_protect_and_sign_off(tmp_path):
    mirror = tmp_path / "m.nt"
    mirror.write_text(NT, encoding="utf-8")
    run = make_run(tmp_path)
    assert pipeline(run, mirror).returncode == 0, "a reused api IRI must pass the duplicate gate"

    entities = resolved(run)
    assert entities["Taleju Bhavānī Mandira|"]["id"] == API
    assert entities["Narayan Mandir|Hadigaun"]["id"] != entities["Narayan Mandir|Patan"]["id"]

    issues = {i["kind"]: i for i in review.open_issues(run)}
    assert {"run_duplicate", "location", "confirm_link"} <= set(issues)
    with pytest.raises(ValueError, match="Choose one of"):
        review.decide(run, issues["run_duplicate"]["id"], "maybe")
    review.decide(run, issues["run_duplicate"]["id"], "different")
    review.decide(run, issues["confirm_link"]["id"], "same")
    review.edit(run, "heritageGraph:struct-narayan-a", field="existence_status", value="Destroyed")
    assert review.status(run)["stale"]
    pipeline(run, mirror)

    # a rerun asks nothing twice, and the edit is applied without touching what the AI wrote
    assert not {"run_duplicate", "confirm_link"} & {i["kind"] for i in review.open_issues(run)}
    assert resolved(run)["Narayan Mandir|Hadigaun"]["existence_status"] == "Destroyed"
    assert "existence_status" not in (run / "01_extracted.json").read_text(encoding="utf-8")
    statuses = {f["key"]: f["status"] for f in review.facts(run)}
    assert statuses["fact:heritageGraph:struct-narayan-a|existence_status"] == "human_corrected"

    source = review.explain(run, API)["sources"][0]
    assert source["quote_found"] and source["span"] == {"page_number": 4}

    # the idol's whereabouts stay home by default
    public = bundle_text(run)
    assert "object-idol> <http://www.cidoc-crm.org/cidoc-crm/P55_has_current_location>" not in public
    assert "Kept in Mulchowk" not in public
    location = next(i for i in review.open_issues(run) if i["kind"] == "location")
    review.decide(run, location["id"], "show")
    shown = bundle_text(run)
    assert "P55_has_current_location" in shown and json.loads(
        (run / "06_contribution_bundle" / "review_summary.json").read_text(encoding="utf-8"))["overridden_warnings"]

    # sign-off: unmet items are recorded, and any later change voids it
    pipeline(run, mirror)
    result = review.complete(run, "Tester")
    assert result["signed"] and not [c for c in result["checklist"] if c["check"] == "shacl" and not c["ok"]]
    assert review.signoff_valid(run)
    assert "Tester" in bundle_text(run) and (run / "06_contribution_bundle" / "CITATION.cff").is_file()
    assert review.impact(run, OxigraphMirror(mirror))["linked"] == 1
    assert explore.runs(tmp_path)[0]["run"] == "run"
    merged = explore.merge([run], tmp_path / "all.ttl")
    assert merged["triples"] and (tmp_path / "all.ttl").is_file()
    review.edit(run, "heritageGraph:struct-narayan-b", field="note", value="Patan Dhoka")
    pipeline(run, mirror)
    assert not review.signoff_valid(run)

    # undo puts the question back
    dl.revert(run, next(d["id"] for d in dl.active(run) if d["kind"] == "location"))
    assert "location" in {i["kind"] for i in review.open_issues(run)}


def test_conflicts_quotes_and_dates_become_questions_and_keep_both_records_both(tmp_path):
    container = {
        "id": "heritageGraph:batch-conflict",
        "structures": [
            {"id": "heritageGraph:struct-a", "name": "Siva Temple", "existence_status": "Lost"},
            {"id": "heritageGraph:struct-b", "name": "Shiva Mandir", "existence_status": "Destroyed"},
        ],
        "time_spans": [{"id": "heritageGraph:time-1", "recorded_date": "१९९०"}],
    }
    links = {"links": {"heritageGraph:struct-a": [{"chunk_id": "chunk-001", "quote": "never written", "field": "name"}]}}
    run = make_run(tmp_path, container, links)
    mirror = tmp_path / "m.nt"
    mirror.write_text(NT, encoding="utf-8")
    pipeline(run, mirror, ok=(0, 1))  # a written date without a calendar fails SHACL until answered
    found = {i["kind"]: i for i in review.open_issues(run)}
    assert {"conflict", "run_duplicate", "quote", "date_era"} <= set(found)
    assert "NS" not in [o["key"] for o in found["date_era"]["options"]]  # NS 1990 is in the future
    review.decide(run, found["date_era"]["id"], "VS")
    review.decide(run, found["run_duplicate"]["id"], "same")
    review.decide(run, found["conflict"]["id"], "keep_both")
    pipeline(run, mirror)
    data = json.loads((run / "02_resolved.json").read_text(encoding="utf-8"))
    assert len(data["structures"]) == 1 and "existence_status" not in data["structures"][0]
    assert [a["reconciliation_status"] for a in data["assertions"]] == ["conflicting"] * 2
    assert data["time_spans"][0]["date_earliest"].startswith("1933")
    assert json.loads((run / "04_shacl_report.json").read_text(encoding="utf-8"))["conforms"]


def test_oral_history_needs_consent(tmp_path):
    packet = tmp_path / "packet"
    packet.mkdir()
    (packet / "interview.txt").write_text("The elder described the jatra.", encoding="utf-8")
    run = ingest.ingest(packet, tmp_path / "run")
    data = {"id": "heritageGraph:b", "ritual_events": [{"id": "heritageGraph:ritual-x", "name": "Jatra"}]}
    (run / "01_extracted.json").write_text(json.dumps(data), encoding="utf-8")
    (run / "01_evidence.json").write_text(json.dumps({"links": {"heritageGraph:ritual-x": ["chunk-001"]}}))
    assert safety.plan(run, data)["excluded"]
    (run / "consent.json").write_text(json.dumps(
        {"records": [{"entities": ["heritageGraph:ritual-x"], "permits": ["publication"]}]}))
    assert not safety.plan(run, data)["excluded"]


def test_gazetteer_decision_does_not_travel_to_another_place():
    from resolve_entities import gazetteer_decision

    row = {"kind": "structure", "uri": "x:hadigaun", "gazetteer": "curated-links.csv", "context": "Hadigaun"}
    assert gazetteer_decision([row], "structure", "Patan, Mangal Bazar")["hit"] is None
    assert gazetteer_decision([row], "structure", "near Hadigaun chowk")["hit"] == row


def test_endpoint_snapshot_is_verified_and_typed(tmp_path):
    class Reply:
        def __init__(self, result):
            self.headers = {"content-type": "application/json"}
            self.content = json.dumps({"result": result}).encode()

        def raise_for_status(self):
            pass

    class Session:
        headers: dict = {}

        def post(self, url, json=None, timeout=None):
            args = json.get("params", {}).get("arguments", {})
            if "COUNT" in args.get("query", ""):
                return Reply({"structuredContent": {"result": {"rows": [{"n": str(total)}]}}})
            rows = [{"s": {"iri": API}, "p": {"iri": "http://www.w3.org/2000/01/rdf-schema#label"}, "o": "Taleju"},
                    {"s": {"iri": API}, "p": {"iri": "http://www.cidoc-crm.org/cidoc-crm/P168_place_is_defined_by"},
                     "o": "POINT(85 27)"}]
            offset = args.get("offset", 0)
            return Reply({"structuredContent": {"result": {  # one row per page, like a capped server
                "rows": rows[offset:offset + 1], "page": {"next_offset": 1 if offset == 0 else None}}}})

    total = 3
    with pytest.raises(RuntimeError, match="partial mirror"):
        remote_mirror.sync_from_endpoint(tmp_path, session=Session())
    total = 2
    from hg.cache import resolve_mirror_snapshot

    remote_mirror.sync_from_endpoint(tmp_path, session=Session())
    snapshot = resolve_mirror_snapshot(tmp_path)
    assert "wktLiteral" in snapshot.read_text(encoding="utf-8")
    assert OxigraphMirror(snapshot).entities() == []


def test_cli_and_local_mcp(tmp_path, capsys):
    run = make_run(tmp_path)
    assert cli.main(["date", "NS 822", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["other_eras"]
    assert cli.main(["schema", "structures", "--json"]) == 0
    assert "existence_status" in json.loads(capsys.readouterr().out)["fields"]
    assert cli.main(["next", str(run), "--json", "--cache-dir", str(tmp_path)]) == 0
    issue = json.loads(capsys.readouterr().out)
    assert cli.main(["decide", str(run), issue["id"], "unsure", "--dry-run", "--cache-dir", str(tmp_path)]) == 0
    assert not dl.history(run)
    assert cli.main(["status", str(tmp_path / "nowhere")]) == 2

    requests = [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                 "params": {"name": "next_issue", "arguments": {"run": str(run)}}}]
    out = io.BytesIO()
    mcp_server.serve(io.BytesIO("".join(json.dumps(r) + "\n" for r in requests).encode()), out)
    listed, called = [json.loads(line) for line in out.getvalue().splitlines()]
    assert len(listed["result"]["tools"]) == 5 and not called["result"]["isError"]


def test_review_page_requires_its_token(tmp_path):
    run = make_run(tmp_path)
    server = ui.make_server(run, port=0, token="secret")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert "secret" in urllib.request.urlopen(base + "/").read().decode()
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(base + "/api/state")
        assert denied.value.code == 403
        reply = urllib.request.urlopen(urllib.request.Request(base + "/api/state", headers={"X-HG-Token": "secret"}))
        assert json.load(reply)["issues"]
    finally:
        server.shutdown()
        server.server_close()


def test_bundle_summary_does_not_leak_what_is_left_out(tmp_path):
    secret = "The hidden shrine lies under the old well."
    data = {"id": "heritageGraph:b", "structures": [
        {"id": "heritageGraph:struct-secret", "name": "Agam Chhen"},
        {"id": "heritageGraph:struct-open", "name": "Open Pati"}]}
    chunks = {"items": [{"chunk_id": "chunk-001", "text": "x", "sensitivity": "restricted-sacred"},
                        {"chunk_id": "chunk-002", "text": "y", "sensitivity": "public"}]}
    links = {"links": {"heritageGraph:struct-secret": [{"chunk_id": "chunk-001", "quote": secret, "field": "name"}],
                       "heritageGraph:struct-open": ["chunk-002"]}}
    run = make_run(tmp_path, data, links, chunks)
    pipeline(run, _mirror(tmp_path))
    script("06_heritage-contribute", "package_bundle.py", run, "--public-only")
    out = run / "06_contribution_bundle"
    published = "".join(p.read_text(encoding="utf-8") for p in out.iterdir() if p.name != "manifest.json")
    assert "Open Pati" in published
    assert "Agam Chhen" not in published and "struct-secret" not in published and secret not in published


def _mirror(tmp_path: Path) -> Path:
    path = tmp_path / "m.nt"
    path.write_text(NT, encoding="utf-8")
    return path

