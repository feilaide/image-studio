# A0-3 评分表（人盲评与 critic 共用）

## 五维加权

| 维度 | 权重 | 5 分 | 3 分 | 1 分 |
|---|---|---|---|---|
| 主体一致 subject | 0.30 | 脸/身份/姿势/构图都保住 | 轻微漂移，能认 | 换脸、换人、主体丢失 |
| 风格达成 style | 0.25 | 一眼是目标画风，笔触/材质对 | 有风格但混，像滤镜 | 几乎没变或串风格 |
| 画面干净 clean | 0.20 | 无文字、无多手多脚、无脏边 | 少量瑕疵，可裁 | 文字/肢体/结构明显崩 |
| 构图可用 composition | 0.15 | 可直接当成品 | 裁一下能用 | 构图散了，不可用 |
| 意图符合 intent | 0.10 | 完全按 brief | 大方向对，细节偏 | 做错方向 |

加权公式：

```
score = 0.30*subject + 0.25*style + 0.20*clean + 0.15*composition + 0.10*intent
```

每个维度打 1–5 的整数分，加权结果保留 2 位小数。

## 硬失败（任一命中直接判失败，不看加权分）

- `no_face_change` 未满足：脸被换成别人 / 五官崩坏；
- `no_text` 未满足：画面出现原图没有的文字、标题、水印；
- `keep_composition` 未满足：主体位置/构图大幅改变；
- `no_extra_limbs` 未满足：多手多脚、结构错乱；
- `element_complete` 未满足：多元素合成漏元素；
- 内容审核拒绝、空图、尺寸错误。

## 通过线

**加权 ≥ 3.5 且无硬失败。**

## 使用方式

1. 用 `eval/runner.py --mock`（或未来的真实跑批）产出 `report.json` 与图片；
2. 复制 `eval/scores_template.csv`，每个案例填 5 个维度分、`hard_fail`（分号分隔，如 `no_text;keep_composition`）与 `note`；
3. `py -3.13 eval/score.py --scores <你的 csv> --report <report.json>` 得到 `scores.json`。
