"""给"最佳优先"策略打分。

分数只决定出队顺序，不影响抓取正确性。权重先按经验给，
后面用三策略对比实验再调——这也是报告里"用测试数据完善算法"的素材。

为什么不看锚文本：Parser 目前只返回 URL 列表，没有带锚文本；
要加的话得改 Parser 的返回结构，等"链接带上下文"那一版再说。
"""

# URL 里出现这些片段，说明更可能是「文章/通知」而不是「栏目页/导航页」
ARTICLE_HINTS = (
    "/news", "/article", "/blog", "/post", "/notice", "/announce",
    "/tzgg", "/content/", "/detail", "/p/",
)

DEPTH_PENALTY = 0.5      # 每深一层扣多少分
ARTICLE_BONUS = 1.5


def task_priority(url: str, depth: int) -> float:
    """越像文章、越浅的链接分越高。"""
    lowered = url.lower()
    score = 0.0
    if any(hint in lowered for hint in ARTICLE_HINTS):
        score += ARTICLE_BONUS
    score -= DEPTH_PENALTY * depth
    return round(score, 2)
