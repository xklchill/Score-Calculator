# Score Calculator · 分数计算器

一个用于逐题评分并自动汇总总评语与总分的 Windows 桌面小工具（Python + Tkinter，可打包为单文件 exe，无第三方依赖）。

## 功能

- 逐题维护「题号 + 原定满分」，支持添加题目、删除（带确认弹窗）、上移/下移调整顺序
- 每道题可填写评语与得分，点「满分」按钮一键填入该题原定满分
- 点「完成」：
  - 按题号顺序生成总评语（题号独占一行，评语在下一行），如：
    ```
    1
    没写
    2
    写了没说
    ```
  - 累加各题得分给出总分，并显示已评题数与满分合计
- 一键复制总评语 / 总分 / 评语 + 总分
- 「重置」只清空评语与得分，保留题号和原定满分；重置与删除前都会保存快照，可点「恢复上一条」撤销
- 题目和填写内容自动保存到配置文件（默认 `G:\分数计算器\分数计算器配置.json`，目录不可用时回退到 exe 所在目录，且禁止写入 C 盘）

## 运行

```bash
python score_calculator.py
```

要求 Python 3.9+，使用标准库 Tkinter，无需安装其他依赖。

## 打包 exe

```bash
pip install pyinstaller
pyinstaller --onefile --noconsole --name ScoreCalculator score_calculator.py
```

也可以直接使用仓库内的 spec 文件：

```bash
pyinstaller ScoreCalculator.spec
```

> 如果 conda 虚拟环境位于含中文的路径下，打包前需要显式指定 Tcl/Tk 目录，否则 PyInstaller 检测不到 tkinter：
>
> ```bat
> set TCL_LIBRARY=<环境目录>\Library\lib\tcl8.6
> set TK_LIBRARY=<环境目录>\Library\lib\tk8.6
> ```

## 文件说明

| 文件 | 说明 |
| --- | --- |
| `score_calculator.py` | 程序全部源码 |
| `ScoreCalculator.spec` | PyInstaller 打包配置 |
| `.gitignore` | 排除运行时数据、虚拟环境与打包产物 |

配置数据文件（`分数计算器配置.json`）属于运行时数据，不纳入版本管理。
