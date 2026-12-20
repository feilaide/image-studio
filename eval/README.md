# eval · A0-3 评测集

12 个固定案例 + 五维评分表 + mock 跑批 + 报告。全部离线可跑，不碰 UI、不调真实 API。

## 12 个案例

人像水彩、宠物古典油画、风景电影感、角色赛博朋克、卡皮巴拉水彩、塔菲日系动漫、
乌萨奇 3D 皮克斯、熊猫头低分辨率、两面宿傩国风工笔（宽图 + 不可靠风格）、
大飞鼠竖长图、带字海报电影感、多元素合成（`workshop.compose`，`status: planned`，跳过）。

输入图全部来自 `assets/samples/`、`elements/`、`assets/demo_case_preview.png`，不新生成。

## 跑 mock

```bash
py -3.13 eval/runner.py --mock
py -3.13 eval/runner.py --mock --case portrait_watercolor
```

输出：`eval/outputs/<run_id>/<case_id>.jpg`、`eval/report/<时间>/report.json` 与 `report.md`。
mock 报告只证明案例齐、管子通，不给出画质结论。

## 人工打分

1. 复制 `eval/scores_template.csv`，填 `subject/style/clean/composition/intent`（1–5）与 `hard_fail`（分号分隔）；
2. 运行：

```bash
py -3.13 eval/score.py --scores <你的 csv> --report eval/report/<时间>/report.json
```

评分维度与硬失败规则见 `eval/rubric.md`。通过线：加权 ≥ 3.5 且无硬失败。

## 真实跑批（本轮不跑）

`--real` 必须同时给 `--allow-real-api`，并设置 `EVAL_ALLOW_REAL=1`，否则直接拒绝：

```bash
set EVAL_ALLOW_REAL=1
py -3.13 eval/runner.py --real --allow-real-api
```

## 入库约定

`eval/outputs/` 与 `eval/report/` 是运行产物，不入库；`cases.json`、`rubric.md`、
`scores_template.csv`、两个脚本与 `README.md` 入库。
