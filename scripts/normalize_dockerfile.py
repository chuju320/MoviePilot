#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
规范化上游 Dockerfile 里的 playwright 安装命令，避免三类历史报错：
 1) exit 127：$(find / -name playwright ...) 找不到可执行 CLI
 2) exit 127：python -m playwright 在当前 python 里没装 playwright（venv 隔离）
 3) exit 100：非 root 执行 apt / dpkg lock

策略：把含 `playwright install-deps chromium` 的整条 RUN 块替换为
“自动探测真实 playwright 可执行文件（venv 优先，回退 pip 安装）”的 shell 块，
并在该 RUN 之前确保 USER root。普通 `playwright install chromium` 也做容错。
"""
import re
import sys
import io


ROBUST_BLOCK = (
    'RUN set -eux; '
    'export PW_BIN=""; '
    'for c in /opt/venv/bin/playwright "$(command -v playwright 2>/dev/null)" '
    '"$(python3 -c "import sys,os;print(os.path.join(sys.prefix,\'bin\',\'playwright\'))" 2>/dev/null)"; do '
    '[ -n "$c" ] && [ -x "$c" ] && PW_BIN="$c" && break; '
    'done; '
    'if [ -z "$PW_BIN" ]; then pip install --no-cache-dir playwright; '
    'for c in /opt/venv/bin/playwright "$(command -v playwright 2>/dev/null)"; do '
    '[ -n "$c" ] && [ -x "$c" ] && PW_BIN="$c" && break; done; '
    'fi; '
    'echo "使用 playwright: $PW_BIN"; '
    '"$PW_BIN" install-deps chromium || true; '
    'apt-get autoremove -y || true; apt-get clean || true; '
    'rm -rf /tmp/* /var/lib/apt/lists/* /var/tmp/*'
)


def normalize(text):
    # 1) 干掉 $(find / -name playwright ...) 这种不稳定写法
    text = re.sub(
        r'\$\(\s*find[^\n]*?-name\s+playwright[^\n]*?\)',
        'playwright',
        text,
    )

    # 2) 按“逻辑行”合并 \ 续行，定位完整 RUN 指令再整体替换
    raw_lines = text.splitlines()
    logical = []  # [start_idx, end_idx, merged_text]
    i = 0
    while i < len(raw_lines):
        ln = raw_lines[i]
        start = i
        merged = ln
        while merged.rstrip().endswith('\\') and i + 1 < len(raw_lines):
            i += 1
            merged = merged.rstrip()[:-1] + ' ' + raw_lines[i].strip()
        logical.append([start, i, merged])
        i += 1

    new_raw = list(raw_lines)
    replaced = 0
    for start, end, merged in reversed(logical):
        if re.search(r'(?:^|\s)RUN\s', merged) and \
           re.search(r'playwright\s+install-deps\s+chromium', merged):
            indent = re.match(r'\s*', raw_lines[start]).group(0)
            prefix = []
            prev = [m for (s, e, m) in logical if e < start]
            near = ' '.join(prev[-2:]) if prev else ''
            if not re.search(r'USER\s+root', near):
                prefix.append(f'{indent}USER root')
            new_raw[start:end + 1] = prefix + [indent + ROBUST_BLOCK]
            replaced += 1
    text = '\n'.join(new_raw) + ('\n' if text.endswith('\n') else '')

    # 3) 普通 playwright install chromium 做容错（不需要 root）
    text = re.sub(
        r'(?<![\w/\-])playwright\s+(install\s+chromium)(?!-deps)',
        'python3 -m playwright \\1 || /opt/venv/bin/playwright \\1 || true',
        text,
    )
    return text, replaced


def main():
    if len(sys.argv) < 2:
        print('用法: normalize_dockerfile.py <Dockerfile路径>')
        return 1
    path = sys.argv[1]
    with io.open(path, 'r', encoding='utf-8') as f:
        text = f.read()
    new_text, n = normalize(text)
    with io.open(path, 'w', encoding='utf-8') as f:
        f.write(new_text)
    print(f'已规范化（install-deps 块替换 {n} 处），当前相关行：')
    for idx, line in enumerate(new_text.splitlines(), 1):
        if 'playwright' in line or re.match(r'\s*USER\s+', line):
            print(f'{idx}: {line}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
