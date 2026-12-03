# PRD Change Manager

面向 PRD 迭代的 AI Skill：基线对比 → 变更识别 → 影响分析 → 用户确认 → 局部写回 → 回读核验。

- 用户、项目、文档三级 SQLite 记忆，保留用户决定和修订历史。
- 业务版本与比较基准独立管理，沿用用户编号和更新记录习惯。
- 仅按批准范围写回；支持记录分资源修订链、部分授权及失败状态。
- 浅蓝色业务变化标记与表格格式保护规范，内容/格式/显示分别核验。

本仓库包含 Skill 规则、Python 记忆组件及测试。语义判断由宿主模型完成，飞书读写由宿主调用另行安装、授权的官方 CLI；不是后台自动监听服务，也不包含通用自动执行器。

## 安装与使用

下载并解压本仓库，将包含 `SKILL.md` 的目录复制到 `~/.codex/skills/prd-change-manager`。Windows 对应 `%USERPROFILE%\.codex\skills\prd-change-manager`。已有同名目录时先备份，保留自己的数据库。

在 Codex 中使用 `$prd-change-manager`，例如：“比较这份 PRD 和上次基准，先给变化、影响和版本建议，不写回。”文档需自行提供读取权限；真实写回仍需批准具体操作。

本地记忆组件要求 Python 3.10+，仅使用标准库。进入仓库目录运行：

```shell
python -m unittest discover -s tests -v
```

首次使用应先登记用户指定的初版。本仓库不附带用户数据库、真实 PRD、账号凭据或运行日志，不能据此恢复作者的私人版本历史。

## 目录

`SKILL.md` 为入口；`references/` 为审查、版本、飞书与表格规范；`scripts/` 为记忆组件及显式联调工具；`schemas/` 为迁移；`tests/` 为本地测试。联调脚本不属于普通单元测试，不会默认执行。

---

## 记忆组件接口

Python 3.10+，只使用标准库。本模块保存数据和检查执行记录，不调用模型或飞书。飞书实际操作由宿主通过已授权工具完成。

## 初始化与测试

```powershell
python scripts/memory_manager.py manager.db
python -m unittest discover -s tests -v
```

`MemoryManager(database)` 自动应用编号迁移，父目录需存在。实际数据放工作区 `.prd-change-manager/manager.db`，不放 Skill 安装目录。`:memory:` 可用于离线演示。

## 直接保存用户记忆

仅保存用户明确的规则、偏好和决定；讨论、假设及 AI 推断留在分析中。原文、差异和回执可自动留档。

```python
from scripts.memory_manager import MemoryManager

with MemoryManager(':memory:') as m:
    m.add_user('u', '用户')
    m.add_project('p', 'u', '课程项目')
    m.add_document('d', 'p', '课程 PRD')
    eid = m.remember('u', 'highlight', {'color': 'light-blue'},
                     statement='以后都用浅蓝色', project_id='p', document_id='d')
    assert m.recall('u', project_id='p', document_id='d')[0]['latest']['payload']['color'] == 'light-blue'
    m.correct(eid, {'color': 'gray'}, 'u', '改为灰色', expected_version=1)
    assert len(m.history(eid)) == 2
```

记忆无可信状态或额外确认；`remember` 必填 `statement`，可传 `expected_version` 防过期更新，`correct` 必须传当前修订。旧 `origin`、`confirmed_only`、`confirm()` 已移除。用户 ID 只查归属，身份和表述来源由调用方核实。

作用域：用户级不传项目/文档，项目级加 `project_id`，文档级再加 `document_id`。`recall` 只查精确范围，父级由宿主另读。同范围、kind、key 复用身份，更新追加修订，不覆盖或删除历史。

需求使用 `kind='requirement'`，须指定文档。用户明确指定关系时可用 `add_relation(source, target, type, evidence, actor=用户ID, statement=用户表述)`；AI 关系推断保存到审查报告或影响记录，不自动成为用户记忆。

## 连续修改使用上一项核验后的版本

下面只模拟回执，不执行飞书写入：

