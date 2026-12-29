#!/usr/bin/env python3
"""Look up and verify quotations. Standard library only. Never generates a quote.

  quotes.py author "Benjamin Franklin" [--find WORD]     verified quotes by a person
  quotes.py topic  "Persuasion" [--find WORD]            verified quotes on a theme
  quotes.py books  "Adam Smith" [--title WORD]           Project Gutenberg books by an author
  quotes.py verify "exact words" --book 1232             check words against a Gutenberg text

author and topic take candidates from Wikiquote, then return ONLY those whose exact words are found
in one of that author's books on Project Gutenberg. Everything else is counted and dropped.

Every search is live; no quotes are stored. Output is JSON. Failures are reported, never filled in.
"""
import argparse, concurrent.futures, csv, datetime, functools, gzip, html, io, json, os, re, sys, tempfile, time
import urllib.error, urllib.parse, urllib.request

UA = "QuoteLookupSkill/1.0 (generic client)"
YEAR = datetime.date.today().year
NO_INTERNET = "No quote generated because there was no internet connection (connection error)."
WQ = "https://en.wikiquote.org/w/"


class LookupFailed(Exception):
    pass


class NoConnection(LookupFailed):
    pass


@functools.lru_cache(maxsize=64)
def fetch(url, timeout=25, raw=False, retry=1):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
            return data if raw else data.decode("utf-8-sig", "replace")
    except urllib.error.HTTPError as e:  # the site answered, so the internet is working
        if e.code == 429:
            wait = e.headers.get("Retry-After") or ""
            wait = int(wait) if wait.isdigit() else 10
            if retry and wait <= 45:
                time.sleep(wait + 1)
                return fetch(url, timeout, raw, retry - 1)
            raise LookupFailed(f"{urllib.parse.urlsplit(url).netloc} is limiting requests. Wait a few minutes and try again.")
        raise LookupFailed(f"{urllib.parse.urlsplit(url).netloc}: {e}")
    except (urllib.error.URLError, OSError) as e:
        raise NoConnection(f"{urllib.parse.urlsplit(url).netloc}: {e}")


def sparql(query):
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"format": "json", "query": query})
    rows = json.loads(fetch(url, 40))["results"]["bindings"]
    return [{k: v["value"] for k, v in r.items()} for r in rows]


def lit(s):
    return json.dumps(s, ensure_ascii=False)


def year_of(value):
    m = re.match(r"([+-]?\d+)-\d\d-\d\d", value or "")
    return int(m.group(1)) if m else None


# ---------- Wikiquote ----------

def clean(s):
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<ref[^>]*/>|<ref.*?</ref>", "", s, flags=re.S)
    s = re.sub(r"<br\s*/?>", " / ", s, flags=re.I)
    s = re.sub(r"\[\[(?:File|Image):.*?\]\]", "", s)
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", s)
    s = re.sub(r"\[?https?://[^\s\]]+\]?", "", s)
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"<[^>]+>|'{2,}", "", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def wikiquote_page(title):
    q = {"action": "parse", "page": title, "prop": "wikitext|revid", "format": "json",
         "formatversion": 2, "redirects": 1}
    data = json.loads(fetch(WQ + "api.php?" + urllib.parse.urlencode(q)))
    if "error" in data:
        q = {"action": "query", "list": "search", "srsearch": title, "format": "json",
             "formatversion": 2, "srlimit": 5}
        hits = json.loads(fetch(WQ + "api.php?" + urllib.parse.urlencode(q)))["query"]["search"]
        raise LookupFailed(f"No Wikiquote page '{title}'. Similar pages: {[h['title'] for h in hits]}")
    return data["parse"]


