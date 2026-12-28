"""Sort a dictionary's words into rough kinds and pick the once-used ones that are worth keeping and syncing.

Words an input method has seen only once are mostly things it learned by itself: fragments of sentences. An
input method composes those again by itself, so carrying them over only fills the dictionary (WeType starts
dropping words at 100,000). This tool keeps the ones a system word list does not have.

Kinds, from macOS's own Chinese segmenter and name tagger (everything stays on this Mac):

    lexicon   one token: a word the system's word list already has
    person    the whole word is tagged as a personal name
    place_org the whole word is tagged as a place or an organisation
    phrase    several tokens, every one of them a multi-character word
    glue      several tokens, the single characters among them all very common ones (的 是 不 我 ...)
    rare      several tokens with an uncommon single character: unknown to the system, often a term or a name
    mixed     contains letters, digits or punctuation

Picked from the once-used words:

    person, place_org   as above
    noun term           a `rare` word of 2-4 characters whose pieces are all tagged as nouns
    in-context          2-4 characters, tagged as a personal name inside a carrier sentence

usage: select_words.py plan              the words of the feed plan (feed.py plan); writes classes.json and
                                         subset.json into the state folder, for trim.py and `feed.py subset`
       select_words.py table WORDS.tsv   a table (import_words.py table, or backup.py's words.tsv); writes
                                         WORDS.kinds.tsv and WORDS.picked.tsv next to it, for `import_words.py --also`

Prints counts only. Before anything is written the system tagger is asked about a plain place name, a personal
name and a noun: a Mac whose Chinese language data does not answer would call every word glue.
"""
from wt import *

CJK = re.compile(r'^[\u4e00-\u9fff\u3400-\u4dbf]+$')


def tool(name, wordlist):
    """Run one of the small tagging helpers over the words, one per line."""
    text = '\n'.join(x.replace('\n', ' ').replace('\r', ' ') for x in wordlist) + '\n'
    out = subprocess.run([helper(name)], input=text, capture_output=True, encoding='utf-8', check=True).stdout.split('\n')
    if name == 'pos':
        assert out[0].startswith('schemes:'), 'the pos helper did not print its header line: rebuild the helpers with scripts/setup.sh'
        out = out[1:]
    assert len(out) >= len(wordlist), (name, len(out), len(wordlist))
    return out[:len(wordlist)]


def check_tagger():
    """The kinds are only as good as the system's Chinese language data: make sure it answers at all."""
    tok = tool('tok', ['北京', '李白'])
    pos = tool('pos', ['苹果'])
    ner = tool('ner', ['李白'])
    if not ('PlaceName' in tok[0] and 'PersonalName' in tok[1] and pos[0].endswith('/Noun') and '\tPe' in ner[0]):
        raise SystemExit('the system\'s Chinese tagger does not recognise a plain place name, personal name or noun '
                         'on this Mac, so the kinds cannot be trusted. Nothing was written.')


def classify(wordlist):
    """The kind of every word. The 120 most frequent single-character tokens of the list count as glue."""
    parsed = []
    singles = collections.Counter()
    for word, line in zip(wordlist, tool('tok', wordlist)):
        _n, lens, tags = (line.split('\t') + ['', ''])[:3]
        lens = [int(x) for x in lens.split(',') if x]
        tags = [t for t in tags.split(',') if t]
        pos = 0
        toks = []
        for n in lens:
            toks.append(word[pos:pos + n])
            pos += n
        for t in toks:
            if len(t) == 1:
                singles[t] += 1
        parsed.append((word, toks, tags))
    common = {c for c, _n in singles.most_common(120)}
    kinds = []
    for word, toks, tags in parsed:
        whole = [t for t in tags if t.endswith(':%d' % len(word))]
        if not CJK.match(word):
            kind = 'mixed'
        elif len(toks) == 1:
            kind = 'lexicon'
        elif whole and whole[0].startswith('PersonalName'):
            kind = 'person'
        elif whole and whole[0].startswith(('PlaceName', 'OrganizationName')):
            kind = 'place_org'
        elif all(len(t) >= 2 for t in toks):
            kind = 'phrase'
        elif all(t in common for t in toks if len(t) == 1):
            kind = 'glue'
        else:
            kind = 'rare'
        kinds.append(kind)
    return kinds


def pick(wordlist, kinds, once):
    """{position: reason} for the once-used words (positions in `once`) worth keeping."""
    chosen = {}
    for i in once:
        if kinds[i] in ('person', 'place_org'):
            chosen[i] = kinds[i]
    rare = [i for i in once if kinds[i] == 'rare' and 2 <= len(wordlist[i]) <= 4]
    for i, line in zip(rare, tool('pos', [wordlist[i] for i in rare])):
        tags = [t.rsplit('/', 1)[1] for t in line.split(' ') if '/' in t]
        if tags and all(t == 'Noun' for t in tags):
            chosen.setdefault(i, 'noun term')
    rest = [i for i in once if kinds[i] in ('rare', 'glue', 'phrase') and 2 <= len(wordlist[i]) <= 4 and i not in chosen]
    for i, line in zip(rest, tool('ner', [wordlist[i] for i in rest])):
        cols = line.split('\t')
        if len(cols) == 3 and cols[1] == 'Pe':
            chosen[i] = 'in-context'
    return chosen


