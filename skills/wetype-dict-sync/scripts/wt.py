"""Shared helpers for the WeType (微信输入法) dictionary tools.

Scope: macOS, WeType 3.0.3. That version keeps the user dictionary as a plain LevelDB in
~/Library/Application Support/WeType/userDict/v5/<id>/ ; newer versions encrypt it (references/versions.md).

Reading never changes anything. The writers take an explicit dictionary folder and are meant to be called inside
`engine_down()`: the input method stopped and the dictionary's LOCK file held. Only one of these tools works on the
dictionary at a time (a lock file in the state folder).

The safety checks are `assert` statements, so the tools refuse to run under `python -O`. End a running tool with
Ctrl-C, a plain `kill`, or the STOP file of feed.py: it then starts the input method again on its way out.
`kill -9` gives it no chance to.

Environment:
    WETYPE_SYNC_HOME   state folder of these tools (default ~/.wetype-dict-sync): plan, positions, log, helpers
    WETYPE_DATA        WeType's data folder (default ~/Library/Application Support/WeType)

The LevelDB reader, the WriteBatch encoder and its checksum, WeType's value shift, the Sogou dictionary parser
and the neutral table format come from imefuse (MIT); the modules used are in vendor/imefuse, copied unchanged
(vendor/NOTICE.md). These tools download nothing.

The other scripts do `from wt import *`, so everything public here is part of their namespace.
"""
import bisect
import collections
import contextlib
import fcntl
import json
import os
import plistlib
import re
import signal
import struct
import subprocess
import sys
import time
import traceback
from pathlib import Path

if not __debug__:
    raise SystemExit('run these tools without -O / PYTHONOPTIMIZE: their safety checks are assert statements')

HOME = Path(os.environ.get('WETYPE_SYNC_HOME') or '~/.wetype-dict-sync').expanduser()
BASE = Path(os.environ.get('WETYPE_DATA') or Path.home() / 'Library/Application Support/WeType')
APP = next((p for p in ('/Library/Input Methods/WeType.app', str(Path.home() / 'Library/Input Methods/WeType.app'))
            if Path(p, 'Contents/Info.plist').is_file()), '/Library/Input Methods/WeType.app')
LIVE = BASE / 'userDict/v5'
SETTINGS = BASE / 'mmkv/wetype.settings'
BIN = HOME / 'bin'
SUPPORTED = ('3.0.3',)
BUNDLE_ID = 'com.tencent.inputmethod.wetype'
UPDATE_OK = 'update-off-confirmed'      # in the state folder: the user looked, automatic update shows off


_VENDOR = Path(__file__).resolve().parent / 'vendor'
if not (_VENDOR / 'imefuse/leveldb/reader.py').is_file():
    raise SystemExit('the imefuse modules that come with these tools are missing from %s: install the skill again' % _VENDOR)
os.environ.pop('IMEFUSE_HOME', None)    # imefuse would read it as a stand-in home folder; these tools use the real one
sys.path.insert(1, str(_VENDOR))        # after the scripts' own folder, so nothing in there shadows them
from imefuse.leveldb import reader, writer  # noqa: E402
from imefuse.adapters import wetype as w  # noqa: E402

# key namespaces of the dictionary
WORD = b'!v2u!'                 # !v2u!<pinyin, comma-separated>           -> one or more word records
INDEX = b'!u_d_v_p!'            # !u_d_v_p!<pinyin>\x01<word>              -> 65-byte pronunciation-index record
PREFIX = b'!user_prefix2!'      # !user_prefix2!<word>                     -> count, time
PAIR = b'!user_bigram2!'        # !user_bigram2!<first>\x7f<pinyin>\x7f<second> -> count, time
EN = b'!en_fe!'                 # !en_fe!<English word>
ENV = b'!env2!'                 # !env2!<lower-case English word>
ACT = b'!dcact!'                # queued sync actions, keyed by big-endian id
HEAD = b'!dcsc!CurrentInfoV3'   # the sync head
META = ACT + bytes(8)           # the action recorder's counter: (0, highest id handed out)
KINDS = {0x80: WORD, 0x9d: INDEX, 0x85: PREFIX, 0x83: PAIR}     # action kind -> namespace it writes
MAGIC = 0xa55aa55a
REC = 51                        # bytes of a word record before the word itself
BLOCK = 32768


class Later(SystemExit):
    """This is not the moment, and nothing was changed: try again shortly.

    Left uncaught it ends the command with its one-line message (exit status 1); the long-running loops of
    feed.py catch it, wait and try again."""


class Busy(Later):
    """The input method must not be restarted right now (a voice input is being recorded)."""


class Torn(Later):
    """The dictionary's write-ahead log ends in an incomplete record (the input method was killed in the middle
    of a write). The input method repairs that itself when it starts; these tools never cut the live log."""


