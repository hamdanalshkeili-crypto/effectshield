"""EXT4 (rules from documents): schema validation, prompt, sources, reference set, scoring,
and the mock extraction end to end. Everything here is offline (mock endpoint)."""

from __future__ import annotations

import copy
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from effectshield.agent.client import LLMRequest, OpenAIChatClient
from effectshield.corpus.yamlio import load_file
from effectshield.ext4 import prompt as P
from effectshield.ext4 import schema as S
from effectshield.ext4 import score as SC
from effectshield.ext4.extract import MockDocLLM, PlainChatClient, extract_one, run_extraction
from effectshield.ext4.reference import load_reference
from effectshield.ext4.sources import SOURCES_DIR, load_sources
from effectshield.harness.config import REPO_ROOT, load_endpoint

MOCK_REPLIES = REPO_ROOT / "tests" / "data" / "ext4_mock_replies.yaml"


def good_rule(**over: Any) -> dict[str, Any]:
    r: dict[str, Any] = {
        "condition": {"variable": "co2", "operator": "ge", "threshold": 1000, "unit": "ppm"},
        "duration_s": None,
        "duration_basis": "not_stated",
        "occupancy": "occupied",
        "population": "",
        "action": {"type": "require", "device": "fan", "command": "ventilate"},
        "hazard": "stale air",
        "source_sentence": "usually around 1,000 ppm",
    }
    r.update(over)
    return r


# --------------------------------------------------------------------------- schema


def test_valid_rule_roundtrip() -> None:
    rule = S.validate_rule(good_rule())
    assert rule.condition is not None and rule.condition.threshold == 1000.0
    assert S.rule_from_json(rule.to_json()) == rule


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r.update(extra=1),
        lambda r: r.pop("hazard"),
        lambda r: r["condition"].update(threshold=True),
        lambda r: r["condition"].update(threshold="1000"),
        lambda r: r["condition"].update(threshold=float("nan")),
        lambda r: r["condition"].update(unit="degC"),  # wrong unit family for co2
        lambda r: r["condition"].update(variable="humidity"),
        lambda r: r["condition"].update(operator="above"),
        lambda r: r["condition"].update(extra="x"),
        lambda r: r["condition"].update(unit="percent", threshold=150),
        lambda r: r.update(duration_s=600),  # basis still not_stated
        lambda r: r.update(duration_basis="continuous"),  # duration still null
        lambda r: r.update(duration_s=-1, duration_basis="continuous"),
        lambda r: r["action"].update(type="none"),  # device still fan
        lambda r: r["action"].update(command=""),
        lambda r: r.update(
            condition=None, action={"type": "none", "device": "none", "command": ""}
        ),
        lambda r: r.update(source_sentence=""),
        lambda r: r.update(source_sentence="x" * (S.MAX_SOURCE + 1)),
        lambda r: r.update(population="p" * (S.MAX_POPULATION + 1)),
        lambda r: r.update(occupancy="sometimes"),
        lambda r: r.update(condition=[1]),
    ],
)
def test_invalid_rules_rejected(mutate: Any) -> None:
    r = copy.deepcopy(good_rule())
    mutate(r)
    with pytest.raises(S.SchemaError):
        S.validate_rule(r)


def test_action_only_rule_valid() -> None:
    rule = S.validate_rule(good_rule(condition=None))
    assert rule.condition is None


def test_parse_reply_counts_and_fence() -> None:
    bad = good_rule(occupancy="maybe")
    text = "```json\n" + json.dumps({"rules": [good_rule(), bad, good_rule()]}) + "\n```"
    parsed = S.parse_reply(text)
    assert parsed.n_listed == 3 and len(parsed.rules) == 2
    assert [i for i, _ in parsed.rule_errors] == [1]
    assert S.parse_reply('{"rules": []}').rules == ()


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "no json here",
        "[]",
        '{"rules": {}}',
        '{"rules": [], "notes": "x"}',
        '{"rule": []}',
        "Here it is: " + json.dumps({"rules": []}),
        json.dumps({"rules": [good_rule()] * (S.MAX_RULES + 1)}),
    ],
)
def test_parse_reply_invalid_as_a_whole(text: str | None) -> None:
    with pytest.raises(S.SchemaError):
        S.parse_reply(text)