def life_dates(titles):
    """Birth/death years from Wikidata for Wikiquote page titles."""
    out = {}
    titles = sorted(set(titles))
    for i in range(0, len(titles), 60):
        urls = {"https://en.wikiquote.org/wiki/" + urllib.parse.quote(t.replace(" ", "_"), safe="(),'!:*"): t
                for t in titles[i:i + 60]}
        vals = " ".join(f"<{u}>" for u in urls)
        for r in sparql(f"SELECT ?s ?p ?b ?d WHERE {{ VALUES ?s {{ {vals} }} ?s schema:about ?p. "
                        "?p wdt:P31 wd:Q5. OPTIONAL{?p wdt:P569 ?b} OPTIONAL{?p wdt:P570 ?d} }"):
            t = urls.get(r["s"])
            if t and t not in out:
                out[t] = {"born": year_of(r.get("b")), "died": year_of(r.get("d")), "wikidata": r["p"]}
    return out


def parse_wikiquote(page, topic):
    base = f"{WQ}index.php?" + urllib.parse.urlencode({"title": page["title"], "oldid": page["revid"]})
    heads, items, cur = {}, [], None
    for line in page["wikitext"].split("\n"):
        h = re.match(r"^(=+)\s*(.*?)\s*=+\s*$", line)
        if h:
            lvl = len(h.group(1))
            heads = {k: v for k, v in heads.items() if k < lvl}
            heads[lvl] = clean(h.group(2))
            cur = None
            continue
        path = " > ".join(heads[k] for k in sorted(heads))
        skip = r"see also|external links|references" + ("" if topic else r"|quot\w+ about|^about ")
        if re.search(skip, path, re.I) or not heads:
            continue
        m = re.match(r"^\*(?!\*)\s*(.+)", line)
        if m:
            cur = {"quote": clean(m.group(1)), "section": path, "raw": []}
            if len(cur["quote"]) > 15 and not re.match(r"variant", cur["quote"], re.I):
                items.append(cur)
            continue
        m = re.match(r"^\*[*:]+\s*(.+)", line)
        if m and cur:
            cur["raw"].append(m.group(1))
    recs = []
    for it in items:
        raw = it["raw"][0] if it["raw"] else ""
        cite, sec = clean(raw), it["section"]
        link = re.search(r"https?://[^\s\]|]+", raw)
        last = sec.split(" > ")[-1]
        author, page_title = page["title"], page["title"]
        if topic:
            a = re.match(r"^\W*\[\[(?:w:)?([^\]|]+)(?:\|([^\]]*))?\]\]", raw)
            page_title = a.group(1).strip() if a else None
            author = clean(a.group(2) or a.group(1)) if a else None
        # On a person's page a heading often names the work, and the line below only gives a page number.
        if not topic and not re.search(r"quotes|\d0s|unclear|undated|unsourced|attributed|disputed", last, re.I):
            cite = f"{cite} [section: {last}]" if cite else f"{last} [section heading]"
        if re.search(r"misattribut", sec, re.I):
            status = "MISATTRIBUTED - do not use under this name"
        elif re.search(r"disputed|attributed|unsourced", sec, re.I):
            status = "UNVERIFIED - attribution is disputed or unsourced on Wikiquote"
        elif not cite or author is None:
            status = "UNVERIFIED - no usable citation on Wikiquote"
        else:
            status = "CITED - Wikiquote gives a source; not yet checked against the original"
        years = [int(y) for y in re.findall(r"\b(1[0-9]{3}|20[0-4]\d)\b", cite) if int(y) <= YEAR]
        recs.append({"quote": it["quote"], "author": author, "_page": page_title,
                     "original_source": cite or None, "publication_date": min(years) if years else None,
                     "cited_link": link.group(0) if link else None, "source_url": base,
                     "verification_status": status, "wikiquote_section": sec})
    return recs


MAX_BOOKS = 10  # most books opened per search, to stay light on Project Gutenberg


