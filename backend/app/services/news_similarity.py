"""按字符二元组倒排，精确计算与已保留标题的 Jaccard 相似度。"""
import re


def bigrams(txt: str) -> set[str]:
    clean = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", str(txt or ""))
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


class TitleIndex:
    def __init__(self, threshold: float = 0.55) -> None:
        self._threshold = threshold
        self._postings: dict[str, list[int]] = {}
        self._sizes: list[int] = []

    def is_duplicate_or_add(self, title: str) -> bool:
        grams = bigrams(title)
        if not grams:
            return False
        intersections: dict[int, int] = {}
        for gram in grams:
            for idx in self._postings.get(gram, ()):
                intersections[idx] = intersections.get(idx, 0) + 1
        for idx, overlap in intersections.items():
            if overlap / (len(grams) + self._sizes[idx] - overlap) >= self._threshold:
                return True
        for gram in grams:
            self._postings.setdefault(gram, []).append(len(self._sizes))
        self._sizes.append(len(grams))
        return False
