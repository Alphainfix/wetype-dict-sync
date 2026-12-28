"""Back up the WeType user dictionary: the raw folder plus portable tables anyone can read.

Into the target folder (which must not exist yet):

    raw/userDict        the complete live userDict folder, copied while the input method is stopped for a moment
                        (it also holds this Mac's sync state for the account: for restoring here, not for sharing)
    words.jsonl         every word, in imefuse's neutral format (`imefuse.dict v1`): word, pinyin, times used, last use
    words.tsv           the same as a table (word, pinyin, count, last_used, source)
    word-pairs.tsv      the word pairs (which word tends to follow which)
    index-only.tsv      words only the pronunciation index still knows (WeType's own clean-up removed the rest)
    README.md           what is what, in Chinese
    SHA256SUMS.txt

A `!v2u!` value can hold several words that share one pinyin key; they are all decoded here (imefuse's own
exporter reads one per key).

Do this while WeType is still a version with a plain dictionary: later versions keep it encrypted and these
tools cannot read that. The backup holds what you typed, names included: treat it as private.

usage: backup.py <target folder>                               back up the live dictionary
       backup.py <target folder> --from <copy of userDict/v5>  tables from a copy (no raw folder, nothing stopped)

Prints counts only.
"""
import hashlib

from wt import *
from imefuse import canonical


def load(v5):
    """({(pinyin, word): (count, time)}, {(first, pinyin, second): (count, time)}, {(pinyin, word)} of the index)."""
    kv = reader.read_db(dbdir(v5))
    table, pairs, index = {}, {}, set()
    for k, v in kv.items():
        if k.startswith(WORD):
            for word, total, stamp, _full, _short, _rec in words(v):
                table[(k[len(WORD):].decode('utf8', 'replace'), word)] = (total, stamp)
        elif k.startswith(PAIR):
            parts = k[len(PAIR):].split(b'\x7f', 2)
            if len(parts) != 3:
                continue
            a, py, b = parts
            n, t = struct.unpack_from('<II', unwrap(v), 0)
            pairs[(a.decode('utf8', 'replace'), py.decode('utf8', 'replace'), b.decode('utf8', 'replace'))] = (n, t)
        elif k.startswith(INDEX) and b'\x01' in k:
            py, word = k[len(INDEX):].split(b'\x01', 1)
            index.add((py.decode('utf8', 'replace'), word.decode('utf8', 'replace')))
    return table, pairs, index