def report(name, kinds, lengths):
    c = collections.Counter(kinds)
    tot = sum(c.values()) or 1
    print(name, sum(c.values()), ' '.join('%s %d (%.0f%%)' % (k, v, 100 * v / tot) for k, v in c.most_common()))
    by = collections.defaultdict(collections.Counter)
    for k, n in zip(kinds, lengths):
        by[k][min(n, 6)] += 1
    for k in ('person', 'place_org', 'rare', 'lexicon', 'phrase', 'glue'):
        if by[k]:
            print('   %-9s by length (6 = 6 or more): %s' % (k, sorted(by[k].items())))


def from_plan():
    state = state_dir()
    plan, marks = load_plan()
    check_tagger()
    rows = [(i, val[REC:].decode('utf8')) for i, (kind, _key, val) in enumerate(plan) if kind == 0x80]
    wordlist = [x for _i, x in rows]
    kinds = classify(wordlist)
    once = [j for j, (i, _w) in enumerate(rows) if i >= marks['stage1']]
    res = {'once': [], 'multi': []}
    for j, (i, word) in enumerate(rows):
        res['once' if i >= marks['stage1'] else 'multi'].append((i, kinds[j], len(word)))
    for name in ('multi', 'once'):
        report(name, [k for _i, k, _n in res[name]], [n for _i, _k, n in res[name]])
    chosen = pick(wordlist, kinds, once)
    indices = sorted(rows[j][0] for j in chosen)
    counts = dict(collections.Counter(chosen.values()))
    # both files at the end and together: trim.py needs the two of them, made in one go for one plan
    save_json(state / 'classes.json', dict(plan=marks['id'], **res))
    save_json(state / 'subset.json', dict(plan=marks['id'], indices=indices, counts=counts))
    print('once-used words:', len(once), '| picked:', len(indices), counts)
    print('picked by length (6 = 6 or more):', sorted(collections.Counter(min(len(wordlist[j]), 6) for j in chosen).items()))
    print('written:', state / 'classes.json', 'and', state / 'subset.json')


def read_table(path):
    """Rows of a words table, whatever the order of its columns: [(word, pinyin with spaces, count)]."""
    rows = []
    with open(path, encoding='utf-8-sig') as fh:
        header = fh.readline().rstrip('\r\n').split('\t')
        missing = [c for c in ('word', 'pinyin', 'count') if c not in header]
        if missing:
            raise SystemExit('%s is not a words table: no column %s' % (path, ', '.join(missing)))
        iw, ip, ic = (header.index(c) for c in ('word', 'pinyin', 'count'))
        for line in fh:
            parts = line.rstrip('\r\n').split('\t')
            if len(parts) > max(iw, ip, ic) and parts[iw]:
                try:
                    n = int(parts[ic] or 0)
                except ValueError:
                    n = 0
                rows.append((parts[iw], parts[ip], n))
    return rows


def from_table(path):
    path = Path(path)
    rows = read_table(path)
    check_tagger()
    wordlist = [r[0] for r in rows]
    kinds = classify(wordlist)
    once = [j for j, r in enumerate(rows) if r[2] == 1]     # never-used rows (count 0) are not imported at all
    report('used twice or more', [kinds[j] for j, r in enumerate(rows) if r[2] > 1], [len(r[0]) for r in rows if r[2] > 1])
    report('used once', [kinds[j] for j in once], [len(wordlist[j]) for j in once])
    chosen = pick(wordlist, kinds, once)
    kinds_path = path.with_suffix('.kinds.tsv')
    picked_path = path.with_suffix('.picked.tsv')
    with open(kinds_path, 'w', encoding='utf-8') as fh:
        fh.write('word\tpinyin\tcount\tkind\n')
        for (word, py, n), kind in zip(rows, kinds):
            fh.write('%s\t%s\t%d\t%s\n' % (word, py, n, kind))
    with open(picked_path, 'w', encoding='utf-8') as fh:
        fh.write('word\tpinyin\tcount\treason\n')
        for j in sorted(chosen):
            fh.write('%s\t%s\t%d\t%s\n' % (rows[j][0], rows[j][1], rows[j][2], chosen[j]))
    for p in (kinds_path, picked_path):
        p.chmod(0o600)
    print('once-used words:', len(once), '| picked:', len(chosen), dict(collections.Counter(chosen.values())))
    print('written:', kinds_path, 'and', picked_path)


if __name__ == '__main__':
    if len(sys.argv) == 2 and sys.argv[1] == 'plan':
        from_plan()
    elif len(sys.argv) == 3 and sys.argv[1] == 'table':
        from_table(sys.argv[2])
    else:
        raise SystemExit(__doc__)