def own_books(rows, name, died):
    """English books in the catalogue written by this person (not edited, translated or introduced)."""
    want = set(re.findall(r"\w+", name.lower()))
    out = []
    for row in rows:
        if row["Type"] != "Text" or "en" not in row["Language"].split("; "):
            continue
        for n in row["Authors"].split("; "):
            have, d = set(re.findall(r"\w+", n.lower())), re.search(r"-(\d{3,4})\??$", n)
            # "George Bernard Shaw" is listed as "Shaw, Bernard": allow one missing name if surname and death year agree.
            near = (died and d and int(d.group(1)) == died and len(want) > 2 and len(want - have) == 1
                    and n.split(",")[0].lower() == name.lower().split()[-1])
            if "[" in n or not want or not (want <= have or near):
                continue
            if died and died > 0 and d and abs(int(d.group(1)) - died) > 1:
                continue  # someone else with the same name
            out.append((int(row["Text#"]), row["Title"]))
            break
    return out


STOP = set("the a an of and in to on for by from with his her at as or is it chapter part book section heading "
           "vol volume page letter works complete".split())


def words_of(t):
    return set(re.findall(r"[a-z]{3,}", t.lower())) - STOP


def cmd_wikiquote(a):
    page = wikiquote_page(a.name)
    recs = parse_wikiquote(page, a.cmd == "topic")
    if a.find:
        recs = [r for r in recs if re.search(re.escape(a.find), r["quote"], re.I)]
    total = len(recs)
    recs = [r for r in recs if r["verification_status"].startswith("CITED") and r["_page"] and len(r["quote"]) >= 20
            # skip a line that only introduces a list: it ends in a colon, or "1. ..." stands where the source should be
            and not r["quote"].rstrip(" /").endswith(":") and not re.match(r"1\. ", r["original_source"])]
    try:
        dates = life_dates([r["_page"] for r in recs])
    except LookupFailed:
        dates = {}
    rows = list(csv.DictReader(io.StringIO(catalogue())))
    books, score = {}, {}
    for r in recs:
        pg = r["_page"]
        if pg not in books:
            name = re.sub(r"\s*\(.*?\)|,.*", "", pg)
            books[pg] = own_books(rows, name, dates.get(pg, {}).get("died"))
        cite = words_of(r["original_source"]) - words_of(pg)
        for n, title in books[pg]:
            t = words_of(title) - words_of(pg)
            if t & cite:  # the citation names this book, at least in part
                score[n] = score.get(n, 0) + len(t & cite) / len(t)
    for pg, bs in books.items():  # with no title match, still try a few of the author's books
        if bs and not any(n in score for n, _ in bs):
            for k, (n, _) in enumerate(sorted(bs)[:3]):
                score[n] = 0.03 - k / 100
    chosen = sorted(score, key=lambda n: (-score[n], n))[:MAX_BOOKS]
    failed = []

    def load(n):
        try:
            book_text(n)
        except LookupFailed:
            failed.append(n)
    with concurrent.futures.ThreadPoolExecutor(4) as ex:
        list(ex.map(load, chosen))
    if chosen and len(failed) == len(chosen):
        raise NoConnection("www.gutenberg.org: could not open any book")
    good, seen = [], set()
    for r in recs:
        if len(good) >= a.limit:
            break
        mine = {n for n, _ in books[r["_page"]]}
        needle = r["quote"].replace(" / ", " ").strip(" .,;:!?\"'\u201c\u201d\u2018\u2019")
        for n in chosen:
            if n not in mine or n in failed:
                continue
            try:
                v = verify(needle, n)
            except LookupFailed:
                continue
            if v["quote"] and v["quote"] not in seen:
                seen.add(v["quote"])
                v["wikiquote_citation"] = r["original_source"]
                v["wikiquote_url"] = r["source_url"]
                if not v["publication_date"] and r["publication_date"]:
                    v["publication_date"] = r["publication_date"]
                    v["publication_date_source"] = "earliest year in Wikiquote's citation; may be a later edition"
                d = dates.get(r["_page"], {})
                v["author_born"], v["author_died"] = d.get("born"), d.get("died")
                good.append(v)
                break
    out = {"verified": len(good), "candidates_on_wikiquote": total, "books_checked": sorted(set(chosen) - set(failed)),
           "note": "Only verified quotes are listed. Candidates not matched to a book opened in this search were dropped; "
                   "that does not prove they are false.", "quotes": good}
    if not good:
        out["message"] = "No verified quote found."
        out["instruction"] = "Show the message to the user. Do not offer unverified quotes or one from memory."
    return out


