"""Гибридный алгоритм поиска нечётких дубликатов записей о клиентах.

Этапы: нормализация -> многопроходная блокировка -> вектор сходства по шести
полям (с выбором перестановки фамилии и имени) -> вес модели Феллеги–Сантера
с частичным согласием -> правила-запреты -> решающее правило с двумя порогами
-> группировка (транзитивное замыкание).
"""
import math
import random
import re
from collections import defaultdict
from functools import lru_cache
from itertools import combinations

from rapidfuzz.distance import OSA

FIELDS = ("Фамилия", "Имя", "Отчество", "ДатаРождения", "Телефон", "Email")
LAT2CYR = str.maketrans("aeopcxykABEKMHOPCTX", "аеорсхукАВЕКМНОРСТХ")
NON_CYR = re.compile(r"[^а-я\-]")


# ---------------------------------------------------------------- нормализация
def norm_name(s):
    """nu(a) = eps(lambda(tau(a))): латиница -> кириллица, нижний регистр, ё -> е,
    удаление всего, кроме букв кириллицы и дефиса."""
    s = (s or "").translate(LAT2CYR).lower().replace("ё", "е")
    return NON_CYR.sub("", s)


def norm_digits(s, keep):
    d = re.sub(r"\D", "", s or "")
    return d[-keep:] if len(d) >= keep else ""


def gender(fam, name, patr):
    """Пол по отчеству, затем по имени, затем по фамилии; '' – не определён."""
    if patr.endswith(("вич", "ич")):
        return "M"
    if patr.endswith(("вна", "чна")):
        return "F"
    if len(name) > 2:
        if name in ("илья", "никита", "фома", "кузьма", "лука"):
            return "M"
        if name.endswith(("а", "я")) or name == "любовь":
            return "F"
        return "M"
    if fam.endswith(("ова", "ева", "ина", "ына", "ская")):
        return "F"
    if fam.endswith(("ов", "ев", "ин", "ын", "ский")):
        return "M"
    return ""


def normalize(rows):
    out = []
    for r in rows:
        f, n, p = norm_name(r["Фамилия"]), norm_name(r["Имя"]), norm_name(r["Отчество"])
        out.append({"id": int(r["ID"]), "f": f, "n": n, "p": p,
                    "dob": norm_digits(r["ДатаРождения"], 8),
                    "ph": norm_digits(r["Телефон"], 10),
                    "em": (r["Email"] or "").strip().lower(),
                    "g": gender(f, n, p)})
    return out


# ---------------------------------------------------------------- блокировка
KEY_NAMES = {"f": "первые три буквы фамилии", "n": "первые три буквы имени",
             "d": "дата рождения", "t": "последние 7 цифр телефона",
             "e": "имя почтового ящика"}


def blocking_keys(r, passes):
    keys = []
    if "f" in passes and r["f"]:
        keys.append("f:" + r["f"][:3])
    if "n" in passes and len(r["n"]) > 1:
        keys.append("n:" + r["n"][:3])
    if "d" in passes and r["dob"]:
        keys.append("d:" + r["dob"])
    if "t" in passes and r["ph"]:
        keys.append("t:" + r["ph"][-7:])
    if "e" in passes and r["em"]:
        keys.append("e:" + r["em"].split("@")[0])
    return keys


def candidate_pairs(recs, passes="fndte", max_block=300):
    blocks = defaultdict(list)
    for i, r in enumerate(recs):
        for k in blocking_keys(r, passes):
            blocks[k].append(i)
    cand = set()
    for idx in blocks.values():
        if 1 < len(idx) <= max_block:
            cand.update(combinations(idx, 2))
    return cand


# ---------------------------------------------------------------- сходство
@lru_cache(maxsize=None)
def name_sim(a, b):
    """Нормированное сходство на основе расстояния Дамерау–Левенштейна (OSA)."""
    if not a or not b:
        return None
    if len(a) == 1 or len(b) == 1:  # инициал
        return 0.9 if a[0] == b[0] else 0.0
    return 1 - OSA.distance(a, b) / max(len(a), len(b))


