<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/header-en-dark.svg">
    <img alt="wetype-dict-sync: your dictionary in WeType, synced to your phone. Import from Sogou, sync to phone and tablet, trim, back up." src="assets/header-en-light.svg" width="814">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/Alphainfix/wetype-dict-sync/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/Alphainfix/wetype-dict-sync?style=flat-square&color=07C160"></a>
  <img alt="macOS" src="https://img.shields.io/badge/macOS-555?style=flat-square">
  <img alt="WeType 3.0.3" src="https://img.shields.io/badge/WeType-3.0.3-07C160?style=flat-square">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue?style=flat-square"></a>
</p>

<p align="center"><a href="README.md">简体中文</a> · <b>English</b></p>

# Import a Sogou dictionary into WeType and sync it to your phone

Imported a Sogou dictionary into WeType on your Mac, and your phone never got the words? This skill makes them sync for real.

**wetype-dict-sync** is an Agent Skill for Claude Code, Codex and other agents; its scripts also run on their own. It moves a personal dictionary from Sogou Pinyin (or a table of words from another input method) into WeType (微信输入法, WeChat Input Method, listed as 微信键盘 in the App Store) on macOS and gets the words to your iPhone, iPad and Windows PC. It also trims an oversized dictionary and backs it up as a readable table.

> Unofficial and not affiliated with Tencent. It only works on your own dictionary, on your own computer.

## The problem

- You imported a Sogou dictionary into WeType on your Mac. The words work on the Mac but **never appear on your phone**, even with "personal dictionary sync" switched on.
- You are moving from Sogou Pinyin to WeType and want to keep years of your own words, names and places.
- Some time after an import, words disappear by themselves, on every device.
- You want a backup or an export of the WeType user dictionary.

Two things cause this:

1. **WeType only syncs recorded changes.** Imported words (or a replaced dictionary file) have no change records, so other devices never receive them. The other path, a full upload, sends a file of tens of megabytes and keeps timing out on a slow connection to the server. Whether it carries imported words over on a fast connection was not verified.
2. **At 100,000 words WeType removes the least used ones and syncs the deletions to every device.** A dictionary brought over from Sogou can have more than that: the one this tool was built on had about 147,000 entries, most of them used only once.

What this does: it queues the dictionary's words as ordinary change records, 256 per batch (the same batch size WeType uses), and lets the input method push them through its own incremental sync. Words used only once are classified first; the ones worth keeping are moved, the rest are left out or trimmed afterwards.

