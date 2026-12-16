---
name: core-irq-softirq-trace
description: 使用 bpftrace 抓取指定 Linux CPU 上的 IRQ 和 softirq 长耗时。适用于独占核心出现 swapper、火焰图突然全核停顿、应用线程疑似被 IRQ、softirq、IPI、RCU、TLB shootdown 或内核线程干扰的排查场景。
---

# 核心 IRQ/SoftIRQ 长耗时追踪

## 目的

用于判断一个本应被应用独占的 CPU 是否被 IRQ 或 softirq 长时间占用。辅助脚本是 `scripts/trace_core_irq_softirq.py`，使用 Python3 生成并运行 bpftrace 程序。

## 操作流程

1. 在目标 Linux 机器上确认已安装 `bpftrace`，通常需要 root 或 `sudo` 权限。
2. 确认要观察的 CPU 编号、长耗时阈值和捕获时长。低延迟业务可以先用 `5` 微秒，默认捕获 `60` 秒。
3. 在问题复现期间运行：

```bash
python3 scripts/trace_core_irq_softirq.py --cpu 3 --threshold-us 5
```

4. 脚本会先检查内核是否支持所需 tracepoint。IRQ 或 SOFTIRQ 任意一组完整支持时都会继续执行，并在输出中标明启用和未启用的追踪类型。
5. 默认运行 `60` 秒后自动退出；如需手动停止，使用 `--duration-sec 0` 后用 `Ctrl-C` 停止。
6. 如果频繁出现 `LONG IRQ` 或 `LONG SOFTIRQ`，说明该核心的时间被中断或软中断上下文拿走，不一定是应用线程主动睡眠或让出 CPU。

## 常用命令

检查当前内核支持哪些追踪类型：

```bash
python3 scripts/trace_core_irq_softirq.py --check-support
```

列出相关 tracepoint：

```bash
python3 scripts/trace_core_irq_softirq.py --list-tracepoints
```

保存生成的 bpftrace 程序，方便手动执行：

```bash
python3 scripts/trace_core_irq_softirq.py --cpu 3 --threshold-us 5 --duration-sec 120 --save-bt core_irq_softirq.bt --no-run
sudo bpftrace core_irq_softirq.bt 3 5
```

设置捕获时长，单位秒；默认 `60`，`0` 表示一直运行直到手动中断：

```bash
python3 scripts/trace_core_irq_softirq.py --cpu 3 --threshold-us 5 --duration-sec 120
python3 scripts/trace_core_irq_softirq.py --cpu 3 --threshold-us 5 --duration-sec 0
```

打印生成的 bpftrace 程序：

```bash
python3 scripts/trace_core_irq_softirq.py --print-program
```

## 输出解读

- `LONG IRQ`：指定 CPU 上某个硬中断处理超过阈值，重点记录 `irq`、`name`、`delta_us`、`ret` 和内核调用栈。
- `LONG SOFTIRQ`：指定 CPU 上某个 softirq vector 超过阈值，重点记录 `vec`、`delta_us` 和内核调用栈。
- `内核部分支持，继续追踪已支持类型`：至少有一组 tracepoint 可用，脚本会跳过缺失类型并继续执行。
- `内核不支持`：IRQ 和 SOFTIRQ 两组 tracepoint 都不可用，脚本无法插入任何有效追踪点。
- 问题复现但没有输出时，优先确认 CPU 选对了、阈值是否过高、应用是否真的绑在该核心，以及当前内核是否具备脚本需要的 tracepoint。

## 校验清单

- CPU 编号与隔离核或疑似问题核心一致。
- `--check-support` 返回至少一组可用，再进入正式追踪。
- 捕获时长覆盖问题复现窗口；默认 `60` 秒，不够时显式指定 `--duration-sec`。
- 将输出时间点和火焰图、`perf`、`mpstat`、业务延迟日志做关联分析。

## 常见失败原因

- 缺少 `bpftrace`：先在目标 Linux 主机安装 bpftrace。
- 内核不支持：IRQ 和 SOFTIRQ 两组 tracepoint 都不可用时，脚本会返回 `内核不支持`。
- 内核部分支持：只有 IRQ 或只有 SOFTIRQ 可用时，脚本会继续执行，并在输出中标明未启用的类型和缺失的 tracepoint。
- 权限不足：使用 root 运行，或允许脚本调用 `sudo`。
- 没有输出：降低 `--threshold-us`，延长采集时间，或确认业务线程确实运行在指定 CPU 上。
