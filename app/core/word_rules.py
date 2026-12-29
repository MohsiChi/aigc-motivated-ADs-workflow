"""Pure V1 R6 word rules shared by the workflow and offline Studio imports."""
import re

BANNED_WORDS = ["第一", "顶级", "国家级", "绝对", "全网首发", "史上"]
# "最"单独做正则：排除 最后/最新/最近/最多/最少/最终/最初 等合法词（审查发现的误伤），
# 同时仍拦截 最好/最优/最低价 这类真极限词
_MOST_PATTERN = re.compile(r"最(?![后新近多少终初])")


def banned_terms(text: str) -> list[str]:
    hits = [w for w in BANNED_WORDS if w in text]
    if _MOST_PATTERN.search(text):
        hits.append("最*")
    return hits