def hide_ids(text):
    """Long numbers (the dictionary folder's name is an account-bound id) do not belong in output or logs."""
    return re.sub(r'\d{12,}', '<id>', str(text))


def _hide_cjk(text):
    """Chinese characters are taken out of the text, along with long numbers."""
    return re.sub(r'[\u3400-\u4dbf\u4e00-\u9fff]+', '<...>', hide_ids(text))


_BYTES = re.compile(r"""(?<![A-Za-z0-9_])b(['"])(?:\\.|(?!\1).)+\1""")
_ESCAPES = re.compile(r'(?:\\x[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8})+')


def hide_words(text):
    """For the text of an error nobody planned for: it may quote what it choked on, and that can be a word of
    the dictionary. Taken out of it: Chinese characters, bytes values (a record shown as text carries the word as
    escaped UTF-8 next to its pinyin), escaped characters, and long numbers."""
    return _hide_cjk(_ESCAPES.sub('<...>', _BYTES.sub("b'<...>'", str(text))))


def _excepthook(tp, e, tb):
    try:
        text = hide_words(''.join(traceback.format_exception(tp, e, tb)))
    except Exception:  # noqa: BLE001
        text = 'error: %s (its text could not be shown safely)\n' % getattr(tp, '__name__', tp)
    sys.stderr.write(text)


sys.excepthook = _excepthook


def _on_signal(signum, _frame):
    raise SystemExit(128 + signum)      # unwind normally, so that the input method is started again on the way out


for _sig in (signal.SIGTERM, signal.SIGHUP):
    if signal.getsignal(_sig) is not signal.SIG_IGN:        # nohup's "ignore" stays
        signal.signal(_sig, _on_signal)


