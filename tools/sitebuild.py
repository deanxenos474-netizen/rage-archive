"""Rebuild songs.json and broadcasts.json from data/playlists.json.gz.

Standard library only, so it runs on GitHub Actions without installing anything.
Song ids are a hash of the normalised artist + title, so covers, videos and merges stay attached across rebuilds.
"""
import collections, datetime, gzip, hashlib, json, os, re, unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "playlists.json.gz")
CHART_NUMBERS = os.path.join(ROOT, "data", "chart_numbers.json")

FEAT = re.compile(r"\s+(?:ft\.?|feat\.?|featuring|with)\s+", re.I)
CONN = re.compile(r"\b(ft\.?|feat\.?|featuring|and|vs\.?|x|with|presents|pres\.?)\b")
LINKS = re.compile(r"(?<!\S)(_and_|&&|from|of|on|versus|present|aka|a\.k\.a\.|f/|t\.|featuring\.?|feat|featuing|feauturing)(?!\S)")
# non-song content: interviews, segments, promos etc. (not songs that merely contain these words)
MISC = re.compile(r"(?i)\binterview|\bdocumentary\b|\bmontage\b|\bsegment\b|\bpromo\b|\bnews footage\b|"
                  r"\bident\b|\bpress conference\b|\bpremiere of\b")
SHOW = re.compile(r"(?i)^(countdown|gtk|flashez|the meldrum tapes|molly meldrum)"
                  r"(\s*$|\s*[-,(]|\s+(revolution|promo|special|prog|countdown|on countdown|part)\b)")
SHOW_T = re.compile(r"(?i)^(on )?countdown( revolution)?\s*[,(]|\bcountdown episode\b|\bthe making of\b")


def fold(s):
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


