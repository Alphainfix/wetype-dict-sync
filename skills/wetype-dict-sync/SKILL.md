---
name: wetype-dict-sync
description: 把搜狗等输入法的个人词库导入 Mac 上的微信输入法（WeType，也叫微信键盘），并让这些词真正同步到 iPhone、iPad 和 Windows 电脑；也负责词库瘦身（10 万条上限）、备份导出、查看同步状态。Use this skill whenever the user mentions 微信输入法 / WeType / 微信键盘 的词库或用户词库、个人词库同步、从搜狗（Sogou）或别的输入法迁移或导入词库到微信输入法、"导入的词手机上没有 / 手机同步不到电脑的词库"、词库超过 10 万条后词自己消失、备份或导出微信输入法词库、或者关联设备（匹配码）后词库不一致，even if they do not name this skill; the same goes for English requests such as "import my Sogou dictionary into WeType", "my WeType dictionary does not sync to my iPhone" or "back up the WeChat input method dictionary". macOS only; it writes the plain dictionary of WeType 3.0.3 (later versions encrypt it). Unofficial tool, not affiliated with Tencent.
license: MIT
compatibility: macOS only. Requires WeType (微信输入法) for Mac 3.0.3, whose dictionary is a plain LevelDB; 3.0.4 and later encrypt it and the scripts refuse to run. Needs python3 and swiftc (Xcode Command Line Tools). The scripts download nothing; the imefuse modules they use (MIT) are included in scripts/vendor.
metadata:
  author: Alphainfix
  version: "0.1.1"
---

# 微信输入法词库：导入、同步到其他设备、瘦身、备份

## 先弄清楚三件事

**1. 导入的词为什么到不了手机。** 微信输入法的同步只传「改动记录」。导入（或者直接换词库文件）进来的词没有改动记录，所以别的设备永远收不到。它另有一条「整库上传」的路，文件有几十 MB，在连服务器慢的网络上一直超时。能用的是平时打字走的那条增量通道：每次同步最多推 256 条改动。`scripts/feed.py` 做的事，就是把词库里的词按正常改动记录的格式一批批排进队，让输入法自己推出去。

**2. 10 万条是条线。** 词库到 10 万个词，微信输入法会自己清理最不常用的，而且把删除同步给所有设备。从搜狗搬来的词库可能有十几万条：做这个工具时的那一份约 14.7 万条，其中八成只用过一次，大多是输入法自己记下的句子碎片。所以要挑着搬，或者搬完瘦身，让总数留在 10 万以内。

**3. 适用范围。** 只在 macOS 上、微信输入法 **3.0.3** 上能写词库：这个版本的词库是明文的 LevelDB。之后的版本（3.0.4 起）把词库加密了，这里的工具读不了也写不了，会直接拒绝。手机、iPad、Windows 只是接收端，不需要在它们上面装任何东西。版本的事（怎么停在 3.0.3、怎么退回、什么时候升级）见 `references/versions.md`，**动手之前先读**。

哪些验证过、哪些没有，见本文最后的表。照实告诉用户，不要把没验证的说成能行。

## 和用户说清楚的规矩

