#!/usr/bin/env python3
"""
Trace user page fault sources on one CPU with bpftrace.

Example:
    python3 trace_core_page_fault.py --cpu 3 --process-name vpp
"""

import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


PAGE_FAULT_TRACEPOINT = "tracepoint:exceptions:page_fault_user"
PAGE_FAULT_PATTERN = "tracepoint:exceptions:page_fault*"


def non_negative_int(value):
    try:
        parsed = int(value, 10)
    except ValueError:
        raise argparse.ArgumentTypeError(f"无效整数: {value!r}")

    if parsed < 0:
        raise argparse.ArgumentTypeError("数值必须大于或等于 0")
    return parsed


def positive_int(value):
    parsed = non_negative_int(value)
    if parsed == 0:
        raise argparse.ArgumentTypeError("数值必须大于 0")
    return parsed


def build_parser():
    parser = argparse.ArgumentParser(
        description="抓取指定 CPU 和进程上的 user page fault 源点。"
    )
    parser.add_argument("--cpu", type=non_negative_int, help="目标 CPU 编号")
    parser.add_argument("--pid", type=positive_int, help="目标进程 PID")
    parser.add_argument(
        "--process-name",
        help="目标进程名；存在多个同名进程时取最新启动的一个",
    )
    parser.add_argument(
        "--allow-all-pids",
        action="store_true",
        help="只按 CPU 过滤，不限制 PID；输出可能很多",
    )
    parser.add_argument(
        "--user-stack-depth",
        type=positive_int,
        default=50,
        help="用户态调用栈深度，默认 50",
    )
    parser.add_argument(
        "--kernel-stack-depth",
        type=positive_int,
        default=30,
        help="内核态调用栈深度，默认 30",
    )
    parser.add_argument(
        "--duration-sec",
        type=non_negative_int,
        default=60,
        help="捕获时长，单位秒；0 表示一直运行直到手动中断，默认 60",
    )
    parser.add_argument(
        "--bpftrace",
        default="bpftrace",
        help="bpftrace 可执行文件路径或名称，默认 bpftrace",
    )
    parser.add_argument(
        "--no-sudo",
        action="store_true",
        help="非 root 运行时不自动添加 sudo",
    )
    parser.add_argument(
        "--check-support",
        action="store_true",
        help="检查内核是否支持 page_fault_user tracepoint 后退出",
    )
    parser.add_argument(
        "--list-tracepoints",
        action="store_true",
        help="列出 exceptions:page_fault* 相关 tracepoint 后退出",
    )
    parser.add_argument(
        "--print-program",
        action="store_true",
        help="打印生成的 bpftrace 程序后退出",
    )
    parser.add_argument(
        "--save-bt",
        metavar="PATH",
        help="把生成的 bpftrace 程序保存到 PATH",
    )
    parser.add_argument(
        "--no-run",
        action="store_true",
        help="只保存或打印，不运行 bpftrace",
    )
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="保留运行时生成的临时 .bt 文件",
    )
    return parser


def resolve_bpftrace(executable):
    if os.path.sep in executable or (os.path.altsep and os.path.altsep in executable):
        return executable

    resolved = shutil.which(executable)
    if resolved:
        return resolved
    return executable


def sudo_prefix(no_sudo):
    if no_sudo:
        return []

    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return []

    sudo = shutil.which("sudo")
    if sudo:
        return [sudo]
    return []


def command_text(argv):
    if hasattr(shlex, "join"):
        return shlex.join(argv)
    return " ".join(shlex.quote(str(item)) for item in argv)


def run_command(argv):
    print("+ " + command_text(argv), flush=True)
    return subprocess.call(argv)


def capture_command(argv):
    try:
        return subprocess.run(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
        )
    except FileNotFoundError as exc:
        print(f"找不到命令: {exc.filename}", file=sys.stderr)
        return None


def check_kernel_support(bpftrace, prefix):
    result = capture_command(prefix + [bpftrace, "-l", PAGE_FAULT_TRACEPOINT])
    if result is None:
        return 127

    lines = [line.strip() for line in result.stdout.splitlines()]
    if result.returncode != 0 or PAGE_FAULT_TRACEPOINT not in lines:
        print("内核不支持", file=sys.stderr)
        print(f"缺少 tracepoint: {PAGE_FAULT_TRACEPOINT}", file=sys.stderr)
        if result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr)
        return 3

    print(f"内核支持: {PAGE_FAULT_TRACEPOINT}", file=sys.stderr)
    return 0


def list_tracepoints(bpftrace, prefix):
    return run_command(prefix + [bpftrace, "-l", PAGE_FAULT_PATTERN])


def read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def proc_start_time(pid):
    stat = read_text(f"/proc/{pid}/stat").strip()
    end = stat.rfind(")")
    if end < 0:
        return -1

    fields = stat[end + 2 :].split()
    if len(fields) < 20:
        return -1

    try:
        return int(fields[19], 10)
    except ValueError:
        return -1