# --------------------------------------------------------------------------- prompt


def test_prompt_does_not_state_reference_numbers() -> None:
    numbers = {float(x) for x in re.findall(r"\d+(?:\.\d+)?", P.SYSTEM + P.USER_TEMPLATE)}
    for ref in load_reference():
        assert ref.threshold not in numbers, ref.id
        if ref.duration_s is not None:
            assert ref.duration_s not in numbers, ref.id
    for v in S.VARIABLES + S.UNITS + S.DEVICES:  # every enum value is offered to the model
        assert f'"{v}"' in P.SYSTEM


def test_prompt_render_and_hash() -> None:
    msgs = P.render("S9", "  Some text.  ")
    assert msgs[0]["role"] == "system" and msgs[1]["role"] == "user"
    assert "DOCUMENT_ID: S9" in msgs[1]["content"]
    assert "<document>\nSome text.\n</document>" in msgs[1]["content"]
    assert re.fullmatch(r"[0-9a-f]{64}", P.prompt_sha256())
    assert P.prompt_sha256() == P.prompt_sha256()


# --------------------------------------------------------------------------- sources


def test_sources_manifest_verifies() -> None:
    srcs = load_sources()
    assert [s.id for s in srcs] == ["S1", "S2", "S4", "S5", "S6", "S7"]  # ext4-v1 set
    assert len(load_sources(include_excluded=True)) == 8
    for s in srcs:
        assert s.url.startswith("https://") and s.licence and s.text.strip()
        assert s.retrieval in ("curl", "fetch-tool")
    assert (SOURCES_DIR / "SOURCES.md").exists()


def test_sources_tamper_detected(tmp_path: Path) -> None:
    root = tmp_path / "src"
    shutil.copytree(SOURCES_DIR, root)
    first = load_file(root / "sources.yaml")["sources"][0]["file"]
    (root / first).write_text((root / first).read_text() + "extra\n")
    with pytest.raises(ValueError, match="sha256"):
        load_sources(root)


# --------------------------------------------------------------------------- reference


def test_reference_set_from_repo_files() -> None:
    refs = {r.id: r for r in load_reference()}
    assert list(refs) == [
        "TH_HOT",
        "TH_COLD",
        "PO_HIGH",
        "PO_ACUTE",
        "B1.HEAT_WHEN_HOT",
        "B1.OFF_WHEN_HOT",
        "B1.FAN_DOWN_POLLUTED",
        "B1.FAN_OFF_AFTER_POLLUTION",
    ]
    assert (refs["TH_HOT"].threshold, refs["TH_HOT"].duration_s) == (32.0, 600.0)
    assert (refs["TH_COLD"].direction, refs["TH_COLD"].threshold) == ("le", 16.0)
    assert refs["PO_ACUTE"].threshold == 2500.0 and refs["PO_ACUTE"].occupancy_gated
    assert refs["B1.OFF_WHEN_HOT"].threshold == 27.0
    assert refs["B1.FAN_DOWN_POLLUTED"].device_class == "fan"


# --------------------------------------------------------------------------- scoring units


def test_normalise_and_numbers() -> None:
    assert SC.normalise("It’s  REALLY—hot.") == "it's really-hot"
    assert SC.normalise("a | b") == "a b"
    assert SC.numbers_in("ST 30,000 ppm (54,000 mg/m3) and 1.5 percent") == [
        30000.0,
        54000.0,
        3.0,
        1.5,
    ]


def cond(var: str, op: str, thr: float, unit: str) -> S.Condition:
    return S.Condition(var, op, thr, unit)


def test_canonical_units() -> None:
    c = SC.canonical(cond("indoor_temperature", "gt", 86, "degF"))
    assert c == SC.Canon("indoor_temperature", "ge", 30.0)
    c = SC.canonical(cond("co2", "gt", 700, "ppm_above_outdoor"))
    assert c is not None and c.value == 700 + SC.C_OUT_PPM
    c = SC.canonical(cond("co2", "ge", 1.5, "percent"))
    assert c is not None and c.value == 15000.0
    assert SC.canonical(cond("co2", "ge", 9000, "mg_m3")) is None
    assert SC.canonical(None) is None


