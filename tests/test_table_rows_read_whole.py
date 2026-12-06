"""A table on a web page is read a row at a time, its name with its figures (web.py).

Live, 6 December: a leaderboard put each model's name in a <div> of its own inside the row's
first cell. The page came apart there, the short name was dropped, and the sheet got ten
"Unnamed model (90.9)" rows.
"""

from pyxi import web

ROW = (
    '<tr><th><div class="x"><a href="/m/alpha">Alpha Nine</a><div>Example Labs'
    '<span>Supported</span></div></div></th><td><span>93.3</span></td><td>1M</td>'
    "<td>$8.00 / $40.00</td><td>Closed</td></tr>"
)
PAGE = (
    "<html><body><main><h1>Leaderboard</h1><p>The models ranked by score, with their prices and context.</p>"
    "<table><thead><tr><th>Model</th><th>Score</th><th>Context</th><th>Price</th><th>Open</th></tr></thead>"
    f"<tbody>{ROW}{ROW.replace('Alpha Nine', 'Beta Two').replace('93.3', '92.1')}</tbody></table></main></body></html>"
)


def test_prose_keeps_each_row_with_its_name():
    text = web.prose(PAGE)
    assert "Alpha Nine Example Labs Supported | 93.3 | 1M | $8.00 / $40.00 | Closed" in text
    assert "Beta Two" in text and "92.1" in text
    assert "Model | Score | Context | Price | Open" in text
    assert "\x00" not in text


def test_listing_keeps_each_row_with_its_name():
    text = web.listing(PAGE)
    assert "Alpha Nine Example Labs Supported | 93.3 | 1M | $8.00 / $40.00 | Closed" in text


def test_a_one_cell_row_is_left_as_it_was():
    page = "<main><table><tr><td>Just a box of words that is not a table at all here</td></tr></table></main>"
    assert "Just a box of words" in web.prose(page)
