# Manifest 读取约定

本文件补充 `docs/development/CIVET_PROJECT_SPEC.md` §15.3 的实现细节。它不改变论文定义，也不另立一套数据规范。DATA-001 只读取和验证；下载、拆段和查询生成分别留给 DATA-003 与 DATA-004。

## 路径

正式 manifest 位于 `<project>/data/manifests/<dataset>-<version>.json`。项目根目录由这个位置决定，不使用进程的当前工作目录。

`series.path` 是相对于项目根目录的 POSIX 路径，并且必须落在 `data/processed/` 下，例如 `data/processed/tiny/v1/series_000.npy`。绝对路径、反斜杠、盘符和 `..` 都拒绝。解析后的真实路径也必须仍在 `data/processed/` 内，因此指向外部文件的符号链接不能通过。`data` 或 `data/processed` 本身如果是符号链接或 Windows junction，也会被拒绝；解析后的 processed 根还必须位于项目根目录内。文件符号链接测试在没有创建特权时仍会跳过，这个跳过不是通过。`np.load` 使用 `allow_pickle=False`。

## 字段

顶层字段和每条 `series` 的字段与 §15.3 的名单一致。缺少字段是错误。允许为 null 的是尚未发生或测试夹具中明确空着的 provenance：`source_url`、`source_citation`、`license`、`download_utc`、`raw_sha256`、`parser_git_commit`、`channel`、`units`、`sampling_interval`、`transform`、`missing_rows`、`split_count`、`seed`、`notes`，以及序列上的 `start_time` 和 `end_time`。

`dataset_id`、`version`、`processed_sha256`、`series` 和 `total_points` 不能为 null。测试夹具里的 null 只表示该项没有真实来源，不能写成虚构的 URL、许可证或 Git SHA。

## 校验

`series.sha256` 是对应 `.npy` 文件全部字节的 SHA256，使用小写十六进制。读取按块进行。校验失败时拒绝整个 manifest，不跳过该记录，也不改写校验值。

`processed_sha256` 是项目约定，不是论文公式，也不是把所有 `.npy` 字节直接串联后的哈希。对按 manifest 顺序排列、并且已经核对过文件哈希的记录计算：

```text
entries = [[series_id, n, file_sha256], ...]
processed_sha256 = SHA256(JSON(entries, ascii, no extra spaces))
```

空的 `series` 列表对应 `JSON([])`。它随 series id、长度、文件内容和记录集合变化，不随 JSON 缩进或绝对路径变化。

`raw_sha256` 是必需字段。它的值可以是 null，也可以是 64 位小写十六进制；字段缺失会被拒绝。这里没有原始文件路径，所以不声称已经核对下载文件。原始文件核对留给 DATA-003。

完整 manifest 文件的 SHA256 与 `processed_sha256` 不是同一个标识。前者跟踪某一次 provenance 文本，后者跟踪已验证的处理后记录集合。索引用哪一个核对身份留给以后的 INDEX 任务。身份不使用对象地址、Python 内置 `hash()` 或可变 metadata。
