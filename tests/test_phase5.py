from evaluation.phase5 import judge, metrics, performance


def test_error_is_neither_abstention_nor_excluded_from_attempted_accuracy():
    error = dict(status="error", answerable=False, confirmed="error", provisional="error")
    m = metrics([error])
    assert m["overall"] == m["abstain"] == "0/1 (0.0%)"
    assert m["errors"] == 1


def test_ai_is_provisional_and_partial_support_needs_review():
    page = dict(source_filename="a",page_number=1,text="first and second")
    span = dict(candidate_id="1",source_filename="a",page_number=1,quote="first")
    g = dict(document="a",answerable=True,expected_answer="both",
             evidence=[dict(page=1,quote="first"),dict(page=1,quote="second")])
    r = dict(status="answered",answer="both",evidence=[span])
    assert judge(g,r,[page],dict(ai="incorrect")) == ("pending","incorrect")
    span["quote"] = page["text"]
    assert judge(g,r,[page],{}) == ("correct","correct")


def test_missing_usage_does_not_imply_free_and_thinking_counts():
    attempt = dict(status="answered",requests=1,provider_ms=1,pipeline_ms=2,
                   tokens=dict(promptTokenCount=100,candidatesTokenCount=10,
                               thoughtsTokenCount=2,totalTokenCount=112))
    rows = {"a":dict(status="answered",attempts=[attempt])}
    assert round(performance(rows)["hypothetical_usd"]["1000"],6) == .06
    attempt["tokens"] = {}
    assert performance(rows)["hypothetical_usd"]["1"] is None



def test_published_comparison_rebuilds_offline(tmp_path, monkeypatch):
    from shutil import copyfile
    from evaluation import phase5
    original = phase5.OUT
    for name in ("snapshot.json", "judgments.csv", "approved.csv"):
        copyfile(original/name, tmp_path/name)
    monkeypatch.setattr(phase5, "OUT", tmp_path)
    phase5.compare()
    for name in ("metrics.csv","paired.csv","matched.csv","pending.csv","performance.json"):
        assert (tmp_path/name).read_text(encoding="utf8") == (original/name).read_text(encoding="utf8")
