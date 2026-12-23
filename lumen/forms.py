"""Forms of a word: plurals, past tenses and comparatives.

The free word list behind the dictionary has some wrong or missing forms: "sheeps", "homeworks", and no plural for "quiz".
corrected() puts the common words right. answer() uses the forms for questions such as "What is the past tense of teach?",
and mistakes() finds wrong forms such as "childs" and "teached" in a message. So the AI does not have to remember them.
You can add more words to the lists below.
"""
import re
import urllib.parse

# One and many are the same word: one sheep, two sheep
SAME = set("""aircraft bison cod crossroads deer fish goldfish headquarters hovercraft jellyfish means moose offspring reindeer salmon
    series sheep spacecraft species squid starfish swordfish trout""".split())
UNCOUNTABLE = set("""accommodation advice agriculture anger applause baggage beef blood bravery bread butter cash chaos chemistry clothing coal
    cotton courage crockery cutlery damage darkness dirt dust electricity employment equipment evidence feedback flour footwear freight fun
    furniture garbage garlic gold gravity greed guidance hair happiness hardware harm health homework honesty hospitality housework humidity
    humor humour hunger hydrogen ice information innocence intelligence jewellery jewelry knowledge laughter leisure lightning literature
    livestock luck luggage machinery merchandise milk money mud music nonsense nutrition oxygen patience permission petrol photography
    poetry pollution pork poverty privacy progress punctuation racism rain research rice rubbish sadness safety sand scenery seafood sewage
    shopping slang smoke snow software spaghetti stationery steel stuff sunlight sunshine teamwork thunder traffic training transport
    transportation trash underwear unemployment violence warmth water wealth weather wheat wildlife wisdom wool work""".split())
NUMBERS = {"dozen", "hundred", "thousand", "million", "billion"}

# The word and its right forms. "/" separates two forms that are both right, and "-" means that there is no such form
PLURALS = """aquarium aquariums, base bases, basis bases, bias biases, brother-in-law brothers-in-law, buffalo buffaloes/buffalo,
    businessperson businesspeople, campus campuses, cookie cookies, counselor counselors, daughter-in-law daughters-in-law, embargo embargoes,
    father-in-law fathers-in-law, focus focuses, formula formulas, godchild godchildren, grandchild grandchildren, index indexes/indices,
    lens lenses, medium media/mediums, mosquito mosquitoes/mosquitos, mother-in-law mothers-in-law, passer-by passers-by, person people, quiz quizzes,
    runner-up runners-up, sale sales, salesperson salespeople, schoolchild schoolchildren, sister-in-law sisters-in-law,
    son-in-law sons-in-law, spokesperson spokespeople, stadium stadiums, stair stairs, status statuses, stepchild stepchildren,
    theater theaters, tornado tornadoes/tornados, volcano volcanoes/volcanos, website websites"""
PAST = """be was/were been, bid bid bid, bite bit bitten, burn burned/burnt burned/burnt, dream dreamed/dreamt dreamed/dreamt, goat - -,
    gossip gossiped gossiped, hyphenate hyphenated hyphenated, kneel knelt/kneeled knelt/kneeled, knit knitted/knit knitted/knit, lay laid laid, lean leaned/leant leaned/leant,
    leap leapt/leaped leapt/leaped, learn learned/learnt learned/learnt, misspell misspelled/misspelt misspelled/misspelt,
    parallel paralleled paralleled, plummet plummeted plummeted, ski skied skied,
    smell smelled/smelt smelled/smelt, speed sped sped, spell spelled/spelt spelled/spelt, spill spilled/spilt spilled/spilt,
    spoil spoiled/spoilt spoiled/spoilt, stink stank stunk, will would -"""
COMPARED = """blue bluer bluest, dense denser densest, far farther/further farthest/furthest, gentle gentler gentlest, grey greyer greyest,
    ill worse worst, little less least, many more most, mean meaner meanest, much more most, odd odder oddest, rainy rainier rainiest,
    sharp sharper sharpest, subtle subtler subtlest, weird weirder weirdest, well better best"""
# Always with "more" and "the most"
MORE = set("""camp compact corrupt curious discreet divine downtown extreme fun obscure profound prudent real right roast robust unfair
    void wrong""".split())
NOT_COMPARED = set("daily double female final former latter main monthly only other single total weekly yearly".split())
MODALS = {"can": "could", "may": "might", "must": "had to", "shall": "should", "will": "would"}
PRESENT = {"am": "was", "is": "was", "are": "were", "does": "did"}
SMALL_WORDS = {"this": "these", "that": "those", "I": "we", "he": "they", "she": "they", "it": "they", "me": "us", "him": "them", "her": "them",
               "myself": "ourselves", "yourself": "yourselves", "himself": "themselves", "herself": "themselves", "itself": "themselves",
               "is": "are", "was": "were", "has": "have", "does": "do"}
