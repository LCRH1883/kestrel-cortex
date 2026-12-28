from types import SimpleNamespace

from . import pdf_sparse


def page(text, gap=False):
    words = [[0, 1, x, y, x + .1, y + .03] for y in (.2, .4, .6)
             for x in (.1, .6 if gap else .23)]
    return SimpleNamespace(words=words, text=text, width=600, height=800, rotation=0)


def test_retry_only_for_consistently_sparse_or_columnar_documents():
    report = "An entry followed by a second column."
    assert pdf_sparse.needs_layout([page(report, True), page("Short title")])
    assert not pdf_sparse.needs_layout([page(report), page("Short title")])
    assert not pdf_sparse.needs_layout([page(report, True)] * 21)
    assert not pdf_sparse.needs_layout([page("사무실 기록")])


def test_layout_retry_cannot_drop_a_payment_or_change_a_number():
    old = page("Costs and refunds. We paid $300. We did not pay $20.", True)
    assert pdf_sparse.improves_layout([old], [page(old.text)])
    assert not pdf_sparse.improves_layout([old], [old])
    assert not pdf_sparse.improves_layout([old], [])
    for part in ["not ", "300", "$", "refunds", "paid"]:
        assert not pdf_sparse.improves_layout([old], [page(old.text.replace(part, ""))])
    assert pdf_sparse.improves_layout([page("Title")], [page("Title and a page of recovered prose")])


def test_split_only_repeated_aligned_columns():
    def lines_at(*positions):
        return [[(" ", {"x0": 10, "x1": 30}), (" ", {"x0": x, "x1": x + 40})] for x in positions]

    for positions in [(100, 100), (100, 160, 100), (31, 33, 35)]:
        lines = lines_at(*positions)
        pdf_sparse.split_cells(lines, 300)
        assert all(row[1][0] == " " for row in lines)
    lines = lines_at(100, 102, 104)
    pdf_sparse.split_cells(lines, 300)
    assert all(row[1][0] == "\n\n" for row in lines)


def test_stacked_card_captions_remain_with_their_own_values():
    lines = [[("", {"text": "Header", "x0": 1, "x1": 8, "top": 1})]]
    for top, size in [(10, 1), (16, 4), (50, 1), (56, 4)]:
        lines.append([(" ", {"text": f"{top}/{offset}", "top": top, "x0": offset + i * 3,
                             "x1": offset + i * 3 + 2})
                      for offset in (10, 55) for i in range(size)])
    pdf_sparse.split_cells(lines, 100)
    assert [line[0][1]["text"] for line in lines] == [
        "Header", "10/10", "16/10", "10/55", "16/55", "50/10", "56/10", "50/55", "56/55",
    ]
