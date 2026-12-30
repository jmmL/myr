#!/usr/bin/env python3
"""MH3 coverage by printed ability line: does a scenario fail when that line stops working?

  lines.py list  GORGE CARDS.txt OUT.tsv
      One row per ability of each card: id, face, text, and the card-script entries that make it work.
  lines.py check GORGE LINES.tsv SCENBRIDGE OUT.tsv SCENARIO_DIR...
      For each line with a labelled scenario, take the line's script entries out of a copy of the card and play the
      scenarios again. Proved = at least one labelled scenario passes on the real card and stops passing without the line.

Labels: a scenario file may hold, beside "card" and "scenarios",
  "covers": {"<scenario name>": ["Six/2", ...]}
  "break":  {"Thraben Charm/2": [["old script text", "new script text"]]}
"break" says how to disable a line when script_lines is empty or takes out too much (a mode of a modal spell, one half
of a sentence). The old text must stand in the card's script exactly once. It is used instead of script_lines.
A file with no "covers" is tried whole: every scenario of its "card" against every line of that card ("proved, unlabelled").
Results: "proved" = an expected result goes wrong without the line. "proved, play only" = without the line the play isn't
offered; that shows the line is used, not that its effect is checked, so add a "break" that changes the effect instead.
Exit 0: every ability is proved. 1: some are not; they are listed. 2: the check did not run for some.
GORGE needs its card data (.cards) and bin/forgec. SCENBRIDGE is `go build ./dirac/oracle/cmd/scenbridge`.
"""
import collections, concurrent.futures as cf, csv, json, os, pathlib, re, shutil, subprocess, sys, tempfile, unicodedata

BASIC = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Snow-Covered Wastes", "Wastes"}


def index(gorge):
    """{front-face name: script path}, and every face name too."""
    out = {}
    for p in pathlib.Path(gorge, ".cards/cardsfolder").rglob("*.txt"):
        for i, m in enumerate(re.findall(r"^Name:(.*)$", p.read_text(errors="replace"), re.M)):
            if i == 0:
                out[m.strip()] = p
            else:
                out.setdefault(m.strip(), p)
    return out


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9{}+/-]+", " ", re.sub(r"\([^)]*\)", "", s)).strip()


def words(s):
    return set(re.findall(r"[a-z0-9]+", norm(s))) - {"a", "the", "of", "to", "you", "it", "this", "cardname", "nickname"}


def abilities(oracle):
    """Printed lines, reminder text off; a line that only lists keywords becomes one entry a keyword."""
    out = []
    for line in oracle.split("\\n"):
        t = re.sub(r"\s*\([^)]*\)", "", line).strip()
        if not t or re.fullmatch(r"(Choose|Reveal)[^.•]*—", t):  # the heading of a modal ability: its modes are the entries
            continue
        parts = t.split(", ")
        out += [p for p in parts] if len(parts) > 1 and "." not in t and ":" not in t and all(len(p.split()) <= 4 for p in parts) else [t]
    return out


def entries(face, name):
    """[(line number, script line, description)] of a face's own abilities."""
    out = []
    for i, l in face:
        if not re.match(r"[KTSRA]:", l):
            continue
        if l[0] == "K":
            d = l[2:].split(":")[0]
        else:
            m = re.search(r"(?:Trigger|Spell|)Description\$ ([^|]*)", l)
            d = m[1] if m else ""
        out.append((i, l, re.sub("CARDNAME|NICKNAME", name, d)))
    return out