def dob_sim(a, b):
    if not a or not b:
        return None
    if a == b:
        return 1.0
    if OSA.distance(a, b) == 1 or (a[2:4] + a[:2] + a[4:]) == b:
        return 0.8
    return 0.0


def phone_sim(a, b):
    if not a or not b:
        return None
    return 1.0 if a == b else (0.8 if a[-7:] == b[-7:] else 0.0)


def email_sim(a, b):
    if not a or not b:
        return None
    return 1.0 if a == b else 0.0


def sim_vector(x, y, permute=True):
    perms = (("f", "n"), ("n", "f")) if permute else (("f", "n"),)
    best = None
    for pf, pn in perms:
        v = (name_sim(x["f"], y[pf]), name_sim(x["n"], y[pn]), name_sim(x["p"], y["p"]))
        s = sum(t for t in v if t is not None)
        if best is None or s > best[0]:
            best = (s, v)
    return best[1] + (dob_sim(x["dob"], y["dob"]), phone_sim(x["ph"], y["ph"]),
                      email_sim(x["em"], y["em"]))


# ---------------------------------------------------------------- модель
def fit_weights(m_vectors, u_vectors, theta=0.85, eps=1e-3, equal=False):
    w = []
    for k in range(len(FIELDS)):
        if equal:
            w.append(dict(m=None, u=None, wa=1.0, wd=-1.0))
            continue
        mm = [v[k] >= theta for v in m_vectors if v[k] is not None]
        uu = [v[k] >= theta for v in u_vectors if v[k] is not None]
        m = min(max(sum(mm) / max(len(mm), 1), eps), 1 - eps)
        u = min(max(sum(uu) / max(len(uu), 1), eps), 1 - eps)
        w.append(dict(m=m, u=u, wa=math.log2(m / u), wd=math.log2((1 - m) / (1 - u))))
    return w


def agreement(k, sk, s0):
    """Степень согласия поля: для полей ФИО сходство ниже s0 считается полным
    несогласием, выше – линейно растёт до 1 (частичное согласие по Винклеру)."""
    if k < 3:
        return max(0.0, (sk - s0) / (1 - s0))
    return sk


def score(v, w, s0=0.5):
    total = 0.0
    for k, sk in enumerate(v):
        if sk is not None:
            a = agreement(k, sk, s0)
            total += a * w[k]["wa"] + (1 - a) * w[k]["wd"]
    return total


def confirmed(v, level=0.8):
    """Есть ли согласие хотя бы одного уточняющего поля (дата, телефон, e-mail)."""
    return any(x is not None and x >= level for x in v[3:])


def veto(x, y, v, use_gender=True, use_dob=True, use_name=True):
    if use_gender and x["g"] and y["g"] and x["g"] != y["g"]:
        return True
    if use_dob and v[3] is not None and v[3] == 0.0:
        return True
    if use_name and v[1] is not None and v[1] < 0.5:
        return True
    return False


def choose_thresholds(scored, review_recall=0.99):
    """Верхний порог – максимум F1 на обучающей выборке; нижний – чтобы выше
    него оказалось не менее 99 % пар-дубликатов из множества кандидатов."""
    scored = sorted(scored)
    total_pos = sum(l for _, l in scored)
    tp, fp = total_pos, len(scored) - total_pos
    best, t_up = -1.0, scored[0][0] if scored else 0.0
    for s, l in scored:
        p = tp / max(tp + fp, 1)
        rc = tp / max(total_pos, 1)
        f1 = 2 * p * rc / max(p + rc, 1e-9)
        if f1 > best:
            best, t_up = f1, s
        tp -= l
        fp -= 1 - l
    pos = sorted(s for s, l in scored if l)
    t_low = pos[int((1 - review_recall) * len(pos))] if pos else t_up
    return t_up, min(t_low, t_up)


