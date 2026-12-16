"""Существующие решения, с которыми сравнивается гибридный алгоритм.

1) Порог по сходству fuzzywuzzy (token_sort_ratio) – типовой «простой» подход.
2) PostgreSQL: расширения pg_trgm (триграммы) и fuzzystrmatch (Левенштейн).
3) Python Record Linkage Toolkit (recordlinkage): модель Феллеги–Сантера (EM)
   и наивный байесовский классификатор, обученный на разметке.
4) Splink: вероятностная модель Феллеги–Сантера на DuckDB.

Для всех методов параметры (пороги) подбираются по F1 на обучающей выборке,
качество оценивается на тестовой.
"""
import logging
import os
import re

import numpy as np
import pandas as pd
from rapidfuzz import fuzz, process, utils

from dedup import norm_name

FIO = ["Фамилия", "Имя", "Отчество"]


def f1_of(found, truth):
    tp = len(found & truth)
    p = tp / max(len(found), 1)
    r = tp / max(len(truth), 1)
    return p, r, 2 * p * r / max(p + r, 1e-9)


def generic_prep(rows):
    """Универсальная подготовка, которую обычно делают перед любым инструментом:
    нижний регистр и обрезка пробелов, телефон – последние 10 цифр."""
    df = pd.DataFrame(rows)
    out = pd.DataFrame({"ID": df["ID"].astype(int)})
    for src, dst in zip(FIO, ["f", "n", "p"]):
        out[dst] = df[src].fillna("").str.strip().str.lower()
    out["dob"] = df["ДатаРождения"].fillna("")
    out["ph"] = df["Телефон"].fillna("").map(lambda s: re.sub(r"\D", "", s)[-10:])
    out["em"] = df["Email"].fillna("").str.strip().str.lower()
    out["entity_id"] = df["entity_id"].astype(int)
    return out


def russian_prep(rows):
    """То же, но с нормализацией русских ФИО из гибридного алгоритма."""
    out = generic_prep(rows)
    for c in ["f", "n", "p"]:
        out[c] = out[c].map(norm_name)
    return out


