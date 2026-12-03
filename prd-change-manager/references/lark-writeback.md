# 飞书接入与局部写回

## 接入及读取

查找官方 `lark-cli`（可检查工作区 `.tools/`），用 `--help` 和嵌入的 `skills read` 核对参数。不将机器路径、profile、账号、文档 URL 或密钥固化到通用 Skill。

用 `profile list` 查配置，显式传 `--profile <profile>`、`--as user`，不切换全局默认。必要时用 `auth status --json --verify` 查身份、scope 和在线状态；本地 ready 不等于在线通过，实际权限也不等于本次授权范围。

缺权限时先查 scope 名称，仅申请所需权限。用 `--no-wait --json` 发起，展示原样 URL 和 PNG 二维码；用户完成后，用同一 profile 和 device code 接收结果。不输出 secret/token，不绕过策略；区分文档共享不足与账号策略拒绝，不盲目重建账号。

当前内容用 `docs +fetch --doc <url> --as user --detail with-ids`。保存原始响应，核对 ok、document_id、revision、正文、reference_map 和降级提示；局部读取不当全文快照。

历史比较优先用本地确切快照；远程历史须查当前 CLI 参考并验证返回标识，不混用 revision/history version 或以当前稿冒充历史。

## 按批准清单写回

表格写回遵循 [格式与可读性](table-layout.md)，分别记录内容与布局证据，不以单元格值正确代替格式核验。

写回前须有明确批准的 O 清单，读 `lark-doc/references/lark-doc-update.md` 及对应 XML/Markdown 规则。重读当前版本与目标块；不同于审查基准则停止重分析。

优先 str_replace 或局部 block_replace/block_insert_after/block_delete，必要时 dry-run，不默认 overwrite 全文。正文、版本号、记录分项执行；每步使用新读到的 revision/块 ID，结构变化后重新定位。

退出码正常、ok=true、result=success 且无未处理 warning 后，仍须回读目标及非目标内容才记 applied。partial_success、异常或回读失败均保存回执并停止；不盲目重试或覆盖全文修复。

连续写回使用同一 review 中按资源分开的修订链。`record_change` 正文默认 `resource_key='document'`，起点为 review.target_revision；嵌入工作簿必须显式传 `resource_key='spreadsheet:<token>'` 和该工作簿的 `target_revision`。同一工作簿不同子表共用工作簿修订链，正文与工作簿不能混用编号。

首项读取版本后调用 `start_writeback(change_id, observed_revision)`；实际执行并回读后调用 `finish_writeback(..., verified=True, result_revision=新版本, verification=真实证据)`。下一项重读，程序核对同 review、同资源的上一核验版本并保存 `predecessor_id`。文本/范围不变沿用授权；未知修订、pending 或无授权项被拦截，新 review 不借用旧链。

异常后仅在回读证明未生效、版本仍匹配时重试，失败记录带 `verification={'not_applied': True, 'readback': 证据}`。结果不明则停止；已生效但未登记时核对现状，为剩余操作建新审查，不重复原操作。本模块不自动执行外部操作或提供跨接口原子回滚。

新快照不自动成为发布版或下次基准；反馈实际版本及成功、失败、跳过项，不把部分成功称全部完成。

## 颜色写回核验

执行前先核对当前 XML 格式参考。当前 CLI 支持 `<span background-color="light-blue">文字</span>`；实测回读会规范化为 `rgba(186,206,253,0.7)`，是同一种浅蓝色背景。比较时接受该已验证的等价映射与等价的富文本嵌套，但必须保留文字、加粗/链接等原有语义和非目标格式。不要将任意颜色都忽略掉来通过校验。

写入后校验不匹配时先停止并查回读。若仅是等价色值转换，可在保存核验证据后登记该步成功，继续尚未执行项；不能盲目重写可能已生效的操作。列表在 XML 中可能是无 ID 的 ul/ol 容器，实际端点为有 ID 的 li；范围操作前核对其真实同父关系。

## 显式单行联调

`scripts/lark_writeback_smoke_test.py` 只在用户明确同意向指定文档添加“API 写入测试”并删除时运行，需显式授权 flag。输出放新的工作区目录；不能自动作为初始化、普通审查或单元测试运行。测试会增加远程 revision，正文清理后历史痕迹仍存在。

失败先看 audit 与真实文档，只清理有证据属于本次测试的块；纯离线演示使用临时数据库，真实测试记录不混入有效需求发布记录。
