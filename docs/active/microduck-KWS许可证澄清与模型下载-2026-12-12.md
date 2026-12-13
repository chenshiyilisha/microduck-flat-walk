# MicroDuck KWS 许可证澄清与模型下载（2026-12-12）

> 用户诉求：「先把能做的都做了，真机站立还无法进行。」本轮只做零板写、零 intent、零刷机、零站立的可闭环项。

## 1. 结论

此前待机方案把 KWS 权重许可证标为 `UNRESOLVED`。本轮用 GitHub/ModelScope 一手 API 复核后**纠正旧记忆**：

- `sherpa-onnx` issue #3760（2026-07-14 提问）已于 **2026-08-10 08:07:58Z** 关闭，维护者 `csukuangfj` 只回复一句 `See #3802`。
- issue #3802 中模型作者 `pkufool` 于 **2026-10-08 05:01:51Z** 明确：`I updated the license in modelscope repo (Apache 2.0).`
- 维护者 `csukuangfj` 于 **2026-10-26 12:22:56Z** 明确：`So both KWS models mentioned in the PR title use Apache 2.0.`
- ModelScope API `License = "Apache License 2.0"`，仓库 README front matter 同为 `license: Apache License 2.0`。
- GitHub release asset `sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2` 的 digest 为 `sha256:68447f4f…`，size `32885699`。

因此 **KWS 权重/仓库 Apache-2.0 已澄清**。唯一保留 caveat：`tokens.txt` / `en.phone` 的逐文件单独归属追问（#3802 末条 2026-12-12 05:36:56Z）**尚无答复**；商用留档须保留此边界，不写成「完全无风险」。

## 2. 本地制品

- 官方 GitHub release 直链经本机代理返回 502；改用官方 ModelScope 同源仓库 `pkufool/icefall-kws-zipformer-zh-en-3M-2025-12-20` 克隆成功。
- HEAD `afc4a534ef85f2db4f84f05ed78eaac385b3387e`，本地路径：
  `.workbuddy/evidence/kws-model-20261212/modelscope-zh-en-3M/`
- 含 ONNX encoder/decoder/joiner（fp32 + int8）、`data/lang_phone/tokens.txt`、`data/lang_phone/g2p.dict`；未把 `en.phone` 写进必需文件清单（本地仓库没有该文件，属于上述 caveat 的一部分）。

## 3. 固化

- 新判据 `.workbuddy/scripts/microduck-stable-motion/md_kws_license_judge.py`：
  - 自检 **11/11 ALL_PASS**（含 issue 重开、作者声明缺失、维护者确认缺失、许可证改 MIT、asset sha 改动、lexicon 追问被谎称为已答、本地文件缺失、HEAD 不符、README 许可证缺失等负对照）；
  - 真判 **KWS_LICENSE_CLEARED_APACHE2**（18/18 check / 0 FAIL）；
  - 证据 `.workbuddy/evidence/kws-license-judge-20261212.json`；
  - 一手 API 原始响应落 `.workbuddy/evidence/kws-license-20261212/*.json`，含 sha256 记录。
- 同步更新 `md_standby_wake_balance_judge.py` 的许可证字段与诚实边界，重生成 `standby-balance-judge-20261212.json`。
- 门禁新增 §4.108（selftest 11 + 证据核对 8 = 19）；§4.61 硬编码 64→65；台账 64→65 工具 / 2449→2468 判据。
- 全量门禁：`bash .workbuddy/scripts/microduck-stand-walk/selftest_all.sh` → rc=0 `ALL_SELFTESTS_PASS (… + 2468 工具判据 + 回填清单 12 文件)`。

## 4. 诚实边界

- 模型已下载不等于语音唤醒可用：尚未在板上运行 KWS，未测唤醒词、误唤醒率、CPU/DSP 占用。
- 深待机（suspend-to-RAM）时 SoC 停摆，不能跑 KWS；语音唤醒只在浅待机（SoC awake）成立。
- `tokens.txt` / `en.phone` 逐文件许可证归属仍 UNANSWERED（issue #3802 末条）——但见 §6 更正：`en.phone` 对本 phone-based 模型并非运行所需，官方清单里根本不存在该文件，"en.phone 归属未答阻断落地"是错误前提。
- 真机站立/HOME/0x0B 重校、低压听感、走路非 limp 录帧均未进行；`ship_verdict = NOT_SHIPPABLE` 不变。
- 全程零 intent、零上力、零刷机、零寄存器写、零站立。