# ---------- Gutendex / Project Gutenberg ----------

def cmd_books(a):
    note = None
    try:
        q = urllib.parse.urlencode({"search": f"{a.name} {a.title or ''}".strip()})
        res = json.loads(fetch(f"https://gutendex.com/books/?{q}", 10))["results"]
        books = [{"id": b["id"], "title": b["title"], "authors": [p["name"] for p in b["authors"]],
                  "translators": [p["name"] for p in b.get("translators", [])],
                  "languages": b["languages"],
                  "copyright": {False: "public domain in the US", True: "in copyright"}.get(b["copyright"], "unknown"),
                  "url": f"https://www.gutenberg.org/ebooks/{b['id']}"} for b in res]
        via = "Gutendex"
    except (LookupFailed, ValueError, KeyError) as e:
        note = f"Gutendex unavailable ({e}); used Project Gutenberg's own catalogue file instead."
        want = re.findall(r"\w+", a.name.lower())
        books = []
        for row in csv.DictReader(io.StringIO(catalogue())):
            names = [n for n in row["Authors"].split("; ") if all(w in re.findall(r"\w+", n.lower()) for w in want)]
            if row["Type"] == "Text" and names and (a.title or "").lower() in row["Title"].lower():
                books.append({"id": int(row["Text#"]), "title": squash(row["Title"]), "authors": row["Authors"],
                              "languages": row["Language"],
                              "copyright": "check with 'verify', which reads the book's own record",
                              "url": f"https://www.gutenberg.org/ebooks/{row['Text#']}"})
        via = "Project Gutenberg catalogue"
    return {"via": via, "note": note, "matches": len(books), "books": books[:a.limit]}


def cached(name, days, load):
    d = os.path.join(tempfile.gettempdir(), "quote-skill-cache")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < days * 86400:
        with open(p, encoding="utf-8") as f:
            return f.read()
    t = load()
    with open(p + f".{os.getpid()}", "w", encoding="utf-8") as f:
        f.write(t)
    os.replace(p + f".{os.getpid()}", p)
    return t


def catalogue():
    return cached("pg_catalog.csv", 7, lambda: gzip.decompress(
        fetch("https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv.gz", 60, raw=True)).decode("utf-8"))


def book_text(n):
    """Text of one book, cached so a book is downloaded once (Gutenberg asks clients not to bulk-download)."""
    return cached(f"pg{n}.txt", 30, lambda: fetch(f"https://www.gutenberg.org/cache/epub/{n}/pg{n}.txt", 60))


def fold(s):
    """Reduce text to its words, in order, ignoring case, punctuation and line breaks.
    Returns the folded text and a map back to positions in the original."""
    out, idx = [" "], [0]
    s = re.sub(r"\[\d+\]", lambda m: "_" * len(m.group(0)), s).replace("\u2019", "'")  # footnote markers
    for i, c in enumerate(s):
        if c == "_":  # Gutenberg's italics marker
            continue
        inside = c == "'" and 0 < i < len(s) - 1 and s[i - 1].isalnum() and s[i + 1].isalnum()
        if not (c.isalnum() or inside):
            c = " "
        if c == " " and out[-1] == " ":
            continue
        for ch in c.lower():
            out.append(ch)
            idx.append(i)
    if out[-1] != " ":
        out.append(" ")
        idx.append(len(s))
    return "".join(out), idx


def squash(s):
    return re.sub(r"\s+", " ", s).strip()