- **词库是私人数据**，里面有人名和打过的句子。所有脚本只打印数量，不打印词；你也不要把词表贴进对话、发到任何外部服务。验证用的词让用户自己挑几个告诉你。
- **会重启输入法，还会抢一下键盘焦点。** 每推一批，输入法停大约一秒，随后一个几乎看不见的小窗口抢一下键盘焦点（不到一秒；服务器没确认时每隔几秒再来一次，一批最多 9 次），输入法靠这一下开始同步。正在打字的人会被打断，所以 `feed.py run` 只在电脑两分钟没人碰或锁屏时才动，语音输入进行中绝不动。瘦身和导入各停几秒。要跑一个小时左右的事，先告诉用户，最好在他离开电脑时跑。
- **推送期间，系统当前选中的输入法要是微信输入法。** 唤醒是发给当前选中的输入法的。验证时一直选着微信输入法；选着别的输入法时没有试过，`status.py check` 和推送日志发现这种情况会提醒。
- **自动更新必须关着，而且由用户自己来关。** 微信输入法会自己静默升级，新版本的词库这套工具写不了。脚本不改任何和更新有关的设置：每次要重启输入法之前，它只读取微信输入法设置里的自动更新开关，不是「关」就退出，输入法和词库都不动。开着的，请用户自己到微信输入法的设置里关掉。设置文件里没有记录的（从没动过这个开关），脚本判断不了：请用户去看一眼，确认是关的，再运行 `python3 scripts/status.py update-off` 记下这次确认。细节见 `references/versions.md`。
- **一次只跑一个。** 这些脚本靠状态文件夹里的一把锁互相让路，后来的那个会报「稍后再试」然后退出，什么都不动。想停掉正在跑的 `run`：建 `STOP` 文件，或者普通的 `kill <进程号>`，它会把输入法重新启动好再退出。不要用 `kill -9`。
- **界面上的事归用户。** 手机上的设置、关联设备时的匹配码、在各台设备上打字验证，都是用户自己做。没有确认过自己能点界面，就不要答应「我来点」。
- **每次改真词库都留退路。** `live` 类命令都要你给一个回滚文件夹，脚本先把整个词库原样拷进去再写，写完校验不过、或者中途被打断，都会自动放回。之后想撤回，用 `scripts/restore.py <回滚文件夹>`，不要自己动手挪微信输入法的文件夹。回滚拷贝和备份不要自己删，用户说可以再移到废纸篓。
- **先在副本上演练。** 导入和瘦身都有 `count`（只数）、`apply`（写进副本并校验）、`live`（写真词库）三档，按这个顺序来。
- 这是一次性的搬家工具。不要改大批量、不要并行跑、不要拿它做别的。

## 准备

这套脚本不下载任何东西，也不联网。读写词库用到的是别人的代码 imefuse（`https://github.com/panda-z519/imefuse`，MIT 许可）：提交 `949f959b` 里的 12 个文件原样放在 `scripts/vendor/imefuse/`，出处、用途和核对办法见 `scripts/vendor/NOTICE.md`。`setup.sh` 在本机编译四个 Swift 小工具，放进状态文件夹，然后跑一遍自检。

下面的命令都以本 skill 的文件夹为当前目录（`scripts/`、`references/` 是相对它的路径）。

```bash
bash scripts/setup.sh          # 编译四个小工具，放进 ~/.wetype-dict-sync，然后自检
python3 scripts/status.py check
```

`check` 每一行都是 `ok` 才往下走。常见的 `NO`：

| 哪一行 | 怎么办 |
|---|---|
| WeType 版本不是 3.0.3 | 读 `references/versions.md`，和用户商量；工具不会在别的版本上写 |
| 没有明文词库 | 还没登录微信，或者已经被新版本转成加密的了（同上） |
| 两个同步开关 | 用户在 设置 → 跨设备 里打开「个人词库同步」「常用语同步」。验证过的配置是两个都开，只开前一个行不行没有试过，所以脚本两个都要求。显示 `??` 表示设置文件里没有记录（从没动过这个开关），请用户到那一页看一眼 |
| 自动更新不是「关」 | 这一行不是 `ok` 时，凡是要重启输入法的脚本都会拒绝运行。开着：请用户在微信输入法的设置里关掉。设置文件里没有记录（从没动过这个开关）：请用户到设置里看一眼，开着就关掉；本来就是关的，运行 `python3 scripts/status.py update-off` 记下这次确认。这条命令只在用户亲眼看过之后运行（`references/versions.md`） |
| 有一行 `!!`：当前选中的不是微信输入法 | 不算 `NO`，但推送之前请用户把输入法切到微信输入法 |
| 没有其他关联设备 | 用户先把手机关联上，见 `references/devices.md` |
| helper 没编译 | 重跑 `setup.sh`（需要 Xcode Command Line Tools） |

工具的状态（计划、进度、日志、快照）都在 `~/.wetype-dict-sync`，可以用环境变量 `WETYPE_SYNC_HOME` 改。里面的文件含词库内容，权限是仅本人可读，不要拷到别处。

## 流程

先问清用户是哪种情况，再选步骤：

| 情况 | 走哪几步 |
|---|---|
| 词还在搜狗（或别的输入法）里，没进微信输入法 | 1 → 2 → 3 → 4 → 6 |
| 已经用别的工具整库导进了 Mac 的微信输入法，Mac 上有、手机上没有（最常见） | 1 → 5 → 4 → 6。`backup.py` 的输出里有词数（`words`）：接近或超过 10 万走第 5 步，远低于 10 万按下一行 |
| 词库在 Mac 的微信输入法里、不到 10 万条，只是别的设备没有 | 1 → 3 → 4 → 6 |
| 只想备份或导出 | 1 |

