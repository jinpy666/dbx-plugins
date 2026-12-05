---
name: dbx-mail-upstream-sync
description: 跟进对标上游 flectar/mail 的新提交并决定是否吸收：抓取 pin 以来的 commits，区分安全修复/功能/渲染器噪音，判断对我们的实际影响，走「补丁回填」或「整体 re-vendor」，处理补丁冲突与迁移号撞车，跑单测/引擎冒烟验证。当用户说「跟进对标项目」「看上游有没有更新」「吸收上游改进」「比对 flectar」或要决定某项上游改动是否同步时使用。
---

# DBX Mail 上游同步（flectar/mail）

本插件（`dbx-mail/`）的功能面以 `flectar/mail` 为对标，core 以 vendoring 方式
引入，所以「上游更新」不是自动的：每次都要判断**哪些改动真的到达我们的执行路径**，
再选回填还是整体升级。

```
pin == main HEAD ? ── 是 ──→ 无更新，结束（可顺手看 tag 是否指向同一 commit）
        │
        否
        ↓
过滤 l10n / 上游 Slint-blitz 渲染器 / 平台封装 ── 全砍掉后还剩什么？
        ├─ 只落在我们调用得到的 core 路径 ──→ 路线 A：补丁回填（第 4 节）
        ├─ 依赖我们不支持的协议/账户类型 ──→ 只同步类型枚举，功能不抄（第 3 节）
        └─ 想整体跟上游 ──→ 路线 B：先查补丁冲突与迁移号（第 5 节）
```

## 事实来源（按权威顺序）

1. `vendor/flectar/UPSTREAM.md` 的 `commit:` 行 —— **唯一 pin**
2. `scripts/vendor-flectar.sh` 的 `UPSTREAM_COMMIT`（必须与 1 一致）
3. `scripts/vendor-patches/README.md` —— 手写的补丁真相、已知冲突点、下次升级清单
4. `docs/IMPL_PLAN_FULL_PARITY.zh-CN.md` —— 差距矩阵与批号（B0–B13）
5. `docs/PROGRESS-*.md` —— 已完成批次与验证记录

**core 版本号（`0.2.29`）不随内容变化**，不能用来判断有没有更新。

## 1. 抓取上游状态

```bash
PIN=$(sed -n 's/^commit:[[:space:]]*//p' vendor/flectar/UPSTREAM.md | head -1)
gh api 'repos/flectar/mail/commits?per_page=1' --jq '.[0] | "\(.sha[0:8]) \(.commit.committer.date)"'
gh api "repos/flectar/mail/compare/$PIN...HEAD" --jq '.ahead_by, (.files[].filename)'
gh api 'repos/flectar/mail/releases?per_page=3' --jq '.[] | "\(.tag_name) \(.published_at)"'
gh api repos/flectar/mail/git/ref/tags/<tag> --jq '.object.sha[0:8]'   # tag 指向哪个 commit
```

- `compare` 的 `.files` 最多 300 条；实质提交用
  `.commits[] | "\(.sha[0:8]) \(.commit.message | split("\n")[0])"` 再 `grep -viE 'l10n|translation|weblate'`。
- 「有更新」= pin ≠ main HEAD；tag 若指向同一 commit，用版本号沟通更清楚。
- `gh api` 偶发 `EOF` / `SSL_ERROR_SYSCALL`：重试几轮，或换 WebFetch
  （`raw.githubusercontent.com`、commit/compare 页面）。

## 2. 先砍三类噪音

| 路径 | 处理 |
| --- | --- |
| `lang/**/*.po|.pot`、`chore(l10n)` | 忽略。我们有自有七语（zh/en/zh-TW/es/it/ja/pt） |
| `src/**`、`ui/**`、`crates/blitz-*`、`patches/blitz/**` | 上游 Slint/blitz 桌面渲染器；我们的读者是浏览器 + DOMPurify（`src/lib/html.ts`），不适用 |
| `platform/**`、`resources/**` | 系统级封装，不适用 |

## 3. 影响判定（问四个问题）

| 问题 | 怎么查 | 结论 |
| --- | --- | --- |
| 改的是 core 哪条路径，我们调用了吗？ | `backend/src/engine/*`、`backend/src/mime.rs`、`backend/src/files.rs` 对 core 的调用 | 调用 → 必须吸收 |
| 是否只在特定协议/账户生效？ | 上游的 `match (provider, mail_protocol)`；我们 `backend/src/engine/hostconn.rs::protocol_of` | 我们不走该协议 → 无触发路径，只同步类型 |
| 是否新增公共 API / 枚举值？ | `grep -oE 'pub (async )?fn [a-z_0-9]+'` 对比 pin 与 HEAD | 要补 RPC + TS union + 七语文案 |
| 是否新增迁移？ | `crates/flectar-mail-core/src/db/migrations/` 与 `migrations.rs` | 见第 5 节迁移号规则 |

已知映射（避免重复考古）：

