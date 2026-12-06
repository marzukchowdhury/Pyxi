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


def test_names_in_a_table_beside_the_figures_are_joined_to_them():
    # Live: ESPN's standings are a one-column table of teams right beside a table of figures.
    names = "<table><tr><th>Team</th></tr>" + "".join(f"<tr><td><a>{n}. Team {n}</a></td></tr>" for n in (1, 2, 3)) + "</table>"
    figures = "<table><tr><th>GP</th><th>W</th><th>PTS</th></tr>" + "".join(f"<tr><td>14</td><td>{10 - n}</td><td>{30 - n}</td></tr>" for n in (1, 2, 3)) + "</table>"
    page = f"<main><h1>Standings</h1><div class='wrap'>{names}</div><div class='scroll'>{figures}</div></main>"
    text = web.prose(page)
    assert "Team | GP | W | PTS" in text
    assert "2. Team 2 | 14 | 8 | 28" in text


def test_tables_far_apart_or_of_other_sizes_stay_apart():
    a = "<table>" + "<tr><td>x</td></tr>" * 3 + "</table>"
    b = "<table>" + "<tr><td>1</td><td>2</td></tr>" * 4 + "</table>"
    page = f"<main>{a}<p>Some words in between the two tables here.</p>{b}</main>"
    assert "x | 1" not in web.prose(page)


def test_a_one_cell_row_is_left_as_it_was():
    page = "<main><table><tr><td>Just a box of words that is not a table at all here</td></tr></table></main>"
    assert "Just a box of words" in web.prose(page)
