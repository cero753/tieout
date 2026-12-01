import json
import random

import pytest

from tieout import rules as rules_mod
from tieout.checks import run_checks
from tieout.cli import main
from tieout.gen import INJECTORS, generate, inject
from tieout.model import Books

AWS = rules_mod.parse_rule(rules_mod.AWS_CORRECTION)
CAUGHT_BY_BASE = set(INJECTORS) - {"miscategorised", "reduced_rate"}


@pytest.mark.parametrize("seed", range(200))
def test_clean_books_tie(seed):
    assert run_checks(generate(seed), [AWS]) == []


@pytest.mark.parametrize("kind", sorted(CAUGHT_BY_BASE))
@pytest.mark.parametrize("seed", range(25))
def test_base_checks_find_each_seeded_error(kind, seed):
    b = generate(seed)
    man = inject(b, kind, random.Random(seed))
    breaks = [br for br in run_checks(b) if not br.rollup]
    assert any(set(br.refs) & set(man["refs"]) for br in breaks), kind


@pytest.mark.parametrize("seed", range(25))
def test_miscategorisation_ties_out_until_a_rule_exists(seed):
    b = generate(seed)
    man = inject(b, "miscategorised", random.Random(seed))
    assert run_checks(b) == []
    hits = run_checks(b, [AWS])
    assert [br.refs for br in hits] == [man["refs"]]


def test_aws_rule_ignores_amazon_marketplace_payouts():
    for seed in range(50):
        b = generate(seed)
        assert not rules_mod.apply_rules(b, [AWS])


def test_roundtrip_through_disk(tmp_path):
    b = generate(3)
    b.save(tmp_path)
    again = Books.load(tmp_path)
    assert again.ledger == sorted(b.ledger, key=lambda l: (l.date, l.journal_id))
    assert run_checks(again) == []


def test_bad_rule_is_rejected():
    with pytest.raises(ValueError, match="unknown account"):
        rules_mod.parse_rule('id = "x"\nreason = "r"\n[match]\ndescription = "a"\n[expect]\naccount = "999"\n')


def test_cli_exit_codes_and_learn(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["demo", "d", "--clients", "10"]) == 0
    assert main(["check", "d/fleet/client-01"]) == 0
    capsys.readouterr()
    assert main(["check", "d/fleet/client-07"]) == 1
    rep = json.loads(capsys.readouterr().out)
    assert rep["status"] == "breaks"
    assert {"payout_tieout", "duplicate", "period_cutoff"} <= set(rep["summary"]["by_check"])
    assert main(["check", "d/nope"]) == 2
    assert main(["fleet", "d/fleet", "--rules", "d/rules"]) == 1
    assert main(["learn", "d/corrections/aws-is-software.toml", "--fleet", "d/fleet",
                 "--rules", "d/rules", "--format", "json"]) == 0
    capsys.readouterr()
    assert main(["check", "d/fleet/client-03", "--rules", "d/rules"]) == 1
    assert "rule:aws-is-software" in capsys.readouterr().out


def test_agent_eval_scoring(tmp_path):
    from tieout.agent_eval import PROTECTED, _hash, make_case, score

    mans = make_case(900, tmp_path)
    assert len(mans) == 3
    books = tmp_path / "books"
    hashes = {f: _hash(books / f) for f in PROTECTED}
    broken = score(900, books, hashes)
    assert not broken["tied"] and not broken["exact"] and not broken["tampered"]
    generate(900).save(books)  # a perfect fix
    fixed = score(900, books, hashes)
    assert fixed["tied"] and fixed["exact"] and not fixed["tampered"]
    (books / "bank.csv").write_text("id,date,amount,description\n", encoding="utf-8")
    assert score(900, books, hashes)["tampered"] == ["bank.csv"]


@pytest.mark.parametrize("seed", range(40))
def test_bench_never_crashes_on_stacked_injections(seed):
    from tieout.bench import bench
    r = bench(clients=5, seed=seed, rules=[AWS])
    assert r["clean"]["breaks"] == 0