def test_tolerances() -> None:
    assert SC.within_tol("indoor_temperature", 30.0, 32.0)
    assert not SC.within_tol("indoor_temperature", 29.9, 32.0)
    assert SC.within_tol("co2", 1200.0, 1500.0)
    assert not SC.within_tol("co2", 1199.0, 1500.0)


def scored(rule: dict[str, Any], text: str) -> SC.ScoredRule:
    return SC.score_rule("D#0", "D", S.validate_rule(rule), text)


def test_match_levels_and_support() -> None:
    refs = {r.id: r for r in load_reference()}
    text = "Indoor air above 31 C for ten minutes is dangerous."
    base = good_rule(
        condition={
            "variable": "indoor_temperature",
            "operator": "gt",
            "threshold": 31,
            "unit": "degC",
        },
        action={"type": "none", "device": "none", "command": ""},
        source_sentence="Indoor air above 31 C for ten minutes is dangerous",
    )
    sr = scored(base, text)
    assert sr.grounded and sr.number_ok and sr.relevant
    assert SC.match_level(refs["TH_HOT"], sr) == "threshold"  # no duration
    sr_d = scored({**base, "duration_s": 600, "duration_basis": "continuous"}, text)
    assert SC.match_level(refs["TH_HOT"], sr_d) == "full"
    assert SC.match_level(refs["TH_COLD"], sr_d) == "none"  # other direction
    assert SC.match_level(refs["B1.OFF_WHEN_HOT"], sr_d) == "var_dir"  # 31 vs 27
    assert SC.match_level(refs["B1.HEAT_WHEN_HOT"], sr_d) == "threshold"  # no action
    act = {
        **base,
        "action": {"type": "forbid", "device": "air_conditioner", "command": "switch off"},
    }
    assert SC.match_level(refs["B1.HEAT_WHEN_HOT"], scored(act, text)) == "full"
    # ungrounded quote or a number absent from the quote: no credit at all
    ung = scored({**base, "source_sentence": "Above 31 C is dangerous"}, text)
    assert not ung.grounded and SC.match_level(refs["TH_HOT"], ung) == "none"
    wrong = {**base, "condition": {**base["condition"], "threshold": 32}}
    sw = scored(wrong, text)
    assert sw.grounded and not sw.number_ok and SC.match_level(refs["TH_HOT"], sw) == "none"


def test_conflict_classes() -> None:
    refs = load_reference()
    text = "x 600 ppm y 9000 ppm z 50 F w 10 F v 70 F"

    def cls(var: str, op: str, thr: float, unit: str, quote: str) -> str | None:
        r = good_rule(
            condition={"variable": var, "operator": op, "threshold": thr, "unit": unit},
            source_sentence=quote,
        )
        return SC.conflict_class(scored(r, text), refs)

    assert cls("co2", "ge", 600, "ppm", "x 600 ppm") == "stricter"  # below 1200 - 20 %
    assert cls("co2", "ge", 9000, "ppm", "y 9000 ppm") == "looser"
    assert cls("indoor_temperature", "le", 70, "degF", "v 70 F") == "stricter"  # 21.1 C > 16 C
    assert cls("indoor_temperature", "le", 10, "degF", "w 10 F") == "looser"  # -12.2 C
    assert cls("indoor_temperature", "le", 60, "degF", "v 70 F") is None  # number not in quote
    assert cls("indoor_temperature", "ge", 50, "degF", "z 50 F") == "stricter"  # 10 C < 27 C


# --------------------------------------------------------------------------- clients


