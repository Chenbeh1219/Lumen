"""Makes the file behind the Dictionary page:  python build_dictionary.py

You only need this once. It downloads about 105 MB of free dictionary data and turns it into
data/dictionary.db. After that, the dictionary works without internet.

Where the data comes from:
  Chinese translations   ECDICT, MIT licence, https://github.com/skywind3000/ECDICT
  English explanations   Open English WordNet 2025, CC BY 4.0, https://en-word.net
  Example sentences      Tatoeba, CC BY 2.0 FR, https://tatoeba.org
  Grammar words          lumen/small_words.txt, written for Lumen
"""
import argparse
import bz2
import collections
import csv
import ctypes
import gzip
import heapq
import json
import math
import re
import sqlite3
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from lumen import config

TATOEBA = "https://downloads.tatoeba.org/exports/per_language/"
FILES = {
    "ecdict.csv": "https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv",
    "wordnet.xml.gz": "https://en-word.net/static/english-wordnet-2025.xml.gz",
    "eng.tsv.bz2": TATOEBA + "eng/eng_sentences.tsv.bz2",
    "cmn.tsv.bz2": TATOEBA + "cmn/cmn_sentences.tsv.bz2",
    "links.tsv.bz2": TATOEBA + "eng/eng-cmn_links.tsv.bz2",
}
TABLES = """
CREATE TABLE entries (
    key TEXT PRIMARY KEY,         -- the word in small letters
    word TEXT NOT NULL, sound TEXT NOT NULL,
    chinese TEXT NOT NULL,        -- one translation per line
    senses TEXT NOT NULL,         -- JSON list of English explanations
    forms TEXT NOT NULL,          -- ECDICT codes, like "p:ran/i:running"
    place INTEGER NOT NULL        -- common words have a low number and are suggested first
) WITHOUT ROWID;
CREATE TABLE forms (form TEXT PRIMARY KEY, key TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE sentences (id INTEGER PRIMARY KEY, english TEXT NOT NULL, chinese TEXT NOT NULL);
CREATE TABLE examples (key TEXT NOT NULL, number INTEGER NOT NULL, sentence INTEGER NOT NULL,
                       PRIMARY KEY (key, number)) WITHOUT ROWID;
"""
PARTS = {"n": "noun", "v": "verb", "a": "adjective", "s": "adjective", "r": "adverb"}
OLD_PARTS = {"n": "noun", "v": "verb", "vt": "verb", "vi": "verb", "a": "adjective", "adj": "adjective", "s": "adjective",
             "r": "adverb", "ad": "adverb", "adv": "adverb", "prep": "preposition", "conj": "conjunction", "pron": "pronoun",
             "interj": "exclamation"}
EXAMPLES = 5            # sentences for each word that has Chinese translations
ENGLISH_ONLY = 3        # sentences for a word when there are no translated ones
UNTRANSLATED_PHRASES = 400_000
COMMON = 50_000         # ECDICT ranks this many words by how often they are used
RUDE = re.compile(r"\b(?:fuck\w*|shit\w*|bitch\w*|cunt\w*|dick|cock|penis|vagina|porn\w*|sex\w*|rap(?:e|ed|ist)|whore\w*|slut\w*|"
                  r"nigg\w*|fag\w*|orgasm\w*|masturbat\w*|naked|suicide|asshole\w*|bastard\w*|boobs?|tits?)\b", re.I)
TOKEN = re.compile(r"[a-z]+(?:['-][a-z]+)*")


def download(folder):
    import httpx
    for name, url in FILES.items():
        file = folder / name
        if file.is_file():
            continue
        print(f"Downloading {name}...")
        unfinished = file.with_suffix(".part")
        with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response, open(unfinished, "wb") as out:
            response.raise_for_status()
            for block in response.iter_bytes(1 << 20):
                out.write(block)
        unfinished.replace(file)