def list_lines(gorge, cards, out):
    idx, rows = index(gorge), []
    for card in filter(None, map(str.strip, open(cards, encoding="utf-8"))):
        if card in BASIC:
            continue
        faces, cur = [], []
        for i, l in enumerate(idx[card].read_text().splitlines()):
            if l == "ALTERNATE":
                faces.append(cur); cur = []
            else:
                cur.append((i, l))
        faces.append(cur)
        n = 0
        for f, face in enumerate(faces):
            get = lambda k: next((l[len(k):] for _, l in face if l.startswith(k)), "")
            name, ents, first = get("Name:"), None, n
            ents = entries(face, name)
            texts = abilities(get("Oracle:"))
            hit = collections.defaultdict(list)
            for i, l, d in ents:
                kw = l[0] == "K"
                def score(t):
                    if kw:
                        return 1.0 if (norm(t) + " ").startswith(norm(d) + " ") else 0.9 if norm(d) and f" {norm(d)} " in f" {norm(t)} " else 0
                    a, b = words(d), words(t)
                    return len(a & b) / max(1, min(len(a), len(b))) if len(a & b) >= 2 or (a and a <= b) else 0
                best = max(range(len(texts)), key=lambda j: score(texts[j]), default=None)
                if best is not None and score(texts[best]) >= 0.6:
                    hit[best].append(i)
            for j, t in enumerate(texts):
                n += 1
                rows.append([f"{card}/{n}", card, f, t, ",".join(map(str, hit[j]))])
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter="\t"); w.writerow(["id", "card", "face", "text", "script_lines"]); w.writerows(rows)
    print(len(rows), "abilities on", len({r[1] for r in rows}), "cards;", sum(not r[4] for r in rows), "need script_lines by hand")


def play(gorge, bridge, idx, files, work, drop=None):
    """{scenario id: outcome} with a corpus of just the cards the files name; drop = (card, line numbers, edits)."""
    c = pathlib.Path(work, "cards"); (c / "cardsfolder").mkdir(parents=True)
    os.symlink(pathlib.Path(gorge, ".cards/tokenscripts").resolve(), c / "tokenscripts")
    shutil.copy(pathlib.Path(gorge, ".cards/cards.lock"), c)
    text = "\n".join(json.dumps(json.load(open(f)), ensure_ascii=False) for f in files)
    names = {s for s in re.findall(r'"((?:[^"\\]|\\.)*)"', text)}
    names = {s.split(":", 1)[-1] if re.match(r"p\d:", s) else s for s in names} | BASIC
    todo = {idx[n] for n in names if n in idx}
    for p in todo:
        d = c / "cardsfolder" / p.parent.name; d.mkdir(exist_ok=True)
        ls = p.read_text().splitlines()
        if drop and p == idx[drop[0]]:
            ls = [l for i, l in enumerate(ls) if i not in drop[1]]
            t = "\n".join(ls)
            for old, new in drop[2]:
                if t.count(old) != 1:
                    raise RuntimeError(f"break: {old!r} stands {t.count(old)} times in the script")
                t = t.replace(old, new)
            ls = t.split("\n")
        (d / p.name).write_text("\n".join(ls) + "\n")
    s = pathlib.Path(work, "scen"); s.mkdir()
    for i, f in enumerate(files):
        shutil.copy(f, s / f"{i}.json")
    env = {**os.environ, "GOMAXPROCS": "1"}
    r = subprocess.run([str(pathlib.Path(gorge, "bin/forgec").resolve()), "compile", "-dir", str(c)], capture_output=True, text=True, env=env)
    if r.returncode or " 0 diagnostics" not in r.stdout + r.stderr:
        raise RuntimeError("the changed card does not compile: " + (r.stdout + r.stderr)[-500:])
    r = subprocess.run([bridge, "-oracle", str(s), "-cards", str(c), "-workers", "1", "-out", f"{work}/o.tsv"], cwd=gorge, capture_output=True, text=True, env=env)
    if not os.path.exists(f"{work}/o.tsv"):
        raise RuntimeError(r.stderr[-600:])
    return {x["case"].split("/", 1)[1]: (x["outcome"], x["detail"] or x["gorge"]) for x in csv.DictReader(open(f"{work}/o.tsv"), delimiter="\t", quoting=csv.QUOTE_NONE)}


