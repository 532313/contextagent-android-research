# ContextAgent on Android

一张相同的照片被问两次时，手机能省去哪次推理？而当用户明确说“请不要打扰”时，决定保持安静又需要多久？这个项目把 ContextAgent 的主动判断、工具执行和回复流程移到一部 Android 手机上，测量了这些环节的实际开销。

这是对 Yang 等人工作的端侧适配与实验。上游提供 ContextAgentBench、提示词、工具定义和 Python 参考实现。本项目增加了 Android 运行时、真实设备工具、端侧模型路由、规划器训练对照和性能测量。原论文的完整基准成绩未在手机上复现。[上游 ContextAgent 与论文入口](https://github.com/bf-yang/ContextAgent/tree/f4674bf2a1385ce829c6a7f2ea9c53871dd1a8ce)

## 从论文找到代码

| 研究问题 | 实现入口 | 可核对的结果 |
|---|---|---|
| 手机怎样决定介入或保持安静？ | [Python 调度](src/mobile/runner.py)、[规划输出协议](src/mobile/sft_protocol.py)、[前台触发](android/contextagent-runner/src/main/java/dev/contextagent/runner/ContextCheckGate.kt) | 实际语音“保持安静”在 12.78 s 后结束，无工具调用或回复。列车场景在 17.99 s 后给出引用手机时钟的回复。 |
| 端侧模型如何利用真实工具？ | [工具适配](src/mobile/live_tools.py)、[Android 设备工具](android/contextagent-runner/src/main/java/dev/contextagent/runner/DeviceTools.kt)、[本地推理](android/contextagent-runner/src/main/java/dev/contextagent/runner/InferenceEngine.kt) | 五条只读路径覆盖手机时钟、日程忙闲、选定图片、天气和百科。天气与百科需要网络。 |
| 规范化训练输出能否改善规划？ | [数据准备](training/prepare.py)、[训练配置](training/configs)、[评估](training/evaluate.py) | 同一组 60 条开发样本上，修订规划器判断正确 57 次。需要工具的 30 条中，工具名和数量完全正确 2 次，连参数也完全匹配 0 次。 |
| CPU、GPU、NPU 分别在哪一步快？ | [文本计时](src/mobile/performance.py)、[独立视觉基准](bench/native)、[逐请求汇总](bench/summarize.py) | 两组固定负载各 36 次请求。NPU 文本首 token 最快，GPU 视觉首 token 最快；两组均由 NPU 取得最高解码速率。 |
| 后续问题能否复用第一次图片描述？ | [缓存键与失效规则](src/mobile/perception_cache.py)、[配对实验](src/mobile/cache_study.py)、[逐图观测](bench/cache/pairs.csv) | 三个合格样例的后续轮总耗时降低 32.7%。计入共享首轮后，重建的两轮总耗时降低 19.1%。 |

## 最快验证结果

从仓库根目录运行。只需 Python 3，使用仓库内的逐请求记录，无需手机、模型或网络。

```sh
python3 bench/summarize.py
```

下表为热请求的中位数。每个后端分三组，每组四次请求，先排除每组首个请求，再对三个组内中位数取中位数。TTFT 单位为秒，decode 单位为 token/s。

| 后端 | 文本 TTFT | 文本 decode | 视觉 TTFT | 视觉 decode |
|---|---:|---:|---:|---:|
| CPU | 22.92 | 3.03 | 33.35 | 8.26 |
| GPU | 4.99 | 9.20 | 1.99 | 13.15 |
| NPU | 1.39 | 12.53 | 3.89 | 14.66 |

测试设备为 BKQ-AN10，Android 17、SM8850、Adreno 840、Hexagon v81。文本使用 Runner 0.22 和 Qwen2.5-7B-Instruct Q4_0，622 个输入 token、32 个输出 token。视觉实验独立运行 GenieX 0.10.0，使用 Qwen2.5-VL-7B GGUF 与投影器，102 个输入 token、16 个输出 token。两列 TTFT 属于不同负载。HTP 路径可有 CPU 回退。上述时间不含完整 App 决策、执行工具和生成回复的全部开销。[文本协议与勘误](bench/text/PROVENANCE.md) · [视觉协议](bench/vision/protocol.json)

## 准备上游输入和测试环境

使用 Python 3.12。下面的脚本从指定提交读取所需的 Git 对象，恢复上游未修改的 Python 模块、提示词、CAB 数据及样例图片。手机开发评估集从固定的 CAB 样本 ID 和视觉标注生成。训练、打包及 Python 测试均使用这同一份准备结果。

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-host.txt
git clone https://github.com/bf-yang/ContextAgent.git .deps/ContextAgent
git -C .deps/ContextAgent checkout --detach f4674bf2a1385ce829c6a7f2ea9c53871dd1a8ce
python tools/prepare_upstream.py --checkout .deps/ContextAgent
python tools/check_core.py
python training/prepare.py
```

最后两步分别检查九组 Python 行为并生成 540 条训练、60 条开发验证样本。测试覆盖 20 个上游沙盒工具、跨工具参数引用、错误处理、模型输出解析和缓存失效。沙盒工具返回的固定值仅用于测试。端侧实际读数通过 Android 适配器获得。[固定上游文件清单](tools/upstream-files.txt)

## 构建并运行 Android App

需要 Android SDK Platform 37、兼容 Gradle 9.6 的 JDK（可用 Android Studio 自带 JBR）、Python 3.12 和 ADB。App 面向 arm64-v8a，最低 API 31。实际 QAIRT 模型还要求受支持的 Qualcomm 芯片、驱动和对应的模型包。普通 ARM 手机能安装应用不代表能运行这组 NPU 权重。

```sh
./android/contextagent-runner/build.sh testDebugUnitTest assembleDebug
adb devices
# 将 SERIAL 替换为 adb devices 显示的已授权设备标识
./android/contextagent-runner/deploy.sh SERIAL import-qairt
python tools/run_phone.py python_test --serial SERIAL
python tools/run_phone.py benchmark --serial SERIAL --tools sandbox --limit 1
```

导入命令要求兼容的可调试 GenieX Demo 已下载 Qwen2.5-VL-7B-Instruct QAIRT，并允许 `run-as` 访问。仅安装 Runner 时省略 `import-qairt`。本仓库发布 Runner 0.25 源码。模型权重和手机签名密钥分别由模型提供方与使用者管理。[Android 构建与导入说明](android/contextagent-runner/README.md)

在 App 中选择一张图片或输入场景。Kotlin 采集前台信号，Chaquopy 运行 CPython 3.12；默认模型在本机完成描述、判断和回复。规划器输出 1–5 分，默认阈值为 3。低分结束本次任务，高分按计划执行工具并将工具结果交给回复模型。分模型模式下，由 QAIRT 视觉模型看图，微调后的文本模型进行判断和回复。前台检测可去重并限制提示频率。语音线索在用户确认后加入场景。[模型路由](android/contextagent-runner/src/main/java/dev/contextagent/runner/ModelRouting.kt)

## 规划器训练、评估与导出

在支持 CUDA 和 BF16 的 Linux 主机上执行。原实验使用 RTX 3060 Ti 8 GiB，PyTorch 2.6.0 + CUDA 12.4。以下步骤另需本机 C 编译器和磁盘空间。先运行上面的数据准备，再安装固定版本的训练依赖并下载基座。

```sh
python -m pip install torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cu124
python -m pip install -c training/constraints.txt -e '.deps/ContextAgent/LLaMA-Factory[bitsandbytes,liger-kernel]'
huggingface-cli download Qwen/Qwen2.5-7B-Instruct --revision a09a35458c702b33eeacc393d103063234e8bc28 --local-dir models/Qwen2.5-7B-Instruct
python training/train.py --recipe refinement-control-v2 --fused-eval-loss
python training/train.py --recipe refinement-canonical-v2 --fused-eval-loss
python training/evaluate.py --label base-validation
```

两个 adapter 使用相同划分、NF4、LoRA rank 8、5 个 epoch 和随机种子 42。数据准备按感官文本的词集合 Jaccard 相似度分组（阈值 0.85），避免近重复跨越训练和验证。原格式组保留原上游标签；修订组规范系统提示、布尔判断、工具参数和输出结构。训练器按验证损失选 checkpoint。用以下命令评估两个选中的检查点。

```sh
for variant in control canonical; do
  ckpt=$(python -c 'import json,sys; print(json.load(open("control/refinement-"+sys.argv[1]+"-v2.json"))["best_model_checkpoint"])' "$variant")
  python training/evaluate.py --label "$variant-validation" --adapter "$ckpt"
done
```

| 60 条开发验证样本 | 基座 | 原格式微调 | 修订微调 |
|---|---:|---:|---:|
| 主动判断正确 | 52 | 53 | 57 |
| 输出可解析 | 38 | 58 | 60 |
| 逐样本工具 F1 均值 | 0.463 | 0.347 | 0.729 |
| 需要工具时完整计划严格匹配 | 0/30 | 0/30 | 0/30 |

这些样本参与 checkpoint 选择。57/60 衡量 Linux 上量化训练框架内的判断质量。手机端还经历权重合并、Q4_0 转换和运行时变化。工具参数采用严格字面匹配，查询的改写也会计为不一致。[规划器实测汇总](training/validation-results.json)

要把自己的 canonical checkpoint 送入 Runner，使用 llama.cpp 提交 `f477f795cb071baf5b8af6488378366a72034ac4` 的转换器、其 Python 依赖与 `build/bin/llama-quantize`。导出器在 CPU 上以 BF16 合并 adapter，对代表性权重独立复算，并随 GGUF 保存 tokenizer、聊天模板及哈希清单。导出需要足够内存与存放临时 BF16 模型的空间。

```sh
python training/export.py --llama /path/to/pinned/llama.cpp
adb -s SERIAL shell mkdir -p /data/local/tmp/contextagent/models/canonical-v2
adb -s SERIAL push exports/canonical-q4/model-Q4_0.gguf /data/local/tmp/contextagent/models/canonical-v2/
python tools/install_sft_model.py --serial SERIAL --model-dir exports/canonical-q4
```

## 性能与缓存实验怎么重跑

- **文本后端。** 逐次记录在 [text/requests.csv](bench/text/requests.csv)。[采集脚本](tools/run_phone_performance_study.py)检查 APK、模型、提示词哈希和 token 数，轮换 CPU/GPU/NPU 顺序。历史协议锁定 0.22 APK。对自编译的 0.25 做新测量，先将协议复制到新的实验目录，登记新 APK 与模型的 SHA-256 及版本，单独报告。
- **视觉后端。** [采集脚本](tools/run_visual_timing_study.py)与[校验器](tools/visual_backend_study.py)核对视觉编码设备、语言模型层卸载、图片和投影器。受控 C 基准的构建入口是 [bench/native/build.sh](bench/native/build.sh)，需要 Android NDK r27d 的 arm64 API 26 编译器及 GenieX 0.10.0 的 arm64 库。将 `CC`、`GENIEX_LIB_DIR` 指向它们，并将 `LLAMA_SRC` 指向 llama.cpp 的 `19cce6919992fdffd92e0ac152caaf1e2b8f254e` 检出目录后执行。运行前须按协议部署对应 SDK 运行库、基准、warmup adapter、GGUF、投影器和图像；历史二进制与模型的精确哈希见协议。自建二进制应在新协议中登记并重新验证。
- **同图缓存。** [配对实验](tools/run_phone_cache_study.py)对每张图片先运行首轮，再比较每次重新描述与命中缓存的后续轮。缓存键包括图片字节、提示、token 预算、模型标识和生成设置。缓存最多两条，TTL 为 600 秒。命中仅复用初始图像描述；规划器要求的视觉工具仍会在本轮真正看图。三组合格对照均使用限定的视觉工具集。开放全部工具的先导实验只有 1/3 对符合比较条件，且相同回复仍可能包含相同识别错误。

在已配置的研究设备上，从仓库根目录新建运行目录并复制相应的 `protocol.json`。例如，视觉实验用 `python tools/run_visual_timing_study.py --serial SERIAL --study artifacts/my-vision-run`。文本和缓存脚本同样接受 `--serial` 和 `--study`。原始设备采集留在本机；仓库提供论文聚合所需的计时列。

## 来源

原始推理、工具接口、提示词和 CAB 数据来自 [bf-yang/ContextAgent](https://github.com/bf-yang/ContextAgent)。端侧模型接口与原生基准基于 [Qualcomm GenieX](https://github.com/qualcomm/GenieX)。训练复用上述 ContextAgent 提交附带的 LLaMA-Factory。模型导出及视觉基准的多模态接口使用各自固定版本的 [llama.cpp](https://github.com/ggml-org/llama.cpp)。原生代码保留 [GenieX BSD-3-Clause](bench/native/LICENSE.GenieX) 与 [llama.cpp MIT](bench/native/LICENSE.llama.cpp) 声明。