def newest_pid_from_proc(process_name):
    exact_candidates = []
    cmdline_candidates = []
    proc_dir = Path("/proc")
    if not proc_dir.exists():
        return None

    try:
        proc_entries = list(proc_dir.iterdir())
    except OSError:
        return None

    for entry in proc_entries:
        if not entry.name.isdigit():
            continue

        pid = int(entry.name, 10)
        comm = read_text(entry / "comm").strip()
        start_time = proc_start_time(pid)

        if comm == process_name:
            exact_candidates.append((start_time, pid))
            continue

        cmdline = read_text(entry / "cmdline").replace("\x00", " ").strip()
        if process_name in cmdline:
            cmdline_candidates.append((start_time, pid))

    candidates = exact_candidates or cmdline_candidates
    if not candidates:
        return None

    candidates.sort()
    return candidates[-1][1]


def newest_pid_from_pgrep(process_name):
    pgrep = shutil.which("pgrep")
    if not pgrep:
        return None

    result = capture_command([pgrep, "-n", process_name])
    if result is None or result.returncode != 0:
        return None

    output = result.stdout.strip().splitlines()
    if not output:
        return None

    try:
        return int(output[-1].strip(), 10)
    except ValueError:
        return None


def resolve_target_pid(args):
    if args.pid and args.process_name:
        print("不能同时指定 --pid 和 --process-name", file=sys.stderr)
        return None, 2

    if args.pid and args.allow_all_pids:
        print("不能同时指定 --pid 和 --allow-all-pids", file=sys.stderr)
        return None, 2

    if args.process_name and args.allow_all_pids:
        print("不能同时指定 --process-name 和 --allow-all-pids", file=sys.stderr)
        return None, 2

    if args.pid:
        if Path(f"/proc/{args.pid}").exists() or os.name != "posix":
            return args.pid, 0
        print(f"PID 不存在: {args.pid}", file=sys.stderr)
        return None, 2

    if args.process_name:
        pid = newest_pid_from_pgrep(args.process_name)
        if pid is None:
            pid = newest_pid_from_proc(args.process_name)
        if pid is None:
            print(f"未找到进程: {args.process_name}", file=sys.stderr)
            return None, 2
        print(f"进程名 {args.process_name} 解析为 PID {pid}", file=sys.stderr)
        return pid, 0

    if args.allow_all_pids:
        print("未限制 PID，将抓取该 CPU 上所有进程的 user page fault", file=sys.stderr)
        return None, 0

    print("请指定 --pid、--process-name，或显式使用 --allow-all-pids", file=sys.stderr)
    return None, 2


def build_duration_program(duration_sec):
    if duration_sec <= 0:
        return ""

    return f"""
interval:s:{duration_sec}
{{
    printf("\\n捕获时长达到 {duration_sec} 秒，退出\\n");
    exit();
}}
"""


def build_bpftrace_program(pid, user_stack_depth, kernel_stack_depth, duration_sec):
    filters = ["cpu == $1"]
    if pid is not None:
        filters.append(f"pid == {pid}")

    predicate = " && ".join(filters)
    if duration_sec > 0:
        duration_text = f"，捕获时长 {duration_sec} 秒"
    else:
        duration_text = "，捕获时长不限"

    return f"""BEGIN
{{
    printf("Tracing user page fault on CPU %d{duration_text}\\n", $1);
}}

{PAGE_FAULT_TRACEPOINT}
/{predicate}/
{{
    printf("\\n=== USER PAGE FAULT === cpu=%d pid=%d tid=%d comm=%s address=0x%lx ip=0x%lx\\n",
           cpu, pid, tid, comm, args.address, args.ip);
    print(ustack({user_stack_depth}));
    print(kstack({kernel_stack_depth}));
}}
{build_duration_program(duration_sec)}
"""


def write_program(path, program):
    target = Path(path)
    target.write_text(program, encoding="utf-8")
    return target


def run_trace(args, bpftrace, prefix, program):
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".bt",
            prefix="core_page_fault_",
            delete=False,
        ) as temp_file:
            temp_file.write(program)
            temp_path = temp_file.name

        cmd = prefix + [bpftrace, temp_path, str(args.cpu)]
        return run_command(cmd)
    finally:
        if temp_path and args.keep_temp:
            print(f"已保留临时 bpftrace 程序: {temp_path}", flush=True)
        elif temp_path:
            try:
                os.unlink(temp_path)
            except OSError as exc:
                print(f"警告: 删除临时文件失败 {temp_path}: {exc}", file=sys.stderr)


def main(argv=None):
    args = build_parser().parse_args(argv)

    bpftrace = resolve_bpftrace(args.bpftrace)
    prefix = sudo_prefix(args.no_sudo)

    if args.check_support:
        return check_kernel_support(bpftrace, prefix)

    if args.list_tracepoints:
        return list_tracepoints(bpftrace, prefix)

    pid, pid_rc = resolve_target_pid(args)
    if pid_rc != 0:
        return pid_rc

    program = build_bpftrace_program(
        pid,
        args.user_stack_depth,
        args.kernel_stack_depth,
        args.duration_sec,
    )

    if args.print_program:
        print(program, end="")
        return 0

    if args.cpu is None:
        print("--cpu 是必需参数，除非使用 --check-support、--list-tracepoints 或 --print-program", file=sys.stderr)
        return 2

    support_rc = check_kernel_support(bpftrace, prefix)
    if support_rc != 0:
        return support_rc

    if args.save_bt:
        saved_path = write_program(args.save_bt, program)
        print(f"已写入 bpftrace 程序: {saved_path}")

    if args.no_run:
        return 0

    return run_trace(args, bpftrace, prefix, program)


if __name__ == "__main__":
    sys.exit(main())