class UnionFind:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def closure_pairs(pairs):
    uf = UnionFind()
    for a, b in pairs:
        uf.union(a, b)
    groups = defaultdict(list)
    for x in list(uf.p):
        groups[uf.find(x)].append(x)
    out = set()
    for g in groups.values():
        out.update(tuple(sorted(p)) for p in combinations(g, 2))
    return out, [g for g in groups.values() if len(g) > 1]


class HybridDeduper:
    """opts: normalize, permute, equal_weights, veto_gender, veto_dob, veto_name, passes,
    s0 (нижняя граница частичного согласия), confirm (правило подтверждения:
    автоматическое решение только при согласии даты, телефона или e-mail)."""

    name = "Гибридный алгоритм"

    def __init__(self, **opts):
        self.o = dict(normalize=True, permute=True, equal_weights=False, veto_gender=True,
                      veto_dob=True, veto_name=True, passes="fndte", theta=0.85,
                      s0=0.5, confirm=True)
        self.o.update(opts)

    def _prep(self, rows):
        if self.o["normalize"]:
            return normalize(rows)
        recs = []
        for r in rows:  # только нижний регистр
            f, n, p = (r[k].lower().strip() for k in ("Фамилия", "Имя", "Отчество"))
            recs.append({"id": int(r["ID"]), "f": f, "n": n, "p": p,
                         "dob": norm_digits(r["ДатаРождения"], 8),
                         "ph": norm_digits(r["Телефон"], 10),
                         "em": r["Email"].strip().lower(), "g": gender(f, n, p)})
        return recs

    def _veto(self, x, y, v):
        o = self.o
        return veto(x, y, v, o["veto_gender"], o["veto_dob"], o["veto_name"])

    def fit(self, rows, truth=None, n_random=100_000, seed=0):
        """truth не нужен: разметка берётся из поля entity_id обучающей таблицы."""
        recs = self._prep(rows)
        ent = [r["entity_id"] for r in rows]
        cand = candidate_pairs(recs, self.o["passes"])
        m_vec = [sim_vector(recs[i], recs[j], self.o["permute"])
                 for i, j in cand if ent[i] == ent[j]]
        rng = random.Random(seed)
        u_vec, n = [], len(recs)
        while len(u_vec) < n_random:
            i, j = rng.randrange(n), rng.randrange(n)
            if i != j and ent[i] != ent[j]:
                u_vec.append(sim_vector(recs[i], recs[j], self.o["permute"]))
        self.w = fit_weights(m_vec, u_vec, self.o["theta"], equal=self.o["equal_weights"])
        scored, scored_all = [], []
        for i, j in cand:
            v = sim_vector(recs[i], recs[j], self.o["permute"])
            if self._veto(recs[i], recs[j], v):
                continue
            item = (score(v, self.w, self.o["s0"]), int(ent[i] == ent[j]))
            scored_all.append(item)
            if not self.o["confirm"] or confirmed(v):
                scored.append(item)
        # верхний порог – по парам, допускающим автоматическое решение,
        # нижний – по всем неотклонённым парам-кандидатам
        self.t_up, _ = choose_thresholds(scored)
        _, t_low = choose_thresholds(scored_all)
        self.t_low = min(t_low, self.t_up)
        return self

    def predict(self, rows):
        recs = self._prep(rows)
        cand = candidate_pairs(recs, self.o["passes"])
        auto, review, detail = set(), set(), {}
        for i, j in cand:
            x, y = recs[i], recs[j]
            v = sim_vector(x, y, self.o["permute"])
            if self._veto(x, y, v):
                continue
            s = score(v, self.w, self.o["s0"])
            pair = tuple(sorted((x["id"], y["id"])))
            if s >= self.t_up and (confirmed(v) or not self.o["confirm"]):
                auto.add(pair)
            elif s >= self.t_low:
                review.add(pair)
            detail[pair] = (s, v)
        return dict(auto=auto, review=review, comparisons=len(cand), detail=detail)