```python
with MemoryManager(':memory:') as m:
    m.add_user('u', '用户')
    m.add_project('p', 'u', '课程项目')
    m.add_document('d', 'p', '课程 PRD')
    review = m.start_review('d', '99', '100')
    changes = [m.record_change(review, None, 'body', 'P1', '旧内容', '新内容',
                               {'block': block}, {'replace_block': block})
               for block in ('b1', 'b2', 'b3')]
    m.finish_analysis(review, '三项明确修改清单')
    for change in changes:
        m.decide(change, 'writeback', 'u', '按这三项清单全部执行')
    for change, before, after in zip(changes, ('100', '101', '102'), ('101', '102', '103')):
        attempt = m.start_writeback(change, before)
        # 此处应由外部工具实际执行，然后重新读取并核对；示例仅模拟结果。
        m.finish_writeback(attempt, verified=True, result_revision=after,
                           verification={'readback': '离线示例：内容匹配'})
```

首项对照审查起点，后续跟进同审查、同资源上一成功版本并记录前驱 ID。未知外部改动、无授权、授权撤销或已有 pending 均被拦截；成功操作不重复登记，跨连接也不能并发开始同资源写回。

正文默认 `resource_key='document'`，起点为审查目标 revision；表格在 `record_change` 指定 `spreadsheet:<真实token>` 和独立 `target_revision`。同工作簿子表共用版本链，正文及不同工作簿各自独立；表格修订不覆盖正文 current_revision。

失败可能已生效，结果不明就停止；回读证明未写入且版本匹配才可重试，登记 `verification={'not_applied': True, 'readback': 证据}`。已生效但未登记时核对现状，为剩余项建新审查，不重复追加。没有自动回执恢复器。

## 保留的工作状态

长期记忆无需确认，但真实飞书操作仍须具体授权。分析 pending/analyzed/failed、操作批准/拒绝、写回 pending/applied/failed 分开保存。`finish_analysis` 后不能经 API 替换原报告、变更和影响；修正方案应新建审查。`decide(..., purpose='review', approved=True)` 会推进 reviewed_revision，只在用户接受该范围作为比较基准时调用。连续写回本身不推进基准、不反复升级业务版本。

`finish_writeback(verified=True,...)` 必须有结果修订及核验证据，但只检查登记条件，不亲自读取飞书。工具权限、用户授权、实际执行成功是不同事项。未知并发修改、跨接口事务和原子回滚不由本模块解决。

## 数据结构与升级

- `users/projects/documents`：归属及文档进度。
- `entities/memory_revisions`：当前用户记忆身份与无可信状态的修订历史。
- `snapshots`：正文快照及版本、元数据。
- `reviews/changes/impact_analyses`：审查、差异与分析档案。
- `requirement_relations`：用户明确指定的需求关系。
- `confirmations/writeback_attempts`：操作授权与执行尝试；旧 knowledge 确认只作历史保留。
- `schema_migrations`：结构升级编号。

迁移：001建旧结构，002保护历史，003建无可信状态的 `memory_revisions`，004加分资源写回链。已发布 SQL 不改写，只追加。旧 `entity_revisions` 及确认记录完整保留；仅导入有用户批准凭据的修订，保留版本号/历史 ID，不将旧 AI 观测升级为规则。新记忆不写旧表，`history/recall` 不返回旧可信等级。

升级前先备份。迁移使用 BEGIN IMMEDIATE 和事务，已应用编号跳过，失败回滚；未来版本拒绝打开。启用外键、范围唯一约束和追加历史保护。一个连接用于单线程，不同连接的写事务由 SQLite 串行化。

## 测试与边界

测试覆盖旧库迁移及旧数据保留、直接保存与纠正、作用域隔离、过期更新、三项连续写回、外部版本冲突、部分批准和撤销、跨连接 pending 防护、结果不明失败、正文/工作簿独立修订、重复执行及事务回滚。

未实现独立语义 Diff、影响推理、后台监听、语义检索、多机同步或通用飞书执行器。当前新增的是本地连续版本检查，不表示外部写入具有原子性。飞书显示核验必须使用用户允许的方式；未经明确允许不得打开、查看或操作浏览器。

`scripts/lark_writeback_smoke_test.py` 是另一个显式授权的单行联调工具，要求 `--authorized-append-and-delete`，不能混入本地单元测试或自动运行。运行方法和安全边界见 `references/lark-writeback.md`。