## 6. 续：模型制品完整性判据 + en.phone 前提更正（"把能做的做了"）

用户再次要求"把能做的做了"（真机站立仍不可进行）。补上上一轮缺口：此前只做了许可证澄清与 clone，**没有逐文件核对本地 clone 与官方清单是否一致**。

- 一手证据落盘：`.workbuddy/evidence/kws-license-20261212/modelscope_filelist.json`（ModelScope API `repo/files?Revision=master&Recursive=true`，26 条记录含 22 个 blob 的 sha256/size，sha `779fb940…`，2026-12-12 直连抓取）；`keyword-spotter.cc`（sherpa-onnx master 源码，sha `91d3fce…`，原文逐字含 `// never builds a BPE encoder, so unlike the streaming recognizer it does not` / `// need bpe_vocab.`）。
- 逐文件核对结果：**22/22 与官方清单一致**——19 个二进制（ONNX/pt/dict/config）原 sha 直接 MATCH；3 个文本（`.gitattributes`/`README.md`/`tokens.txt`）因 Windows git checkout 将 LF→CRLF，size/sha 漂移，按 `CRLF→LF` 归一化后 sha 全部 MATCH（记忆里的换行坑，未误判为损坏）。
- **错误前提更正**：本模型是 phone-based（`tokens.txt` 是音素 `AA0/AA1/...` + `g2p.dict` 拼音音素字典），官方仓库根本没有 `en.phone`；sherpa-onnx KWS 源码明确"reads keywords already split into tokens, never builds a BPE encoder ... does not need bpe_vocab"，KWS 运行最小集 = encoder + decoder + joiner + tokens.txt，不需要任何 lexicon/en.phone。因此上一轮"`en.phone` 逐文件归属 UNANSWERED 是落地阻断"站不住脚——它既非运行所需、也不在官方清单里。许可证 caveat（tokens.txt 单独归属）仍保留作商用留档，但不再当作声学唤醒落地前提。
- 新判据 `.workbuddy/scripts/microduck-stable-motion/md_kws_model_integrity_judge.py`：自检 **11/11 ALL_PASS**（9 类负对照：单文件 sha 不符、blob 缺失、HEAD 不符、BPE 锚丢失、注入 en.phone、运行文件缺失、清单 sha 改、源码 sha 改、g2p.dict 缺失）；真判 **KWS_MODEL_INTEGRITY_OK**（12/12），证据 `.workbuddy/evidence/kws-model-integrity-20261212.json`。
- 门禁新增 §4.109（selftest 11 + 证据核对 8 = 19）；§4.61 硬编码 65→66；台账 65→66 工具 / 2468→2487 判据；一致性 judge `tools=66 criteria=2487 gate_anchor=66 findings=[]`；全量门禁 rc=0 `ALL_SELFTESTS_PASS (… + 2487 工具判据 …)`。
- 板级 TCP+banner 探测：`192.168.50.216:22` connect OK 0.07s，banner `SSH-2.0-OpenSSH_10.0p2 Debian-7`（板在线、无 outline-tap0 劫持）。但本环境无 paramiko venv、系统 python 无 paramiko，板级只读探针无法在此环境执行，未强连、未假造数据（此前板级只读已多次落证）。
- 诚实边界不变：完整性 PASS ≠ KWS 可用，未上板跑 KWS、未测唤醒词/误唤醒/功耗；站立/HOME/0x0B/低电听感/走路录帧均未做，零 intent 零刷机零板写，`ship_verdict = NOT_SHIPPABLE`。

## 5. 仍需拍板的下一步

1. 在 `pet-detect` 中加二级 KWS worker（复用现有 SoundSentry 能量门控），需固件改动授权。
2. 加待机/唤醒状态机 + `SoundTag::Greet` 提示音，需固件改动 + 刷机授权（走 F02 已验证流程）。
3. 现场声学验证（唤醒词/误唤醒/功耗）与真机站立物理门。

来源与查证日期：GitHub API issue #3760/#3802、release kws-models、ModelScope API，均于 2026-12-12 查证；原始响应已落盘。