### 1. 备份

```bash
python3 scripts/backup.py ~/wetype-backup-$(date +%Y%m%d)
```

输入法停一秒。得到词库原样拷贝和可读的表格（词、拼音、次数、时间）。这是整件事的保险，放在用户知道的地方。

### 2. 把词搬进 Mac 的微信输入法

```bash
python3 scripts/import_words.py table --out ~/sogou-table          # 读搜狗词库，原文件先留一份
python3 scripts/select_words.py table ~/sogou-table/words.tsv      # 给只用过一次的词分类，挑出值得留的
```

第一条会报：多少词、用过两次以上的多少、只用过一次的多少。第二条挑出只用过一次但值得留的（人名、地名机构名、短的名词术语），写进 `words.picked.tsv`。分类全在本机做（macOS 自带的分词和命名实体识别）。挑词的道理和各类的比例见 `references/selection-and-trim.md`，把数字讲给用户听，让他决定要不要多留或少留。

然后演练、再写入。副本从第 1 步的备份里拷一份出来用（`cp -R <备份>/raw/userDict/v5 <某个临时目录>/v5`）：

```bash
python3 scripts/import_words.py count ~/sogou-table/words.tsv <副本v5> --pairs ~/sogou-table/pairs.tsv --also ~/sogou-table/words.picked.tsv
python3 scripts/import_words.py apply ~/sogou-table/words.tsv <副本v5> --pairs ~/sogou-table/pairs.tsv --also ~/sogou-table/words.picked.tsv
python3 scripts/import_words.py live  ~/sogou-table/words.tsv ~/wetype-rollback-import --pairs ~/sogou-table/pairs.tsv --also ~/sogou-table/words.picked.tsv
```

默认只取用过两次以上的词，加上 `--also` 给的那些，并且让词库总数不超过 9 万（`--max-total`）。它只添加：词库里已有的词原样不动，什么都不删。`live` 会让输入法停几秒。写完请用户在 Mac 上打几个搬过来的词试试。

别的来源也行：只要是带 `word`、`pinyin`（音节用空格分开）、`count` 三列的表格。细节和记录格式见 `references/import.md`。

### 3. 推到其他设备

```bash
python3 scripts/feed.py plan            # 给词库拍快照，排出推送顺序（输入法停一秒）
python3 scripts/feed.py once 16         # 先推一小批
python3 scripts/feed.py mark 词甲 词乙   # 再把用户挑的几个验证词插队推出去
```

`plan` 排的顺序：先是用过两次以上的词（按次数从高到低，每个词带着它的读音索引和前缀记录），再是词对，最后是只用过一次的词。已经有计划时不要重做（`plan` 会拒绝；`feed.py status` 看现有的计划和进度）。

`once` 和 `mark` 的最后一行告诉你结果，退出码也跟着走：

| 最后一行开头 | 意思 | 退出码 |
|---|---|---|
| `OK` | 排进去了，服务器也收下了 | 0 |
| `NO` | 排进去了，一分钟内没等到服务器确认。记录还在队列里，下次同步会带上。先按 `references/troubleshooting.md` 查原因，不要接着加 | 1 |
| `WAIT` | 这次没有排新的（比如输入法自己积压的记录太多，先推掉了一批）。照提示再跑一次 | 2 |

看到 `OK` 之后，**停下来请用户在手机上打那几个验证词**（全拼和简拼都试）。手机上出来了，再放开跑：

```bash
nohup python3 scripts/feed.py run > ~/.wetype-dict-sync/run.out 2>&1 &
python3 scripts/feed.py status          # 随时看进度；日志在 ~/.wetype-dict-sync/feed.log
```

每批 256 条，约 8 秒一批：10 万条记录大约一小时。它自己会等电脑空闲。想停，在状态文件夹里建一个名为 `STOP` 的空文件，它跑完当前这批就退出（再跑之前把 `STOP` 删掉）。这样放到后台的进程收不到 Ctrl-C。

词库有 9 万个词以上时，不带 `--to` 的 `run` 会拒绝：全部推出去会把其他设备带到 10 万条那条线上。那种词库走第 5 步。

