# Third-party code in this folder

`imefuse/` holds twelve files of [imefuse](https://github.com/panda-z519/imefuse), copied unchanged from commit
`949f959b2e9b2d2e55762ab4bbb577fc2bc664a4`:

| File | What the tools use it for |
|---|---|
| `leveldb/reader.py`, `leveldb/snappy.py` | reading the dictionary (tables and write-ahead log) |
| `leveldb/writer.py`, `leveldb/crc32c.py` | encoding a WriteBatch and its checksum |
| `adapters/wetype.py` | WeType's value shift (`encode`, `decode`) |
| `adapters/sogou.py` | reading a Sogou personal dictionary |
| `canonical.py` | the neutral dictionary format of the backup tables |
| `paths.py`, `util.py` | imported by the adapters |
| three empty `__init__.py` | package markers |

imefuse is MIT-licensed. Its licence, as it stands at that commit, is `imefuse/LICENSE`.

The rest of imefuse (among others its command line, wizard, local web page, backup and merge code and the other
adapter) is not included and not used. The scripts in the folder above import these modules from here; they
download nothing.

## What is called and what is not

The tools call `reader.read_db`, `reader.read_log` and the reader's block helpers; `writer.encode_batch` and the
checksum `crc32c.masked`; `wetype.encode` and `wetype.decode`; `sogou.dict_dir`, `sogou.read_container` and
`sogou.syllable_table`; and six functions of `canonical` (`make_header`, `write_jsonl`, `write_tsv`,
`read_jsonl`, `read_tsv`, `merge_key`).

The files are whole, so they also hold code the tools never call: imefuse's own writers for the WeType and
Sogou dictionaries (`write_entries` in both adapters), `writer.append_log`, the write helpers in `util.py`, the
exporters, and the data-folder helpers in `paths.py`. None of the twelve files opens a network connection or
starts another program.

`paths.py` reads two environment variables. `IMEFUSE_HOME` would make imefuse look for the Sogou and WeType
folders under another home folder; the tools remove it from their own environment when they start.
`IMEFUSE_DATA` is read only by `paths.data_dir()`, which nothing here calls.

## Checking a copy

In a full clone of imefuse, `git hash-object <file here>` prints the same id as
`git rev-parse 949f959b2e9b2d2e55762ab4bbb577fc2bc664a4:<path in imefuse>`. The path in imefuse is the path
under this folder (`imefuse/leveldb/reader.py` and so on). Only the licence differs: `imefuse/LICENSE` here is
`LICENSE` at the top of imefuse.
