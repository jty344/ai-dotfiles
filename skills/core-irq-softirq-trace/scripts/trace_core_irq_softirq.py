#!/usr/bin/env python3
"""
Trace long IRQ and softirq handlers on one CPU with bpftrace.

Example:
    python3 trace_core_irq_softirq.py --cpu 3 --threshold-us 20
"""

import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


TRACEPOINT_PATTERNS = [
    "tracepoint:irq:*",
    "tracepoint:irq:softirq*",
    "tracepoint:softirq:*",
    "tracepoint:ipi:*",
    "tracepoint:irq_vectors:*",
]

TRACEPOINT_GROUPS = [
    (
        "IRQ",
        [
            "tracepoint:irq:irq_handler_entry",
            "tracepoint:irq:irq_handler_exit",
        ],
    ),
    (
        "SOFTIRQ",
        [
            "tracepoint:irq:softirq_entry",
            "tracepoint:irq:softirq_exit",
        ],
    ),
]


def build_begin_program(duration_sec):
    if duration_sec > 0:
        duration_text = f", duration {duration_sec} seconds"
    else:
        duration_text = ", duration unlimited"

    return f"""BEGIN
{{
    printf("Tracing IRQ/softirq latency on CPU %d, threshold %d us{duration_text}\\n", $1, $2);
}}
"""


def build_duration_program(duration_sec):
    if duration_sec <= 0:
        return ""

    return f"""
interval:s:{duration_sec}
{{
    printf("\\nTracing duration reached: {duration_sec} seconds\\n");
    exit();
}}
"""

IRQ_PROGRAM = """
tracepoint:irq:irq_handler_entry
/cpu == $1/
{
    @irq_start[args.irq] = nsecs;
    @irq_name[args.irq] = args.name;
}

tracepoint:irq:irq_handler_exit
/cpu == $1 && @irq_start[args.irq]/
{
    $delta_us = (nsecs - @irq_start[args.irq]) / 1000;

    if ($delta_us >= $2) {
        printf("\\n=== LONG IRQ === cpu=%d irq=%d name=%s delta_us=%d ret=%d\\n",
               cpu, args.irq, str(@irq_name[args.irq]), $delta_us, args.ret);
        print(kstack(40));
    }

    delete(@irq_start[args.irq]);
    delete(@irq_name[args.irq]);
}
"""

SOFTIRQ_PROGRAM = """
tracepoint:irq:softirq_entry
/cpu == $1/
{
    @soft_start[args.vec] = nsecs;
}

tracepoint:irq:softirq_exit
/cpu == $1 && @soft_start[args.vec]/
{
    $delta_us = (nsecs - @soft_start[args.vec]) / 1000;

    if ($delta_us >= $2) {
        printf("\\n=== LONG SOFTIRQ === cpu=%d vec=%d delta_us=%d\\n",
               cpu, args.vec, $delta_us);
        print(kstack(40));
    }

    delete(@soft_start[args.vec]);
}
"""

BPFTRACE_SECTIONS = {
    "IRQ": IRQ_PROGRAM,
    "SOFTIRQ": SOFTIRQ_PROGRAM,
}


def non_negative_int(value):
    try:
        parsed = int(value, 10)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer: {value!r}")

    if parsed < 0:
        raise argparse.ArgumentTypeError("value must be non-negative")
    return parsed


def positive_int(value):
    parsed = non_negative_int(value)
    if parsed == 0:
        raise argparse.ArgumentTypeError("value must be greater than zero")
    return parsed


def build_parser():
    parser = argparse.ArgumentParser(
        description="Trace long IRQ and softirq latency on a selected Linux CPU."
    )
    parser.add_argument("--cpu", type=non_negative_int, help="target CPU id")
    parser.add_argument(
        "--threshold-us",
        type=positive_int,
        default=20,
        help="minimum latency to print, in microseconds (default: 20)",
    )
    parser.add_argument(
        "--duration-sec",
        type=non_negative_int,
        default=60,
        help="capture duration in seconds; 0 means run until interrupted (default: 60)",
    )
    parser.add_argument(
        "--bpftrace",
        default="bpftrace",
        help="bpftrace executable path or name (default: bpftrace)",
    )
    parser.add_argument(
        "--no-sudo",
        action="store_true",
        help="do not prepend sudo when not running as root",
    )
    parser.add_argument(
        "--list-tracepoints",
        action="store_true",
        help="list irq, softirq, ipi, and irq_vectors tracepoints and exit",
    )
    parser.add_argument(
        "--check-support",
        action="store_true",
        help="check whether the kernel exposes required tracepoints and exit",
    )
    parser.add_argument(
        "--print-program",
        action="store_true",
        help="print the generated bpftrace program and exit",
    )
    parser.add_argument(
        "--save-bt",
        metavar="PATH",
        help="write the generated bpftrace program to PATH",
    )
    parser.add_argument(
        "--no-run",
        action="store_true",
        help="save or print only; do not run bpftrace",
    )
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="keep the temporary .bt file used for tracing",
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


