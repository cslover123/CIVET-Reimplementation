# 外部来源

访问日期：2026-11-26。本阶段没有把作者源码复制进本项目，没有逐行翻译实现，没有执行 `test.sh`，也没有安装 C++ 工具链或下载大型数据。

## 论文

| 项 | 本次状态 |
|---|---|
| 文献 | [P] Xiong, Zhang, Wang, He, Wang, and Wang, PVLDB 17(9):2123–2135, 2024. DOI https://doi.org/10.14778/3665844.3665845 |
| 本地 PDF | [P] `references/CIVET.pdf`，6,210,967 字节，SHA256 `8da6722b7d802cdbf4063f4e7aa0d1c94b8949e9ca0783f72ebc53bda0880668`，与规范 §5.1 相同 |
| 在线 PDF | [V] HEAD `https://www.vldb.org/pvldb/vol17/p2123-he.pdf` 返回 200，`Content-Length: 6210967`，类型 `application/pdf`。未下载正文，二进制是否相同仍是 [U] |
| 许可证 | [P] 论文首页声明 CC BY-NC-ND 4.0。`.gitignore` 排除 `references/*.pdf` |

## 作者代码

| 资源 | 2026-11-26 的实际结果 |
|---|---|
| https://github.com/CIVET-TS/CIVET | [V] HTTP HEAD 返回 404。内容无法区分删除、私有或改名 |
| https://github.com/hrxiong/CIVET | [V] `git ls-remote --heads` 成功。`refs/heads/main` 为 `936b0dce28f393993e07e9a01ee1e4d5ce74f23a` |
| 递归树 | [V] GitHub Git Trees API 返回同一 SHA，61 个条目。只保存了路径和大小，没有下载源码 blob |
| README | [V] raw README 195 字节。内容是 `cmake .`、`make`、`sh test.sh`。没有依赖和平台说明 |
| LICENSE | [V] raw LICENSE 18,092 字节，文件头是 GNU GPL version 2, June 1991。没有打开各个源文件检查 copyright header，因此 or-later 是否逐文件声明仍是 [U] |
| `CMakeLists.txt` | [V] raw 路径返回 404。61 个树条目中也没有 `CMakeLists.txt` 或 `Makefile`。README 中的构建命令在这个 commit 上没有对应文件 |
| `test.sh` | [V] 已读取 737 字节。它设置 `minl=256,maxl=512,W=26,H=26,window_size=20`，调用 `./USIndex`，并包含 `rm -rf ${index_dir}`。本次没有执行 |
| 目录 | [V] 可见 `isax/` 的 C 头文件和 `.c`，`usi/` 与 `main/` 的 C++ `.cpp`，以及 `data/sample_data/{data,query}`。sample data 约 1.8 MB，query 约 14 KB。没有下载，也没有运行 |
| 构建与行为 | [U] 没有编译，没有运行，没有核对距离、SAX cardinality、block builder 或 Algorithm 2 的实际代码 |

作者实现语言可以从树中的 `.c` 和 `.cpp` 确认是 C/C++。[V] 这与论文 §6 的 C++ 实验描述一致，但不证明该 commit 就是论文二进制。

复现路线保持 paper-only。作者仓库不可用或不能安全编译时，不阻塞课程实现。

## 本项目环境中的库

2026-11-26 再次执行 `pip freeze --exclude civet`，结果与 `requirements-lock.txt` 的版本行完全相同。`pip show` 给出：

- `pillow==13.0.0`，`Required-by: matplotlib`，许可证字段 `MIT-CMU`。
- `python-dateutil==4.0.0`，`Required-by: matplotlib`，自身要求 `tzdata`，许可证字段 `BSD-3-Clause`。

二者都是 matplotlib 3.9.2 的已安装依赖，不是手写进直接依赖列表的包。DEC-002 接受这份 lock。本期没有哈希锁定。

MATH-001 查看 Equation 14 字形时，使用了系统解释器 `E:\python\python.exe` 中已有的 PyMuPDF 1.27.2.2，只把本地 PDF 第 6 页光栅化后阅读。该库不在 `.venv` 中，也没有加入 `pyproject.toml` 或 lock。

| 包 | 版本 | METADATA 中的许可证 |
|---|---|---|
| numpy | 1.26.4 | BSD 版权声明 |
| numba | 0.60.0 | BSD |
| llvmlite | 0.43.0 | BSD |
| scipy | 1.13.1 | BSD 版权声明 |
| matplotlib | 3.9.2 | Matplotlib License，1.3.0 及之后版本 |
| psutil | 6.0.0 | BSD-3-Clause |
| pytest | 8.3.3 | MIT |
| hypothesis | 6.112.0 | MPL-2.0 |
| pillow | 13.0.0 | MIT-CMU |
| python-dateutil | 4.0.0 | BSD-3-Clause |
| contourpy | 1.3.3 | BSD-3-Clause |
| fonttools | 4.68.0 | MIT |
| kiwisolver | 1.5.1 | Modified BSD |
| cycler | 0.12.1 | BSD 版权声明 |
| pyparsing | 3.3.3 | MIT |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pluggy | 1.7.0 | MIT |
| iniconfig | 2.3.1 | MIT |
| attrs | 26.1.0 | MIT |
| sortedcontainers | 2.4.0 | Apache 2.0 |
| tzdata | 2026.6 | Apache-2.0 |
| colorama | 0.4.6 | License 字段为空，不补写 |

Python 3.11.9 由 winget 包 `Python.Python.3.11` 安装，解释器使用 PSF License。项目自身许可证尚未由团队选择。

## 明确没有使用的操作

- 没有 clone 作者仓库。
- 没有把 GPL 源码放进 `src/`。
- 没有运行包含删除命令的 `test.sh`。
- 没有访问 UCI 或 PhysioNet 的数据文件。

上面这一条是 2026-11-26 的记录。2026-11-28 的 DATA-003 已经下载 UCI household power，见下一节。

## UCI household power（2026-11-28）

DATA-003 使用 UCI Individual Household Electric Power Consumption 作为 GAP-source subset。它不是论文作者的 GAP 10M 文件。

- 页面：https://archive.ics.uci.edu/dataset/235/individual+household+electric+power+consumption
- DOI：https://doi.org/10.24432/C58K54
- 实际下载 URL：https://archive.ics.uci.edu/static/public/235/individual%2Bhousehold%2Belectric%2Bpower%2Bconsumption.zip
- 下载 UTC：2026-11-28T01:23:21Z
- 引用：Hebrail, G., & Berard, A. Individual Household Electric Power Consumption. UCI Machine Learning Repository.
- 许可：CC BY 4.0
- 压缩包 SHA256 是本机计算值 `9f84b46ade8a2d8e1286ec4b2b6c2987a45a755c59f263be3b3b3d10dfbda3ff`，20,640,916 字节。发布者没有随这次下载提供 checksum。
- 成员 `household_power_consumption.txt` 的解压内容 SHA256 也是本机计算值 `4259c9d7ece5dbee9ab8d53682baac68d791c864f0f64a52b4043cb3b90894b7`，132,960,755 字节。
- 通道 `Global_active_power`，单位 kW。没有使用 pandas、requests 或 ucimlrepo。

Appliances Energy Prediction 只保留解析器和离线夹具，没有下载。它的页面是 https://archive.ics.uci.edu/dataset/374/appliances-energy-prediction ，DOI 是 https://doi.org/10.24432/C5VC8G ，许可同样是 CC BY 4.0。细节见 `docs/design/real_data.md`。