NO_PLURAL = set("""the and but for not you your his our their they them who whom what which when where why how all any some each every many much
    more most its very too also than then there here are were have been yes""".split())

GOOD_TO_KNOW = {
    "be": "Use “was” with I, he, she and it, and “were” with you, we and they.",
    "fish": "“Fishes” is only for different kinds of fish.",
    "glasses": "But the glasses for your eyes are always plural: “Where are my glasses?”",
    "get": "In American English the past participle is often “gotten”.",
    "lay": "“Lay” means put something down: “She laid the book on the table.” It is also the past tense of “lie”: “He lay on the sofa.”",
    "lie": "This is “lie” = be in a flat position. The other “lie” = say something that is not true: lie, lied, lied.",
    "person": "“Persons” is only used in law and on signs.",
    "read": "You write all three in the same way, but the two past forms sound like “red”.",
}


def _table(text, *names):
    rows = (row.split() for row in text.split(","))
    return {word: {name: [] if form == "-" else form.split("/") for name, form in zip(names, forms)} for word, *forms in rows}


FIXED = {}
for _part in ({word: {"plural": [word]} for word in SAME}, dict.fromkeys(UNCOUNTABLE, {"plural": []}), _table(PLURALS, "plural"),
              _table(PAST, "past tense", "past participle"), dict.fromkeys(MORE, {"comparative": [], "superlative": []}),
              _table(COMPARED, "comparative", "superlative")):
    for _word, _forms in _part.items():
        FIXED[_word] = FIXED.get(_word, {}) | _forms


def corrected(word, forms):
    """The forms from the dictionary file, with the known mistakes put right."""
    fixed = FIXED.get(word, {})
    return [form for form in forms if form["name"] not in fixed] + \
           [{"name": name, "word": new} for name, words in fixed.items() for new in words]


# ---- questions about one form of one word ----

QUESTION = re.compile(
    r"(?P<asking>[^.?!\n]{0,60}?)\b(?P<kind>plural|singular|past tense|past simple|simple past|(?:second|2nd) form|v2|past participle|(?:third|3rd) form|v3|"
    r"past|ing(?= form)|gerund|present participle|comparative|superlative)(?: form)?\s+(?:of|for)\s+(?:the\s+)?(?:(?:word|verb|noun|adjective|adverb)\s+)?"
    r"[\"“'‘]?(?:(?:a|an|to)\s+)?[\"“'‘]?(?P<word>[a-z][a-z' -]{0,30}?)[\"”']?(?:\s+(?:please|in english|again))*\s*[.?!]*", re.I)
ASKING = set("""a about and ask can correct could do does english exactly for form give hello hey hi how i in irregular is know me need of ok okay
    please question right say so spell tell thanks the to us want what what's whats which write you""".split())
AFTER_A_VERB = set("about after along around at away back by down for forward in into off on out over through to up with".split())
NAMES = {"past participle": "past participle", "third form": "past participle", "3rd form": "past participle", "v3": "past participle",
         "ing": "-ing form", "gerund": "-ing form", "present participle": "-ing form"}


def answer(question, dictionary):
    """The answer to a question such as "What is the plural of sheep?", or None if it asks something else."""
    found = QUESTION.fullmatch(question.strip().replace("’", "'"))
    if not found or not ASKING.issuperset(re.findall(r"[a-z']+", found["asking"].lower())):
        return None
    word, kind = found["word"].lower(), found["kind"].lower()
    words = _Words(dictionary)
    if kind in ("plural", "singular"):
        text = _number(words, word, kind)
    elif kind in ("comparative", "superlative"):
        text = _compared(words, word, kind)
    else:
        text = _verb(words, word, NAMES.get(kind, "past tense"))
    if not text:
        return None
    if word in GOOD_TO_KNOW and NAMES.get(kind) != "-ing form":
        text += f"\n\n{GOOD_TO_KNOW[word]}"
    return {"text": text, "sources": [{"title": "See its forms on Wiktionary",
                                       "url": "https://en.wiktionary.org/wiki/" + urllib.parse.quote(word.replace(" ", "_"))}]}