`run` 结束后看最后一行日志：`pushed_to` 等于计划总数就是推完了。也让用户在手机上再试几个不常用的词。

推送只发真词库里现在还有的东西：计划里有、但词库里已经没有的词（瘦身拿掉的、输入法自己清理掉的）会被跳过，日志里记作 `skipped`。

如果这台 Mac 的微信输入法是从新版本退回来的，或者词库是从旧拷贝恢复的，第一批的编号起点有讲究，见 `references/troubleshooting.md` 的「编号」一节（默认值已经按验证过的那次设好）。

### 4. 其他设备

新关联进来的设备（见过的是一台之后才装的 iPad 和一台之后才关联的 Windows 电脑）会自己把服务器上留着的批次从头拉一遍，不用再推。前提是服务器还留着全部批次：`status.py` 里 `oldest kept 1`。关联怎么做、谁来做、怎么验证，见 `references/devices.md`。

其他设备上**不要再导入一次同样的词库**：那边的词库一过 10 万就开始清理，删除会同步回来。

### 5. 词库已经超过 10 万条（之前整库导入过）

顺序是：先推值得同步的，再把确定没用的从 Mac 上拿掉。开头和第 3 步一样，先小批、让用户在手机上确认，再放开：

```bash
python3 scripts/feed.py plan                            # 已经有计划就跳过这一条
python3 scripts/feed.py once 16
python3 scripts/feed.py mark 词甲 词乙                   # 用户挑的验证词；两条都要看到 OK，并等用户在手机上确认
nohup python3 scripts/feed.py run --to stage2 > ~/.wetype-dict-sync/run.out 2>&1 &    # 只推用过两次以上的词和词对
```

`run` 结束（日志最后一行的 `pushed_to` 到了 `feed.py status` 里的 `stage2`）之后：

```bash
python3 scripts/select_words.py plan                    # 给只用过一次的词分类、挑选（写 classes.json 和 subset.json）
nohup python3 scripts/feed.py subset ~/.wetype-dict-sync/subset.json > ~/.wetype-dict-sync/subset.out 2>&1 &   # 只推挑出来的
```

`subset` 也结束之后瘦身。副本从第 1 步的备份里拷一份出来用（`cp -R <备份>/raw/userDict/v5 <某个临时目录>/v5`；备份本身和计划的快照脚本不让写）：

```bash
python3 scripts/trim.py count <副本v5>                  # 会拿掉多少
python3 scripts/trim.py apply <副本v5>                  # 在副本上演练
python3 scripts/trim.py live ~/wetype-rollback-trim     # 真的拿掉（输入法停几秒）
```

`trim.py` 只拿掉「只用过一次、没排进过推送队列、分类是常用字拼接 / 普通词拼接 / 系统词库本来就有」的词，而且要求记录从拍快照到现在一个字节没变（也就是之后没再用过）。因为这些词别的设备从来没有，所以不产生任何同步删除。拿掉前把数字讲给用户，等他说可以。详见 `references/selection-and-trim.md`。

### 6. 收尾

- 再备份一次（`backup.py`），这份才是最终的词库。新版本的词库是加密的，**升级之前**的这份明文备份是以后唯一能读的。
- `python3 scripts/compare.py <备份里的 raw/userDict/v5>` 可以随时看词库相对备份丢了几个词、新增了几个（只报数）。隔几天看一次，「丢」不为 0 说明还有东西在删词。
- 全部设备都确认好了，才考虑把 Mac 升回新版本（`references/versions.md`）。

## 出了问题

`NO` / `NOT pushed`、连续五批没确认、「稍后再试」、脚本说自动更新没关、输入法没起来、菜单栏里微信输入法不见了、`oldest kept` 变大、自动升级了：都在 `references/troubleshooting.md`。先读再动手，不要靠重试硬闯。

## 参考文件

| 文件 | 什么时候读 |
|---|---|
| `references/versions.md` | 动手之前；版本不是 3.0.3；要升级或退回时 |
| `references/import.md` | 导入前；来源不是搜狗；想知道写进去的记录长什么样 |
| `references/selection-and-trim.md` | 要决定「只用过一次的词」留哪些；瘦身前 |
| `references/devices.md` | 关联设备、在别的设备上验证、之后加新设备 |
| `references/troubleshooting.md` | 任何一步的输出不是预期的样子 |
| `references/how-it-works.md` | 想弄懂机制、要改脚本、或者遇到文档没写到的情况 |

