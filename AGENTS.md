# AGENTS.md

This repository is one Agent Skill: `skills/wetype-dict-sync/`. It moves a personal dictionary (for example from Sogou Pinyin) into WeType (微信输入法, WeChat Input Method) on macOS, gets it synced to the user's iPhone, iPad and Windows PC, trims it and backs it up.

这个仓库是一个 Agent Skill：`skills/wetype-dict-sync/`。它把搜狗等输入法的个人词库导入 Mac 上的微信输入法，同步到用户的 iPhone、iPad 和 Windows 电脑，并做瘦身和备份。

## If a user asks you to use it

1. Read `skills/wetype-dict-sync/SKILL.md` in full before running anything. It is written in Chinese; the scripts' messages are in English.
2. Run the scripts from inside `skills/wetype-dict-sync/` (`bash scripts/setup.sh`, then `python3 scripts/status.py check`).
3. Follow the workflow table in SKILL.md for the user's situation. Read `references/versions.md` before any step that writes.

## Rules that matter

- The dictionary is private data: it holds names and sentences the user typed. The scripts print counts only. Do not print words, paste word lists into the conversation, or send them to any service.
- The scripts only write the plain dictionary of WeType 3.0.3 for macOS. On any other version they refuse; do not work around that.
- The scripts download nothing and make no network connections. The imefuse modules they use (MIT) are in `scripts/vendor/`; `setup.sh` compiles four small Swift helpers and runs the self-check.
- The scripts change no update setting. They refuse to restart the input method unless WeType's automatic update switch is off; switching it off in WeType settings is the user's to do. When the settings file holds no value for the switch, the user looks at it and you record their answer with `python3 scripts/status.py update-off`. Never run that command without asking them.
- Pushing restarts the input method for about a second per batch and briefly takes keyboard focus. Tell the user before starting, and prefer a time when they are away.
- Rehearse on a copy first: `count`, then `apply`, then `live`. Every `live` command takes a rollback folder.
- Settings on the phone, pairing codes and typing tests are the user's to do. Do not promise to click through the interface for them.
- Be plain about what was verified and what was not. The table at the end of SKILL.md lists both.

## Installing instead of cloning

```bash
npx skills add Alphainfix/wetype-dict-sync
```

or copy `skills/wetype-dict-sync` into the agent's skills folder (`~/.claude/skills/`, `~/.codex/skills/`).
