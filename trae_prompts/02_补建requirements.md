# Trae 提示词 02：补建 requirements.txt

> 使用方法：将下面分隔线之间的内容完整粘贴给 Trae。

---

请为项目补建依赖锁定文件 requirements.txt，要求如下：

1. 由于本机 python 未加入 PATH，使用 `py -m pip freeze` 查看当前已安装包及实际版本。
2. 不要把 freeze 的全部内容直接写入（包含大量传递依赖）。只保留本项目的直接依赖：
   gradio、pillow、numpy、requests、python-dotenv，并标注当前实际安装版本号。
3. 在项目根目录创建 requirements.txt，每行一个依赖，格式为「包名==版本号」。
4. 完成后用 `py -m pip check` 确认依赖之间没有冲突，输出检查结果。
5. 输出简短报告：requirements.txt 的完整内容、pip check 结果、本次改动的文件清单。

约束：除新建 requirements.txt 外不改动任何现有文件；不安装新包；不读取 .env 内容。