class _Words:
    def __init__(self, dictionary):
        self._look_up = dictionary.look_up

    def forms(self, word, name):
        entry = self._look_up(word) or {"forms": []}
        return [form["word"] for form in corrected(word, entry["forms"]) if form["name"] == name]

    def is_a(self, word, *parts):
        entry = self._look_up(word)
        return bool(entry) and entry["word"] == word and any(sense["part"].startswith(parts) for sense in entry["senses"])

    def has_meaning(self, word):
        entry = self._look_up(word)
        return bool(entry) and bool(entry["senses"] or (entry["base"] or {}).get("senses"))

    def base(self, word, name):
        """"child" for ("children", "plural"), or None if the word is not such a form."""
        entry = self._look_up(word)
        if not entry:
            return None
        base = entry["base"]["word"] if entry["base"] else entry["word"]
        return base if base.lower() != word and word in self.forms(base.lower(), name) else None


def _either(forms):
    return " or ".join(f"“{form}”" for form in forms)


def _start(word):
    return f"“{word[0].upper()}{word[1:]}”"


def _number(words, word, kind):
    small = "I" if word == "i" else word
    if small in SMALL_WORDS and kind == "plural":
        return f"The plural of “{small}” is “{SMALL_WORDS[small]}”."
    if word in UNCOUNTABLE:
        wrong = re.sub(r"(?<=[^aeiou])y$", "ie", word) + ("es" if re.search(r"(?:s|x|z|ch|sh)$", word) else "s")
        return f"{_start(word)} is uncountable, so it normally has no plural. Say “{word}”, not “{wrong}”."
    if word in SAME:
        other = "singular" if kind == "plural" else "plural"
        return f"The {kind} of “{word}” is also “{word}”. It is the same as the {other}: one {word}, two {word}."
    if word in NUMBERS and kind == "plural":
        return f"The plural of “{word}” is “{word}s”: “{word}s of people”. But after a number there is no -s: “two {word} people”."
    single = "person" if word == "people" else words.base(word, "plural")
    if single:
        start = f"The singular of “{word}” is “{single}”" if kind == "singular" else f"{_start(word)} is already plural. The singular is “{single}”"
        return f"{start}: one {single}, two {word}."
    plurals = words.forms(word, "plural")
    if kind == "singular" or not plurals or plurals == [word] or word in NO_PLURAL or len(word) < 2 or not words.is_a(word, "noun"):
        return None                                       # "trousers" has no singular. A note explains it
    return f"The plural of “{word}” is {_either(plurals)}: one {word}, two {plurals[0]}."


def _verb(words, word, kind):
    if word in MODALS and kind != "-ing form":
        return f"The past of “{word}” is “{MODALS[word]}”. It has no past participle."
    if word in PRESENT and kind == "past tense":
        return f"The past tense of “{word}” is “{PRESENT[word]}”."
    verb, _, rest = word.partition(" ")                   # "give up" changes like "give"
    if rest and rest.split()[0] not in AFTER_A_VERB:
        return None
    rest = rest and f" {rest}"
    past, participle = words.forms(verb, "past tense"), words.forms(verb, "past participle")
    if not past or not participle:                        # "goes" and "teaching" lead to "go" and "teach"
        verb = words.base(verb, "he/she/it form") or words.base(verb, "-ing form") or verb
        past, participle = words.forms(verb, "past tense"), words.forms(verb, "past participle")
    if not past or not participle:
        name = next((name for name in ("past tense", "past participle") if words.base(verb, name)), "")
        base = words.base(verb, name)
        if not base or kind == "-ing form":
            return None
        three = _three(base, words.forms(base, "past tense"), words.forms(base, "past participle"), rest)
        return f"{_start(word)} is already the {name} of “{base}{rest}”.\n\nAll three forms: {three}."
    wanted = {"past tense": past, "past participle": participle, "-ing form": words.forms(verb, "-ing form")}[kind]
    if not wanted or verb not in FIXED and not words.is_a(verb, "verb"):
        return None
    start = f"The {kind} of “{verb}{rest}” is {_either(form + rest for form in wanted)}."
    if kind == "-ing form":
        return start
    if len(past) > 1 and verb != "be":
        about = "Both are right. The forms with -t are more British." if past[-1].endswith("t") and past[-1] != verb else "Both are right."
    else:
        regular = past == participle and past[0].endswith("ed") and len(past[0]) > len(verb)
        about = f"It is {'a regular' if regular else 'an irregular'} verb."
    return f"{start}\n\nAll three forms: {_three(verb, past, participle, rest)}. {about}"


def _three(verb, past, participle, rest):
    return ", ".join(" or ".join(form + rest for form in forms) for forms in ([verb], past, participle))