def run_command(argv):
    if hasattr(shlex, "join"):
        cmdline = shlex.join(argv)
    else:
        cmdline = " ".join(shlex.quote(str(item)) for item in argv)

    print("+ " + cmdline, flush=True)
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


def build_bpftrace_program(enabled_groups, duration_sec):
    sections = [build_begin_program(duration_sec)]
    for group_name in enabled_groups:
        sections.append(BPFTRACE_SECTIONS[group_name])
    duration_program = build_duration_program(duration_sec)
    if duration_program:
        sections.append(duration_program)
    return "\n".join(sections)


def check_kernel_support(bpftrace, prefix):
    support = {}

    for group_name, tracepoints in TRACEPOINT_GROUPS:
        missing = []
        failed = []

        for tracepoint in tracepoints:
            result = capture_command(prefix + [bpftrace, "-l", tracepoint])
            if result is None:
                return None

            lines = [line.strip() for line in result.stdout.splitlines()]
            if result.returncode != 0:
                failed.append(tracepoint)
            elif tracepoint not in lines:
                missing.append(tracepoint)

        support[group_name] = {
            "supported": not missing and not failed,
            "missing": missing,
            "failed": failed,
        }

    return support


def supported_groups(support):
    return [
        group_name
        for group_name, _tracepoints in TRACEPOINT_GROUPS
        if support[group_name]["supported"]
    ]


def print_support_report(support):
    groups = supported_groups(support)
    if not groups:
        print("内核不支持", file=sys.stderr)
    elif len(groups) < len(TRACEPOINT_GROUPS):
        print("内核部分支持，继续追踪已支持类型", file=sys.stderr)
    else:
        print("内核支持 IRQ 和 SOFTIRQ 追踪", file=sys.stderr)

    if groups:
        print("已启用追踪: " + ", ".join(groups), file=sys.stderr)

    for group_name, _tracepoints in TRACEPOINT_GROUPS:
        group = support[group_name]
        if group["supported"]:
            continue

        print(f"未启用追踪: {group_name}", file=sys.stderr)
        for tracepoint in group["missing"]:
            print(f"缺少 tracepoint: {tracepoint}", file=sys.stderr)
        for tracepoint in group["failed"]:
            print(f"检查 tracepoint 失败: {tracepoint}", file=sys.stderr)


def support_return_code(support):
    if support is None:
        return 127
    if not supported_groups(support):
        return 3
    return 0



def list_tracepoints(bpftrace, prefix):
    rc = 0
    for pattern in TRACEPOINT_PATTERNS:
        print(f"\n## {pattern}", flush=True)
        cmd = prefix + [bpftrace, "-l", pattern]
        current_rc = run_command(cmd)
        if current_rc != 0:
            rc = current_rc
    return rc


def write_program(path, program):
    target = Path(path)
    target.write_text(program, encoding="utf-8")
    return target


def run_trace(args, bpftrace, prefix, program):
    if args.cpu is None:
        print("--cpu is required unless using --list-tracepoints or --print-program", file=sys.stderr)
        return 2

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".bt",
            prefix="core_irq_softirq_",
            delete=False,
        ) as temp_file:
            temp_file.write(program)
            temp_path = temp_file.name

        cmd = prefix + [bpftrace, temp_path, str(args.cpu), str(args.threshold_us)]
        return run_command(cmd)
    finally:
        if temp_path and args.keep_temp:
            print(f"kept temporary bpftrace program: {temp_path}", flush=True)
        elif temp_path:
            try:
                os.unlink(temp_path)
            except OSError as exc:
                print(f"warning: failed to remove temporary file {temp_path}: {exc}", file=sys.stderr)


def main(argv=None):
    args = build_parser().parse_args(argv)

    if args.print_program:
        print(build_bpftrace_program(["IRQ", "SOFTIRQ"], args.duration_sec), end="")
        return 0

    bpftrace = resolve_bpftrace(args.bpftrace)
    prefix = sudo_prefix(args.no_sudo)

    if args.check_support:
        support = check_kernel_support(bpftrace, prefix)
        if support is not None:
            print_support_report(support)
        return support_return_code(support)

    if args.list_tracepoints:
        return list_tracepoints(bpftrace, prefix)

    if args.no_run and not args.save_bt:
        print("--no-run is useful with --save-bt or --print-program", file=sys.stderr)
        return 0

    if args.cpu is None:
        print("--cpu is required unless using --list-tracepoints, --check-support, or --print-program", file=sys.stderr)
        return 2

    support = check_kernel_support(bpftrace, prefix)
    if support is not None:
        print_support_report(support)

    support_rc = support_return_code(support)
    if support_rc != 0:
        return support_rc

    program = build_bpftrace_program(supported_groups(support), args.duration_sec)

    if args.save_bt:
        saved_path = write_program(args.save_bt, program)
        print(f"wrote bpftrace program: {saved_path}")

    if args.no_run:
        return 0

    return run_trace(args, bpftrace, prefix, program)


if __name__ == "__main__":
    sys.exit(main())
