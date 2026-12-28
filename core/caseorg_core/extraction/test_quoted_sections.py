from . import html, markdown


def test_nested_html_quote_keeps_author_headings_separate():
    blocks = html.blocks_of(html.parse(
        "<h1>Source</h1><blockquote><h2>Quoted heading</h2><ul><li>Quote</li></ul></blockquote>"
        "<p>Author statement</p>",
    ))
    assert [(b.type, b.text) for b in blocks] == [
        ("heading", "Source"), ("quote", "Quoted heading"), ("quote", "Quote"),
        ("paragraph", "Author statement"),
    ]
    assert blocks[-1].heading_path == ["Source"]


def test_nested_markdown_quote_keeps_author_headings_separate():
    blocks = markdown.blocks_of("# Source\n\n> ## Quoted heading\n> - Quote\n\nAuthor statement\n")
    assert [(b.type, b.text) for b in blocks] == [
        ("heading", "Source"), ("quote", "Quoted heading"), ("quote", "Quote"),
        ("paragraph", "Author statement"),
    ]
    assert blocks[-1].heading_path == ["Source"]
