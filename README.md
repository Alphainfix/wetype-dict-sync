<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/header-zh-dark.svg">
    <img alt="wetype-dict-sync：把词库搬进微信输入法，再同步到手机。搜狗词库导入、多设备同步、词库瘦身、备份导出。" src="assets/header-zh-light.svg" width="737">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/Alphainfix/wetype-dict-sync/releases/latest"><img alt="最新版本" src="https://img.shields.io/github/v/release/Alphainfix/wetype-dict-sync?style=flat-square&color=07C160"></a>
  <img alt="macOS" src="https://img.shields.io/badge/macOS-555?style=flat-square">
  <img alt="微信输入法 3.0.3" src="https://img.shields.io/badge/%E5%BE%AE%E4%BF%A1%E8%BE%93%E5%85%A5%E6%B3%95-3.0.3-07C160?style=flat-square">
  <a href="LICENSE"><img alt="许可：MIT" src="https://img.shields.io/badge/license-MIT-blue?style=flat-square"></a>
</p>

<p align="center"><b>简体中文</b> · <a href="README.en.md">English</a></p>

# 把搜狗词库导入微信输入法，并同步到手机

搜狗词库导进了 Mac 的微信输入法，手机上却同步不到？这个 Skill 让这些词真的同步过去。

**wetype-dict-sync** 是一个 Agent Skill，Claude Code、Codex 等都能用，里面的脚本也能单独运行。它把搜狗等输入法的个人词库导入 Mac 上的微信输入法（WeType，App Store 里也叫微信键盘），同步到 iPhone、iPad 和 Windows 电脑，还能给词库瘦身、备份导出。

> 非官方工具，与腾讯无关。只处理你自己电脑上、你自己的词库。

*Import a Sogou dictionary into WeType (微信输入法, WeChat Input Method) on your Mac and get it synced to your phone. [English README](README.en.md).*

## 解决什么问题

你可能是这样找到这里的：

- 用工具把搜狗词库导进了 Mac 的微信输入法，**Mac 上打得出来，手机上没有**，「个人词库同步」开着也同步不过去。
- 想从搜狗输入法换到微信输入法，不想丢掉用了多年的自造词、人名、地名。
- 词库导进去之后，过一阵有些词自己消失了，其他设备上也跟着没了。
- 想把微信输入法的用户词库备份或导出成能看的表格。

原因有两个：

1. **微信输入法的同步只传「改动记录」。** 导入的词（或者直接替换词库文件）没有改动记录，别的设备永远收不到。它另有一条整库上传的路，文件有几十 MB，在连服务器慢的网络上一直超时（网络好的时候这条路能不能把导入的词带过去，没有验证）。
2. **词库到 10 万个词，输入法会自己清理最不常用的，并把删除同步给所有设备。** 从搜狗搬来的词库可能有十几万条：做这个工具时的那一份约 14.7 万条，其中大部分只用过一次。

这里的做法：把词库里的词按输入法自己的改动记录格式一批批排进队（每批 256 条，和它平时同步的批量一样），让输入法自己经它的增量同步推出去；只用过一次的词先分类，值得留的才搬，其余的不搬或者搬完瘦身。

| 功能 | 状态 |
|---|---|
| 搜狗个人词库 → Mac 微信输入法（保留次数、同音词、词对） | ✅ |
| Mac → iPhone / iPad / Windows 电脑（经微信输入法自己的增量同步） | ✅ |
| 之后才关联的设备自己拉取已经推送的词 | ✅ 在一台 iPad 和一台 Windows 电脑上见过；前提是服务器还留着全部批次 |
| 挑出「只用过一次」里值得留的词（人名、地名、术语），其余不搬 | ✅ |
| 词库瘦身到 10 万条以内，避免输入法自己删词并同步删除 | ✅ |
| 备份成可读的表格（词、拼音、次数、时间） | ✅ |
| 其他来源的词表（带词、拼音、次数三列的表格） | 🟡 格式支持，只用搜狗词库实际跑过 |
| 微信输入法 3.0.4 及以后（词库已加密） | ❌ |
| 在手机、Windows 上直接读写词库 | ❌ |
| 把英文词、自定义短语（常用语）同步到其他设备 | ❌ 英文词只导入到 Mac；常用语有它自己的同步开关 |

✅ 指这套方法在一次真实迁移里做成过。那次用的是这些脚本的前一版；本仓库里整理后的版本，对着真的输入法只跑过环境自检、排计划、推一小批和对比（0.1.0 和 0.1.1 各跑过一次），其余命令在词库副本和模拟的输入法上跑通（0.1.1 重跑过）。逐项见 [`SKILL.md`](skills/wetype-dict-sync/SKILL.md) 最后一节。

## 安装

**让 agent 自己装。** 把下面这段发给 Claude Code、Codex、Cursor 等能上网、能跑命令的 agent，后面加上你的情况：

```text
请安装并使用这个 skill：https://github.com/Alphainfix/wetype-dict-sync
我的情况：搜狗词库已经导进了 Mac 的微信输入法，但手机上同步不到。
```