- 附件缓存落盘 = `Core::get_attachment` → 我们 `backend/src/engine/cloud.rs`、`parts.rs`。
- 正文/内嵌图：我们**不用** core 的 `sanitize_html` / `rewrite_cid_src`，走自己的
  `backend/src/mime.rs`（mail-parser 解析 + cid→data URL）。core 的 MIME 净化类修复
  通常只作参考，真正的等价风险要单独审自己的实现。
- 云端规则只对 `(Gmail, MailProtocol::Gmail)` 与 `(Microsoft, MailProtocol::Imap)` 生效；
  我们 Gmail 走 IMAP、微软走 Graph → 暂无触发路径。

## 4. 路线 A：补丁回填（默认，pin 不动）

适用：安全修复或小行为修正，且落在我们调用得到的 core 路径。

1. 直接改 `vendor/flectar/`，先跑
   `cd vendor/flectar && cargo test -p flectar-mail-core --lib <filter>`。
2. 生成补丁：对每个改动文件 `diff -u <pristine> <changed>`，首两行改成
   `--- a/<path>` / `+++ b/<path>`；顶部写 `Subject:` + 中文理由
   （为什么、对应上游哪个 commit、重放顺序）。文件名接到现有编号后。
3. 在 `scripts/vendor-patches/README.md` 表格加一行，在
   `vendor/flectar/UPSTREAM.md` 的补丁列表加一条（脚本重放时也会这样列）。
4. **验证重放**（关键，不能只信 `git apply --check`）：

```bash
TMP=$(mktemp -d); cd "$TMP"; git init -q
git remote add origin https://github.com/flectar/mail
git fetch -q --depth 1 --filter=blob:none origin "$PIN"
git checkout -q FETCH_HEAD
git sparse-checkout set --skip-checks crates/flectar-mail-core
for p in <repo>/scripts/vendor-patches/*.patch; do patch -p1 -d . -s -i "$p" || break; done
diff -r -q crates/flectar-mail-core/src <repo>/vendor/flectar/crates/flectar-mail-core/src
```

`diff -r` 必须无输出：工作树就是「上游 + 补丁」的可复现结果。

## 5. 路线 B：整体 re-vendor

前置检查，顺序不能反：

1. 新 commit 上逐个 `git apply --check <patch>`，记录失败文件（含行号），估手工合并量。
2. **迁移号**：`LATEST_VERSION = MIGRATIONS.len()`，**数组位置就是 `user_version`**，
   已发布用户库停在当前最大值。
   - 规则：**已发布版本占用的号永远不动**。我们的 Graph 迁移是
     `080_graph_app_only.sql`（`Migration::GraphAppOnly`）；升级时上游任何 ≥080 的
     迁移都要改名为 `081_...`，并同步 `include_str!` 与注册顺序。
   - 改完更新 `scripts/vendor-flectar.sh` 的守卫（它在叠补丁**之前**检查上游是否
     已出现 ≥ 本地最大号的迁移，发现就中止）。
3. 改 `UPSTREAM_COMMIT` → `scripts/vendor-flectar.sh --force` → 修好每个冲突补丁。
4. 枚举/模型新增（如 `ServerRulesState`）：补 backend 的 `answer_from` 一类转换、
   前端 TS union、七语文案；漏掉的 `match` 让编译器指出来。
5. **未提交的工作树先另开分支**：这是大改动，别和正在进行的功能混在一起。

## 6. 验证清单（按改动面选）

- 必跑：`cd backend && cargo test --bin backend`（全量）
- core 改动：`cd vendor/flectar && cargo test -p flectar-mail-core --lib`
- 引擎/启动/协议：`cargo build --bin backend && node scripts/engine-check.mjs`
- 阅读器/HTML 净化：`npm run build && node scripts/sanitize-check.mjs`
- UI 文案：七语齐（缺键编译报错）
- 补丁改动：第 4 节的重放 + `diff -r`

## 7. 记录与交付

- 手写真相只写 `scripts/vendor-patches/README.md`（含「下次升级」实测结论）。
  `UPSTREAM.md` 由脚本生成，只补脚本也会产出的行。
- 报告顺序：pin → 上游 HEAD/tag → +N commits（实质提交数）→ 变更分类 →
  **对我们的影响（能不能触发）** → 升级风险（冲突文件、迁移重排）→ 建议。
- 不要把「整体升级」当成默认动作：把回填与升级的代价写清楚，让用户选。

## 8. 常见坑

- **版本号不 bump**：只有 commit 可信；同一版本号下内容可能已变。
- **上游的净化修复 ≠ 我们安全**：我们的净化在浏览器侧，服务端拼 HTML 的地方
  （如 `data:` URL 的类型直接来自 `Content-Type`）要单独审计。
- **解析器会归一化，但不保证合法**：mail-parser 把 `image/png"><svg…` 截成
  `image/>`，仍不是合法 media type；别假设「解析器挡住了」。
- **只发 darwin 不等于问题不存在**：core 代码跨平台，附件缓存目录跨设备共享，
  Windows 盘符逃逸是潜在问题。
- **`compare` 返回的提交可能是旧日期**：fork 合并会把 11 月的提交带进「新增」，
  按 commit 是否在 pin 的祖先链上判断，不要看日期。
