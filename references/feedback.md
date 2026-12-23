# 人类反馈记录

每次需求的 `workflow.json` 旁保留一份 `feedback.jsonl`。收到用户主动表达的评价、偏好、修改意见、需求纠正或流程意见时，主代理在处理前登记原话。涉及多屏或整套的意见只记一次，列出适用对象。正向反馈也要记录。原始用户消息与 Agent 的理解、处理和核验分别保存。没有意见时保持空记录。展示、认可、状态制作许可和交付继续用原工作流登记。

## 需求起点

若需求起始消息里含有对旧稿的意见，或开始准备清单后收到过补充意见，在 `init --hybrid` 时加 `--first-quote-file` 指向本需求首条人类消息的完整原文文件。重复原话另加 `--first-item-id`。脚本核实人类来源后以该消息时间开始检查，初始化后用 `pending` 补记。不指定时从初始化时间起算。

## 收到反馈

用户看过版本后要求修改，记录原消息与实际所见版本。按[整 Page 迭代](page-revision.md)一次复制该批涉及的 Page，复用本需求内的反馈来源，核实同组影响。只提出讨论或评估时不建副本、不写画布。

`SCRIPTS` 指向本技能的 `scripts/`，`TASK` 指向当前需求目录。用可核实的完整消息。包含换行时用 `--quote-stdin`。同一句话出现多次时加 `--item-id` 指定实际消息。补记任务已绑定的历史聊天时加 `--from-chat`。源消息找不到时按实际情况说明，勿将助手转述登记为人类原话。

```sh
python3 "$SCRIPTS/feedback.py" add "$TASK" --quote '底部大按钮应和其他页面一样高' --metadata "$TASK/feedback-note.json"
```

`--metadata` 可省略。以下字段按已知情况填写。可以只给本需求的轮次 ID，脚本从该轮补充页号和屏号。页面级意见只填页号，整套意见可省略对象。后来的人类更正可在下一条消息的 `supersedes` 中列出被更正的反馈 ID。两条原话继续可查。

```json
{
  "category": "correction",
  "targets": [{"page": "朗读", "screen": "S01", "run_id": "实际轮次ID"}],
  "understanding": "先回读本版节点和组件规范，核对与其余页面的差异。",
  "supersedes": []
}
```

分类可使用 `positive`、`negative`、`suggestion`、`preference`、`correction`、`process` 或 `other`。同一条消息重复登记时会返回原记录。先登记原话，后续可通过处理记录补充新的理解与证据。

## 修订、恢复与收尾

实际处理后关联原反馈 ID。修改前后的证据可重复传入，写能定位的 run ID、截图、节点或报告。标记 `resolved` 时填写实际核验结果。`deferred` 表示待后续处理，`open` 表示重新打开。

```sh
python3 "$SCRIPTS/feedback.py" resolve "$TASK" '反馈ID' --status resolved \
  --note '已恢复 Large 按钮在本页的规范高度' \
  --before 'S01 的原轮次与具体按钮节点' --after 'S01 的修订轮次与具体按钮节点' \
  --verification '复读已过审画板的 Large 按钮实际高度为 48'
```

恢复或交付前，用 `pending` 核对任务时段内未登记的真人消息，再逐条补记与该需求有关的主动意见。检查清单会包含仍待判断的消息，无关内容留在聊天里。旧任务缺少起点时，可用明确的 `--since` 时间范围列出历史消息，或直接按原话补记。用 `sync-decisions` 补录已有的真实样板评价与方案偏好。`summary` 仅读取本需求的记录，给出反馈和处理数量，方便收尾核对。

```sh
python3 "$SCRIPTS/feedback.py" pending "$TASK"
python3 "$SCRIPTS/feedback.py" sync-decisions "$TASK"
python3 "$SCRIPTS/feedback.py" summary "$TASK"
```

反馈默认留在该需求内。以后复盘时，按需读取选定的需求目录和实际前后稿，先区分单页偏好与反复出现的问题。历史意见只作设计依据，当前任务许可和技能迭代继续走各自的流程。
