from afm.normalize import norm, distinctive
from afm.families import UF, score, coverage


def test_norm_drops_legal_suffixes():
    assert norm("Leidos, Inc.") == norm("LEIDOS INC") == "LEIDOS"
    assert norm("Booz Allen Hamilton Inc.") == "BOOZ ALLEN HAMILTON"
    assert norm("AT&T Corp") == "AT AND T"


def test_distinctive_skips_generic_words():
    assert distinctive("General Dynamics Information Technology, Inc.") == {"DYNAMICS"}


def test_score_pairs():
    s = score([["a", "b", "c"], ["d"]], [["a", "b"], ["c", "d"]])
    assert s["correct_pairs"] == 1 and s["wrong_pairs"] == 2 and s["missed_pairs"] == 1


def test_union_find_and_coverage():
    uf = UF(["a", "b", "c"])
    uf.union("a", "b")
    rows = [{"id": "a", "amount": 60}, {"id": "b", "amount": 0}, {"id": "c", "amount": 40}]
    cov = coverage(uf.groups(), rows, {"a": "F", "b": "F", "c": "F"})
    assert cov["F"]["share"] == 0.6 and cov["F"]["rows_together"] == 2 and not cov["F"]["whole"]
