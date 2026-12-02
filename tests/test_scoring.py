"""最佳优先的打分函数。"""

from crawler.scoring import task_priority


def test_article_url_beats_plain_url():
    assert task_priority("http://a.com/news/1", 1) > task_priority("http://a.com/about", 1)


def test_deeper_link_scores_lower():
    assert task_priority("http://a.com/news/1", 1) > task_priority("http://a.com/news/1", 3)


def test_same_url_same_depth_is_stable():
    assert task_priority("http://a.com/x", 2) == task_priority("http://a.com/x", 2)
