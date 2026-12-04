---
name: prd-change-manager
description: 对比 PRD 本次与上次或指定业务版本，整理需求变化、影响及版本建议，管理 SQLite 记忆，并按明确确认的清单局部写回飞书。用户说“这次改了什么”“管理一下改动”“整理 V1 到 V2 记录”时使用；历史读取和自动分析执行器未全部实现。
---

# PRD Change Manager

先读 [审查交互流程](references/review-workflow.md)；涉及基线、编号或版本对比读 [版本规则](references/version-policy.md)，远程读写读 [飞书接入与写回](references/lark-writeback.md)。默认只分析；“管理一下”“继续”“确认报告”不单独授权改原文，已明确批准的操作不重复询问。

已实现本地记忆，实测过官方 CLI 当前文档读取、追加、删除及回读；其他环境仍须检查工具、profile、身份和权限。分析由宿主结合快照完成，没有独立解析器、语义 Diff、需求匹配或批量执行器；远程历史正文读取未全面验证，不编造历史。

表格写回前读 [格式与可读性](references/table-layout.md)，保留原样并检查新增/删除后的宽高、换行和描述完整性。内容、格式属性、实际显示分别核验，不承诺未验证的多维表格能力，不因此擅改历史格式。

## 使用方法

接口和数据库结构见 [README.md](README.md)。以 Skill 安装目录为导入根，使用 `from scripts.memory_manager import MemoryManager`；脚本和 SQL 路径也相对该目录。

使用已有 Python 3.10+；命令不可用时查找已安装解释器，不自动安装。初始化/迁移：`python scripts/memory_manager.py <database>`；测试：`python -m unittest discover -s tests -v`。

数据优先用用户指定位置，否则复用工作区 `.prd-change-manager/manager.db`；不存在时先检查用户提供的其他历史位置。仅在工作区建库，不写入 Skill 安装目录。首次报告实际绝对路径，后续复用。

## 执行流程

1. 确认用户、项目、文档，查旧记录再新建；归属不明才询问。用户 ID 仅作本地归属标识，不是登录身份。
2. `save_snapshot`、`record_change`、`record_impact` 可自动保存真实快照与分析证据；不编造 revision、编辑者或历史，不自动转为长期记忆。
3. 仅将用户明确的规则、偏好和决定用 `remember(..., statement=实际表述)` 保存，直接生效，无可信等级或二次确认。讨论、假设、未决提案及 AI 推断留在报告；`recall` 返回该作用域最新用户记忆。
4. 纠正用 `correct`，提供拥有者、实际表述及刚读取的 `expected_version`，保留旧修订。不使用已移除的 `confirm`、`origin`、`confirmed_only`；迁移保留历史，只导入有用户决定凭据的旧知识。
5. 用 `finish_analysis` 完成分析。`decide(..., purpose='review', approved=True)` 会推进 `reviewed_revision`，仅在用户接受该范围为下次基线时调用；部分认可保留原基线。具体写回授权记录为 change 的 `purpose='writeback'` 决定。
6. 官方 CLI 执行外部操作；`start_writeback` 核对首项起点，后续跟进同审查、同资源上一步已核验版本。正文用 `document`，工作簿用 `spreadsheet:<token>` 及独立起始 revision。记忆接口不调用飞书；真实执行并回读后才用 `finish_writeback` 登记 `applied`。未知修订、pending 或结果不明时停下核查。测试只用临时库，不混入发布记录。

用户明确的版本规则存项目级；业务版本映射与比较基准分别存文档级，互不自动推进。保存记忆不授权写飞书，没有独立版本模块。原文、回执和数据库放工作区，不修改 `sources/`。未经明确允许不打开、查看或操作浏览器；未核验显示时如实说明。

分别查询用户、项目、文档作用域，不串用其他项目规则。需求关系与影响判断保留证据，`confirmed_impact` 不等于用户确认。

## 输出

按 [固定反馈格式](references/review-workflow.md#每次给用户的反馈) 依次说明范围、变化、影响、版本、执行结果、待批准操作及确认事项。小改动用一张前后表加数句，可合并段落、略去空项；首次分析必须交代当前/建议版本及发布状态。用户指定格式优先，但不得漏掉修改内容、版本和执行结果。写回后报告事实，不将计划当成功；这是宿主规范，不是自动检查器。

优先级：本次明确指令＞文档规则＞项目/公司规则＞用户通用偏好＞默认模板。保留既有编号、记录表的列/位置/日期/历史；冲突先说明，不强套四列表格，也不从编号外观猜升号语义。

必要时说明已保存决定、历史和真实存储位置；分析、授权、写回状态分开，部分成功不称整体完成。缺原文、连接或能力时说明限制，继续可完成的部分。
