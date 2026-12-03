# 社区触读展台导览服务

策展编辑登记手势和讲解，按原稿试读后发行固定版。值班员为展台装版并开场。访客逐个提交触读符号，服务在讲解确定时立即记录实播。闭馆时，值班员按场次核对实际讲解、接受的输入及原版次。

## 运行

需要 Python 3.11，仅使用标准库和 SQLite。以下命令自项目根目录运行。

```sh
python3 -B -m session.http_api --db ./guide.sqlite3 --port 8041
python3 -B check_project.py
python3 -B -m tests.fixture
```

服务监听 `127.0.0.1`。`--init-only` 建表后退出。同一库反复初始化或重启都会保留现有记录，演示使用自己的临时新库。完整回归入口 `check_project.py` 随平台导出提供。也可以用 `python3 -B -m unittest discover -s tests -t .` 直接执行测试包。

## JSON HTTP 接口

`POST` 使用 UTF-8 JSON 对象。ID 字段 `draft_id`、`version_id`、`session_id`、`review_id` 为正的 SQLite 整数，GET 查询字符串使用十进制。`station_id`、`stream_id`、`request_id`、符号、提示引用和文本均为非空字符串。字符串按原值比较，纯空白无效。请求参数需与下表一致。

| 方法与路径 | 参数 | 成功响应 |
| --- | --- | --- |
| POST `/draft` | `symbols`、`cues`、`rules` | 201，`draft_id` |
| POST `/proof` | `draft_id`、`symbols` | 200，`draft_id`、`status`、`interpretations` |
| POST `/release` | `draft_id` | 201，`draft_id`、`version_id` |
| POST `/open` | `station_id`、`version_id` | 201，`station_id`、`version_id`、`session_id` |
| POST `/append` | `session_id`、`stream_id`、`request_id`、`symbol` | 200，`status` 为 `accepted`，另有 `input_count`、`emitted` |
| POST `/finish` | `session_id`、`stream_id`、`request_id` | 200，`status` 为 `finished` 或 `ambiguous`，另有 `input_count`、`emitted` |
| GET `/history` | `session_id`，可选 `stream_id` | 200，`session_id`、`version_id`、`outputs`，指定串时回带 `stream_id` |
| POST `/close` | `session_id` | 200，`session_id`、`review_id`，重复收场复领原号 |
| GET `/review` | `review_id` | 200，`review_id`、`session_id`、`station_id`、`version_id`、`streams`、`outputs` |

追加和结束的成功回执还回带 `session_id`、`stream_id`、`request_id`、`version_id`。`emitted` 只包含该次请求实际新增的条目。`samples/guide.json` 是可直接提交给 `/draft` 的文档。`symbols` 是无重复的声明列表，`cues` 是提示引用到文本的对象，`rules` 是有序列表，每条含 `symbols` 和 `cues` 两个非空列表。规则使用已声明符号，同一个完整手势只定义一次。草稿允许保存尚待检查的引用，校样和发行都会检查所有引用是否在本稿中。校样只列能覆盖整段试读的解释。每项含按稿内从 1 起算的 `rule_numbers` 和有序 `cues` 文本，解释按规则序号排列。不同分词的提示文本序列有差异时校样状态为 `ambiguous`，否则为 `complete`。

## 触读与实播

开放追加时，服务考虑所有完整分词和所有尾段仍能补成一条手势的分词。尾段所对应的整段提示参与比较。所有候选的可见提示文本逐位取共同前缀，立即兑现超出已经实播的部分。结束请求只考虑完整分词。多个完整分词的文本序列相同可以正常结束，存在差异时只兑现共同新增部分并以歧义终结。每个实播条目含 `stream_id`、从 1 起算的串内 `position`、从 1 起算的场内 `sequence`、`text`、`version_id`、`request_id` 和播出时已接受的 `input_position`。同文异位分别记录。空新增和空历史均返回空数组。夹具以已提交的实播条目为现场输出。

例如固定版定义 `x → G`、`xy → G,H`、`yz → K`。输入 `x` 的完整解释及未完 `xy` 均先给出 G。开放 `xy` 仍可结束为 `xy` 或继续为 `x`、`yz`，因此当时保持 G。一个访客在这里结束，只新增 H。另一个访客在这里输入 `z`，只新增 K。两条路径的输出位置均是 1、2。`samples/day.json` 记录普通触读及这两条路径的输入，演示通过正式 HTTP 入口做完试读、发行、开场、逐步查询和收场。

请求号以场次为作用域，绑定操作、串号和符号。已知场次中的首个格式合法请求固定其业务结果，包含可复领的业务拒绝。原参重投返回相同状态码和 JSON，包括原新增条目，即使串已推进或场次已关闭。参数变化返回冲突。新请求只能写入开放场次中的开放串。首次合法追加才建立串。非法追加和无法完整分词的结束保留原串与原实播。场次与串可以用 `/history` 查询，存在但未出声的串返回空列表。

关闭前该场所有串必须终结，歧义终局也允许收场。复盘的 `streams` 按首次接受顺序列出串号、原符号、各符号的原请求号、终局及结束请求号。`outputs` 按场内实际次序保留对应历史条目并附 `input_symbols`，表示当时已接受的输入前缀。发行新稿不会改变已装版的活跃场和已关闭场的旧文本或版号。

## 错误

JSON 错误对象包含 `error`、`message`，给定额外信息时包含 `details`。400 表示请求结构不合法。404 表示稿、版、场、串、复盘或入口不存在。409 表示展台已活跃、场或串已终结、请求号冲突或仍有开放串。422 表示引用失效、符号未知、追加后无可延伸解释或试读及结束无完整分词。输入、实播、回执在同一事务中提交。内部一致性或存储失败回滚整次工作。