## 验证到什么程度

一次真实迁移（2026-12，macOS，微信输入法 3.0.3 build 697，搜狗词库约 14.7 万条）里实际发生过的。那次用的是这些脚本的前一版，记录格式和推送方法相同；本仓库里的是之后整理、加了保护的版本，下表里写「本仓库的脚本」的行说的是它：

| 事情 | 状态 |
|---|---|
| 搜狗词库按这套记录格式写进 3.0.3，Mac 上能正常打出、排序合理 | ✅ 用户确认 |
| 增量通道推送：约 10.6 万条记录、415 批，服务器全部收下 | ✅ |
| iPhone 收到并能打出（常用的简拼首选，不常用的全拼能出） | ✅ 用户确认 |
| 之后才装的 iPad 自己把词拉了下来 | ✅ 用户打字抽查确认，没有逐词核对 |
| 之后才关联的 Windows 电脑（微信输入法 3.0.4）也自己把词同步了下来 | ✅ 用户确认，没有逐词核对 |
| 瘦身拿掉约 8 万个词后，词库不再被输入法自己清理 | ✅ 两小时后对比，丢 0 个 |
| 迁移结束时把词库导出成表格（词、拼音、次数、时间） | ✅ |
| 本仓库的脚本：导入、挑词、瘦身、排队、备份、对比 | ✅ 在词库副本上跑过；导入算出的记录和那次写进词库的逐字段一致（时间整体平移除外） |
| `setup.sh` 从零编译小工具、自检；随带的 imefuse 模块和上游那个提交逐字节相同 | ✅ 在禁止联网的沙盒里也跑完了 |
| 本仓库的脚本对着真的输入法和服务器：环境自检、排计划（停输入法、拍快照）、推一小批 16 条（输入法停 0.2 秒，约 8 秒后服务器收下）、推完用 `compare.py` 对比（词库和快照逐键一致） | ✅ 0.1.0 和 0.1.1 各跑过一次。0.1.1 那次前后对照，应用的「上次检查更新时间」和版本都没有变 |
| 自动更新开关的检查（0.1.1 加的） | 🟡 真的设置文件读出来是「关」，上一行 0.1.1 那次就是带着这个检查跑的。「开」和「没有记录」只在设置文件的副本上试过：这两种情况下，备份、排计划、推送、插队、导入、瘦身、恢复都在停输入法之前退出，词库副本没有变化；没有记录、但用 `status.py update-off` 记过确认之后，自检这一行显示 `ok`，推一小批照常进行；开关开着时，记过确认也照样退出；连续推送途中把开关打开，下一批之前退出，输入法照常在运行；设置文件读不出来时不停输入法，连续推送等一阵之后自己停下 |
| 本仓库的脚本里其余会停输入法、写真词库的路径（备份、插队、连续推送、没确认后补推、挑词子集、瘦身、导入、恢复） | 🟡 在替身环境里整套跑通（0.1.0 和 0.1.1 各跑过一遍）：词库是副本，输入法进程是模拟的（这套测试用的替身不在仓库里）。停、写、启、唤醒用的是「对着真的输入法和服务器」那一行验证过的同一段代码，这些命令本身没有对着真的输入法跑过 |
| 出错时的收尾（写到一半被 kill 或 Ctrl-C 后自动放回、日志结尾不完整时不写、输入法停不下来或抢先回来时不写、两个脚本同时跑时后来的让路、已拿掉的词的词条和读音索引不再推出去、输入法自己的队列超过一批时先推不加） | 🟡 只在替身环境里逐项试过（0.1.0 和 0.1.1 各一遍） |
| 从新版本退回 3.0.3 | 🟡 只做过一次，且手里有升级前的明文词库 |
| 全部做完后把 Mac 升回新版本 | 🟡 还没有做。升级时的词库转换见过一次（3.0.3 升 3.0.5，词都在），升级之后同步是否照常没有核对 |
| 安卓手机作为接收端 | ❌ 没有试过 |
| 没有 3.0.3 明文词库、只有加密词库的机器 | ❌ 没有办法 |
| 英文词、自定义短语（常用语）走这条通道 | ❌ 没做（常用语有它自己的同步开关） |