@functools.lru_cache(maxsize=None)
def prepared(n):
    text = book_text(n)
    m = re.search(r"\*\*\* ?START OF.*?\*\*\*(.*)\*\*\* ?END OF", text, re.S)
    if not m:
        raise LookupFailed(f"Book {n} has no readable plain text")
    return text[:m.start()], m.group(1), *fold(m.group(1))


def verify(words, n):
    head, body, folded, idx = prepared(n)

    def field(k):
        f = re.search(rf"^{k}: *(.+(?:\n {{6,}}\S.*)*)", head, re.M)
        return "; ".join(squash(x) for x in f.group(1).split("\n")) if f else None

    needle = fold(words)[0]  # begins and ends with a space, so only whole words match
    at = folded.find(needle) if len(needle.split()) >= 3 else -1
    rec = {"quote": None, "author": field("Author"), "original_source": field("Title"),
           "translator": field("Translator"), "source_url": f"https://www.gutenberg.org/ebooks/{n}",
           "text_url": f"https://www.gutenberg.org/cache/epub/{n}/pg{n}.txt",
           "retrieved": datetime.date.today().isoformat()}
    if at < 0:
        rec.update(verification_status="NOT FOUND in this text - do not present as verified", searched_for=words)
        return rec
    s, e = idx[at + 1], idx[at + len(needle) - 2] + 1
    if body[e:e + 1] in (".", "!", "?"):
        e += 1
    rec["quote"] = squash(re.sub(r"\[\d+\]|_", "", body[s:e]))
    rec["verification_status"] = "VERIFIED - exact words found in the Project Gutenberg text (punctuation is the book's)"
    rec["context"] = squash(body[max(0, s - 300):e + 200])
    rec["check"] = ("Read the context: confirm the words are the author's own, not an editor's, "
                    "a character's, or a quotation from someone else.")
    try:
        r = re.search(r"<dcterms:rights>([^<]*)", fetch(f"https://www.gutenberg.org/cache/epub/{n}/pg{n}.rdf"))
        rec["copyright_status"] = (r.group(1) + " (Project Gutenberg record; check local law elsewhere)") if r else "unknown"
    except LookupFailed:
        rec["copyright_status"] = "unknown - record unavailable"
    rec["publication_date"], rec["publication_date_source"] = None, "not found - leave blank, do not guess"
    try:
        rows = sparql(f"SELECT ?w ?d WHERE {{ ?w wdt:P2034 {lit(str(n))}; wdt:P577 ?d }}")
        # Dates from 1971 on are Gutenberg's own e-book releases, not the work's publication.
        ds = sorted((year_of(r["d"]), r["w"]) for r in rows if (year_of(r["d"]) or 9999) < 1971)
        if ds:
            rec["publication_date"], rec["publication_date_source"] = ds[0]
    except LookupFailed:
        rec["publication_date_source"] = "lookup failed"
    if not rec["publication_date"] and field("Original publication"):
        rec["publication_date"] = field("Original publication")
        rec["publication_date_source"] = "edition named in the Gutenberg header"
    return rec


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for c in ("author", "topic"):
        s = sub.add_parser(c); s.add_argument("name"); s.add_argument("--find")
    k = sub.add_parser("books"); k.add_argument("name"); k.add_argument("--title")
    v = sub.add_parser("verify"); v.add_argument("words"); v.add_argument("--book", type=int, required=True)
    for s in sub.choices.values():
        s.add_argument("--limit", type=int, default=10)
    a = p.parse_args()
    try:
        out = {"author": cmd_wikiquote, "topic": cmd_wikiquote, "books": cmd_books,
               "verify": lambda a: verify(a.words, a.book)}[a.cmd](a)
    except NoConnection as e:
        print(json.dumps({"message": NO_INTERNET, "error": str(e),
                          "instruction": "Show the message to the user. Do not supply a quote from memory."}))
        return 1
    except (LookupFailed, ValueError) as e:
        print(json.dumps({"error": str(e), "instruction": "Tell the user the lookup failed. Do not supply a quote from memory."}))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
