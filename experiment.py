"""Все эксперименты НИР 7-го семестра.

Перед запуском: python gen_data.py --seed 1 --out data/train.csv
                python gen_data.py --seed 2 --out data/test.csv
и запущенный PostgreSQL с расширениями pg_trgm и fuzzystrmatch (см. README).

Результаты: results_run/results.json и графики results_run/*.png
(значения из отчета сохранены в results/; PostgreSQL необязателен – без него
два решения на PostgreSQL пропускаются).
"""
import csv
import json
import os
import statistics
import time
import warnings
from collections import defaultdict, Counter
from itertools import combinations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

import baselines as B
from matplotlib.ticker import FuncFormatter

from dedup import HybridDeduper, candidate_pairs, closure_pairs, confirmed, normalize, KEY_NAMES, FIELDS
from gen_data import generate

warnings.filterwarnings("ignore")
# результаты отчета лежат в results/; новый запуск пишет в results_run/, чтобы их не затереть
OUT = os.environ.get("OUT", "results_run")
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.edgecolor": "#666666",
                     "axes.labelcolor": "#191919", "xtick.color": "#666666",
                     "ytick.color": "#666666", "axes.grid": True, "grid.color": "#e6e6e6",
                     "grid.linewidth": 0.8, "axes.axisbelow": True})
BLUE, ORANGE, AQUA, GRAY = "#257de0", "#f47230", "#00b894", "#b5b5b5"
COMMA = FuncFormatter(lambda x, _: f"{x:g}".replace(".", ","))


def load(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter=";"))


def truth(rows):
    g = defaultdict(list)
    for r in rows:
        g[r["entity_id"]].append(int(r["ID"]))
    return {tuple(sorted(p)) for v in g.values() for p in combinations(v, 2)}


def prf(found, M):
    p, r, f = B.f1_of(found, M)
    return dict(P=round(p, 3), R=round(r, 3), F1=round(f, 3), found=len(found))


PG = None


def methods():
    global PG
    if PG is None:
        PG = B.pg_available()
    pg = [("pg_trgm", B.Postgres("trgm")), ("pg_lev", B.Postgres("lev"))] if PG else []
    return ([("fuzzy", B.FuzzyThreshold())] + pg +
            [("rl_ecm", B.RecordLinkage("ecm")), ("rl_nb", B.RecordLinkage("nb")),
             ("splink", B.Splink(False)), ("splink_ru", B.Splink(True)), ("hybrid", HybridDeduper())])


def distortion_recall(found, rows):
    """Доля пар «дубликат – исходная запись», найденных методом, по видам искажений."""
    orig = {r["entity_id"]: int(r["ID"]) for r in rows if r["distortions"] == "original"}
    hit, tot = Counter(), Counter()
    for r in rows:
        if r["distortions"] == "original":
            continue
        pair = tuple(sorted((int(r["ID"]), orig[r["entity_id"]])))
        for t in r["distortions"].split(","):
            tot[t] += 1
            hit[t] += pair in found
    return {t: (round(hit[t] / tot[t], 3), tot[t]) for t in tot}