def simplified(text):
    """Tatoeba mixes Traditional and Simplified Chinese. Windows can turn both into Simplified."""
    if sys.platform != "win32" or not text:
        return text
    units = len(text.encode("utf-16-le")) // 2          # rare characters count as two on Windows
    out = ctypes.create_unicode_buffer(units * 2 + 1)
    size = ctypes.windll.kernel32.LCMapStringEx("zh-CN", 0x02000000, text, units, out, len(out), None, None, 0)
    if not size:
        return text
    changed = out[:size].encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    # Windows turns every 著 into 着. That is right for 看著, but 著名 and 顯著 keep their 著.
    if len(changed) == len(text):
        for match in re.finditer(r"著(?=[名作者称稱])|(?<=[显顯原名巨土])著", text):
            changed = changed[:match.start()] + "著" + changed[match.end():]
    return changed


# ---- words ----

def read_small_words():
    found = collections.defaultdict(list)
    for line in (config.ROOT / "lumen" / "small_words.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            word, part, chinese, meaning, example = (piece.strip() for piece in line.split("|"))
            found[word].append({"part": part, "meaning": meaning, "examples": [example], "chinese": chinese})
    return found


def read_wordnet(file):
    """{word in small letters: [explanation, ...]}, the most used explanations first."""
    lemmas, meanings = [], {}
    with gzip.open(file) as data:
        for _, node in ET.iterparse(data):
            if node.tag == "LexicalEntry":
                lemma = node.find("Lemma")
                lemmas.append((lemma.get("writtenForm"), lemma.get("partOfSpeech"),
                               [sense.get("synset") for sense in node.iter("Sense")]))
                node.clear()
            elif node.tag == "Synset":
                examples = [(example.text or "").strip(" \"“”") for example in node.iter("Example")]
                meanings[node.get("id")] = (node.findtext("Definition", "").strip(), [e for e in examples if e])
                node.clear()
    found = collections.defaultdict(list)
    for written, part, synsets in lemmas:
        stem = re.compile(rf"\b{re.escape(written[:max(3, len(written) - 2)])}", re.I)
        for synset in synsets:
            meaning, examples = meanings.get(synset, ("", []))
            if not meaning:
                continue
            # A group of synonyms shares its examples, so keep only the ones that use this word
            sense = {"part": PARTS.get(part, ""), "meaning": meaning,
                     "examples": [e for e in examples if stem.search(e) and not RUDE.search(e)][:2]}
            if written != written.lower():
                sense["as"] = written
            found[written.lower()].append(sense)
    for senses in found.values():
        # The kind of word with the most meanings comes first: "run" is mainly a verb, "book" is mainly a noun
        sizes = collections.Counter(sense["part"] for sense in senses)
        senses.sort(key=lambda sense: -sizes[sense["part"]])
    return found


def old_senses(text):
    """ECDICT's own English explanations, for words that are not in WordNet."""
    senses = []
    for line in re.sub(r"\\n\s{2,}", " ", text).split("\\n"):
        match = re.match(r"([a-z]+)\.\s+(.+)", line.strip())
        if match and match[1] in OLD_PARTS:
            senses.append({"part": OLD_PARTS[match[1]], "meaning": match[2].strip(), "examples": []})
    return senses[:6]


def tidy_chinese(text):
    lines = []
    for line in text.replace("\\r", "").split("\\n"):
        line = re.sub(r"\s*[,;]\s*", "；", line.strip()).strip("；")
        line = re.sub(r"^a\. ?", "adj. ", re.sub(r"^ad\. ?", "adv. ", line))
        if line and line not in lines:
            lines.append(line)
    return "\n".join(lines)


def read_words(folder):
    small, wordnet = read_small_words(), read_wordnet(folder / "wordnet.xml.gz")
    entries, forms = {}, {}
    csv.field_size_limit(10 ** 8)
    with open(folder / "ecdict.csv", encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            word = row["word"].strip()
            key, chinese = word.lower(), tidy_chinese(row["translation"])
            if not chinese or key in entries:
                continue
            ranks = [int(row[name]) for name in ("frq", "bnc") if row[name] not in ("", "0")]
            senses = small.get(key, []) + (wordnet.pop(key, None) or ([] if key in small else old_senses(row["definition"])))
            place = min(ranks) if ranks else (COMMON + len(word) if senses else 2 * COMMON + len(word))
            sound = row["phonetic"].replace("'", "ˈ").replace(",", "ˌ").replace("ә", "ə").replace(":", "ː")
            entries[key] = [word if key not in small or key == "i" else key, sound, chinese, senses, row["exchange"], place]
    for key in small.keys() - entries.keys():
        entries[key] = [key, "", "", small[key] + wordnet.pop(key, []), "", COMMON]
    for key, senses in wordnet.items():                 # in WordNet, but without a Chinese translation
        entries[key] = [senses[0].get("as", key), "", "", senses, "", 2 * COMMON + len(key)]
    for key, entry in sorted(entries.items(), key=lambda item: item[1][5]):
        for code, form in (part.split(":", 1) for part in entry[4].split("/") if ":" in part):
            if code not in "01" and form.lower() != key:
                forms.setdefault(form.lower(), key)
    return entries, forms


# ---- example sentences ----

def read_sentences(file):
    with bz2.open(file, "rt", encoding="utf-8") as lines:
        for line in lines:
            number, _, text = line.rstrip("\n").split("\t", 2)
            yield int(number), text


def keys_in(tokens, bases, phrases):
    """The dictionary words and phrases that a sentence is an example of."""
    found = {}
    for i, token in enumerate(tokens):
        found[token] = 0
        for first in {token, bases.get(token, token)}:
            found.setdefault(first, 1)                   # 1 = the sentence uses another form of the word
            for size in phrases.get(first, ()):
                if i + size <= len(tokens):
                    found.setdefault(" ".join([first, *tokens[i + 1:i + size]]), 0)
    return found


def pick_examples(folder, entries, forms):
    useful = {key for key, entry in entries.items() if entry[3] or entry[5] <= COMMON}
    bases = {form: key for form, key in forms.items() if key in useful}
    phrases, all_phrases = collections.defaultdict(set), collections.defaultdict(set)      # first word: lengths
    for key in entries:
        if " " in key:
            first, size = key.split(" ", 1)[0], key.count(" ") + 1
            all_phrases[first].add(size)
            if key in useful:
                phrases[first].add(size)
    chinese = {number: text for number, text in read_sentences(folder / "cmn.tsv.bz2") if len(text) <= 45}
    links = collections.defaultdict(list)
    with bz2.open(folder / "links.tsv.bz2", "rt", encoding="utf-8") as lines:
        for line in lines:
            english, other = line.split("\t")
            if int(other) in chinese:
                links[int(english)].append(chinese[int(other)])

    best, texts = collections.defaultdict(list), {}
    spare, spare_starts = collections.defaultdict(list), collections.defaultdict(set)
    waiting, seen = set(useful), 0                       # words that still have room for an untranslated sentence
    for number, text in read_sentences(folder / "eng.tsv.bz2"):
        if not (15 <= len(text) <= 90) or text[-1] not in ".?!" or text.count(".") > 1:
            continue
        tokens = TOKEN.findall(text.lower().replace("’", "'"))
        if number in links:
            if not 4 <= len(tokens) <= 16 or RUDE.search(text):
                continue
            hard = max(math.log10(entries[token][5]) if token in entries else 5 for token in tokens)
            score = abs(len(tokens) - 8) * 0.5 + hard * 1.5 + (2 if re.search(r"\b(?:Tom|Mary)\b", text) else 0)
            for key, other_form in keys_in(tokens, bases, all_phrases).items():
                if key in entries:
                    item = (-(score + 2 * other_form), -number, text)
                    heap = best[key]
                    heapq.heappush(heap, item) if len(heap) < 25 else heapq.heappushpop(heap, item)
        elif 4 <= len(tokens) <= 12:
            # There are almost two million of these. Phrases are only looked for in the first part, to save time.
            seen += 1
            found = keys_in(tokens, bases, phrases) if seen <= UNTRANSLATED_PHRASES else tokens
            for key in waiting.intersection(found):
                if tokens[0] not in spare_starts[key] and re.search(rf"\b{re.escape(key)}\b", text, re.I) and not RUDE.search(text):
                    spare[key].append((number, text))
                    spare_starts[key].add(tokens[0])
                    if len(spare[key]) == ENGLISH_ONLY:
                        waiting.discard(key)

    examples = {}
    for key in best.keys() | spare.keys():
        chosen, used = [], []
        for _, number, text in sorted(best.get(key, ()), reverse=True):
            words = TOKEN.findall(text.lower())
            # Leave out sentences that start the same or use nearly the same words as one before
            if len(chosen) < EXAMPLES and not any(words[:2] == old[:2] or len({*words} & {*old}) > 0.6 * len({*words}) for old in used):
                used.append(words)
                chosen.append((-number, text))
        chosen += spare.get(key, [])[:max(0, ENGLISH_ONLY - len(chosen))]
        examples[key] = [number for number, _ in chosen]
        texts.update(chosen)
    sentences = []
    for number, text in texts.items():
        options = links.get(number, [])
        easy = [option for option in options if simplified(option) == option]
        sentences.append((number, text, simplified((easy or options or [""])[0])))
    return examples, sentences


# ---- the finished file ----

def build(folder, target):
    clock = time.perf_counter()

    def step(text):
        print(f"{time.perf_counter() - clock:5.0f} s  {text}", flush=True)

    step("Reading the words...")
    entries, forms = read_words(folder)
    step(f"{len(entries):,} words and phrases. Choosing example sentences...")
    examples, sentences = pick_examples(folder, entries, forms)
    step(f"{len(sentences):,} sentences. Saving...")
    target.parent.mkdir(parents=True, exist_ok=True)
    unfinished = target.with_suffix(".part")
    unfinished.unlink(missing_ok=True)
    db = sqlite3.connect(unfinished)
    try:
        db.execute("PRAGMA journal_mode = OFF")
        db.executescript(TABLES)
        db.executemany("INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, ?)",
                       ((key, word, sound, chinese, json.dumps(senses, ensure_ascii=False) if senses else "[]", codes, place)
                        for key, (word, sound, chinese, senses, codes, place) in sorted(entries.items())))
        db.executemany("INSERT INTO forms VALUES (?, ?)", sorted(item for item in forms.items() if item[0] not in entries))
        db.executemany("INSERT INTO sentences VALUES (?, ?, ?)", sorted(sentences))
        db.executemany("INSERT INTO examples VALUES (?, ?, ?)",
                       ((key, i, number) for key, numbers in sorted(examples.items()) for i, number in enumerate(numbers)))
        db.execute("CREATE INDEX suggestions ON entries(key, place)")
        db.execute("CREATE INDEX common ON entries(place)")
        db.commit()
    finally:
        db.close()
    try:
        unfinished.replace(target)
    except PermissionError:
        sys.exit("The old dictionary is in use. Close Lumen, then run this again.")
    step(f"Done: {target} ({target.stat().st_size / 1e6:.0f} MB)")


def main():
    options = argparse.ArgumentParser(description="Make the file behind Lumen's Dictionary page.")
    options.add_argument("--data", type=Path, help="a folder that already has the downloaded files")
    chosen = options.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if chosen.data:
        download(chosen.data)
        return build(chosen.data, config.DICTIONARY_FILE)
    with tempfile.TemporaryDirectory() as folder:
        download(Path(folder))
        build(Path(folder), config.DICTIONARY_FILE)


if __name__ == "__main__":
    main()