def norm(s):
    s = fold(s).lower()
    s = FEAT.sub(" feat ", " " + s + " ")
    s = s.replace("&", " and ").replace("+", " and ")
    s = re.sub(r"[‘’'`\"“”]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"^\s*the\s+", "", s)
    return re.sub(r"\s+", " ", s).strip()


# "(clean version)", "(censored)", "(rage clean version)", "(extra censored version)", "(uncensored)", "(PG version)", and one cut
# off as "(Clean V", and "(no credits version)" (its credits left off): always the same song as the plain title, and the label is never shown (owner, 21 Dec 2026)
CLEAN = re.compile(r"(?i)\s*[\(\[]\s*(?:(?:rage|extra)\s+)?(?:clean|censored|censorship|uncensored|explicit|dirty version|pg version|no credits)"
                   r"(?:\s+no credits)?(?:\s+(?:version|edit|v))?(?:\s*-\s*director'?s cut)?\s*(?:[\)\]]|$)")


# the one exception (owner, 30 Dec 2026): Metallica's clean version (live footage from the late '80s, 2022 on) stays a song of
# its own, as nothing proves it's the video rage played as plain "Master Of Puppets" in 2004-2009
KEEP_CLEAN = re.compile(r"(?i)^master of puppets \(rage clean version\)$")


def unclean(t):
    if KEEP_CLEAN.match(t.strip()):
        return t.strip()
    t = re.sub(r"(?i)([\(\[]\s*short),\s*clean(?=\s+version)", r"\1", t)   # "[short, clean version]" is still the short one
    return CLEAN.sub("", t).strip() or t


def norm_title(s):
    s = unclean(s)
    s = re.sub(r"\s*\[[^\]]*\]\s*$", "", s)
    s = re.sub(r"(?i)\s*[\(\[]\s*(censored|clean|explicit|edited|radio edit)( version| edit)?\s*[\)\]]", "", s)
    return norm(s)


# the ABC's listings write "_and_" (or "_&_") in some titles, for either "and" or "&" ("T_and_A" is T&A,
# "Rice _and_ Beans" is listed elsewhere as "Rice and Beans"): a spelling without it is preferred, else it's undone
MARK = re.compile(r"_(and|&)_")


def unmark(t, amp=False):   # amp: always "&" (record labels: A&M, 4th & Broadway, Mom & Pop)
    t = re.sub(r"(?<=\S)_(?:and|&)_(?=\S)", "&", t)   # no spaces around it: T_and_A -> T&A, I_and_I -> I&I
    t = re.sub(r"\s*_(and|&)_\s*", lambda m: " " + ("&" if amp else m.group(1)) + " ", t)
    return re.sub(r"\s+", " ", t).strip()


def song_id(a, t):
    return hashlib.sha1("\x1f".join((norm(a), norm_title(t))).encode("utf-8")).hexdigest()[:12]


def is_caps(a):
    # all capitals, also counting older ABC spellings in half capitals: "The WEEKND", "PAUL McCARTNEY",
    # "FOO FIGHTERS - Live from ..." (only the name before " - " counts; a leading "The" and Mc/Mac are ignored)
    core = re.sub(r"(?i)^the\s+", "", a.split(" - ")[0])
    core = re.sub(r"\bMa?c(?=[A-Z]{2})", "", core)
    core = CONN.sub("", core)
    before = core == core.upper()
    # small linking words the ABC writes in lower case between capitalised names ("JOHN LYDON _and_ JAH WOBBLE from
    # PUBLIC IMAGE LTD", "B-REAL of CYPRESS HILL"), and words that are mixed case by design ("9th", "B.o.B", "A$AP")
    core = LINKS.sub("", core)
    core = " ".join(w for w in core.split() if not re.search(r"[0-9.$]", w))
    if not re.search(r"[A-Za-z]", core):
        return before
    return core == core.upper()


# a playlist's name type -> broadcasts.json kind: 0 = a regular episode's name ("Charts"), 1 = special, 2 = guest programmer
KIND = {"Show": 0, "Special": 1, "Guest programmer": 2}

# 2006-2018 the ABC titled guest nights with the guest's name alone ("Bluejuice", "Steve Albini"): those count as guest
# programmers (owner, 13 Dec 2026: keep the titles, list them as guest programmers). A name-only title is one with none
# of the words a special or theme night uses; the few themed names without such words are listed in NOT_GUEST.
NAME_ONLY_SP = re.compile(r"(?i)special|tribute|vault|on rage|charts|guest|program|best of|retro|hottest|month|countdown|"
                          r"live|memoriam|album|hosts?|selects|week|festival|awards|top \d|new music|year|night|day|"
                          r"anniversary|marathon|aria|triple j|edition|repeat|\d{4}|rage |videos|music|songs|classics|"
                          r"\d(am|pm)|blurb")
NOT_GUEST = {"head to head", "let's dance!", "money money money", "passion of the rage", "six degrees of sepa-rage",
             "splendour in the grass", "women with attitude", "rege fifty"}


def kind_of(sp, date):
    if not sp:
        return 0
    k = KIND.get(sp[0], 1)
    if k == 1 and re.search(r"(?i)\bonly due to\b", sp[1] or ""):   # "ARIA Top 30 only due to short program": a cut-short night, not a special
        return 0
    if k == 1 and 2006 <= int(date[:4]) <= 2018 and sp[1] and not NAME_ONLY_SP.search(sp[1]) \
            and sp[1].strip().lower() not in NOT_GUEST:
        return 2
    return k


# artists with a set spelling that the listings don't always use ("MALI JOSE", "Asap Rocky", "Ty Dolla Sign").
# Applied to the shown name after the capitals are fixed, so song ids stay the same.
STYLED = [(re.compile(p, re.I), r) for p, r in [
    (r"\bmali jo[s$]e\b", "MALI JO$E"),
    (r"\bla de da(h?)s\b", r"La De Da\1s"),
    (r"\berlend øye\b", "Erlend Øye"),
    (r"\bde la (?=[a-z])", "De La "),
    (r"(?<![\w'.])de (?=[a-z])", "De "),   # little words, not initials; the site capitalises them (owner, 2 Jan 2027)
    (r"(?<![\w'.])da (?=[a-z0-9])", "Da "),
    (r"(?<![\w'.])du (?=[a-z])", "Du "),
    (r"^le peuple\b", "Le Peuple"),
    (r"\bmf doom\b", "MF DOOM"),   # owner, 13 Dec 2026; his other names are capitals too
    (r"\bjj doom\b", "JJ DOOM"),
    (r"\bdangerdoom\b", "DANGERDOOM"),
    (r"(?<=\bft )doom$", "DOOM"),
    (r"\ba[s$]ap(?= )", "A$AP"),
    (r"\btravi[s$] scott\b", "Travis Scott"),
    (r"\bbbno[s$](?![\w$])", "bbno$"),
    (r"\bty dolla (?:\$ign|sign)\b", "Ty Dolla $ign"),
    (r"\bmanu crook[s$](?![\w$])", "Manu Crook$"),
    (r"^angel du[s$]t\b", "Angel Du$t"),   # the band; "Savage featuring Angel Dust" is someone else
    (r"\bbeyonc[eé](?! knowles)\b", "Beyoncé"),
    (r"\br[oö]yksopp\b", "Röyksopp"),
    (r"\bemeli sand[eé]\b", "Emeli Sandé"),
    (r"\bdonny ben[eé]t\b", "Donny Benét"),
    (r"(?<![\w])[aá]sgeir\b", "Ásgeir"),
    (r"\btouch[eé] amor[eé]\b", "Touché Amoré"),
    (r"\bgabriel garz.n-montano\b", "Gabriel Garzón-Montano"),
    (r"^the models\b", "Models"),   # never "The Models" (a few old listings wrote it so)
    (r"\b300skullsandcounting\b", "300SkullsAndCounting"),
    (r"(?<![\w$])[s$]iggy rett[s$](?![\w$])", "$iggy Rett$"),
    (r"\b1 ?tbsp\b", "1tbsp"),
    (r"\bjon hopkins\b", "Jon Hopkins"),
    (r"\bde la soul\b", "De La Soul"),
    # names in capitals with a "!" on purpose (a trailing "!" no longer keeps a word in capitals; owner, 17 Dec 2026)
    (r"\bmagic!", "MAGIC!"),
    (r"^off!", "OFF!"),
    (r"\bdie! die! die!", "DIE! DIE! DIE!"),
    (r"\bms\. dynamite\b", "Ms. Dynamite"),
    (r"\bmr hudson\b", "Mr Hudson"),
    (r"\bno ?fx\b", "NOFX"),
    (r"\bsitg\b", "SITG"),   # Splendour in the Grass
    (r"\bpartiboi69\b", "Partiboi69"),     # ABC lists the name in caps; Apple Music does not (owner, 23 Dec 2026)
    (r"\b1900rugrat\b", "1900Rugrat"),     # ABC lists the name in caps (owner, 17 Dec 2026)
    (r"^courbe$", "Courbé"),     # ABC writes COURBE, no accent (owner, 17 Dec 2026)
    (r"\bdowngirl\b", "DOWNGIRL"),   # written in capitals on Apple Music (owner, 21 Dec 2026)
    (r"\borbrose\b", "ORBROSE"),     # the band's own YouTube channel uses capitals (owner, 23 Dec 2026)
    (r"^sir & sol$", "Sir&Sol"),     # no spaces in rage's caption (owner, 23 Dec 2026)
    (r"\bfriday\*", "FRIDAY*"),     # written in capitals on Apple Music (owner, 23 Dec 2026)
    (r"^dylan atlantis ft\. friday$", "Dylan Atlantis ft. FRIDAY*"),     # the same FRIDAY*; the ABC left the star off
    (r"\bmac demarco\b", "Mac DeMarco"),   # "HAAi & JON HOPKINS": HAAi's small i stops the case fixer seeing the name as capitals
    # band names written in capitals (the listings often have them in capitals, so the case fixer lowered them)
    (r"\binxs\b", "INXS"),
    (r"\babba\b", "ABBA"),
    (r"\btism\b", "TISM"),
    (r"\bufo\b", "UFO"),
    (r"\blmfao\b", "LMFAO"),
    (r"\bafi\b", "AFI"),
    (r"\bajr\b", "AJR"),
    (r"\batb\b", "ATB"),
    (r"\batc\b", "ATC"),
    (r"\bbbe\b", "BBE"),
    (r"\bcky\b", "CKY"),
    (r"\bcmat\b", "CMAT"),
    (r"\bdna\b", "DNA"),
    (r"\bdnce\b", "DNCE"),
    (r"\bdiiv\b", "DIIV"),
    (r"\bemf\b", "EMF"),
    (r"\beob\b", "EOB"),
    (r"\bgta\b", "GTA"),
    (r"\bgza\b", "GZA"),
    (r"\bjme\b", "JME"),
    (r"\bjid\b", "JID"),
    (r"\bjvke\b", "JVKE"),
    (r"\bksi\b", "KSI"),
    (r"\blany\b", "LANY"),
    (r"\blfo\b", "LFO"),
    (r"\bmkto\b", "MKTO"),
    (r"\bmnek\b", "MNEK"),
    (r"\bnofx\b", "NOFX"),
    (r"\bnotd\b", "NOTD"),
    (r"\bomc\b", "OMC"),
    (r"\bomd\b", "OMD"),
    (r"\bopm\b", "OPM"),
    (r"\bpvris\b", "PVRIS"),
    (r"\brza\b", "RZA"),
    (r"\bsza\b", "SZA"),
    (r"\bugk\b", "UGK"),
    (r"\bunkle\b", "UNKLE"),
    (r"\brac\b", "RAC"),
    (r"\brpa\b", "RPA"),
    (r"\bgwar\b", "GWAR"),
    (r"\bftse\b", "FTSE"),
    (r"\bckay\b", "CKay"),
    (r"\biio\b", "iiO"),
    (r"^nwa\b", "N.W.A"),
    (r"^n\.w\.a\.(?=$| )", "N.W.A"),
    (r"\bcocorosie\b", "CocoRosie"),
    (r"\brupaul\b", "RuPaul"),
    (r"\balunageorge\b", "AlunaGeorge"),
    (r"^redhook\b", "RedHook"),
    (r"^sonicanimation\b", "sonicanimation"),
    (r"\bk\.d\. lang\b", "k.d. Lang"),
    (r"^kiss\b(?! facility)", "KISS"),
    (r"(?<!the )\babc\b(?! news)", "ABC"),
]]


def styled(a):
    for rx, rep in STYLED:
        a = rx.sub(lambda m, r=rep: m.expand(r) if "\\1" in r else r, a)
    return a


# slips in the ABC's listings; labels follow the latest one, so a slip there would show on the site
LABEL_TYPOS = {"Isl& Records": "Island Records", "NLK Records": "NLV Records", "Virgin/I&gt;": "Virgin", "A and M Records": "A & M Records", "Jajaguwar / Inertia": "Jagjaguwar / Inertia"}


def unlabel(title, label):
    """A label with brackets in it broke the ABC's own split: "About A Girl (Universal" / "MCA)", "Kool Thing (Universal (MCA))" / "",
    "In Bloom" / "Universal (MCA", "The Void (Epitath / Resist" / "", "No Surprises" / "RADIOHEAD) Warner" (owner, 23 Dec 2026)."""
    label = (label or "").strip()
    label = LABEL_TYPOS.get(label, label)
    m = re.match(r"(?i)^(.+?)\s*\(Universal(?:\s*\(MCA\)*)?$", title)
    if m and label.strip(")").upper() in ("", "MCA"):
        return m.group(1), "Universal (MCA)"
    m = re.match(r"(?i)^(.+?)\s*\(Epitath / Resist\)?$", title)
    if m and not label:
        return m.group(1), "Epitaph / Resist"
    if label.count("(") > label.count(")"):
        label += ")"
    elif label.count(")") > label.count("("):
        label = {"doom)": "p(doom)", "MCA)": "Universal (MCA)", "Australia) Limited": "Sony Music Entertainment (Australia) Limited"}.get(label) \
            or re.sub(r"^[^()]*\)\s+(?=\S)", "", label).rstrip(")").strip()
    return title, label


def clean_row(r):
    artist, title, label = (r + ["", "", ""])[:3]
    artist, title = (artist or "").strip(" -"), (title or "").strip(" -\"“”")
    if not artist or not title or len(title) > 150:
        return None
    artist, title = artist.replace("&&", "&"), re.sub(r"^\.\s+", "", title.replace("&&", "&"))   # "Echo && The Bunnymen", ". Something Special"
    artist, title = SPLITS.get((squeeze(artist), squeeze(title))) or unsplit(artist, title)
    artist = re.sub(r"(?i)(?<=\w)- (?=(?:live|like a version|lord of the lobsters)\b)", " - ", artist)   # "LAMB- Live at ..."
    artist, title = NOTE.sub(" ", artist).strip(), NOTE.sub(" ", title).strip()   # "Shaggy   ***Please Note: ...***"
    artist = unthe(artist)   # "POGUES, THE ft. KIRSTY MacCOLL" -> "THE POGUES ft. KIRSTY MacCOLL"
    artist = re.sub(r"\s*[,;:]+$", "", artist)   # "The WEEKND," (a stray comma left after the name)
    artist, title = unglue_word(artist, title)   # "TYLER, THE CREATOR I" / "Think" -> "TYLER, THE CREATOR" / "I Think"
    artist = re.sub(r"(?i)\bBeyonc(?=\s|$)", "Beyoncé", artist)   # a listing that cut off the "é"
    artist = re.sub(r"(?i)^humankind(?= ft\. kalmi\b)", "HANUMANKIND", artist)   # the ABC's typo, Aug 2024
    title, label = unlabel(title, label)
    return artist, title, label


# data/splits.json: rows cut at the wrong dash ("Heart" by "Shaped Box - Nirvana") or with artist and title swapped (owner, 2 Jan 2027)
squeeze = lambda s: re.sub(r"\s+", " ", s).strip().lower()
with open(os.path.join(ROOT, "data", "splits.json"), encoding="utf-8") as _fh:
    SPLITS = {(squeeze(a), squeeze(t)): (a2, t2) for a, t, a2, t2 in json.load(_fh)["rows"]}


# data/typos.json: the ABC's typos in artist names and titles (owner, 21 Dec 2026)
def _typo(w):
    body = re.escape(w.strip("^$"))
    return re.compile((r"^" if w[0] == "^" else r"(?<![\w&])") + body + (r"$" if w[-1] == "$" else r"(?!\w)"), re.I)


with open(os.path.join(ROOT, "data", "typos.json"), encoding="utf-8") as _fh:
    _t = json.load(_fh)
TYPO_A = [(_typo(w), g) for w, g in _t["artists"]]
TYPO_T = {(norm(a), norm_title(w)): g for a, w, g in _t["titles"]}


def _as_listed(m, g):   # a name in capitals stays in capitals, so it's styled like any other ("SANTANA featuring STEVE TYLER")
    if re.search(r"[A-Z][a-zé]", m.group(0)):
        return g
    return " ".join(w if w in ("featuring", "feat", "ft.", "and", "with", "vs", "vs.", "presents", "aka") else w.upper() for w in g.split(" "))


def fix_typos(artist, title):
    for rx, g in TYPO_A:
        artist = rx.sub(lambda m, g=g: _as_listed(m, g), artist)
    return artist, TYPO_T.get((norm(artist), norm_title(title)), title)


# the old ABC pages were split at the first hyphen, so a hyphen inside a title pushed the rest into the artist:
# "Ray Of Light (Sasha Ultra" / "Violet Mix) - Madonna", "Woo" / "Hah!! (Got You All In Check) - BUSTA RHYMES".
# A "live" note can also come first: "Live On Recovery - The Whitlams" -> "The Whitlams - Live On Recovery".
# old ABC listings put "The" last: "POGUES, THE ft. ...", "Chainsmokers, The ft. Halsey", "Weeknd, The, Madonna".
# Only when "The" ends the name or is followed by a credit/separator, so "Tyler, The Creator" stays as it is.
UNTHE = re.compile(r"^(?P<x>[^,]+?),\s*(?P<the>the)(?P<rest>(?:\s+(?:ft\.?|feat\.?|featuring|with|and|&|_and_|vs\.?|x|conducted|presents|live|-)(?=\s|$).*|\s*\(.*|\s*,.*)?)\s*$", re.I)


# 2018-2019 ABC pages without dashes were split at the wrong space when the title starts with "I" or "A":
# "PRINCE I" / "Would Die 4 U", "RVG A" / "Quality Of Mercy". Real names ending in I/A are kept
# (Tones And I, You Am I, The All Seeing I, The Third I, Zion I, My Enemies And I, Them & I, Class A, "Glow, A").
GLUED_WORD = re.compile(r"^(?P<a>.+?)\s+(?P<w>[IA])$")
KEEP_END = re.compile(r"(?i)(?:\band|&|_and_|\bam|\bseeing|\bthird|\bzion|\bclass|\blike|,)\s+[IA]$")


def unglue_word(artist, title):
    m = GLUED_WORD.match(artist)
    if not m or KEEP_END.search(artist) or not title[:1].isupper():
        return artist, title
    return m.group("a"), f"{m.group('w')} {title}"


def unthe(a):
    m = UNTHE.match(a)
    if not m:
        return a
    the = "THE" if m.group("the").isupper() else "The"
    x = m.group('x').strip()
    if re.match(r"the\s", x, re.I):   # "THE MASTER'S APPRENTICES, THE & HOODOO GURUS": the ABC wrote The twice
        return f"{x}{m.group('rest')}"
    return f"{the} {x}{m.group('rest')}"


NOTE = re.compile(r"\s*\*\*\*\s*(please note|abc tv)[^*]*\*\*\*\s*|\s*\(\s*missing label\s*\)\s*", re.I)   # also ABC's "(missing label)" note
HY_PAREN = re.compile(r"^([^()]*?\))\s*-\s*(\S.*)$")
HY_REST = re.compile(r"^(\S[^-]*?)\s+-\s+(\S.*)$")
QUAL = re.compile(r"(live|in concert|from the video)\b", re.I)
QUAL_FIRST = re.compile(r"^((?:live|in concert|from the video)\b.*?)\s+-\s+(\S.*)$", re.I)


def unsplit(artist, title):
    m = HY_PAREN.match(artist)
    if m and title.count("(") > title.count(")"):
        return m.group(2), title + "-" + m.group(1)
    m = HY_REST.match(artist)
    if m and len(title) <= 3 and title[:1].isalpha() and not (len(title) > 1 and title.isupper()) \
            and not QUAL.match(m.group(2)):    # not "Powderfinger - Live on Recovery" / "JC", nor "EPK"
        return m.group(2), title + "-" + m.group(1)
    m = QUAL_FIRST.match(artist)
    if m:
        return m.group(2) + " - " + m.group(1), title
    return artist, title


# a chart position written before the artist in countdown playlists: "3. Europe", "01.GOTYE". Not "7.30 Report",
# and dash forms ("1 - The Vandals", "4-3-2-1 - Thursday") are left alone as they may be part of a name
RANK = re.compile(r"^\s*(the\s+)?(\d{1,2})\.\s*(?!\d)(\S.*)$", re.I)   # also the ABC's "THE 6. BANGLES"


# library-style names: "Proclaimers, The" -> "The Proclaimers", "Tribe Called Quest, A" -> "A Tribe Called Quest"
INVERTED = re.compile(r"^(.+?)\s*,\s*(the|a)\s*$", re.I)


# 1999 top 50 playlists put the number before the title instead: "Smash Mouth - 31.All Star".
# Real titles that look like that are kept as they are.
TRANK = re.compile(r"^\s*(\d{1,2})\.(?:\s+|(?!\d)|(?=\d{1,2}\s*[ap]m\b))(\S.*)$", re.I)   # also "9. 2 Times" and "22.9pm ('Til I Come)"
KEEP_TITLES = {"7.X"}   # Hviske


# the Hottest 100 of 1999 (Feb 2000) pages: "No.9????Last Kiss" (the ? are a garbled separator)
HRANK = re.compile(r"^\s*No\.\s*(\d{1,3})\?{2,}\s*(\S.*)$")


def split_title_rank(title):
    m = HRANK.match(title)
    if m:
        return int(m.group(1)), m.group(2).strip()
    m = TRANK.match(title)
    return (int(m.group(1)), m.group(2).strip()) if m and title.strip() not in KEEP_TITLES else (0, title)


# junk the old ABC pages left around artist names
JUNK_TIME = re.compile(r"^\s*\d{1,2}:\d{2}\s*[ap]m\s+", re.I)          # "04:00am\r\n\r\nDAVID ESSEX"
JUNK_V = re.compile(r"^v(?=[A-Z][a-z])")                                # "vSmash Mouth" (Aug-Oct 1999 pages)
JUNK_INTOP = re.compile(r"^(.*?)\s+(\d{1,2})\s+in\s+top\s*50\s*$", re.I)  # "Westlife  19 in Top 50"
JUNK_END = re.compile(r"\s+\W?\s*end of (the )?(top 50|triple j's hottest 100)\s*$", re.I)   # "Eiffel 65   End of the Top 50"


def split_rank(artist):
    """(chart number or 0, artist as it should read): also turns "Proclaimers, The" round"""
    artist = JUNK_V.sub("", JUNK_TIME.sub("", artist)).strip()
    artist = JUNK_END.sub("", artist).strip()
    m = JUNK_INTOP.match(artist)
    if m:
        return int(m.group(2)), m.group(1).strip()
    m = RANK.match(artist)
    rank, artist = (int(m.group(2)), ((m.group(1) or "") + m.group(3)).strip()) if m else (0, artist)
    m = INVERTED.match(artist)
    if m:
        artist = m.group(2).capitalize() + " " + m.group(1)
    return rank, artist


def today_au():
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=10)).date().isoformat()