def main():
    train, test = load("data/train.csv"), load("data/test.csv")
    Mtr, Mte = truth(train), truth(test)
    R = {"data": {}}
    for name, rows, M in [("train", train, Mtr), ("test", test, Mte)]:
        n = len(rows)
        R["data"][name] = dict(clients=len({r["entity_id"] for r in rows}), records=n,
                               dup_records=n - len({r["entity_id"] for r in rows}),
                               true_pairs=len(M), all_pairs=n * (n - 1) // 2)
    R["data"]["test_distortions"] = Counter(
        t for r in test for t in r["distortions"].split(",") if t != "original")

    # ---------- 1. основное сравнение
    R["main"], preds = {}, {}
    for key, m in methods():
        t0 = time.time()
        m.fit(train, Mtr)
        t1 = time.time()
        res = m.predict(test)
        t2 = time.time()
        preds[key] = res
        param = getattr(m, "T", getattr(m, "param", getattr(m, "t", None)))
        if key == "hybrid":
            param = [round(m.t_low, 2), round(m.t_up, 2)]
        R["main"][key] = dict(name=getattr(m, "name", "Гибридный алгоритм"),
                              **prf(res["auto"], Mte), comparisons=res["comparisons"],
                              param=param, fit_s=round(t1 - t0, 1), predict_s=round(t2 - t1, 2))
        print(key, R["main"][key], flush=True)
        if key == "hybrid":
            hyb = m
    h = preds["hybrid"]
    R["hybrid_modes"] = {
        "auto": prf(h["auto"], Mte),
        "auto_plus_review": prf(h["auto"] | (h["review"] & Mte), Mte),
        "review_pairs": len(h["review"]), "review_true": len(h["review"] & Mte),
        "closure": prf(closure_pairs(h["auto"])[0], Mte),
        "groups_found": len(closure_pairs(h["auto"])[1]),
        "groups_true": sum(1 for v in Counter(r["entity_id"] for r in test).values() if v > 1),
    }
    R["weights"] = [dict(field=f, **{k: round(v, 4) for k, v in w.items()})
                    for f, w in zip(FIELDS, hyb.w)]
    R["thresholds"] = dict(t_up=round(hyb.t_up, 2), t_low=round(hyb.t_low, 2))

    # ---------- 2. полнота по видам искажений
    R["by_distortion"] = {k: distortion_recall(preds[k]["auto"], test)
                          for k in ["fuzzy", "pg_trgm", "rl_nb", "splink", "hybrid"] if k in preds}

    # ---------- 3. анализ ошибок гибридного алгоритма
    recs = {r["id"]: r for r in normalize(test)}
    fp = h["auto"] - Mte
    fp_kind = Counter()
    for a, b in fp:
        x, y = recs[a], recs[b]
        if (x["f"], x["n"], x["p"]) == (y["f"], y["n"], y["p"]):
            fp_kind["полные тёзки"] += 1
        elif x["p"] == y["p"] and (x["f"][:4] == y["f"][:4]):
            fp_kind["родственники (общие фамилия и отчество)"] += 1
        else:
            fp_kind["прочие"] += 1
    fn = Mte - h["auto"]
    nt = normalize(test)
    cand = {tuple(sorted((nt[i]["id"], nt[j]["id"]))) for i, j in candidate_pairs(nt)}
    fn_kind = Counter()
    for p in fn:
        if p not in cand:
            fn_kind["не попали в кандидаты (блокировка)"] += 1
        elif p in h["review"]:
            fn_kind["в зоне ручной проверки"] += 1
        elif p in h["detail"]:
            fn_kind["вес ниже нижнего порога"] += 1
        else:
            fn_kind["отклонены правилами-запретами"] += 1
    R["errors"] = dict(fp=len(fp), fp_kind=fp_kind, fn=len(fn), fn_kind=fn_kind)

    # ---------- 4. абляционный анализ
    variants = [("full", {}), ("no_norm", dict(normalize=False)), ("no_perm", dict(permute=False)),
                ("equal_w", dict(equal_weights=True)), ("no_cutoff", dict(s0=0.0)),
                ("no_confirm", dict(confirm=False)), ("no_veto_name", dict(veto_name=False)),
                ("no_veto_dob", dict(veto_dob=False)), ("no_veto_gender", dict(veto_gender=False)),
                ("no_veto_all", dict(veto_name=False, veto_dob=False, veto_gender=False))]
    R["ablation"] = {}
    for k, o in variants:
        r = HybridDeduper(**o).fit(train).predict(test)
        R["ablation"][k] = prf(r["auto"], Mte)
        R["ablation"][k]["fp"] = len(r["auto"] - Mte)

    # ---------- 5. ключи блокировки
    N = len(nt) * (len(nt) - 1) // 2
    R["blocking"] = {}
    for key in list("fndte") + ["fndte"]:
        c = {tuple(sorted((nt[i]["id"], nt[j]["id"]))) for i, j in candidate_pairs(nt, key)}
        R["blocking"][key] = dict(name=KEY_NAMES.get(key, "объединение пяти ключей"),
                                  pairs=len(c), PC=round(len(c & Mte) / len(Mte), 3),
                                  RR=round(1 - len(c) / N, 4))

    # ---------- 6. устойчивость: пять независимых тестовых выборок
    R["robust"] = defaultdict(list)
    fitted = {k: m.fit(train, Mtr) for k, m in methods()}
    for seed in range(3, 8):
        rows = generate(1500, seed)
        M = truth(rows)
        for k, m in fitted.items():
            R["robust"][k].append(prf(m.predict(rows)["auto"], M)["F1"])
        print("seed", seed, {k: v[-1] for k, v in R["robust"].items()}, flush=True)
    R["robust"] = {k: dict(values=v, mean=round(statistics.mean(v), 3),
                           sd=round(statistics.stdev(v), 3)) for k, v in R["robust"].items()}

    # ---------- 7. масштабируемость
    R["scale"] = []
    fz = B.FuzzyThreshold()
    fz.T = R["main"]["fuzzy"]["param"]
    for clients in [250, 500, 1000, 2000, 4000]:
        rows = generate(clients, 100 + clients)
        n = len(rows)
        t0 = time.time()
        res = hyb.predict(rows)
        th = time.time() - t0
        tf = None
        if n <= 3500:
            t0 = time.time()
            fz.predict(rows)
            tf = round(time.time() - t0, 2)
        R["scale"].append(dict(records=n, all_pairs=n * (n - 1) // 2, hybrid_pairs=res["comparisons"],
                               hybrid_s=round(th, 2), fuzzy_s=tf,
                               F1=prf(res["auto"], truth(rows))["F1"]))
        print(R["scale"][-1], flush=True)

    # ---------- 8. кривая качества гибридного алгоритма по порогу
    sc = [(s, int(p in Mte)) for p, (s, v) in h["detail"].items() if confirmed(v)]
    curve = []
    tot = len(Mte)
    for t in [x / 2 for x in range(0, 41)]:
        sel = [l for s, l in sc if s >= t]
        tp = sum(sel)
        p = tp / max(len(sel), 1)
        r = tp / tot
        curve.append((t, round(p, 3), round(r, 3), round(2 * p * r / max(p + r, 1e-9), 3)))
    R["curve"] = curve

    with open(f"{OUT}/results.json", "w", encoding="utf-8") as f:
        json.dump(R, f, ensure_ascii=False, indent=1)
    figures(R)
    print("done")


def figures(R):
    # рисунок: F1 по методам
    keys = ["fuzzy", "pg_trgm", "pg_lev", "rl_ecm", "rl_nb", "splink", "splink_ru", "hybrid"]
    labels = ["fuzzywuzzy\n(порог)", "PostgreSQL\npg_trgm", "PostgreSQL\nЛевенштейн",
              "recordlinkage\n(EM)", "recordlinkage\n(разметка)", "Splink\n(EM)",
              "Splink (EM) +\nнормализация", "Гибридный\nалгоритм"]
    labels = [l for k, l in zip(keys, labels) if k in R["main"]]
    keys = [k for k in keys if k in R["main"]]
    vals = [R["main"][k]["F1"] for k in keys]
    fig, ax = plt.subplots(figsize=(8.5, 3.6), dpi=200)
    bars = ax.bar(range(len(keys)), vals, width=0.6,
                  color=[BLUE if k == "hybrid" else GRAY for k in keys])
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v + 0.015, f"{v:.3f}".replace(".", ","),
                ha="center", fontsize=9, color="#191919")
    ax.set_xticks(range(len(keys)), labels, fontsize=8)
    ax.set_ylim(0, 1.05)
    ax.yaxis.set_major_formatter(COMMA)
    ax.set_ylabel("F1-мера на тестовой выборке")
    ax.grid(axis="x", visible=False)
    fig.tight_layout()
    fig.savefig(f"{OUT}/fig_f1_methods.png")
    plt.close(fig)

    # рисунок: полнота по видам искажений
    names = {"typo": "опечатка в ФИО", "case": "ошибка регистра", "latin": "латинские буквы",
             "yo": "«ё» → «е»", "spaces": "лишние пробелы", "swap": "перестановка фамилии и имени",
             "initial": "инициал / нет отчества", "dob_typo": "ошибка в дате рождения",
             "dob_missing": "нет даты рождения", "surname_change": "смена фамилии",
             "phone_change": "смена телефона"}
    ks = list(names)[::-1]
    series = [("fuzzy", "fuzzywuzzy (порог)", GRAY), ("splink", "Splink (EM)", ORANGE),
              ("hybrid", "Гибридный алгоритм", BLUE)]
    fig, ax = plt.subplots(figsize=(7.5, 6.2), dpi=200)
    h_ = 0.26
    for i, (k, lab, col) in enumerate(series):
        v = [R["by_distortion"][k].get(t, (0, 0))[0] for t in ks]
        ax.barh([y + (1 - i) * (h_ + 0.02) for y in range(len(ks))], v, height=h_, color=col, label=lab)
    ax.set_yticks(range(len(ks)), [names[t] for t in ks], fontsize=9)
    ax.set_xlim(0, 1.0)
    ax.xaxis.set_major_formatter(COMMA)
    ax.set_xlabel("Полнота (доля найденных пар «дубликат – исходная запись»)")
    ax.grid(axis="y", visible=False)
    ax.legend(frameon=False, ncol=3, loc="lower center", bbox_to_anchor=(0.4, 1.0), fontsize=9)
    fig.tight_layout()
    fig.savefig(f"{OUT}/fig_recall_distortions.png")
    plt.close(fig)

    # рисунок: точность, полнота, F1 гибридного алгоритма в зависимости от порога
    c = R["curve"]
    fig, ax = plt.subplots(figsize=(7, 3.4), dpi=200)
    for idx, lab, col in [(1, "точность", ORANGE), (2, "полнота", AQUA), (3, "F1", BLUE)]:
        ax.plot([x[0] for x in c], [x[idx] for x in c], color=col, linewidth=2, label=lab)
    for t, ls in [(R["thresholds"]["t_low"], ":"), (R["thresholds"]["t_up"], "--")]:
        ax.axvline(t, color="#666666", linestyle=ls, linewidth=1)
    ax.text(R["thresholds"]["t_low"] - 0.3, 0.05, "нижний\nпорог", ha="right", color="#666666", fontsize=8)
    ax.text(R["thresholds"]["t_up"] + 0.3, 0.05, "верхний\nпорог", ha="left", color="#666666", fontsize=8)
    ax.set_xlabel("Порог веса пары S, бит")
    ax.set_ylim(0, 1.05)
    ax.yaxis.set_major_formatter(COMMA)
    ax.xaxis.set_major_formatter(COMMA)
    ax.legend(frameon=False, loc="lower left", fontsize=9)
    fig.tight_layout()
    fig.savefig(f"{OUT}/fig_threshold.png")
    plt.close(fig)

    # рисунок: число сравниваемых пар
    s = R["scale"]
    fig, ax = plt.subplots(figsize=(7, 3.4), dpi=200)
    ax.plot([x["records"] for x in s], [x["all_pairs"] for x in s], color=GRAY, linewidth=2,
            marker="o", markersize=5, label="полный перебор n(n−1)/2")
    ax.plot([x["records"] for x in s], [x["hybrid_pairs"] for x in s], color=BLUE, linewidth=2,
            marker="o", markersize=5, label="гибридный алгоритм (блокировка)")
    ax.set_yscale("log")
    ax.set_xlabel("Число записей n")
    ax.set_ylabel("Число сравниваемых пар")
    ax.legend(frameon=False, fontsize=9)
    fig.tight_layout()
    fig.savefig(f"{OUT}/fig_scale.png")
    plt.close(fig)


if __name__ == "__main__":
    import sys
    os.makedirs(OUT, exist_ok=True)
    if len(sys.argv) > 1 and sys.argv[1] == "figures":
        figures(json.load(open(f"{OUT}/results.json", encoding="utf-8")))
    else:
        main()
