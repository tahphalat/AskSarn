from evaluation.calibrate import choose, measure, select, stats
from ingest import Page
from retrieve import PageRecord


def test_positive_overlap_only_keeps_source_and_order():
    records = [PageRecord("a.pdf",Page(i,t)) for i,t in
               [(4,"abc xyz"),(2,"abc xyz"),(1,"other")]]
    hits = select("abc",records,0,5)
    assert [h.page_number for h in hits] == [2,4]
    assert hits[0].text == "abc xyz" and hits[0].source_filename == "a.pdf"
    assert select("abc",records,hits[0].score,1) == hits[:1]
    assert select("abc",records,1,3) == []


def test_wrong_document_and_partial_coverage():
    records = [PageRecord(name,Page(1,"abc")) for name in ("a","b")]
    gold = dict(id="q",document="b",type="multi_fact",
                evidence=[dict(page=1,quote=t) for t in ("abc","missing")])
    row = measure(gold,select("abc",records,0,3),2,0)
    assert row["rr"] == .5 and row["found"] == 1 and not row["complete"]
    negative = measure(dict(gold,evidence=[]),[],2,0)
    assert stats([row,negative])["negative_any"] == "0/1 (0.0%)"


def test_selection_limits_loss_and_excludes_fold():
    def sample(c,n):
        return [dict(doc="a",complete=int(i<c),count=n) for i in range(3)]
    grid = {(0,5):sample(3,5),(0,3):sample(2,3),(.25,1):sample(0,1)}
    assert choose(grid)==(0,3)
    grid[0,5].append(dict(doc="b",complete=1,count=5))
    assert choose(grid)==(0,5)
    assert choose(grid,"b")== (0,3)
