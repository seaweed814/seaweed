# 好任务

面对一张原图和一份经确认的勘误或双语表，需要更换指定位置的文字，同时保住科学符号、图形像素和指向。一个负号、一个限定词或一处错配就会改变含义。支持中文、英文、指定先后顺序的双语图。原表是唯一文本依据，不自行翻译，不推断被遮住的数据，不改实验结论。

# 好作品

SKILL.md 负责定位、实际调用平台图像编辑模型、候选核查、复杂图形和最终交付。labels.py 是独立的无损排字与复算工具，不代替生图模型。运行时由 Agent 根据实际附件建立正确文字表和布局。先核准底板，再逐行排字。以真实字体度量、不可拆分短语和行宽均衡选择换行；在下限内找可用字号，冲突时停在具体标签。最后以原件为基准检测非授权像素变化。附带文字资源均为本作品自编。

Python 3.10+，Pillow 10+、fonttools 4，优先用预装依赖。测试环境 Python 3.12、Pillow 13.0.0、fonttools 4.69.1。允许安装时可用 python -m pip install Pillow fonttools。字体用环境已有且获准的实际文件，TTC 指明 index。以下是单标签接口示意，路径和位置须根据真实输入填写，不是正式结果。

truth.json 示例

```json
{"case_id":"demo","versions":["zh-en"],"labels":{"A1":{"original":"Temprature","object":"left panel","evidence":"correction table row 1","zh":"样品温度 25 ± 1 °C","en":"Sample temperature 25 ± 1 °C","atoms":["25 ± 1 °C"]}}}
```

plan.json 示例

```json
{"case_id":"demo","truth":"truth.json","version":"zh-en","source":"source.png","clean":"clean.png","erase":"erase.png","protect":"protect.png","fonts":{"zh":{"path":"approved.ttc","index":0},"en":{"path":"approved.ttc","index":0}},"px":[18,24],"gap":7,"pad":8,"ink":"#153450","layout":{"A1":{"old":[60,120,390,180],"box":[30,88,420,257],"align":"center","max_lines":4}}}
```

所有路径相对计划文件。source 为已校正方向的单帧 RGB/RGBA 无损图，clean 为同尺寸、同坐标、同色域的实际无字候选。两张蒙版为同尺寸 L 或 1 模式，白色分别表示允许擦除和必须保护，黑色为其余。无旧字时 erase 全黑且省略 old，clean 可省略。old 约束旧字可擦范围，box 是已检查的安全留白，左上为原点，右下不含。不同标签的安全框不得重叠。px 是最小与首选像素字号，gap 与 pad 分别为行距增量和内边距，可按标签覆盖 px、ink、align。语言枚举 en、zh、zh-en、en-zh，后两者是同框堆叠；各出一图时分开运行。只填目标语言所需的完整文本，不能给单语版插入另一个语言的行。

```sh
cd /app/work
python -B /skills/weekly-skill/labels.py plan.json run1
python -B /skills/weekly-skill/labels.py plan.json run1 --verify
```

首次输出目录必须不存在。生成 figure.png 和 audit.json，含行文本、字符跨度、断行空格、实际字体、墨迹框、散列及差异。核验会重算并比对每个像素和记录。失败时检查版本、ID、字体覆盖、保护区及框宽，修正后换新目录。版本和文件名按原合同交付。脚本不负责 OCR、自由形变、旋转、复杂公式或整页矢量重排，入口另列对应处理方法。缺少必要依赖或证据需报告。

# 好效果

本地自绘两个带箭头的框，使用已知无字底板和测试错字，按独立对照表渲染中、英、中上英下、英上中下四版。逐张查看后，长英文浓度标签换为两行，8 μg/mL 与 25 ± 1 °C 均未拆开。每版两处标签，重跑逐像素一致，授权范围外变化均为 0。逐项注入未请求版本、漏标签、过小框、保护区相交、字体缺字、擦除越界、复核时把 μ 换成 µ、修改箭头一个像素，八项均被拦截。该检查能发现已记录版本发生变动，不能识别初始对照表自身的错误。未用正式案例或平台模型验证，真实背景修补、实际字体可用性及科学符号视觉识别仍须运行时核对。


## 好效果（补充对照，2026-12-21）

scripts/bench.py 两条条件同一套 10 项机械检查（0 次模型调用，模型环节在
运行时执行）：基线（PIL 直接画字）仅过 2 项；本 Skill zh-en 双语与 en 单语
长标签换行两样本均 10/10，且 8 项负向探针（未请求版本、漏标签、过小框、
保护区入框、字体缺字、擦除越界、复核 μ→µ、改箭头 1 像素）全部被拦截。
数字与复跑命令见 references/benchmark.md，原始值 assets/bench_report.json。
合成图与平台正式素材无关。