def load():
    with gzip.open(DATA, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def save(d):
    # mtime=0 keeps the file byte-identical when the data hasn't changed
    raw = json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with open(DATA, "wb") as fh:
        fh.write(gzip.compress(raw, mtime=0))


CORRECTIONS = os.path.join(ROOT, "data", "corrections.json")
ABC_LISTS = os.path.join(ROOT, "data", "abc_lists.json.gz")


def abc_lists(pls):
    """data/abc_lists.json.gz: the ABC's own lists for 2007 to June 2017 (labels, whole names, missing openers), used instead of
    RageAgain's copies (owner, 2 Jan 2027). A night is found by date + the old page link + title. Songs only the old copy had are
    already in these rows, lists the ABC pasted twice are already single, and "new" is a night the old copies missed."""
    try:
        with gzip.open(ABC_LISTS, "rt", encoding="utf-8") as fh:
            a = json.load(fh)
    except FileNotFoundError:
        return pls
    lists, out, used = {(n["date"], n["old"], n["title"]): n for n in a["nights"]}, [], set()
    for p in pls:
        k = (p["date"], p.get("url") or "", p.get("title") or "")
        if k in lists:
            used.add(k); p = dict(p, url=lists[k]["url"], rows=lists[k]["rows"])
        out.append(p)
    for k in set(lists) - used:
        print("abc_lists.json.gz: no playlist matched", k)
    return out + a["new"]


def corrected(playlists):
    """Apply data/corrections.json: drop wrongly dated copies, move playlists to their real date, add missing ones.
    Entries are matched by date + page link + title; the stored data file itself is never changed."""
    try:
        with open(CORRECTIONS, encoding="utf-8") as fh:
            c = json.load(fh)
    except FileNotFoundError:
        return playlists
    key = lambda e: (e["date"], e.get("url") or "", e.get("title") or "")
    drop = {key(e) for e in c.get("remove", [])}
    move = {key(e): e for e in c.get("redate", [])}
    out, used = [], set()
    for p in playlists:
        k = key(p)
        if k in drop:
            used.add(k); continue
        if k in move:
            used.add(k); p = dict(p, date=move[k]["to"], title=move[k].get("to_title") or p.get("title"))
        out.append(p)
    for k in (drop | set(move)) - used:
        print("corrections.json: no playlist matched", k)
    # names: a name for a night the ABC left unnamed, e.g. ["Special", "Going Solo...", ""] (matched like remove)
    names, named = {key(e): e["sp"] for e in c.get("names", [])}, set()
    for i, p in enumerate(out):
        if key(p) in names:
            named.add(key(p)); out[i] = dict(p, sp=names[key(p)])
    for k in set(names) - named:
        print("corrections.json: no playlist matched", k)
    out = abc_lists(out)
    # rows: single rows the ABC's page got wrong (e.g. the label glued to the artist), matched by date + exact row;
    # "to" is one row, or a list of rows to put in its place (to add songs the owner chose to add)
    fixes = {}
    for e in c.get("rows", []):
        fixes.setdefault(e["date"], {})[tuple(e["from"])] = e["to"]
    hit = set()
    for i, p in enumerate(out):
        f = fixes.get(p["date"])
        if f and any(tuple((r + ["", "", ""])[:3]) in f for r in p["rows"]):
            rows = []
            for r in p["rows"]:
                k = tuple((r + ["", "", ""])[:3])
                if k in f:
                    hit.add((p["date"], k))
                    to = f[k]
                    if to and isinstance(to[0], list):   # several rows: a fix that also adds rows next to this one
                        rows.extend(list(x) for x in to); continue
                    r = list(to)
                rows.append(r)
            out[i] = dict(p, rows=rows)
    for dte, f in fixes.items():
        for k in f:
            if (dte, k) not in hit:
                print("corrections.json: no row matched", dte, k)
    have = {key(p) for p in out}
    for e in c.get("add", []):
        p = {f: e.get(f) for f in ("date", "title", "url", "src", "abc_id", "sp", "rows", "credit")}   # credit: who found a night the ABC never published
        if key(p) not in have:
            out.append(p)
    # cut: songs listed again by mistake (the same time slot twice on ABC's page, or a saved copy that read a slot plus everything
    # after it). "from" is the first row to drop (counted from 1), "count" how many. Only cut when every dropped song is still in the list
    for e in c.get("cut", []):
        i = next((i for i, p in enumerate(out) if key(p) == key(e)), None)
        r = out[i]["rows"] if i is not None else []
        a, b = e["from"] - 1, e["from"] - 1 + e["count"]
        kept = r[:a] + r[b:]
        if b > len(r) or not {tuple(x[:2]) for x in r[a:b]} <= {tuple(x[:2]) for x in kept}:
            print("corrections.json: cut doesn't match", key(e)); continue
        out[i] = dict(out[i], rows=kept)
    return [undoubled(p) for p in out]


def upcoming_fixed(p):
    """The corrections.json "rows" fixes for a playlist that hasn't aired yet (so an added clip shows in Upcoming too)."""
    try:
        with open(CORRECTIONS, encoding="utf-8") as fh:
            c = json.load(fh)
    except FileNotFoundError:
        return p
    f = {tuple(e["from"]): e["to"] for e in c.get("rows", []) if e["date"] == p["date"]}
    if not f:
        return p
    rows = []
    for r in p["rows"]:
        to = f.get(tuple((r + ["", "", ""])[:3]))
        if to is None:
            rows.append(r)
        elif to and isinstance(to[0], list):
            rows.extend(list(x) for x in to)
        else:
            rows.append(list(to))
    return dict(p, rows=rows)


def undoubled(p):
    """Some ABC pages list the whole night two or three times over (the same block pasted again, same times):
    keep one copy. Only when every copy is identical and at least 6 rows long."""
    rows = p["rows"]
    n = len(rows)
    for k in (3, 2):
        if n % k == 0 and n // k >= 6 and all(rows[i * n // k:(i + 1) * n // k] == rows[:n // k] for i in range(1, k)):
            return dict(p, rows=rows[:n // k])
    return p


def chart_place(rows, want):
    """Where a chart's numbered rows sit in the night's rows (same order). A chart song often aired earlier that night
    too, so the tightest run wins. -> row indexes, or None"""
    key = [tuple(x.lower() for x in (r + ["", ""])[:2]) for r in rows]
    w = [tuple(x.lower() for x in r[:2]) for r in want]
    best = None
    for s in [i for i, k in enumerate(key) if k == w[0]]:
        i = s
        for x in w[1:]:
            i = next((k for k in range(i + 1, len(key)) if key[k] == x), None)
            if i is None:
                break
        if i is not None and (best is None or i - s < best[1] - best[0]):
            best = (s, i)
    if best is None:
        return None
    out = [best[1]]
    for x in w[-2::-1]:
        out.append(next(k for k in range(out[-1] - 1, -1, -1) if key[k] == x))
    return out[::-1]


def chart_numbers(pls):
    """data/chart_numbers.json: chart numbers read from the ABC's own archived playlist pages (Wayback copies), for
    countdowns whose stored rows lost their numbers. Each entry names a playlist (date + page link) and its numbered
    rows as stored ([artist, title, number]); they are matched in running order. "top50": true marks an ARIA Top 50,
    which gets the on-screen Top 50 look; Hottest 100s and end-of-year charts only get the numbers.
    An ARIA Top 50 is numbered with NO GAPS (owner, 30 Dec 2026): only songs on the playlist count, the last one is 1
    and the first is however many there are, so 47 songs run 47 to 1. The real chart numbers stay in the data file.
    Returns {playlist index: {row index: (number, top50)}}."""
    try:
        with open(CHART_NUMBERS, encoding="utf-8") as fh:
            c = json.load(fh)
    except FileNotFoundError:
        return {}
    where = {(p["date"], p.get("url") or ""): i for i, p in enumerate(pls)}
    out = {}
    for e in c.get("lists", []):
        pi = where.get((e["date"], e.get("url") or ""))
        if pi is None:
            print("chart_numbers.json: no playlist matched", e["date"], e.get("url")); continue
        rows, want = pls[pi]["rows"], e["rows"]
        has = {tuple(x.lower() for x in (r + ["", ""])[:2]) for r in rows}
        want = [r for r in want if (r[0].lower(), r[1].lower()) in has]
        at = chart_place(rows, want) if want else None
        if at is None:
            print("chart_numbers.json: no match", e["date"], len(e["rows"]), "rows"); continue
        if len(want) < len(e["rows"]):
            print("chart_numbers.json:", e["date"], "matched", len(want), "of", len(e["rows"]), "rows")
        if not e.get("top50"):
            out[pi] = {i: (r[2], False) for i, r in zip(at, want)}; continue
        # titles that start with a number ("2 Times", "3AM") lost theirs when the pages were read, also at either end
        digit = lambda i: 0 <= i < len(rows) and re.match(r"\W*\d", (rows[i] + ["", ""])[1])
        a, b, low, left = at[0], at[-1], want[-1][2], len(rows) - 1 - at[-1]
        if want[0][2] < 50 and digit(a - 1):
            a -= 1
        if low > 1 and 0 < left < low and (left == 1 or low > 2):   # the page stopped numbering: the chart runs to the end
            b = len(rows) - 1
        elif low == 2 and digit(b + 1):
            b += 1
        block = [i for i in range(a, b + 1) if clean_row(rows[i])]
        out[pi] = {i: (len(block) - k, True) for k, i in enumerate(block)}
    return out


try:   # ARIA Singles Chart #1 by chart date (Monday): data/aria_number_ones.json, kept current by tools/update.py
    with open(os.path.join(ROOT, "data", "aria_number_ones.json"), encoding="utf-8") as _fh:
        ARIA_ONES = json.load(_fh)["ones"]
except (OSError, ValueError, KeyError):
    ARIA_ONES = {}
_ARIA_DATES = sorted(ARIA_ONES)
# the Classic Like A Version clip's tag, typos included ("Like A Verison", 1 Aug 2026)
LAV = re.compile(r"(?i)like a ver(?:si|is)on")
try:   # corrections.json "segments": {"YYYYMMDD": [[pos, name], ...]} for Saturday mornings no rule gets right
    with open(os.path.join(ROOT, "data", "corrections.json"), encoding="utf-8") as _fh:
        SEG_FIX = {int(k): v for k, v in json.load(_fh).get("segments", {}).items() if k.isdigit()}
except (OSError, ValueError):
    SEG_FIX = {}
_n1 = lambda t: re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", t.lower()).split("(")[0])


def _n1_date(d, back):
    """the latest ARIA chart date at least `back` days before d"""
    want = (d - datetime.timedelta(days=back)).isoformat()
    import bisect
    i = bisect.bisect_right(_ARIA_DATES, want) - 1
    return _ARIA_DATES[i] if i >= 0 and want[:4] >= _ARIA_DATES[0][:4] else None


def saturday_segments(lists, songs, artists):
    """Saturday mornings: where each part starts (owner, 5 Dec 2026), found by matching songs to the week's repeats:
    Charts (that week's Thursday Charts, or the first 20 songs of the last two Saturdays: Thursday Charts began mid-2024), The VAULT (up to the Like A Version clip),
    Classic Like A Version (the "(On triple j's Like A Version)" clip), Best New Music Videos (that week's New Music
    shows), then the guest programmer / tribute preview (that Saturday night's show). The charts count down to #1, so
    the last 10 chart songs are 10..1 (owner checked 5 Dec 2026: Tame Impala "Dracula" was 10).
    Returns {list index: (segments [[pos, name]], top10 [[pos, n]])}."""
    day = lambda n: datetime.date(n // 10000, n // 100 % 100, n % 100)
    num = lambda x: int(x.strftime("%Y%m%d"))
    by = collections.defaultdict(list)
    for l in lists:
        by[l[0]].append(l)
    def ids(days, test):
        return {i for x in days for l in by.get(num(x), []) if test(l) for i in l[3]}
    out, prev = {}, []
    for li, l in enumerate(lists):
        sat = re.search(r"(?i)saturday morning", l[1])
        titled = re.search(r"(?i)\bcharts\b", l[4] or "") and not re.search(r"(?i)best of the charts|\d{4} charts special", l[4] or "")
        if not sat and not titled:
            continue
        D, tr = day(l[0]), l[3]
        week = [D + datetime.timedelta(days=k) for k in range(-6, 4)]
        lav = -1   # the Like A Version clip: found below, once the chart songs are known
        charts = ids(week, lambda x: re.fullmatch(r"(?i)\s*charts\s*", x[4] or "") and not x[5]) | {i for c in prev[-2:] for i in c}   # pure chart shows only (not "Charts, New Music Videos")
        if sat:   # the clip is the first Like A Version song that isn't a chart song (a charting cover: The Wiggles, 2022)
            lav = next((k for k, i in enumerate(tr) if LAV.search(songs[i][1]) and i not in charts), -1)
        # the chart block: the opening run of chart songs (new entries at the top, or one or two in the middle, may be
        # missing from last week's charts). 2019 blocks ran ~34 songs (Top 40 era), 2020s ~15.
        lastc, miss = -1, 0
        for k, i in enumerate(tr[:(lav if lav > 0 else 50)]):
            if i in charts:
                lastc, miss = k, 0
            else:
                miss += 1
                if miss > (5 if lastc < 0 else 3):
                    break
        if lav > 0:   # with the clip: the last chart song before it (steadier than the run, which a few new entries break)
            byclip = max([k for k in range(lav) if tr[k] in charts] or [-1])
            if byclip < 25 or lastc < 10:   # a clip far down (Retro Month) means a long other segment: keep the run
                lastc = max(lastc, byclip)
        if lastc >= 45 or (not titled and lastc < 10):   # longer = a special morning (Top 50 etc.); untitled short runs aren't charts
            lastc = -2
        # anchor on ARIA's #1 (charts dated 5 and 12 days before): the countdown ends on it when it's played within 3
        # songs of the estimate. Before 2018 (no "Charts" titles) a countdown counts only when its last song is that #1.
        n1 = {_n1(ARIA_ONES[c]) for c in (_n1_date(D, 5), _n1_date(D, 12)) if c}
        if lastc >= 0 and n1:
            near = [k for k in range(max(9, lastc - 3), min(len(tr), lastc + 4)) if _n1(songs[tr[k]][1]) in n1]
            if not near and 20180101 <= l[0] < 20200101:   # new songs straight after the charts can join the run (May-June 2019): look back further
                near = [k for k in range(max(9, lastc - 8), lastc - 3) if _n1(songs[tr[k]][1]) in n1]
            if near:
                lastc = min(near, key=lambda k: abs(k - lastc))
            elif l[0] < 20180101:
                lastc = -2
        if sat:
            prev.append([tr[k] for k in range(lastc + 1)] if lastc >= 12 else tr[:40])   # charts repeat week to week
        if not sat:   # a repeat of the charts on another night (2019 Sunday "Charts, New Music Videos"): numbers only
            if lastc >= 9 and not (len(l) > 6 and l[6]):
                out[li] = ([], [[k, lastc + 1 - k] for k in range(lastc - 9, lastc + 1)])
            continue
        segs = [[0, "charts"]] if lastc >= 0 else []
        newm = ids(week, lambda x: re.search(r"(?i)new music", x[4] or "") and "Saturday morning" not in x[1])
        night = ids([D], lambda x: "Saturday night" in x[1] and "ABC TV" in x[1])
        # where the music after the charts starts (no charts that morning: from the first song, when the title names the VAULT)
        sp = l[4] or ""
        c0 = lastc + 1 if lastc >= -1 else 0 if re.search(r"(?i)\bvault\b", sp) else -1
        # "Best of the Charts 2026, The VAULT: ..." (19 Dec 2026): the year's chart songs first, the VAULT from the first old song
        if sat and c0 == 0 and re.match(r"(?i)\s*best of the charts", sp):
            k = next((k for k, i in enumerate(tr) if (D - day(songs[i][4])).days > 730), -1)
            if k > 0:
                segs, c0 = [[0, "charts"]], k
        # a tribute straight after the charts (Dolly Parton, 29 Aug 2026): the run of that artist's songs
        trib = None
        tw = re.search(r"(?i)([^,]+?)\s+(?:tribute|vale)\b", sp)
        if tw and c0 >= 0 and sat:
            who, k = tw.group(1).strip().lower(), c0
            while k < len(tr) and who in artists[songs[tr[k]][0]].lower():
                k += 1
            if k - c0 >= 3:
                trib, c0 = [c0, "tribute"], k
        if lav > 0:
            nw = lav + 1
        elif c0 >= 0 and (lastc >= 9 or lastc < 0) and re.search(r"(?i)new (release )?music", sp):   # no Like A Version clip: New Music starts at the first two new-music songs in a row
            nw = next((k for k in range(c0, len(tr) - 1) if tr[k] in newm and tr[k + 1] in newm), -1)
        else:
            nw = -1
        if nw > 0:
            if trib:
                segs.append(trib)
            end = lav if lav > 0 else nw
            if 0 <= c0 < end and (lav > 0 or re.search(r"(?i)\bvault\b", sp)):
                segs.append([c0, "vault"])
            if lav > 0:
                segs.append([lav, "lav"])
            segs.append([nw, "new"])
            g = next((k for k in range(nw, len(tr) - 1) if tr[k] in night and tr[k] not in newm
                      and tr[k + 1] in night
                      # still new music: a new video only the Saturday night show repeats isn't the guest yet (17 Jan, 4 Apr 2026)
                      and sum(i in newm and (D - day(songs[i][4])).days <= 180 for i in tr[k:k + 10]) < 6), None)
            if g:
                segs.append([g, "guest"])
        elif sat and (lastc >= 9 or lastc == -1 or c0 >= 0 or not segs):
            # older and special mornings (2018-2020 mostly; no New Music): Charts, "X on Rage", then the guest or special
            s0 = max(c0, 0)
            if trib:
                segs.append(trib)
            fend = s0   # where the last "X on Rage" set ends
            for m in re.finditer(r"(?i)(?:^|,|&|\band\b|\bplus\b)\s*([^,&]+?)\s+on rage\b", sp):   # "X on Rage" (2018-2020): a mini guest set
                who = re.sub(r"(?i)^(the\s+)", "", m.group(1).strip()).lower()
                if len(who) < 3 or re.search(r"(?i)special|month|week", who):
                    continue
                mine = [k for k in range(s0, len(tr)) if who in artists[songs[tr[k]][0]].lower()]
                if mine:   # it opens with one of their songs and ends with another (within ~25 songs)
                    segs.append([mine[0], "feature"])
                    fend = max(fend, max(k for k in mine if k - mine[0] <= 25) + 1)
            guest = re.search(r"(?i)guest[- ]?program|programs? rage", sp)
            night2 = ids([D], lambda x: "Saturday night" in x[1] and not re.search(r"ABC ME|Entertains|ABC2", x[1]))   # 2018-2019 nights were "on ABC"
            g = None
            gw = re.search(r"(?i)(?:^|,|&|\band\b)\s*([^,&]+?)\s+(?:guest[- ]?programs?|programs? rage)", sp)
            if gw:   # a guest set opens with one of the guest's own songs (Methyl Ethel, Mark McEntee's Divinyls)
                who = re.sub(r"(?i)^(the\s+)|\s+from\s+.*$|\s+of\s+.*$", "", gw.group(1).strip()).lower()
                if len(who) >= 3:
                    g = next((k for k in range(fend, len(tr)) if who in artists[songs[tr[k]][0]].lower()), None)
            named = guest or re.search(r"(?i)special|tribute|in memoriam|selects|best of|retro|hosts? rage", sp)
            if g is None and named:   # else four songs in a row from that night's show (only when the title names a guest or special)
                g = next((k for k in range(fend, len(tr) - 3) if all(tr[k + j] in night2 for j in range(4))), None)
            if g is None and not guest and lastc >= 9 and re.search(r"(?i)special|tribute|in memoriam|selects|best of", re.sub(r"(?i)^.*?charts?,?\s*", "", sp)):
                g = fend   # not repeated that night: the special follows the charts (or the "X on Rage" set)
            if g is not None and g < len(tr) and g not in [p for p, _ in segs]:
                segs.append([g, "guest" if guest else "special"])
            segs.sort()
        segs = SEG_FIX.get(l[0], segs)   # mornings no rule gets right (corrections.json "segments")
        top = [[k, lastc + 1 - k] for k in range(max(0, lastc - 9), lastc + 1)] if lastc >= 9 else []
        if segs or top:
            out[li] = (segs, top)
    return out


def build(d, out_dir=ROOT):
    today = today_au()
    pls = sorted([p for p in corrected(d["playlists"]) if p["date"] <= today], key=lambda p: (p["date"], p.get("url") or ""))
    plays, play_page, play_rank = [], [], []
    numbers = chart_numbers(pls)
    for pi, p in enumerate(pls):
        for ri, r in enumerate(p["rows"]):
            c = clean_row(r)
            if c:
                rank, a = split_rank(c[0])
                trank, title = split_title_rank(c[1])
                a, title = fix_typos(a, title)
                plays.append((a, title, c[2], p["date"]))
                play_page.append(pi)
                n, top50 = numbers.get(pi, {}).get(ri, (0, False))
                rank = n or rank or trank
                play_rank.append([rank, 1] if rank and top50 else rank)

    mixed = collections.defaultdict(collections.Counter)
    for a, t, l, dt in plays:
        if not is_caps(a):
            mixed[norm(a)][a] += 1

    # Mc/Mac names as written somewhere in the data ("TATE McRAE", "Angie McMahon"), so "TATE MCRAE" becomes Tate McRae too
    mcmap = {}
    for a, t, l, dt in plays:
        for w in re.findall(r"\bMa?c[A-Z][A-Za-z']+", a):
            k = 3 if w.startswith("Mac") else 2
            mcmap.setdefault(w.lower(), w[:k] + w[k:].capitalize() if w[k:].isupper() else w)

    CAPW = re.compile(r"^[\"'(]?(?:Ma?c)?[A-Z][A-Z'.-]*[A-Z][A-Z'.)\",-]*$")   # a word in capitals ("JON", "McCORMACK", "(JUNO')")

    def smart_case(a):
        if not is_caps(a):
            # a mixed name with a run of two or more words still in capitals ("HAAi & JON HOPKINS", "Interviews - FOO
            # FIGHTERS"): those words get the same treatment as an all-capitals name (owner, 6 Dec 2026)
            ws = a.split(" ")
            out, i = [], 0
            while i < len(ws):
                j = i
                while j < len(ws) and CAPW.match(ws[j]):
                    j += 1
                if j - i >= 2:
                    out.append(case_caps(" ".join(ws[i:j]))); i = j
                else:
                    out.append(ws[i]); i += 1
            return " ".join(out)
        m = mixed.get(norm(a))
        if m:
            # borrow the mixed-case spelling, but keep this listing's own "The" or not ("DIVINYLS" stays Divinyls
            # even though older listings wrote "The Divinyls"; owner, 14 Dec 2026)
            b = m.most_common(1)[0][0]
            the_a, the_b = a.lower().startswith("the "), b.lower().startswith("the ")
            if the_a and not the_b:
                b = "The " + b
            elif the_b and not the_a:
                b = b[4:]
            return b
        return case_caps(a)

    def case_caps(a):
        head, sep, tail = a.partition(" - ")   # "FOO FIGHTERS - Live from 'Skin And Bones' DVD": only the name changes
        if tail == tail.upper():   # "THE VINES - LIVE ON TRIPLE J TV": all of it is in capitals, so all of it changes
            head, sep, tail = a, "", ""
        out = []
        for w in head.split(" "):
            lw = w.lower()
            if lw in ("ft.", "ft", "feat.", "featuring", "and", "vs", "vs.", "x", "with") or w in (
                    "_and_", "from", "of", "on", "versus", "present", "aka", "a.k.a.", "f/", "t.",
                    "featuring.", "feat", "featuing", "feauturing"):   # written in lower case in the listing: stays so
                out.append({"_and_": "and", "_&_": "&"}.get(lw, lw))   # the ABC's "_and_" stands in for "and"
            elif w == "_&_":
                out.append("&")
            elif re.match(r"^Ma?c[A-Z]{2}", w):   # "McCARTNEY" -> McCartney, "MacCOLL" -> MacColl
                k = 3 if w.startswith("Mac") else 2
                out.append(w[:k] + w[k:].capitalize())
            elif out and lw in ("jr", "jr.", "sr", "sr."):   # "GARY CLARK JR" -> Gary Clark Jr. (not a first word: SR 71 is a band)
                out.append(lw[:1].upper() + lw[1:2] + ".")
            elif re.search(r"[0-9/.$]", w) or "!" in w.rstrip("!") or not re.search(r"[AEIOUY]", w) or len(w.rstrip("!")) <= 2 and w.rstrip("!") not in (
                    "OF", "IN", "ON", "TO", "MY", "ME", "WE", "BY", "AT", "IS", "IT", "OR", "NO", "SO", "DO", "GO",
                    "UP", "US", "OH", "AN", "AS", "BE", "HE", "DJ", "AL", "ED", "BO", "JO", "EL"):   # AL Green, ED Sheeran: first names, not initials; EL Perro Del Mar: Spanish "the" (owner, 29 Dec 2026)
                out.append(w)
            elif lw in mcmap:
                out.append(mcmap[lw])
            else:
                # capital after a hyphen, bracket, quote or apostrophe (O'Brien, Kee'Ahn), but not in "'s", "n't", "'ll"
                out.append(re.sub(r"(^|[-(\"]|'(?!(?:s|t|d|m|ll|re|ve)\b))([a-z])", lambda m: m.group(1) + m.group(2).upper(), lw))
        s = " ".join(out) + sep + tail
        return s[:1].upper() + s[1:]

    groups, play_key = {}, []
    for a, t, l, dt in plays:
        k = (norm(a), norm_title(t))
        play_key.append(k)
        g = groups.get(k)
        if g is None:
            g = groups[k] = {"a": collections.Counter(), "t": collections.Counter(), "l": collections.Counter(),
                             "n": 0, "first": dt, "last": dt, "y": collections.Counter()}
        g["y"][int(dt[:4])] += 1
        sa = styled(smart_case(a)); g["a"][sa] += 1
        g.setdefault("al", {})[sa] = max(g.get("al", {}).get(sa, ""), dt)   # when each spelling was last listed
        g["t"][t] += 1
        if l:
            g["l"][l] += 1
            if not MARK.search(l):
                g["ll"] = l   # plays run oldest to newest, so this ends up as the label rage used last
        g["n"] += 1
        g["first"] = min(g["first"], dt)
        g["last"] = max(g["last"], dt)

    rows = []
    for gk, g in groups.items():
        pick = lambda c: (collections.Counter({k: v for k, v in c.items() if not MARK.search(k)}) or c).most_common(1)[0][0]
        a = pick(g["a"])
        # spellings that differ only by a leading "The": follow the ABC's latest listing (owner, 14 Dec 2026)
        bare = lambda x: x[4:] if x.lower().startswith("the ") else x
        twins = [x for x in g["a"] if x != a and bare(x) == bare(a)]
        if twins:
            a = max([a] + twins, key=lambda x: g["al"][x])
        amp = a.replace(" and ", " & ") if " and " in a else None   # the same name with "&": the ABC's later listings may credit it that way
        if amp and amp in g["a"] and g["al"][amp] >= g["al"][a]:
            a = amp   # the newest listing says "&" (NINAJIRACHI and DAINE in Feb 2026, & DAINE from Nov 2026): rage's caption shows "&" (owner, 6 Dec 2026)
        andv = a.replace(" & ", " and ") if " & " in a else None   # and the other way: this song's newest listing says "and", so "and"
        if andv and andv in g["a"] and g["al"][andv] > g["al"][a]:   # (each song follows its own latest listing; owner, 17 Dec 2026)
            a = andv
        a = unmark(a)
        clean = collections.Counter({k: v for k, v in g["t"].items() if not MARK.search(k)})
        t = (clean or g["t"]).most_common(1)[0][0]
        t = unclean(unmark(t.replace("\xa0", " ")))
        # the label follows rage's latest listing that has one; a label we added ourselves gives way once rage lists its own (owner, 1 Jan 2027)
        l = unmark(g.get("ll") or pick(g["l"]), amp=True) if g["l"] else ""
        rows.append((a, t, l, g["n"], g["first"], g["last"], g["y"], gk))
    rows.sort(key=lambda r: (fold(r[0]).lower(), fold(r[1]).lower()))

    artists, aidx, labels, lidx, songs = [], {}, [], {}, []
    for a, t, l, n, first, last, y, gk in rows:
        if a not in aidx:
            aidx[a] = len(artists); artists.append(a)
        if l not in lidx:
            lidx[l] = len(labels); labels.append(l)
        yc = ",".join(f"{yy - 1998}:{c}" for yy, c in sorted(y.items()))
        misc = 1 if (MISC.search(a + " | " + t) or SHOW.search(a) or SHOW_T.search(t)
                     or (re.search(r"(?i)\bcountdown\s*$|rock awards|rocktober", a) and not re.search(r"(?i)\bon countdown", a))) else 0
        sid = hashlib.sha1("\x1f".join(gk).encode("utf-8")).hexdigest()[:12]
        songs.append([aidx[a], t, lidx[l], n, int(first.replace("-", "")), int(last.replace("-", "")), yc, misc, sid])

    ridx = {r[7]: i for i, r in enumerate(rows)}
    tracks, ranks = collections.defaultdict(list), collections.defaultdict(list)
    for k, pi, rank in zip(play_key, play_page, play_rank):
        if rank:   # [position in the running order, chart number] (+ 1 when it's an ARIA Top 50: the on-screen Top 50 look)
            ranks[pi].append([len(tracks[pi])] + (rank if isinstance(rank, list) else [rank]))
        tracks[pi].append(ridx[k])
    lists = []
    for pi, p in enumerate(pls):
        if not tracks[pi]:
            continue
        sp = p.get("sp")
        lists.append([int(p["date"].replace("-", "")), p.get("title") or "", p.get("url") or "", tracks[pi],
                      re.sub(r"\bAria\b", "ARIA", sp[1]) if sp and sp[1] else "", kind_of(sp, p["date"])]
                     + ([ranks[pi] or 0] if ranks[pi] or p.get("credit") else [])
                     + ([p["credit"]] if p.get("credit") else []))   # [7]: "Episode discovered by ..." for a recovered night
    lists.sort(key=lambda x: (x[0], x[1]))
    for l in lists:   # a plain chart show (Thursday "Charts", 11-20 songs) counts down to #1 too: its last 10 are 10..1
        if not l[5] and 11 <= len(l[3]) <= 20 and re.match(r"(?i)^(the\s+)?(rage\s+)?(top \d+\s+)?(music video\s+)?charts?$", (l[4] or "").strip()):
            while len(l) < 7:
                l.append(0)
            if not l[6]:
                l[6] = [[k, len(l[3]) - k] for k in range(len(l[3]) - 10, len(l[3]))]
    for li, (segs, top) in saturday_segments(lists, songs, artists).items():   # [8]: Saturday morning segments; top 10 as chart numbers
        l = lists[li]
        while len(l) < 7:
            l.append(0)
        if top and not l[6]:
            l[6] = top
        if segs:
            while len(l) < 8:
                l.append(0)
            l.append(segs)

    # upcoming: posted by the ABC but not aired yet; rows carry their own text + song id (they don't count as plays)
    upcoming = []
    for p in sorted([p for p in d["playlists"] if p["date"] > today] + d.get("upcoming", []),
                    key=lambda p: (p["date"], p.get("title") or "")):
        if p["date"] <= today:
            continue
        rr = []
        for r in upcoming_fixed(p)["rows"]:
            c = clean_row(r)
            if c:
                rank, a = split_rank(c[0])
                trank, title = split_title_rank(c[1])
                a, title = fix_typos(a, title)
                rank = rank or trank
                rr.append([styled(smart_case(a)), unclean(unmark(title)), c[2], song_id(a, title)] + ([rank] if rank else []))
        if rr:
            sp = p.get("sp")
            upcoming.append([int(p["date"].replace("-", "")), p.get("title") or "", p.get("url") or "", rr,
                             sp[1] if sp else "", kind_of(sp, p["date"])])

    yearly = collections.Counter(int(dt[:4]) for *_, dt in plays)
    meta = {"songs": len(rows), "plays": len(plays), "playlists": len(lists),
            "first": min(dt for *_, dt in plays), "last": max(dt for *_, dt in plays),
            "yearly": {y: yearly[y] for y in sorted(yearly)}, "updated": today, "upcoming": len(upcoming)}
    # broadcasts.json points at songs by their place in songs.json: both carry the same stamp, so the page can tell when a
    # browser has one old and one new copy (that put the wrong songs in playlists; owner, 29 Dec 2026)
    stamp = hashlib.sha1("\n".join(r[8] for r in songs).encode("utf-8")).hexdigest()[:12]
    with open(os.path.join(out_dir, "songs.json"), "w", encoding="utf-8") as fh:
        json.dump({"v": stamp, "meta": meta, "artists": artists, "labels": labels, "songs": songs}, fh, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(out_dir, "broadcasts.json"), "w", encoding="utf-8") as fh:
        json.dump({"v": stamp, "lists": lists, "upcoming": upcoming}, fh, ensure_ascii=False, separators=(",", ":"))
    return meta


if __name__ == "__main__":
    import sys
    m = build(load(), sys.argv[1] if len(sys.argv) > 1 else ROOT)
    print(json.dumps({k: v for k, v in m.items() if k != "yearly"}))
