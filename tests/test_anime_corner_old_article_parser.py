from inu.utils.rest.anime_corner import (
    AnimeCornerAPI,
    _parse_old_article_html,
)


TABLE = '''
<div id="penci-post-entry-inner">
  <p>Firefly Wedding finished second with 8.67%, just behind the winner.
     STEEL BALL RUN JoJo's Bizarre Adventure 2nd-3rd STAGE placed third at
     6.57%, followed by Fool Night in fourth with 4.63%.</p>
  <table class="has-fixed-layout">
    <thead><tr><th>Rank</th><th>Title</th><th>Votes</th></tr></thead>
    <tbody>
      <tr><td>1st</td><td>Blue Box Season 2</td><td>9.06%</td></tr>
      <tr><td>2nd</td><td>Firefly Wedding</td><td>8.67%</td></tr>
      <tr><td>3rd</td><td>STEEL BALL RUN JoJo&#8217;s Bizarre Adventure 2nd-3rd STAGE</td><td>6.57%</td></tr>
      <tr><td>4th</td><td>Fool Night</td><td>4.63%</td></tr>
      <tr><td>9th</td><td>Ranma &#189; (2024) Season 3</td><td>2.63%</td></tr>
      <tr><td>10th</td><td>A Certain Dark Side&#8217;s Item</td><td>2.35%</td></tr>
    </tbody>
  </table>
</div>
'''


def test_old_article_table_is_parsed_in_rank_order():
    matches = _parse_old_article_html(TABLE)

    assert [m["rank"] for m in matches] == [1, 2, 3, 4, 9, 10]
    assert matches[0] == {
        "rank": 1, "rank_suffix": "st", "name": "Blue Box Season 2", "score": 9.06,
    }
    assert matches[-1]["name"] == "A Certain Dark Side\u2019s Item"


def test_old_article_prose_is_not_parsed_as_a_ranking_row():
    # The prose contains "2nd-3rd STAGE ... 6.57%" and used to match the
    # line-based regex, producing a bogus rank-3 row before the real table.
    matches = _parse_old_article_html(TABLE)

    assert len(matches) == 6
    assert matches[0]["name"] == "Blue Box Season 2"
    assert all("finished second" not in m["name"] for m in matches)


def test_old_article_without_table_returns_empty():
    assert _parse_old_article_html("<html><body>prose only</body></html>") == []


def test_old_article_ignores_unrelated_tables():
    html = '<table><tr><th>Foo</th><th>Bar</th></tr><tr><td>x</td><td>y</td></tr></table>'
    assert _parse_old_article_html(html) == []


def test_find_latest_week_with_ranking_is_part_of_the_api():
    # Regression: the method was accidentally nested inside _clean_text and
    # therefore missing from the class, breaking the backfill task.
    assert callable(AnimeCornerAPI.find_latest_week_with_ranking)