@contextlib.contextmanager
def uninterrupted():
    """Ctrl-C and kill wait until the body is done (putting things back must not stop half-way)."""
    old = {sig: signal.signal(sig, signal.SIG_IGN) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


def state_dir():
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    return HOME


def version():
    """(version, build) of the installed app; ('not installed', '') when it is not there."""
    plist = Path(APP, 'Contents/Info.plist')
    if not plist.is_file():
        return ('not installed', '')
    try:
        info = plistlib.loads(plist.read_bytes())
        return info['CFBundleShortVersionString'], info['CFBundleVersion']
    except Exception as e:  # noqa: BLE001
        return ('?', hide_words(repr(e)))


def dbdir(v5):
    v5 = Path(v5)
    return v5 / (v5 / 'db_path.conf').read_text().strip()


def given_v5(path):
    """The dictionary folder inside a userDict/v5 folder named on the command line, or a plain refusal."""
    path = Path(path)
    if not (path / 'db_path.conf').is_file():
        raise SystemExit('%s is not a userDict/v5 folder (there is no db_path.conf in it)' % hide_ids(str(path)))
    return dbdir(path)


def _chain(path):
    """File identities of a path and of every folder above it (parts that do not exist are left out)."""
    out = []
    for q in (path, *path.parents):
        try:
            st = os.stat(q)
            out.append((st.st_dev, st.st_ino))
        except OSError:
            pass
    return out


def is_live(path):
    """True when the path is WeType's data folder, lies inside it, or holds it. Compared by file identity, so
    another spelling of the same place (a symlink, /System/Volumes/Data/...) counts as well."""
    path, base = Path(path).resolve(), BASE.resolve()
    if path == base or base in path.parents or path in base.parents:
        return True
    mine, theirs = _chain(path), _chain(base)
    return bool(theirs) and base.exists() and (theirs[0] in mine or (path.exists() and mine[0] in theirs))


def is_keepsake(v5):
    """True for a dictionary copy that must stay as it is: the feed plan's snapshot, or a backup's raw folder."""
    v5 = Path(v5).resolve()
    snap = HOME / 'snapshot'
    if snap.exists() and _chain(snap.resolve())[0] in _chain(v5):
        return True
    return v5.parent.parent.name == 'raw' and (v5.parent.parent.parent / 'SHA256SUMS.txt').is_file()


def take_opts(args, **defaults):
    """Split a command's arguments into options and the rest. `defaults` maps option names (underscores for the
    dashes) to defaults: a value is converted to the default's type (kept as text for None), False makes a flag."""
    out, rest = dict(defaults), []
    i = 0
    while i < len(args):
        a = args[i]
        if not a.startswith('--'):
            rest.append(a)
            i += 1
            continue
        name = a[2:].replace('-', '_')
        if name not in defaults:
            raise SystemExit('unknown option %s' % a)
        if defaults[name] is False:
            out[name] = True
            i += 1
            continue
        if i + 1 >= len(args):
            raise SystemExit('%s needs a value' % a)
        try:
            out[name] = args[i + 1] if defaults[name] is None else type(defaults[name])(args[i + 1])
        except ValueError:
            raise SystemExit('%s: not a usable value: %s' % (a, args[i + 1])) from None
        i += 2
    return out, rest


def cat(k):
    """Namespace name of a key ('v2u', 'u_d_v_p', ...)."""
    return k.split(b'!')[1].decode() if k.startswith(b'!') and k.count(b'!') >= 2 else '?'


def ts(ms):
    return time.strftime('%H:%M:%S', time.localtime(ms / 1000)) if ms else '-'


# --- value framing and records ----------------------------------------------------------------

def wrap(d):
    """Stored form of a value: the bytes shifted by imefuse's wetype codec, then length and a magic number."""
    return w.encode(d) + struct.pack('<II', len(d), MAGIC)


def unwrap(v):
    n, magic = struct.unpack_from('<II', v, len(v) - 8)
    assert magic == MAGIC and n == len(v) - 8, 'frame'
    return w.decode(v[:-8])


def words(v):
    """Entries of one !v2u! value: (word, total, stamp, full, short, raw_record).

    A record is 51 bytes and then the word in UTF-8: [1:3] word length in bytes, [3:7] times used, [7:11] last use
    (unix seconds), [11:15] of those typed with full pinyin, [15:19] typed by initials, [35:39] a float weight.
    """
    raw = unwrap(v)
    p = 0
    out = []
    while p < len(raw):
        wl = struct.unpack_from('<H', raw, p + 1)[0]
        word = raw[p + REC:p + REC + wl].decode('utf8')
        total, stamp, full, short = struct.unpack_from('<4I', raw, p + 3)
        out.append((word, total, stamp, full, short, raw[p:p + REC + wl]))
        p += REC + wl
    assert p == len(raw)
    return out


def word_table(kv):
    """{(pinyin bytes, word): raw record} of every word in a dictionary read with reader.read_db."""
    out = {}
    for k, v in kv.items():
        if k.startswith(WORD):
            for r in words(v):
                out[(k[len(WORD):], r[0])] = r[5]
    return out


def parse_action(raw):
    """op u8 | keylen u16 | key | vallen u16 | value | msg_id u64 | kind u16 (all little-endian)."""
    op = raw[0]
    kl = struct.unpack_from('<H', raw, 1)[0]
    key = raw[3:3 + kl]
    p = 3 + kl
    vl = struct.unpack_from('<H', raw, p)[0]
    val = raw[p + 2:p + 2 + vl]
    p += 2 + vl
    mid, kind = struct.unpack_from('<QH', raw, p)
    assert p + 10 == len(raw), ('tail', len(raw) - p - 10)
    return op, key, val, mid, kind


def build_action(op, key, val, mid, kind):
    return bytes([op]) + struct.pack('<H', len(key)) + key + struct.pack('<H', len(val)) + val + struct.pack('<QH', mid, kind)


def act_key(mid):
    return ACT + struct.pack('>Q', mid)


def head_fields(raw):
    """The u64 slots of the 3.0.3 sync head (at least 224 bytes: numbered slots first, strings after them).

    1 pull position (the group's batch counter), 2 highest own action id the server took, 5/7 last push OK/tried,
    6/8 last pull OK/tried, 9/10 full upload OK/tried, 11/12 full download OK/tried, 13/14 group info OK/tried,
    15 oldest batch the server still keeps, 17 flags. Times are unix milliseconds.
    Never print anything past slot 17: the string part can hold a temporary upload address.
    """
    return list(struct.unpack_from('<%dQ' % (len(raw) // 8), raw, 0))


# --- LevelDB bookkeeping: strict WAL walk, MANIFEST, point lookups, appends ---------------------

def _varint(buf, pos):
    return reader._varint(buf, pos)


def wal_scan(path):
    """Walk a log-format file strictly. Returns (records, clean_end, size).

    clean_end is the offset just after the last complete, checksum-valid logical record;
    anything after it is a torn tail that LevelDB itself would ignore.
    """
    data = Path(path).read_bytes()
    pos = 0
    clean = 0
    pending = None
    out = []
    while pos < len(data):
        left = BLOCK - pos % BLOCK
        if left < 7:
            if data[pos:pos + left].strip(b'\0'):
                break
            pos += left
            if pending is None:
                clean = pos
            continue
        if pos + 7 > len(data):
            break
        crc, length, rtype = struct.unpack_from('<IHB', data, pos)
        if rtype == 0 and length == 0 and crc == 0:
            if data[pos:pos + left].strip(b'\0'):
                break
            pos += left
            if pending is None and pos <= len(data):
                clean = pos
            continue
        chunk = data[pos + 7:pos + 7 + length]
        if 7 + length > left or len(chunk) < length or writer.crc32c.masked(bytes([rtype]) + chunk) != crc:
            break
        pos += 7 + length
        if rtype == 1:
            out.append(chunk)
            pending = None
            clean = pos
        elif rtype == 2:
            pending = chunk
        elif rtype == 3 and pending is not None:
            pending += chunk
        elif rtype == 4 and pending is not None:
            out.append(pending + chunk)
            pending = None
            clean = pos
        else:
            break
    return out, min(clean, len(data)), len(data)


def manifest(d):
    """Replay the MANIFEST: live tables {number: (level, size, smallest, largest)} and counters."""
    d = Path(d)
    recs, clean, size = wal_scan(d / (d / 'CURRENT').read_text().strip())
    info = dict(comparator=None, log_number=0, prev_log=0, next_file=0, last_seq=0, files={})
    for rec in recs:
        p = 0
        while p < len(rec):
            tag, p = _varint(rec, p)
            if tag == 1:
                n, p = _varint(rec, p)
                info['comparator'] = rec[p:p + n]
                p += n
            elif tag == 2:
                info['log_number'], p = _varint(rec, p)
            elif tag == 9:
                info['prev_log'], p = _varint(rec, p)
            elif tag == 3:
                info['next_file'], p = _varint(rec, p)
            elif tag == 4:
                info['last_seq'], p = _varint(rec, p)
            elif tag == 5:
                _lvl, p = _varint(rec, p)
                n, p = _varint(rec, p)
                p += n
            elif tag == 6:
                _lvl, p = _varint(rec, p)
                num, p = _varint(rec, p)
                info['files'].pop(num, None)
            elif tag == 7:
                lvl, p = _varint(rec, p)
                num, p = _varint(rec, p)
                sz, p = _varint(rec, p)
                n, p = _varint(rec, p)
                small = rec[p:p + n]
                p += n
                n, p = _varint(rec, p)
                large = rec[p:p + n]
                p += n
                info['files'][num] = (lvl, sz, small, large)
            else:
                raise ValueError('manifest tag %d' % tag)
    return info


_index_cache = {}


def _table_index(path):
    st = os.stat(path)
    ck = (str(path), st.st_size, st.st_mtime_ns)
    hit = _index_cache.get(ck)
    if hit is None:
        with open(path, 'rb') as fh:
            fh.seek(st.st_size - 48)
            footer = fh.read(48)
            assert struct.unpack_from('<Q', footer, 40)[0] == reader.TABLE_MAGIC, 'table magic'
            p = 0
            _a, p = _varint(footer, p)
            _b, p = _varint(footer, p)
            io, p = _varint(footer, p)
            isz, p = _varint(footer, p)
            seps, handles = [], []
            for k, v in reader._iter_block(reader._read_block(fh, io, isz)):
                q = 0
                off, q = _varint(v, q)
                sz, q = _varint(v, q)
                seps.append(k[:-8])
                handles.append((off, sz))
        hit = _index_cache[ck] = (seps, handles)
    return hit


def table_get(path, ukey):
    """Every stored version of one user key in one table: [(seq, type, value)]."""
    seps, handles = _table_index(path)
    i = bisect.bisect_left(seps, ukey)
    out = []
    with open(path, 'rb') as fh:
        while i < len(handles):
            last = None
            for ik, v in reader._iter_block(reader._read_block(fh, *handles[i])):
                uk, seq, typ = reader._parse_internal_key(ik)
                last = uk
                if uk == ukey:
                    out.append((seq, typ, v))
            if last != ukey:
                break
            i += 1
    return out


def db_get(d, keys):
    """Newest value of each key (None when absent or deleted): WAL first, then only tables whose range holds it."""
    d = Path(d)
    keys = list(keys)
    want = set(keys)
    best = {}
    for log in logs(d):
        for seq, typ, k, v in reader.read_log(log):
            if k in want and (k not in best or seq >= best[k][0]):
                best[k] = (seq, typ, v)
    for num, (lvl, sz, small, large) in manifest(d)['files'].items():
        path = d / ('%06d.ldb' % num)
        for k in keys:
            if small[:-8] <= k <= large[:-8]:
                for seq, typ, v in table_get(path, k):
                    if k not in best or seq > best[k][0]:
                        best[k] = (seq, typ, v)
    return {k: (best[k][2] if k in best and best[k][1] == 1 else None) for k in keys}


def last_seq(d):
    """Highest sequence number the DB has handed out (MANIFEST counter and every WAL batch)."""
    d = Path(d)
    hi = manifest(d)['last_seq']
    for log in logs(d):
        for rec in wal_scan(log)[0]:
            seq, count = struct.unpack_from('<QI', rec, 0)
            hi = max(hi, seq + count - 1)
    return hi


def wal_append(log_path, seq, entries):
    """Append one WriteBatch as correctly check-summed FULL/FIRST/MIDDLE/LAST fragments.

    entries: [(key, value)], value None deletes the key.
    """
    payload = writer.encode_batch(seq, entries)
    with open(log_path, 'ab') as stream:
        pos = stream.tell()
        first = True
        while payload:
            free = BLOCK - pos % BLOCK
            if free < 7:
                stream.write(bytes(free))
                pos += free
                continue
            chunk, payload = payload[:free - 7], payload[free - 7:]
            kind = (2 if payload else 1) if first else (3 if payload else 4)
            stream.write(struct.pack('<IHB', writer.crc32c.masked(bytes([kind]) + chunk), len(chunk), kind) + chunk)
            pos += 7 + len(chunk)
            first = False
        stream.flush()
        os.fsync(stream.fileno())


def logs(d):
    """The dictionary's write-ahead logs, oldest first (by number, not by name)."""
    return sorted(Path(d).glob('*.log'), key=lambda p: (int(p.stem) if p.stem.isdigit() else -1, p.name))


def newest_log(d, cut_tail=False):
    """The write-ahead log to append to. Returns (path, records in it, bytes cut off).

    A log that ends in an incomplete record raises Torn, unless `cut_tail` is set: then the incomplete tail is
    cut off, which is what LevelDB itself ignores. Only do that to a copy. The live log is left to the input
    method, which writes a fresh one when it starts."""
    found = logs(d)
    assert found, 'no write-ahead log'
    target = found[-1]
    recs, clean, size = wal_scan(target)
    if clean != size:
        if not cut_tail:
            raise Torn('the dictionary\'s log ends in an incomplete record (%d bytes); nothing was written. The '
                       'input method repairs that when it starts: try again in a moment '
                       '(references/troubleshooting.md).' % (size - clean))
        with open(target, 'r+b') as fh:
            fh.truncate(clean)
    return target, len(recs), size - clean


@contextlib.contextmanager
def appending(target):
    """If the body raises, cut the log back to the length it had: a batch that did not verify is never left for
    the input method to find."""
    size = Path(target).stat().st_size
    try:
        yield
    except BaseException:
        with uninterrupted(), open(target, 'r+b') as fh:
            fh.truncate(size)
            fh.flush()
            os.fsync(fh.fileno())
        raise


def write_ops(d, ops, batch=4000, cut_tail=False):
    """Append many writes to the dictionary's log, a batch at a time, and read the log back.

    Returns (number of batches, bytes the log grew by). `cut_tail`: see newest_log (copies only)."""
    target, before, _cut = newest_log(d, cut_tail)
    start = target.stat().st_size
    done = 0
    seq = last_seq(d) + 1
    with appending(target):
        for i in range(0, len(ops), batch):
            part = ops[i:i + batch]
            wal_append(target, seq, part)
            seq += len(part)        # LevelDB hands out one sequence number per write in a batch
            done += 1
        assert last_seq(d) == seq - 1, 'sequence numbers do not line up'
        recs2, clean2, size2 = wal_scan(target)
        assert clean2 == size2 and len(recs2) == before + done, 'the appended batches do not read back'
    return done, size2 - start


def expect_after(before, ops):
    """What a dictionary read before the writes must read as after them."""
    expect = dict(before)
    for k, v in ops:
        if v is None:
            expect.pop(k, None)
        else:
            expect[k] = v
    return expect


# --- the tools' own files in the state folder ----------------------------------------------------

def save_json(path, obj):
    path = Path(path)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(obj, indent=1))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def plan_id(plan):
    """A short fingerprint of the plan's records: every file that holds plan positions carries it."""
    import hashlib
    h = hashlib.sha256()
    for kind, key, val in plan:
        h.update(struct.pack('<BHH', kind, len(key), len(val)) + key + val)
    return h.hexdigest()[:16]


def load_plan():
    """(records, marks) of the feed plan in the state folder (feed.py plan writes it)."""
    import pickle
    path = HOME / 'plan.pickle'
    if not path.exists():
        raise SystemExit('no plan in %s yet: run `feed.py plan` first' % HOME)
    d = pickle.loads(path.read_bytes())     # written by feed.py into the 0700 state folder, nobody else's file
    if 'id' not in d['marks']:
        d['marks']['id'] = plan_id(d['plan'])
    return d['plan'], d['marks']


def plan_file(name, marks):
    """Content of a JSON state file that holds positions of the plan, or None when it is not there.

    A file written for another plan stops the tool: its positions would point at other words."""
    path = HOME / name
    if not path.exists():
        return None
    obj = json.loads(path.read_text())
    if obj.get('plan') != marks['id']:
        raise SystemExit('%s was written for another plan than the one now in %s. To start over on purpose run '
                         '`feed.py plan --reset` (the old files are moved aside, not deleted).' % (name, HOME))
    return obj


# --- WeType's settings store (MMKV), read-only --------------------------------------------------

def mmkv_pairs(body):
    """Every (key, value) pair of an MMKV body in file order; a later pair replaces an earlier one."""
    _hold, p = _varint(body, 0)
    out = []
    while p < len(body):
        kl, p = _varint(body, p)
        key = body[p:p + kl]
        p += kl
        vl, p = _varint(body, p)
        out.append((key, body[p:p + vl]))
        p += vl
    assert p == len(body), 'the settings store does not parse to its end'
    return out


def settings(tries=5):
    """{key: last stored value} of mmkv/wetype.settings (retried: the app may be in the middle of a write)."""
    err = None
    for _ in range(tries):
        try:
            raw = SETTINGS.read_bytes()
            size = struct.unpack_from('<I', raw, 0)[0]
            return dict(mmkv_pairs(raw[4:4 + size]))
        except (AssertionError, IndexError, struct.error, OSError) as e:
            err = e
            time.sleep(0.2)
    raise RuntimeError('cannot read WeType settings: %r' % (err,))


def switches(store=None):
    """The two sync switches this workflow needs (设置 → 跨设备 → 个人词库同步 / 常用语同步).

    True or False as stored; None when the settings file has no value for a switch (never touched: WeType's
    own default applies, and only the settings window can tell)."""
    store = settings() if store is None else store
    return {name: {b'\x01': True, b'\x00': False}.get(store.get(key)) for name, key in
            (('dictionary sync', b'DeviceSyncUserDictSync'), ('phrase sync', b'DeviceSyncHotwordSync'))}


def devices(store=None):
    """The linked devices as WeType lists them, without their account and device ids."""
    store = settings() if store is None else store
    v = store.get(b'DeviceSyncDeviceList')
    if not v:
        return []
    n, q = _varint(v, 0)
    out = []
    for item in json.loads(v[q:q + n].decode('utf8')):
        out.append(dict(name=item.get('name', ''), platform=item.get('platform', ''), client=item.get('client_version', ''),
                        is_self=str(item.get('is_self', '')).lower() == 'true', bound=int(item.get('bind_time') or 0)))
    return out


# --- the input method's process -----------------------------------------------------------------

def pids():
    p = subprocess.run(['/usr/bin/pgrep', '-x', '-u', str(os.getuid()), 'WeType'], capture_output=True, text=True)
    return [int(x) for x in p.stdout.split()]


def engine_pids():
    out = []
    for pid in pids():
        comm = subprocess.run(['/bin/ps', '-p', str(pid), '-o', 'comm='], capture_output=True, text=True).stdout.strip()
        if comm == APP + '/Contents/MacOS/WeType':
            out.append(pid)
    return out


def stop_engine():
    """Ask the input method to quit (SIGTERM, never SIGKILL: it must finish what it is writing). True once gone."""
    for pid in engine_pids():
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass                    # it went away by itself in between
    for _ in range(80):
        if not engine_pids():
            return True
        time.sleep(0.08)
    return False


def boot():
    """Start the input method. LaunchServices can refuse for a moment while the old process is still being
    reaped (error -600), so try a few times before giving up; never leave the Mac without the input method."""
    err = ''
    for attempt in range(8):
        r = subprocess.run(['/usr/bin/open', '-g', APP], capture_output=True, text=True)
        if r.returncode == 0:
            for _ in range(20):
                if engine_pids():
                    return
                time.sleep(0.1)
        err = (r.stderr or '').strip()
        if engine_pids():
            return
        time.sleep(0.5 + 0.5 * attempt)
    raise RuntimeError('could not start the input method: ' + err)


def helper(name):
    path = BIN / name
    if not path.is_file():
        raise SystemExit('helper %s is missing: run scripts/setup.sh (it compiles the Swift helpers into %s)' % (name, BIN))
    return str(path)


def poke(hold=0.6):
    """Give the engine an input session to start: a tiny text field takes keyboard focus for a moment.

    A freshly started engine runs its sync check when it gets its first input session. The session goes to
    whichever input source is selected at that moment, so this only wakes WeType while WeType is the one."""
    r = subprocess.run([helper('poke'), 'window', str(hold)], capture_output=True, text=True, timeout=30)
    return 'key window true' in r.stdout


def input_source():
    """Identifier of the keyboard input source that is selected right now ('' when it cannot be read)."""
    try:
        out = subprocess.run([helper('poke'), 'source'], capture_output=True, text=True, timeout=10).stdout
    except (SystemExit, Exception):  # noqa: BLE001
        return ''
    m = re.search(r'current source (\S+)', out)
    return m[1] if m else ''


def source_is_wetype(source=None):
    """True / False, or None when the selected input source cannot be read."""
    source = input_source() if source is None else source
    return source.startswith(BUNDLE_ID) if source else None


def voice_busy():
    """True while the input method is recording a voice input (never restart it in the middle of one)."""
    out = subprocess.run(['/usr/bin/pmset', '-g', 'assertions'], capture_output=True, text=True).stdout
    return 'WeType Voice Input Recording' in out


def locked():
    return b'CGSSessionScreenIsLocked"=Yes' in subprocess.check_output(['/usr/sbin/ioreg', '-n', 'Root', '-d1'])


def idle():
    """Seconds since the last keyboard or mouse input."""
    raw = subprocess.check_output(['/usr/sbin/ioreg', '-c', 'IOHIDSystem', '-d', '1', '-r'])
    return int(re.search(rb'"HIDIdleTime" = (\d+)', raw)[1]) / 1e9


def auto_update(store=None):
    """WeType's own automatic update switch as its settings file has it: 'on', 'off', or 'unknown' when the
    file holds no value for it (never touched: WeType's own default applies, and only its settings window can
    tell which that is). Raises RuntimeError when the settings file cannot be read."""
    store = settings() if store is None else store
    return {b'\x01': 'on', b'\x00': 'off'}.get(store.get(b'keepLatestVersion'), 'unknown')


def update_confirmed():
    """Has the user said that the switch shows off (`status.py update-off`)? Only asked while no value is stored."""
    return (HOME / UPDATE_OK).is_file()


def refuse_auto_update():
    """Do not restart the input method while it may replace itself with a newer version.

    WeType can install a newer version by itself, and a newer version converts the dictionary into a store
    these tools cannot write. These tools change nothing about updates: the switch belongs to the user, in
    WeType's own settings. They go on only when the settings file says it is off, or holds no value and the
    user has confirmed that it shows off. Otherwise they stop here, before the input method is stopped: with a
    plain SystemExit when the switch is on or not known to be off, with Later when the settings file cannot be
    read at the moment."""
    try:
        state = auto_update()
    except RuntimeError as e:
        raise Later('WeType\'s settings file cannot be read right now (%s), so these tools cannot tell whether its '
                    'automatic update is on. The input method was not stopped. Try again in a moment.'
                    % hide_words(e)) from None
    if state == 'on':
        raise SystemExit('WeType\'s automatic update is switched on: it could replace this version in the middle of '
                         'the work, and these tools cannot write the newer dictionary. The input method was not '
                         'stopped and the dictionary was not touched. Have the user switch automatic update off in '
                         'WeType settings, then run this again (references/versions.md).')
    if state == 'unknown' and not update_confirmed():
        raise SystemExit('WeType\'s settings file holds no value for its automatic update switch (it was never '
                         'touched), so these tools cannot tell whether it is on. The input method was not stopped and '
                         'the dictionary was not touched. Have the user look at that switch in WeType settings: if it '
                         'is on, they switch it off; if it is off, run `python3 scripts/status.py update-off` to '
                         'record that they looked. Then run this again (references/versions.md).')


def check_ready(sync=False, db=None):
    """Refuse to go on unless this is a dictionary these tools can write. Returns the dictionary folder."""
    v = version()
    if v[0] == 'not installed':
        raise SystemExit('WeType (微信输入法) is not installed in /Library/Input Methods or ~/Library/Input Methods')
    if v[0] not in SUPPORTED:
        raise SystemExit('WeType %s (%s) is installed; these tools only write the plain store of %s. '
                         'See references/versions.md.' % (v[0], v[1], ', '.join(SUPPORTED)))
    if not (LIVE / 'db_path.conf').is_file():
        raise SystemExit('no plain dictionary at %s (not signed in yet, or a newer version converted it)' % LIVE)
    d = dbdir(LIVE)
    if db and d.name != db:
        raise SystemExit('the dictionary folder is not the one the plan was built from (another account signed in?)')
    if sync:
        try:
            store = settings()
        except RuntimeError as e:
            raise Later('WeType\'s settings file cannot be read right now (%s), so these tools cannot tell whether sync '
                        'is switched on. Nothing was changed. Try again in a moment.' % hide_words(e)) from None
        off = [name for name, on in switches(store).items() if on is False]
        if off:
            raise SystemExit('switched off in WeType settings (跨设备): ' + ', '.join(off))
        if not any(not x['is_self'] for x in devices(store)):
            raise SystemExit('no other device is linked to this Mac in WeType settings (跨设备 → 关联设备)')
    return d


@contextlib.contextmanager
def tool_lock():
    """One of these tools at a time: held from before the input method is stopped until it runs again, so that
    two of them never stop it under each other or read each other's half-written state."""
    path = state_dir() / 'lock'
    with open(path, 'a+') as fh:
        os.chmod(path, 0o600)
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Later('another of these tools is working on the dictionary right now: try again in a moment') from None
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def stop_for_write():
    """Stop the input method, or raise Later with it running (or started again) and nothing changed. Exits
    with a plain SystemExit, the input method untouched, unless automatic update is off (refuse_auto_update)."""
    refuse_auto_update()
    if stop_engine():
        return
    time.sleep(3)                   # it was asked to quit and may still do so
    if not engine_pids():
        boot()
    raise Later('the input method did not quit within a few seconds; nothing was written. Try again in a moment.')


@contextlib.contextmanager
def engine_down(d):
    """Stop the input method and hold the dictionary's LOCK for the body; always start the input method again.

    Raises Later, with nothing changed, when this is not the moment: a voice input is being recorded, another of
    these tools is at work, the input method does not quit, or it comes back before the dictionary is locked.
    Exits with a plain SystemExit, nothing changed, unless WeType's automatic update is off."""
    if voice_busy():
        raise Busy('a voice input is being recorded: try again when it is finished')
    with tool_lock():
        stop_for_write()
        held = False
        try:
            with (Path(d) / 'LOCK').open('r+') as lock:
                try:
                    fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    raise Later('the dictionary is in use (its LOCK is taken); nothing was written. '
                                'Try again in a moment.') from None
                held = True
                if engine_pids():
                    raise Later('the input method came back before the dictionary was locked; nothing was written. '
                                'Try again in a moment.')
                yield
        finally:
            with uninterrupted():
                if held and engine_pids():
                    # started by the system while the dictionary was locked: it may have failed to open it
                    if not stop_engine():
                        print('warning: the input method came back during the write and did not quit again; '
                              'check that it works (references/troubleshooting.md)', file=sys.stderr)
                if not engine_pids():
                    boot()


def copy_live(dst):
    """Copy the whole live userDict folder to dst with the input method stopped for a moment."""
    dst = Path(dst)
    assert not dst.exists(), 'the target already exists'
    d = check_ready()
    with engine_down(d):
        subprocess.run(['/bin/cp', '-Rp', str(LIVE.parent), str(dst)], check=True)
    return dst / 'v5'


def same_tree(a, b):
    """True when two folders hold the same files with the same sizes."""
    def listing(root):
        root = Path(root)
        return sorted((str(p.relative_to(root)), p.stat().st_size) for p in root.rglob('*') if p.is_file())
    return listing(a) == listing(b)


def put_back(rollback, tag='failed'):
    """Make the copy in `rollback` the live userDict folder again. What was live is kept: it is moved into the
    state folder as <tag>-<time>, or left beside the live folder (userDict-<tag>-<time>) when the state folder is
    on another disk. The copy itself is not changed.
    Call it with the input method stopped. Returns where the replaced folder went."""
    live = LIVE.parent
    rollback = Path(rollback)
    fresh = live.with_name(live.name + '.restoring')
    assert not fresh.exists(), '%s is in the way' % fresh
    subprocess.run(['/bin/cp', '-Rp', str(rollback), str(fresh)], check=True)
    assert same_tree(rollback, fresh), 'the copy to put back did not copy completely'
    os.chmod(fresh, os.stat(live).st_mode & 0o7777)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    aside = live.with_name('%s-%s-%s' % (live.name, tag, stamp))
    os.rename(live, aside)
    try:
        os.rename(fresh, live)
    except BaseException:
        os.rename(aside, live)      # never leave the place empty
        raise
    better = state_dir() / ('%s-%s' % (tag, stamp))
    try:
        if not better.exists():
            os.rename(aside, better)
            aside = better
    except OSError:
        pass
    return aside


def live_write(rollback, work):
    """Change the live dictionary with a way back.

    Stops the input method, copies the live userDict folder to `rollback` (which must not exist yet), runs
    work(dictionary folder) and starts the input method again. If work raises or is interrupted, the dictionary
    is put back from that copy before the input method starts, and the failed state is kept in the state folder
    (see put_back). Returns work's result. `work` runs with the tool lock held: read the state files it depends
    on inside it, not before.
    """
    rollback = Path(rollback).resolve()
    assert not rollback.exists(), 'the rollback folder already exists'
    assert not is_live(rollback), 'the rollback folder must be outside WeType\'s own folder'
    d = check_ready()
    t0 = time.time()
    failed = None
    result = None
    with engine_down(d):
        newest_log(d)                   # a torn log is the input method's to repair: stop before anything is copied
        subprocess.run(['/bin/cp', '-Rp', str(LIVE.parent), str(rollback)], check=True)
        assert same_tree(LIVE.parent, rollback), 'the rollback copy is not complete; nothing was written'
        os.chmod(rollback, 0o700)       # it holds the user's words
        try:
            result = work(d)
        except BaseException as e:  # noqa: BLE001  (Ctrl-C and kill included: a half-done write must not stay)
            failed = e
            with uninterrupted():
                try:
                    aside = put_back(rollback)
                    print('the write did not go through; the dictionary was put back, the failed state is kept at', aside)
                except BaseException as e2:  # noqa: BLE001
                    print('the write did not go through, and the dictionary could not be put back automatically '
                          '(%s). Put it back with: restore.py %s' % (hide_words(repr(e2)), rollback))
    if failed is not None:
        raise failed
    print('the input method was down for %.1f s; the dictionary as it was before is at %s' % (time.time() - t0, rollback))
    time.sleep(1.5)
    try:
        poke()      # lets the engine load the dictionary now rather than at the next keystroke
    except (SystemExit, Exception):  # noqa: BLE001
        pass
    return result