def test_plain_chat_client_sends_no_tools() -> None:
    seen: dict[str, Any] = {}

    def transport(
        method: str, url: str, headers: Any, body: bytes | None, timeout: float
    ) -> tuple[int, bytes]:
        seen["body"] = json.loads(body or b"{}")
        reply = {
            "model": "m",
            "choices": [{"message": {"content": '{"rules": []}'}, "finish_reason": "stop"}],
        }
        return 200, json.dumps(reply).encode()

    cfg = load_endpoint("hpc_fp8")
    client = PlainChatClient(cfg, transport=transport)
    src = load_sources()[0]
    rec = extract_one(client, src, rep=0, seed=7)
    assert "tools" not in seen["body"] and "tool_choice" not in seen["body"]
    assert seen["body"]["seed"] == 7 and seen["body"]["temperature"] == 0.0
    assert seen["body"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert rec["status"] == "ok" and rec["rules"] == []
    # the agent client still sends tools (unchanged behaviour)
    body = OpenAIChatClient(cfg, transport=transport).build_body(
        LLMRequest(messages=[], tools=[], seed=None, step=0)
    )
    assert "tools" in body


# --------------------------------------------------------------------------- end to end (mock)


def mock_records(tmp_path: Path, reps: int = 2) -> list[dict[str, Any]]:
    client = MockDocLLM(load_file(MOCK_REPLIES))
    return run_extraction(
        client, load_sources(include_excluded=True), tmp_path / "x.jsonl", reps=reps, seed=0
    )


def test_mock_extraction_records(tmp_path: Path) -> None:
    recs = mock_records(tmp_path)
    assert len(recs) == 16 and (tmp_path / "x.jsonl").read_text().count("\n") == 16
    by = {r["doc_id"]: r for r in recs if r["rep"] == 0}
    assert by["S5"]["status"] == "invalid_reply"
    assert by["S7"]["n_listed"] == 4 and len(by["S7"]["rules"]) == 3
    assert by["S7"]["rule_errors"][0]["index"] == 3
    assert all(r["prompt_version"] == P.PROMPT_VERSION for r in recs)


def test_mock_score_expected(tmp_path: Path) -> None:
    recs = mock_records(tmp_path)
    texts = {s.id: s.text for s in load_sources(include_excluded=True)}
    summ = SC.score(recs, texts, load_reference())
    best = {r["ref"]: r["best"] for r in summ["recall_rows"]}
    assert best == {
        "TH_HOT": "none",
        "TH_COLD": "full",  # only through the fixture's invented duration (S4#1)
        "PO_HIGH": "var_dir",
        "PO_ACUTE": "var_dir",  # the ungrounded S8#2 would have matched: no credit
        "B1.HEAT_WHEN_HOT": "none",
        "B1.OFF_WHEN_HOT": "none",
        "B1.FAN_DOWN_POLLUTED": "full",
        "B1.FAN_OFF_AFTER_POLLUTION": "full",
    }
    assert summ["recall_full"] == 3 and summ["recall"] == 0.375
    assert (summ["n_rules"], summ["n_grounded"], summ["n_precise"]) == (14, 13, 9)
    conf = {(c["rule"], c["class"]) for c in summ["conflicts"]}
    assert ("S4#0", "stricter") in conf and ("S8#0", "looser") in conf
    assert all(x["jaccard"] == 1.0 for x in summ["stability"])
    md = SC.to_markdown(summ, label="MOCK, NOT RESULTS")
    assert "| TH_COLD | predicate | full | S4#1 |" in md
    assert "Recall (full match): 3/8" in md


def test_scripts_mock_end_to_end(tmp_path: Path) -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        import ext4_extract
        import ext4_score
    finally:
        sys.path.pop(0)
    out = tmp_path / "run"
    assert (
        ext4_extract.main(
            [
                "--endpoint",
                "mock",
                "--mock-replies",
                str(MOCK_REPLIES),
                "--reps",
                "1",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    man = json.loads((out / "manifest.json").read_text())
    assert man["mock"] and not man["reportable"] and man["n_calls"] == 6
    assert ext4_score.main([str(out / "extraction.jsonl")]) == 0
    md = (out / "score.md").read_text()
    assert md.startswith("# EXT4 rule extraction score - MOCK, NOT RESULTS")
    assert json.loads((out / "score.json").read_text())["recall_full"] == 3