def check(gorge, lines, bridge, out, dirs):
    rows = list(csv.DictReader(open(lines, encoding="utf-8"), delimiter="\t"))
    known, idx, lab, bad = {r["id"] for r in rows}, index(gorge), collections.defaultdict(list), []
    auto = collections.defaultdict(list)
    brk = {}
    for d in dirs:
        if not any(pathlib.Path(d).rglob("*.json")):
            sys.exit(f"no scenarios in {d}")
        for f in sorted(pathlib.Path(d).rglob("*.json")):
            j = json.load(open(f)); have = {s["name"] for s in j.get("scenarios", [])}
            if "covers" not in j:
                auto[j.get("card")] += [(f, sc) for sc in sorted(have)]
            for i, e in j.get("break", {}).items():
                bad += [f"{f}: no line {i}"] * (i not in known)
                brk[i] = e
            for sc, ids in j.get("covers", {}).items():
                bad += [f"{f}: no scenario {sc}"] * (sc not in have) + [f"{f}: no line {i}" for i in ids if i not in known]
                for i in ids:
                    lab[i].append((f, sc))
    def one(r):
        res = prove(r, lab.get(r["id"]))
        if res[0].startswith("proved") or r["card"] not in auto:
            return res
        res2 = prove(r, auto[r["card"]])
        return (res2[0] + ", unlabelled", res2[1]) if res2[0].startswith("proved") else res if lab.get(r["id"]) else res2
    def prove(r, ls):
        if not ls:
            return "no scenario", ""
        edits = brk.get(r["id"], [])
        if not r["script_lines"] and not edits:
            return "labelled, but needs a break entry", ""
        files = sorted({f for f, _ in ls}); cut = set() if edits else {int(x) for x in r["script_lines"].split(",")}
        try:
            with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
                was, now = play(gorge, bridge, idx, files, a), play(gorge, bridge, idx, files, b, (r["card"], cut, edits))
        except RuntimeError as e:
            return "check did not run", str(e).replace("\n", " ")[-200:]
        ids = [f"{files.index(f)}.json#{sc}" for f, sc in ls]
        no = ("not found", "")
        ok = [i for i in ids if was.get(i, no)[0] == "pass"]
        if not ok:
            return "scenario does not pass", ", ".join(f"{i}: {was.get(i, no)[0]}" for i in ids)
        # a card dirac refuses once changed proves nothing
        caught = [i for i in ok if now.get(i, no)[0] in ("shared-fail", "start-fail", "diverges", "harness")]
        checked = [i for i in caught if now[i][0] != "harness"]  # an expected result went wrong, not just a play missing
        return ("proved" if checked else "proved, play only" if caught else "not proved: still passes without the line"), ", ".join(f"{i.split('#')[1]}: {now.get(i, no)[0]} {now.get(i, no)[1][:160]}" for i in checked or caught or ok)
    with cf.ThreadPoolExecutor(int(os.environ.get("CORES", "4"))) as ex:
        res = list(ex.map(one, rows))
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter="\t"); w.writerow(["id", "text", "result", "without_the_line"])
        w.writerows([r["id"], r["text"], *x] for r, x in zip(rows, res))
    for b in bad:
        print("note: a label names nothing in the list:", b)
    open_, broken = [r["id"] for r, x in zip(rows, res) if not x[0].startswith("proved")], [r["id"] for r, x in zip(rows, res) if x[0] == "check did not run"]
    if open_:
        print("not noticed when removed, or not testable (see OUT.tsv):", "; ".join(open_))
    for k, v in collections.Counter(x[0] for x in res).most_common():
        print(v, k)
    return 2 if broken else 1 if open_ else 0


if __name__ == "__main__":
    a = sys.argv
    if len(a) == 5 and a[1] == "list":
        list_lines(*a[2:5])
    elif len(a) >= 7 and a[1] == "check":
        sys.exit(check(os.path.abspath(a[2]), a[3], os.path.abspath(a[4]), a[5], a[6:]))
    else:
        sys.exit(__doc__)
