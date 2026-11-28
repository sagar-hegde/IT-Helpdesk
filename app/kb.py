import json, math, re
from collections import Counter
from . import security as sec

STOP = set("the a an is are was to of in on my me i it and or for with at be this that please how do what does can from as by if so we you your every again very since".split())

def stem(w):
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w

class KB:
    def __init__(self, path, cfg):
        self.syn = cfg["synonyms"]
        self.articles = json.load(open(path, encoding="utf-8"))
        for a in self.articles:  # sanitise once, at load; index ONLY the safe text
            a["clean"], a["dropped"] = sec.sanitize_article(a["content"], cfg["allowed_url_domains"])
        docs = [self._tok(a["title"] + " " + a["title"] + " " + a["clean"], expand=False) for a in self.articles]
        n = len(docs)
        df = Counter(t for d in docs for t in set(d))
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1 for t, c in df.items()}
        self.vecs = [self._vec(d) for d in docs]

    def _tok(self, text, expand):
        out = []
        for w in re.findall(r"[a-z0-9]+", text.lower()):
            if w in STOP:
                continue
            out.append(stem(w))
            if expand:
                out += [stem(x) for x in self.syn.get(w, [])]
        return out

    def _vec(self, toks):
        tf = Counter(toks)
        v = {t: c * self.idf.get(t, 1.0) for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    def get(self, kb_id):
        return next((a for a in self.articles if a["id"] == kb_id), None)

    def _groups(self, text):
        """One group per user word: the word (stemmed) plus its synonyms."""
        out = []
        for w in re.findall(r"[a-z0-9]+", text.lower()):
            if w not in STOP:
                out.append({stem(w), *[stem(x) for x in self.syn.get(w, [])]})
        return out

    def search(self, text, k=3):
        q = self._vec(self._tok(text, expand=True))
        groups = self._groups(text)
        scored = []
        for a, dv in zip(self.articles, self.vecs):
            matched = sum(1 for g in groups if g & dv.keys())   # distinct user words found in the article
            scored.append((sum(w * dv.get(t, 0.0) for t, w in q.items()), matched, a))
        scored.sort(key=lambda x: -x[0])
        return [{"id": a["id"], "title": a["title"], "category": a["category"], "score": round(s, 3), "matched_terms": m}
                for s, m, a in scored[:k]]