| Feature | Status |
|---|---|
| Sogou personal dictionary → WeType on Mac (keeps counts, homophones, word pairs) | ✅ |
| Mac → iPhone / iPad / Windows PC (through WeType's own incremental sync) | ✅ |
| Devices linked later pull the pushed words by themselves | ✅ seen with an iPad and a Windows PC; needs the server to still keep every batch |
| Keep the used-once words worth keeping (names, places, terms), leave out the rest | ✅ |
| Trim the dictionary below 100,000 words so WeType stops deleting | ✅ |
| Back up as a readable table (word, pinyin, count, time) | ✅ |
| Other sources as a table with word, pinyin and count columns | 🟡 format supported, only run with a Sogou dictionary |
| WeType 3.0.4 and later (encrypted dictionary) | ❌ |
| Reading or writing the dictionary on a phone or on Windows | ❌ |
| Syncing English words and custom phrases to other devices | ❌ English words are imported on the Mac only; phrases have their own sync switch |

✅ means the method worked in one real migration. That migration used an earlier version of these scripts. The cleaned-up version in this repository has run against the real input method only for the setup check, planning, one small batch and the comparison (once with 0.1.0 and once with 0.1.1); every other command ran on copies of the dictionary with a simulated input method (repeated with 0.1.1). The last section of [`SKILL.md`](skills/wetype-dict-sync/SKILL.md) lists each item.

## Install

**Let your agent install it.** Send this to Claude Code, Codex, Cursor or another agent that can browse and run commands, followed by your situation:

```text
Install and use this skill: https://github.com/Alphainfix/wetype-dict-sync
My situation: I imported my Sogou dictionary into WeType on my Mac, but it does not sync to my phone.
```

**With the skills CLI** (Claude Code, Codex, Cursor, OpenCode and others; needs Node.js):

```bash
npx skills add Alphainfix/wetype-dict-sync
```

**As a Claude Code plugin** (type in Claude Code):

```text
/plugin marketplace add Alphainfix/wetype-dict-sync
/plugin install wetype-dict-sync@wetype-dict-sync
```

On Claude Code 2.1.275 or later, in one step:

```text
/plugin install wetype-dict-sync --marketplace Alphainfix/wetype-dict-sync
```

**By hand.** Clone the repository and copy the `skills/wetype-dict-sync` folder into the agent's skills folder:

```bash
git clone https://github.com/Alphainfix/wetype-dict-sync.git
mkdir -p ~/.claude/skills && cp -R wetype-dict-sync/skills/wetype-dict-sync ~/.claude/skills/    # Claude Code
mkdir -p ~/.codex/skills && cp -R wetype-dict-sync/skills/wetype-dict-sync ~/.codex/skills/      # Codex
```

**Claude desktop app.** Download `wetype-dict-sync.skill` from [Releases](https://github.com/Alphainfix/wetype-dict-sync/releases/latest) and upload it where you manage skills. The scripts have to run on your Mac, so use it in Code mode; a chat on the web cannot reach the dictionary on your computer.

## Use

Describe your situation, in Chinese or English:

- "I imported my Sogou dictionary into WeType. It is on my Mac but not on my phone."
- "Move my Sogou Pinyin dictionary to WeType, and I want it on my iPhone and iPad too."
- "My WeType dictionary is over 100,000 words and words are disappearing. Trim it."
- "Back up my WeType dictionary as a table."

The agent checks the setup, makes a backup, and tells you what will happen before each change. Settings on the phone, the pairing code for linking devices, and typing on each device to verify are yours to do.

When a small batch goes through, the script's last line looks like this (counts only, never words):

```text
$ python3 scripts/feed.py once 16
OK   16 new record(s) queued and taken by the server (plan position 16 of 173348)
```

A batch is 256 records and takes about 8 seconds, so 100,000 records take about an hour. The continuous push only runs after two idle minutes or while the screen is locked. Before the last line there is a log line with the timing (in that run the input method was down for 0.2 s and the server confirmed after 7.6 s).

### Without an agent

```bash
cd skills/wetype-dict-sync
bash scripts/setup.sh              # builds four small helpers, then runs the self-check (no download, no network)
python3 scripts/status.py check    # go on only when every line says ok
```

The steps after that are in [`skills/wetype-dict-sync/SKILL.md`](skills/wetype-dict-sync/SKILL.md). Each script documents its usage at the top of the file. The skill's documentation is in Chinese; the scripts' messages are in English.

## Requirements

- **macOS with WeType 3.0.3**, whose dictionary is a plain LevelDB. From 3.0.4 on the dictionary is encrypted and the scripts refuse to run. How to stay on 3.0.3, go back to it, and when to upgrade: [`references/versions.md`](skills/wetype-dict-sync/references/versions.md). Read it before you start.
- Xcode Command Line Tools (`python3`, `swiftc`). No other dependencies, and nothing is downloaded at run time.
- iPhone, iPad and Windows are receiving devices only, and nothing is installed on them. The versions used were the iOS / iPadOS client 4.0.4 and Windows 3.0.4; others were not tried.
- The method worked in one real migration (with an earlier version of these scripts): about 147,000 Sogou entries, about 106,000 records pushed, received on an iPhone, an iPad and a Windows PC. The last section of [`SKILL.md`](skills/wetype-dict-sync/SKILL.md) lists what was verified and what was not.

## What it changes on your computer

- While pushing, it restarts WeType again and again (about a second per batch), then a nearly invisible window takes keyboard focus for under a second to wake it (again every few seconds while the server has not confirmed, at most 9 times per batch). The continuous push (`feed.py run`) happens only after two idle minutes or while the screen is locked; planning, a small batch, a backup, an import, a trim and a restore stop the input method at once, for one to a few seconds.
- It appends data to WeType's dictionary. Before an import or a trim it makes a full copy, and puts it back if a check fails or the run is interrupted.
- It changes no update setting. An automatic upgrade in the middle of the work would convert the dictionary into the encrypted form these tools cannot write, so before each restart the scripts read WeType's own automatic update switch and exit unless it is off. If it is on, switch it off yourself in WeType settings. If the settings file holds no value for it (the switch was never touched), look at it, make sure it is off, and have the agent record that with `status.py update-off`.
- State lives in `~/.wetype-dict-sync`. It holds your dictionary's contents and is readable by you only.
- The scripts make no network connections and download nothing: the imefuse modules they use come with the skill (`scripts/vendor/`). The scripts send your dictionary nowhere themselves; the words leave only through WeType's own sync. The scripts print counts, never words.

## FAQ

### Why are the words I imported into WeType missing on my phone?

Sync carries change records, and imported words have none. The full upload is too large to finish on a slow connection to the server. This tool puts the words into the incremental sync queue and the input method pushes them itself. Details: [`references/how-it-works.md`](skills/wetype-dict-sync/references/how-it-works.md).

### How do I import a Sogou dictionary into WeType?

`import_words.py` reads the Sogou personal dictionary (parsed with [imefuse](https://github.com/panda-z519/imefuse)) and writes it into the Mac's dictionary in WeType's record format, keeping use counts, homophones and word pairs. By default it takes words used twice or more; the names, places and terms that `select_words.py` picks from the used-once words can be added with `--also`; the total stays at 90,000 or less. Rehearse on a copy of the dictionary first, then write the real one. Steps: step 2 of [`SKILL.md`](skills/wetype-dict-sync/SKILL.md) and [`references/import.md`](skills/wetype-dict-sync/references/import.md).

### Where is the WeType user dictionary? Can I back it up or export it?

On a Mac: `~/Library/Application Support/WeType/userDict/v5/`. On 3.0.3 it is a plain LevelDB; `backup.py` copies it as it is and exports a table. From 3.0.4 on it is encrypted and cannot be read.

### My WeType is already a newer version. Can I still use this?

You have to go back to 3.0.3 first, and you need a copy of the plain dictionary from before the upgrade. A machine that only has the encrypted dictionary cannot be helped for now (what 3.0.3 does with an encrypted dictionary was not tried). The downgrade was done once; steps and risks are in [`references/versions.md`](skills/wetype-dict-sync/references/versions.md). When everything is done and the last plain backup is made, you can upgrade again; by then the words are in the cloud and on your devices. That final upgrade itself has not been done yet.

### Does it work on Windows or Android?

The scripts run on a Mac only. WeType for Windows works as a receiving device: once linked, it synced the words down by itself (tried with 3.0.4, confirmed by the user). Android was not tried.

### Does my dictionary get uploaded anywhere?

Not by these scripts. The words reach your linked devices only through WeType's own sync (Tencent's servers), which is the point of this tool; nothing goes anywhere else. Classification uses the tokenizer and named-entity recognition built into macOS, on your machine. The scripts make no network connections and print only counts.

### What happens above 100,000 words?

WeType removes the least used words and syncs the deletions to every device. Push what is worth syncing first, then use `trim.py` to remove the words that are certainly useless from the Mac. Only words that no other device ever had are removed, so no deletion is synced. See [`references/selection-and-trim.md`](skills/wetype-dict-sync/references/selection-and-trim.md).

### How long does pushing take? Can I stop it?

About an hour for 100,000 records. Create an empty file named `STOP` in the state folder and it exits after the current batch; delete `STOP` and run it again to continue where it stopped.

### What if a push does not go through?

See [`references/troubleshooting.md`](skills/wetype-dict-sync/references/troubleshooting.md). Read it before acting; do not push through by retrying.

## Layout

```text
skills/wetype-dict-sync/
  SKILL.md          the manual for the agent (workflow, rules, what was verified)
  references/       versions, import, selection and trim, devices, troubleshooting, how it works
  scripts/          setup.sh, status.py, backup.py, import_words.py, select_words.py,
                    feed.py, trim.py, compare.py, restore.py, wt.py (shared code) and a few Swift helpers
  scripts/vendor/   the imefuse modules the scripts use (MIT, unchanged) and NOTICE.md
.claude-plugin/     Claude Code plugin manifests
AGENTS.md           notes for an agent that opens this repository directly
```

## Credits and licence

LevelDB reading and writing and the Sogou dictionary parser come from [imefuse](https://github.com/panda-z519/imefuse) (MIT). The twelve files used are included unchanged in [`scripts/vendor/imefuse/`](skills/wetype-dict-sync/scripts/vendor/imefuse), with its licence in the same folder; where they come from and how to check them is in [`NOTICE.md`](skills/wetype-dict-sync/scripts/vendor/NOTICE.md).

Released under the [MIT](LICENSE) licence. WeType, 微信输入法 and 微信键盘 are product names of Tencent, and Sogou Pinyin is a product name of its owner. This project is not affiliated with them. The WeType icon in the header images is a trademark of Tencent, shown only to identify the product this tool works with; it is not covered by the MIT licence.