**用 skills 命令行**（支持 Claude Code、Codex、Cursor、OpenCode 等，需要 Node.js）：

```bash
npx skills add Alphainfix/wetype-dict-sync
```

**Claude Code 插件**（在 Claude Code 里输入）：

```text
/plugin marketplace add Alphainfix/wetype-dict-sync
/plugin install wetype-dict-sync@wetype-dict-sync
```

Claude Code 2.1.275 及以后可以一步完成：

```text
/plugin install wetype-dict-sync --marketplace Alphainfix/wetype-dict-sync
```

**手动。** 克隆仓库，把 `skills/wetype-dict-sync` 整个文件夹拷进 agent 的技能目录：

```bash
git clone https://github.com/Alphainfix/wetype-dict-sync.git
mkdir -p ~/.claude/skills && cp -R wetype-dict-sync/skills/wetype-dict-sync ~/.claude/skills/    # Claude Code
mkdir -p ~/.codex/skills && cp -R wetype-dict-sync/skills/wetype-dict-sync ~/.codex/skills/      # Codex
```

**Claude 桌面版。** 在 [Releases](https://github.com/Alphainfix/wetype-dict-sync/releases/latest) 下载 `wetype-dict-sync.skill`，在管理 skill 的页面上传。脚本要在你的 Mac 上运行，所以在 Code 模式下用；网页版聊天碰不到你电脑上的词库。

不用 agent 也可以，见下面「直接跑脚本」。

## 用法

装好以后直接说你的情况，例如：

- 「我把搜狗词库导进了微信输入法，Mac 上有，手机上同步不到，帮我看看。」
- 「帮我把搜狗输入法的词库迁移到微信输入法，手机和 iPad 也要有。」
- 「微信输入法的词库超过 10 万条了，有些词自己消失了，帮我瘦身。」
- 「把我的微信输入法词库备份成表格。」

agent 会先检查环境、做备份，每一步改动前告诉你会发生什么。手机上的设置、关联设备的匹配码、在各台设备上打字验证，需要你自己做。

推一小批成功时，脚本最后一行是这样的（只有数量，没有词）：

```text
$ python3 scripts/feed.py once 16
OK   16 new record(s) queued and taken by the server (plan position 16 of 173348)
```

它前面还有一行日志，写着输入法停了多久（那次 0.2 秒）、几秒后服务器确认（那次 7.6 秒）。

每批 256 条，约 8 秒一批：10 万条记录大约一小时。连续推送只在电脑两分钟没人碰或锁屏时进行。

### 直接跑脚本

```bash
cd skills/wetype-dict-sync
bash scripts/setup.sh              # 编译四个小工具，然后自检（不下载、不联网）
python3 scripts/status.py check    # 每一行都是 ok 再往下
```

之后的步骤见 [`skills/wetype-dict-sync/SKILL.md`](skills/wetype-dict-sync/SKILL.md)，每个脚本的文件头有完整用法。文档是中文的，脚本的输出是英文的。

## 适用范围

- **macOS，微信输入法 3.0.3**（词库是明文 LevelDB）。3.0.4 起词库加密，脚本会拒绝运行。怎么停在 3.0.3、怎么退回、什么时候升级，见 [`references/versions.md`](skills/wetype-dict-sync/references/versions.md)，动手之前先读。
- 需要 Xcode Command Line Tools（`python3`、`swiftc`），没有其他依赖，运行时不下载任何东西。
- iPhone、iPad、Windows 只是接收端，不需要在上面装任何东西。验证时用的是 iOS / iPadOS 客户端 4.0.4 和 Windows 3.0.4，别的版本没有试过。
- 这套方法做成过一次真实迁移（用的是这些脚本的前一版）：约 14.7 万条搜狗词条，推送约 10.6 万条记录，iPhone、iPad 和 Windows 电脑都收到。哪些验证过、哪些没有，逐项写在 [`SKILL.md`](skills/wetype-dict-sync/SKILL.md) 最后一节。

## 会动你电脑上的什么

- 推送时反复重启微信输入法（每批约一秒），随后一个几乎看不见的小窗口抢一下键盘焦点（不到一秒；服务器没确认时每隔几秒再来一次，一批最多 9 次）来唤醒它。连续推送（`feed.py run`）只在电脑两分钟没人碰或锁屏时进行；排计划、推一小批、备份、导入、瘦身、恢复会立刻让输入法停一秒到几秒。
- 往微信输入法的词库里追加数据。导入和瘦身之前先做完整拷贝，校验不过或中途被打断都自动还原。
- 不改任何和更新有关的设置。微信输入法中途自动升级会把词库转成加密的，这套工具就写不了了，所以每次重启输入法之前，脚本先读取它设置里的自动更新开关，不是「关」就退出：开着的，请你自己在微信输入法的设置里关掉；设置里没有记录的（从没动过这个开关），请你看一眼，确认是关的，再让 agent 用 `status.py update-off` 记下来。
- 状态文件放在 `~/.wetype-dict-sync`，其中含有你的词库内容，仅本人可读。
- 脚本不联网，也不下载任何东西：用到的 imefuse 模块随 skill 一起带着（`scripts/vendor/`）。脚本不把词库发到任何地方；词是微信输入法自己经它的同步功能传出去的。脚本只打印数量，不打印词。

## 常见问题

### 微信输入法导入的词库，为什么手机上没有？

同步只传改动记录，导入的词没有改动记录。整库上传那条路文件太大，在连服务器慢的网络上传不完。这个工具把词排进增量同步的队列，由输入法自己推出去。机制的细节见 [`references/how-it-works.md`](skills/wetype-dict-sync/references/how-it-works.md)。

### 搜狗词库怎么导入微信输入法？

`import_words.py` 读搜狗的个人词库（解析用的是 [imefuse](https://github.com/panda-z519/imefuse)），按微信输入法的记录格式写进 Mac 的词库，保留使用次数、同音词和词对。默认只取用过两次以上的词；`select_words.py` 从「只用过一次」里挑出的人名、地名、术语可以用 `--also` 一并导入；总数不超过 9 万。先在词库副本上演练，再写真词库。步骤见 [`SKILL.md`](skills/wetype-dict-sync/SKILL.md) 第 2 步和 [`references/import.md`](skills/wetype-dict-sync/references/import.md)。

### 微信输入法的用户词库存在哪里？能备份、导出吗？

Mac 上在 `~/Library/Application Support/WeType/userDict/v5/`。3.0.3 是明文 LevelDB，`backup.py` 会把它原样拷一份，并导出成表格。3.0.4 起是加密的，读不了。

### 我的微信输入法已经是新版本了，还能用吗？

要先回到 3.0.3，前提是手里有一份升级之前的明文词库。只有加密词库的机器目前没有办法（3.0.3 面对加密词库会怎样没有试过）。退回只做过一次，步骤和风险见 [`references/versions.md`](skills/wetype-dict-sync/references/versions.md)。全部做完、做好最后一份明文备份之后可以再升级，那时词已经在云端和各设备上；升级这一步本身还没有实际做过。

### Windows、安卓能用吗？

脚本只在 Mac 上运行。Windows 版微信输入法可以作为接收端：关联之后它自己把词同步了下来（实测版本 3.0.4，用户确认）。安卓没有试过。

### 词库超过 10 万条会怎样？

输入法会清理最不常用的词，并把删除同步给所有设备。先把值得同步的推出去，再用 `trim.py` 把确定没用的从 Mac 上拿掉。拿掉的只是别的设备从来没有的词，所以不产生同步删除。见 [`references/selection-and-trim.md`](skills/wetype-dict-sync/references/selection-and-trim.md)。

### 会不会把我的词库传到别处？

脚本自己不会。词只经微信输入法自己的同步功能（腾讯的服务器）传到你关联的设备上，这正是这个工具要做的事；除此之外不发到任何地方。分类和挑词用 macOS 自带的分词和命名实体识别，全在本机做。脚本不联网，只打印数量。

### 推送要多久？能中途停吗？

10 万条记录大约一小时。在状态文件夹里建一个名为 `STOP` 的空文件，它跑完当前这批就退出；删掉 `STOP` 再跑，会从停下的地方继续。

### 推送没成功怎么办？

看 [`references/troubleshooting.md`](skills/wetype-dict-sync/references/troubleshooting.md)。先读再动手，不要靠重试硬闯。

## 仓库结构

```text
skills/wetype-dict-sync/
  SKILL.md          给 agent 的操作手册（流程、规矩、验证到什么程度）
  references/       版本、导入、挑词和瘦身、设备、排错、机制
  scripts/          setup.sh、status.py、backup.py、import_words.py、select_words.py、
                    feed.py、trim.py、compare.py、restore.py、wt.py（公共部分）和几个 Swift 小工具
  scripts/vendor/   随带的 imefuse 模块（MIT，原样未改）和说明 NOTICE.md
.claude-plugin/     Claude Code 插件清单
AGENTS.md           给直接打开这个仓库的 agent 的说明
```

## 致谢与许可

LevelDB 读写和搜狗词库解析来自 [imefuse](https://github.com/panda-z519/imefuse)（MIT）。用到的 12 个文件原样放在 [`scripts/vendor/imefuse/`](skills/wetype-dict-sync/scripts/vendor/imefuse)，它的许可证在同一个文件夹里；出处和核对办法见 [`NOTICE.md`](skills/wetype-dict-sync/scripts/vendor/NOTICE.md)。

本项目以 [MIT](LICENSE) 许可发布。「微信输入法」「WeType」「微信键盘」是腾讯的产品名称，「搜狗输入法」是其所有者的产品名称；本项目与它们没有关联。头图里的微信输入法图标是腾讯的商标，只用来指明本工具配合的是哪个产品，不在 MIT 许可的范围内。
