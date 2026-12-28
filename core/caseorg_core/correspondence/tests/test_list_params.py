"""The case correspondence list answers a bad page size or offset with 400, not a server error."""


def test_non_numeric_limit_or_offset_is_a_clear_400(client):
    for params in ({"limit": "abc"}, {"offset": "x"}, {"limit": "1.5"}):
        response = client.get("/api/proceedings/C1/correspondence", params)
        assert response.status_code == 400, params
        assert response.json()["detail"] == "limit and offset must be whole numbers."


def test_numeric_limit_and_offset_still_page_the_list(client):
    response = client.get("/api/proceedings/C1/correspondence", {"limit": "1", "offset": "0"})
    assert response.status_code == 200
    assert len(response.json()["results"]) <= 1


def _case_mail(user):
    """Three dated messages and one without a date, added out of order."""
    from email.message import EmailMessage

    from .test_mail import ingest

    out = {}
    for name, date in (("second", "Tue, 07 May 2024 10:00:00 +0000"), ("undated", ""),
                       ("third", "Wed, 08 May 2024 10:00:00 +0000"), ("first", "Mon, 06 May 2024 10:00:00 +0000")):
        mail = EmailMessage()
        mail["From"], mail["To"], mail["Subject"] = "sender@example.invalid", "me@example.invalid", f"Zebra {name}"
        if date:
            mail["Date"] = date
        mail.set_content("Zebra crossing.")
        out[ingest(user, mail.as_bytes()).label] = name
    return out


def test_newest_first_pages_through_the_list_with_undated_last(user, client):
    names = _case_mail(user)

    def pages(**params):
        got = []
        while True:
            page = client.get("/api/proceedings/C1/correspondence",
                              {"subject": "Zebra", "limit": 2, "offset": len(got), **params}).json()
            got += [names[r["label"]] for r in page["results"]]
            if len(got) >= page["count"]:
                return got

    assert pages(sort="-sent") == ["third", "second", "first", "undated"]
    assert pages(sort="-sent", q="Zebra crossing") == ["third", "second", "first", "undated"]
    assert pages(sort="-sent", **{"from": "sender"}) == ["third", "second", "first", "undated"]
    assert pages() == pages(sort="sent") == ["first", "second", "third", "undated"], "other callers keep their order"


def test_an_unknown_order_is_a_clear_400(client):
    response = client.get("/api/proceedings/C1/correspondence", {"sort": "subject"})
    assert response.status_code == 400 and response.json()["detail"] == "sort must be sent or -sent."


def test_only_the_named_messages_are_listed(user, client):
    names = _case_mail(user)
    label = next(k for k, v in names.items() if v == "third")
    url = "/api/proceedings/C1/correspondence"
    assert [r["label"] for r in client.get(url, {"labels": f"{label}, COR-9999"}).json()["results"]] == [label]
    assert client.get(url, {"labels": ""}).json()["count"] == 0, "none named means none, not all"
    assert client.get(url, {"labels": ",".join(["X"] * 501)}).status_code == 400
