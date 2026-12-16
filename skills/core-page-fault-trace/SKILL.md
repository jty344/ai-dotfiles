---
name: core-page-fault-trace
description: 使用 bpftrace 抓取指定 Linux CPU 和进程上的 user page fault 源点。适用于排查卡顿是否集中在缺页、mmap 首次触碰、THP 分裂/合并、内存回收、NUMA 远端分配、文件页回读、allocator purge、madvise 或 munmap 等 page fault 相关场景。
---

# 核心 Page Fault 源点追踪

## 目的

用于定位指定 CPU 上某个进程触发 user page fault 的用户态和内核态调用栈。辅助脚本是 `scripts/trace_core_page_fault.py`，使用 Python3 生成并运行 bpftrace 程序。

## 操作流程

1. 在目标 Linux 机器上确认已安装 `bpftrace`，通常需要 root 或 `sudo` 权限。
2. 确认要观察的 CPU 编号、目标 PID 或进程名，以及捕获时长。默认捕获 `60` 秒。
3. 在问题复现期间运行：

```bash
python3 scripts/trace_core_page_fault.py --cpu 3 --process-name vpp
```

也可以直接指定 PID：

```bash
python3 scripts/trace_core_page_fault.py --cpu 3 --pid 12345
```

4. 脚本会先检查 `tracepoint:exceptions:page_fault_user` 是否存在；不存在时输出 `内核不支持` 并退出。
5. 默认运行 `60` 秒后自动退出；如需手动停止，使用 `--duration-sec 0` 后用 `Ctrl-C` 停止。
6. 如果卡顿时间点集中出现 `USER PAGE FAULT`，优先沿调用栈分析缺页、首次触碰、THP、内存回收、NUMA、文件页回读或 allocator 行为。

## 常用命令

检查当前内核是否支持 user page fault tracepoint：

```bash
python3 scripts/trace_core_page_fault.py --check-support
```

列出 page fault 相关 tracepoint：

```bash
python3 scripts/trace_core_page_fault.py --list-tracepoints
```

保存生成的 bpftrace 程序，方便手动执行：

```bash
python3 scripts/trace_core_page_fault.py --cpu 3 --process-name vpp --duration-sec 120 --save-bt core_page_fault.bt --no-run
sudo bpftrace core_page_fault.bt 3
```

设置捕获时长，单位秒；默认 `60`，`0` 表示一直运行直到手动中断：

```bash
python3 scripts/trace_core_page_fault.py --cpu 3 --process-name vpp --duration-sec 120
python3 scripts/trace_core_page_fault.py --cpu 3 --process-name vpp --duration-sec 0
```

只按 CPU 抓取，不限制 PID：

```bash
python3 scripts/trace_core_page_fault.py --cpu 3 --allow-all-pids
```

## 输出解读

- `USER PAGE FAULT`：指定 CPU 上命中过滤条件的用户态缺页事件。
- `address`：触发缺页的虚拟地址。
- `ip`：触发缺页时的指令地址。
- `ustack`：用户态调用栈，用于定位业务或库函数源点。
- `kstack`：内核态调用栈，用于观察缺页处理、THP、回收、文件页回读等路径。
- `内核不支持`：当前内核没有 `tracepoint:exceptions:page_fault_user`，脚本无法插入该追踪点。

## 校验清单

- CPU 编号与隔离核或疑似问题核心一致。
- PID 或进程名解析正确；使用 `--process-name` 时脚本默认取最新的同名进程。
- `--check-support` 确认 tracepoint 存在。
- 捕获时长覆盖问题复现窗口；默认 `60` 秒，不够时显式指定 `--duration-sec`。
- 将输出时间点与火焰图、`perf`、业务卡顿日志和内存事件做关联分析。

## 常见失败原因

- 缺少 `bpftrace`：先在目标 Linux 主机安装 bpftrace。
- 内核不支持：没有 `tracepoint:exceptions:page_fault_user`。
- 进程名解析失败：改用 `--pid` 明确指定目标进程。
- 输出太多：优先指定 `--pid` 或 `--process-name`，避免只按 CPU 抓全量进程。
- 没有输出：确认业务确实运行在指定 CPU 上，且卡顿阶段确实发生 page fault。