# ------------------------------------------------------------ 1. fuzzywuzzy
class FuzzyThreshold:
    """Критерий: token_sort_ratio по каждому из полей ФИО больше T (полный перебор)."""

    name = "fuzzywuzzy, порог по полям ФИО"

    def _matrices(self, rows):
        df = pd.DataFrame(rows)
        mats = []
        for c in FIO:
            vals = df[c].fillna("").tolist()
            m = process.cdist(vals, vals, scorer=fuzz.token_sort_ratio,
                              processor=utils.default_process, dtype=np.uint8, workers=-1)
            empty = np.array([not utils.default_process(v) for v in vals])
            m[empty, :] = 0  # fuzzywuzzy возвращает 0 для пустой строки
            m[:, empty] = 0
            mats.append(m)
        return np.minimum(np.minimum(mats[0], mats[1]), mats[2]), df["ID"].astype(int).to_numpy()

    def pairs(self, rows, T):
        mn, ids = self._matrices(rows)
        iu = np.triu_indices(len(ids), 1)
        sel = mn[iu] > T
        return {(int(min(a, b)), int(max(a, b))) for a, b in zip(ids[iu[0][sel]], ids[iu[1][sel]])}

    def fit(self, rows, truth):
        mn, ids = self._matrices(rows)
        iu = np.triu_indices(len(ids), 1)
        vals = mn[iu]
        best = (-1, None)
        for T in range(40, 100, 5):
            sel = vals > T
            found = {(int(min(a, b)), int(max(a, b))) for a, b in zip(ids[iu[0][sel]], ids[iu[1][sel]])}
            f = f1_of(found, truth)[2]
            if f > best[0]:
                best = (f, T)
        self.T = best[1]
        return self

    def predict(self, rows):
        n = len(rows)
        return dict(auto=self.pairs(rows, self.T), comparisons=n * (n - 1) // 2)


# ------------------------------------------------------------ 2. PostgreSQL
PG_DSN = os.environ.get("PG_DSN", "host=localhost port=5432 user=postgres dbname=postgres")


def pg_available():
    """True, если PostgreSQL доступен по строке PG_DSN (иначе эксперимент идет без него)."""
    try:
        import psycopg2
        psycopg2.connect(PG_DSN, connect_timeout=3).close()
        return True
    except Exception as e:
        print(f"PostgreSQL недоступен ({type(e).__name__}): решения pg_trgm и fuzzystrmatch пропущены")
        return False


class Postgres:
    """mode='trgm':  similarity(ФИО1, ФИО2) > t, поиск через GIN-индекс pg_trgm;
    mode='lev':   сумма levenshtein по полям ФИО <= k (полный перебор в SQL)."""

    def __init__(self, mode):
        import psycopg2
        self.mode = mode
        self.con = psycopg2.connect(PG_DSN)
        self.con.autocommit = True
        cur = self.con.cursor()
        cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm; CREATE EXTENSION IF NOT EXISTS fuzzystrmatch;")
        self.name = ("PostgreSQL pg_trgm, сходство ФИО" if mode == "trgm"
                     else "PostgreSQL fuzzystrmatch, Левенштейн по ФИО")

    def _load(self, rows):
        cur = self.con.cursor()
        cur.execute("DROP TABLE IF EXISTS clients; CREATE TABLE clients (id int primary key, "
                    "f text, n text, p text, fio text)")
        data = [(int(r["ID"]), r["Фамилия"].lower().strip(), r["Имя"].lower().strip(),
                 r["Отчество"].lower().strip(),
                 " ".join(x.lower().strip() for x in (r["Фамилия"], r["Имя"], r["Отчество"])))
                for r in rows]
        cur.executemany("INSERT INTO clients VALUES (%s,%s,%s,%s,%s)", data)
        cur.execute("CREATE INDEX ON clients USING gin (fio gin_trgm_ops); ANALYZE clients;")

    def _query(self, param):
        cur = self.con.cursor()
        if self.mode == "trgm":
            cur.execute(f"SET pg_trgm.similarity_threshold = {param}")
            cur.execute("SELECT a.id, b.id FROM clients a JOIN clients b "
                        "ON a.id < b.id AND a.fio % b.fio")
        else:
            cur.execute("SELECT a.id, b.id FROM clients a JOIN clients b ON a.id < b.id "
                        "AND levenshtein(a.f, b.f) + levenshtein(a.n, b.n) "
                        f"+ levenshtein(a.p, b.p) <= {param}")
        return {tuple(sorted(x)) for x in cur.fetchall()}

    def grid(self):
        return [round(x, 2) for x in np.arange(0.3, 0.96, 0.05)] if self.mode == "trgm" else range(0, 7)

    def fit(self, rows, truth):
        self._load(rows)
        best = (-1, None)
        for prm in self.grid():
            f = f1_of(self._query(prm), truth)[2]
            if f > best[0]:
                best = (f, prm)
        self.param = best[1]
        return self

    def predict(self, rows):
        self._load(rows)
        found = self._query(self.param)
        n = len(rows)
        cmp = n * (n - 1) // 2 if self.mode == "lev" else None
        return dict(auto=found, comparisons=cmp)


# ------------------------------------------------------------ 3. recordlinkage
BLOCK_COLS = ["f3", "n3", "dob", "ph7", "eml"]


def count_pairs(df, cols):
    """Число различных пар, попадающих хотя бы в один блок."""
    pairs = set()
    for c in cols:
        for _, g in df[df[c] != ""].groupby(c)["ID"]:
            ids = sorted(g.tolist())
            pairs.update((ids[i], ids[j]) for i in range(len(ids)) for j in range(i + 1, len(ids)))
    return len(pairs)


def add_block_cols(df):
    df = df.copy()
    df["f3"] = df["f"].str[:3]
    df["n3"] = df["n"].str[:3]
    df["ph7"] = df["ph"].str[-7:]
    df["eml"] = df["em"].str.split("@").str[0]
    return df


class RecordLinkage:
    """Python Record Linkage Toolkit: та же многопроходная блокировка, бинарное
    сравнение полей (Дамерау–Левенштейн >= 0.85 для ФИО, точное совпадение для
    даты, телефона и e-mail), классификатор – ECM (Феллеги–Сантер, EM) либо
    наивный Байес, обученный на разметке."""

    def __init__(self, clf="ecm"):
        self.clf_kind = clf
        self.name = ("recordlinkage, Феллеги–Сантер (EM, без разметки)" if clf == "ecm"
                     else "recordlinkage, Феллеги–Сантер (обучен на разметке)")

    def _features(self, df):
        import recordlinkage as rl
        df = add_block_cols(df).set_index("ID")
        for c in BLOCK_COLS + ["f", "n", "p", "dob", "ph", "em"]:
            df[c] = df[c].replace("", np.nan)
        idx = rl.Index()
        for c in BLOCK_COLS:
            idx.block(c)
        cand = idx.index(df)
        cmp = rl.Compare()
        for c in ["f", "n", "p"]:
            cmp.string(c, c, method="damerau_levenshtein", threshold=0.85, label=c)
        for c in ["dob", "ph", "em"]:
            cmp.exact(c, c, label=c)
        X = cmp.compute(cand, df)
        return X, df

    def fit(self, rows, truth):
        import recordlinkage as rl
        X, df = self._features(generic_prep(rows))
        y = pd.MultiIndex.from_tuples([p for p in X.index if tuple(sorted(p)) in truth])
        if self.clf_kind == "ecm":
            self.clf = rl.ECMClassifier(binarize=None)
            self.clf.fit(X)
        else:
            self.clf = rl.NaiveBayesClassifier(binarize=None)
            self.clf.fit(X, y)
        # порог вероятности подбирается по F1 на обучающей выборке
        prob = self.clf.prob(X)
        best = (-1, 0.5)
        for t in [0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99]:
            found = {tuple(sorted(p)) for p in prob.index[prob.values > t]}
            f = f1_of(found, truth)[2]
            if f > best[0]:
                best = (f, t)
        self.t = best[1]
        return self

    def predict(self, rows):
        X, _ = self._features(generic_prep(rows))
        prob = self.clf.prob(X)
        found = {tuple(sorted(map(int, p))) for p in prob.index[prob.values > self.t]}
        return dict(auto=found, comparisons=len(X))


# ------------------------------------------------------------ 4. Splink
class Splink:
    """Splink 5 (DuckDB). Сравнения: NameComparison (Джаро–Винклер и точное
    совпадение) для ФИО, Дамерау–Левенштейн для даты, точное совпадение для
    телефона и e-mail. u – случайная выборка пар, m – EM-алгоритм (без разметки)."""

    def __init__(self, russian=False):
        self.russian = russian
        self.name = "Splink, Феллеги–Сантер (EM)" + (" + нормализация ФИО" if russian else "")

    def _settings(self):
        import splink.comparison_library as cl
        from splink import SettingsCreator, block_on
        return SettingsCreator(
            link_type="dedupe_only",
            unique_id_column_name="ID",
            blocking_rules_to_generate_predictions=[block_on(c) for c in BLOCK_COLS],
            comparisons=[cl.NameComparison("f"), cl.NameComparison("n"), cl.NameComparison("p"),
                         cl.DamerauLevenshteinAtThresholds("dob", [1]),
                         cl.ExactMatch("ph"), cl.ExactMatch("em")],
            retain_intermediate_calculation_columns=False,
        )

    def _df(self, rows):
        df = russian_prep(rows) if self.russian else generic_prep(rows)
        df = add_block_cols(df).drop(columns=["entity_id"])
        return df.replace("", None)

    def _linker(self, df, settings):
        from splink import DuckDBAPI, Linker
        db = DuckDBAPI()
        return Linker(db.register(df), settings, log_level=logging.WARNING)

    def fit(self, rows, truth):
        from splink import block_on
        df = self._df(rows)
        lk = self._linker(df, self._settings())
        lk.training.estimate_probability_two_random_records_match(
            [block_on("f", "n", "p", "dob")], recall=0.6)
        lk.training.estimate_u_using_random_sampling(max_pairs=5e6, seed=1)
        for br in [block_on("f3", "dob"), block_on("ph7"), block_on("n3", "p")]:
            lk.training.estimate_parameters_using_expectation_maximisation(br)
        self.model = lk.misc.save_model_to_json()
        pred = lk.inference.predict(threshold_match_probability=0.01).as_pandas_dataframe()
        best = (-1, 0.5)
        for t in [0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99]:
            sel = pred[pred.match_probability > t]
            found = {tuple(sorted((int(a), int(b)))) for a, b in zip(sel.ID_l, sel.ID_r)}
            f = f1_of(found, truth)[2]
            if f > best[0]:
                best = (f, t)
        self.t = best[1]
        return self

    def predict(self, rows):
        df = self._df(rows)
        lk = self._linker(df, self.model)
        pred = lk.inference.predict(threshold_match_probability=self.t).as_pandas_dataframe()
        found = {tuple(sorted((int(a), int(b)))) for a, b in zip(pred.ID_l, pred.ID_r)}
        return dict(auto=found, comparisons=count_pairs(add_block_cols(df.fillna("")), BLOCK_COLS))