def main():
    args = sys.argv[1:]
    src = None
    if '--from' in args:
        i = args.index('--from')
        src = Path(args[i + 1]).resolve()
        del args[i:i + 2]
    if len(args) != 1:
        raise SystemExit(__doc__)
    target = Path(args[0]).resolve()
    assert not target.exists(), 'the target folder already exists'
    assert not is_live(target), 'the target must be outside WeType\'s own folder'
    if src is None:
        check_ready()
        if voice_busy():
            raise Busy('a voice input is being recorded: try again when it is finished')
    else:
        assert (src / 'db_path.conf').is_file(), 'not a userDict/v5 folder: %s' % src
    os.umask(0o077)
    target.mkdir(parents=True)
    stamp = time.strftime('%Y-%m-%d %H:%M:%S')
    if src is None:
        (target / 'raw').mkdir()
        try:
            src = copy_live(target / 'raw/userDict')
        except BaseException:
            # nothing was copied (not the moment, or interrupted): do not leave an empty backup behind
            for leftover in (target / 'raw', target):
                if leftover.is_dir() and not any(leftover.iterdir()):
                    leftover.rmdir()
            raise
        time.sleep(1.5)
        try:
            poke()
        except (SystemExit, Exception):  # noqa: BLE001
            pass
    table, pairs, index = load(src)
    index_only = sorted(index - set(table))

    records = [dict(w=word, py=py.replace(',', ' '), n=n, raw=n, t=t, kind='user', src='wetype') for (py, word), (n, t) in table.items()]
    records.sort(key=lambda r: (-r['n'], -r['t'], r['py'], r['w']))
    header = canonical.make_header('wetype', str(version()[0]), len(records))
    canonical.write_jsonl(target / 'words.jsonl', header, records)
    canonical.write_tsv(target / 'words.tsv', records)
    with open(target / 'word-pairs.tsv', 'w', encoding='utf-8') as fh:
        fh.write('first\tfirst_pinyin\tsecond\tcount\tlast_used\n')
        for (a, py, b), (n, t) in sorted(pairs.items(), key=lambda x: (-x[1][0], -x[1][1], x[0])):
            fh.write('%s\t%s\t%s\t%d\t%d\n' % (a, py.replace(',', ' '), b, n, t))
    with open(target / 'index-only.tsv', 'w', encoding='utf-8') as fh:
        fh.write('word\tpinyin\n')
        for py, word in index_only:
            fh.write('%s\t%s\n' % (word, py.replace(',', ' ')))

    # read the exports back the way imefuse would
    h2, r2 = canonical.read_jsonl(target / 'words.jsonl')
    assert h2['count'] == len(r2) == len(records), 'the export does not read back'
    assert len({canonical.merge_key(r) for r in r2}) == len(r2), 'duplicate entries in the export'
    _h3, r3 = canonical.read_tsv(target / 'words.tsv')
    assert {canonical.merge_key(r) for r in r3} == {canonical.merge_key(r) for r in r2}, 'the table and the jsonl differ'

    twice = sum(1 for r in records if r['n'] >= 2)
    stats = dict(stamp=stamp, version=version()[0], words=len(records), twice=twice, once=len(records) - twice,
                 pairs=len(pairs), index_only=len(index_only),
                 raw='| `raw/userDict/` | 备份那一刻词库文件夹的原样拷贝（拷贝时输入法停了大约一秒，文件是完整的）。里面还有这台电脑的同步状态，只用来在本机恢复 |\n' if (target / 'raw').exists() else '')
    (target / 'README.md').write_text(README.format(**stats), encoding='utf-8')
    lines = []
    for p in sorted(target.rglob('*')):
        if p.is_file() and p.name != 'SHA256SUMS.txt':
            lines.append('%s  %s' % (hashlib.sha256(p.read_bytes()).hexdigest(), p.relative_to(target)))
    (target / 'SHA256SUMS.txt').write_text('\n'.join(lines) + '\n')
    for p in target.rglob('*'):
        p.chmod(0o700 if p.is_dir() else 0o600)
    target.chmod(0o700)
    for k in ('stamp', 'version', 'words', 'twice', 'once', 'pairs', 'index_only'):
        print('%-12s %s' % (k, stats[k]))
    print('written to', target)


README = """# 微信输入法词库备份

备份时间：{stamp}（电脑上的微信输入法 {version}）

## 里面有什么

| 文件 | 内容 |
|---|---|
| `words.jsonl` | 全部词，{words} 个。imefuse 的通用格式，一行一个词：词、拼音、使用次数、最后使用时间 |
| `words.tsv` | 同一份内容的表格版，文本编辑器或表格软件都能打开 |
| `word-pairs.tsv` | 词对（哪个词后面常接哪个词），{pairs} 条 |
| `index-only.tsv` | 词库里只剩读音索引的词，{index_only} 个：输入法自己清理时删掉了词、留下了索引 |
{raw}| `SHA256SUMS.txt` | 每个文件的校验值 |

{words} 个词里，用过两次以上的 {twice} 个，只用过一次的 {once} 个。

## 以后怎么用

- **原样恢复**（同一台电脑、同样是明文词库的版本）：用本工具的 `restore.py <这个文件夹>/raw/userDict`。它会停一下
  输入法，把现在的词库挪到一边（不删），再把这份放回去。新版本的词库是加密的，不能这样恢复。
- **导进别的输入法或别的电脑**：`words.jsonl` 是 imefuse（https://github.com/panda-z519/imefuse）的通用格式，
  可以用它导入；`words.tsv` 也可以交给本工具的 `import_words.py`。
- `words.tsv` 的列：`word`（词）、`pinyin`（拼音，空格分开）、`count`（使用次数）、`last_used`（最后使用时间，Unix 秒）、`source`。

这份备份里是你自己打过的词，包括人名，属于私人数据，不要随手发给别人或传到网上。
"""


if __name__ == '__main__':
    main()