def _compared(words, word, kind):
    base = words.base(word, "comparative") or words.base(word, "superlative")
    asked, word = word, base or word
    more, most = words.forms(word, "comparative"), words.forms(word, "superlative")
    more, most = more or [form[:-2] + "r" for form in most], most or [form[:-1] + "st" for form in more]      # "likeliest" and "likelier"
    long = len(re.findall(r"[aeiouy]+", re.sub(r"e$", "", word))) > 1
    if word in MORE or not more:
        if word not in MORE and (not long or word in NOT_COMPARED or not words.is_a(word, "adj", "adv")):
            return None
        more, most = [f"more {word}"], [f"most {word}"]
    elif long and word not in FIXED and not re.search(r"(?:y|le|ow|er|et)$", word):                          # "politer" and "more polite"
        more, most = [f"more {word}", *more], [f"most {word}", *most]
    three = f"{word}, {more[0]}, the {most[0]}"
    if base:
        return f"{_start(asked)} is already the {'comparative' if asked in more else 'superlative'} of “{base}”: {three}."
    return f"The {kind} of “{word}” is {_either(more if kind == 'comparative' else [f'the {form}' for form in most])}: {three}."


# ---- wrong forms in a message ----

IRREGULAR = re.compile(r"(?:men|children|teeth|feet|mice|geese|oxen|ves)$")      # "cacti" is not here, because "cactuses" is right too
RIGHT_TOO = set("""accommodations broadcasted caped coals dwarfs fishes forecasted goldfishes golds hairs hoofs intelligences jellyfishes literatures
    persons reindeers scarfs squids starfishes stringed strived swordfishes teared weaved wharfs""".split())
NEVER_RIGHT = {"leaved", "sended", "writed"}              # the dictionary knows them only as forms of very rare words
# "My foots hurt" is a mistake, but "The company foots the bill" is not
BEFORE_A_NOUN = set("""the my your his her its our their these those two three four five six seven eight nine ten many some any no all few several
    both of with""".split())


def mistakes(text, dictionary):
    """{wrong word: a fact that helps to correct it}, for words such as "childs", "informations" and "teached"."""
    words = _Words(dictionary)
    found = {}
    parts = re.findall(r"[^\W_]+(?:['’][^\W_]*)*|[^\w\s]", text)
    for before, written in dict.fromkeys(zip([".", *parts], parts)):
        word = written.lower()
        a_name = written[0].isupper() and not written.isupper() and before[0].isalnum()          # "Mr Childs"
        if len(word) < 4 or word in RIGHT_TOO or a_name or not re.fullmatch(r"[a-z]+", word):
            continue
        fact = _wrong_plural(words, word, before.lower()) if word.endswith("s") else _wrong_past(words, word) if word.endswith("ed") else None
        if fact:
            found[word] = fact
    return found


def _wrong_plural(words, word, before):
    if IRREGULAR.search(word[:-1]) and words.base(word[:-1], "plural"):      # "feets"
        return f"“{word}” is wrong. “{word[:-1]}” is already plural."
    for base in (word[:-1], word[:-2] if word.endswith("es") else "", f"{word[:-3]}y" if word.endswith("ies") else ""):
        a_verb_too = word in words.forms(base, "he/she/it form")
        if base in UNCOUNTABLE:
            return None if a_verb_too else f"“{word}” is wrong. “{base}” is uncountable, so it has no plural."
        plurals = words.forms(base, "plural")
        if word in plurals:
            return None
        bad_spelling = re.search(r"(?:[^aeiou]y|s|x|z|ch|sh)s$", word) and not words.has_meaning(word)            # "babys", but not "discuss"
        if plurals and (base in SAME or IRREGULAR.search(plurals[0]) or base in ("hero", "potato", "tomato") or bad_spelling):
            return None if a_verb_too and before not in BEFORE_A_NOUN else f"“{word}” is wrong. The plural of “{base}” is “{plurals[0]}”."
    return None


def _wrong_past(words, word):
    if word not in NEVER_RIGHT and words.has_meaning(word):
        return None
    for base in (word[:-2], word[:-1], word[:-3] if word[-3] == word[-4] else "", f"{word[:-3]}y" if word.endswith("ied") else ""):
        past, participle = words.forms(base, "past tense"), words.forms(base, "past participle")
        american = re.search(r"[aeiouy][^aeiouy]+[aeiouy]+[lp]$|[iu][ae]l$", base) and past == [f"{base}{base[-1]}ed"]      # "canceled" and "cancelled"
        if past and participle and word not in past + participle and not american and words.is_a(base, "verb"):
            return f"“{word}” is wrong. The past tense of “{base}” is “{past[0]}”, and the past participle is “{participle[0]}”."
    return None
