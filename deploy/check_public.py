"""Fail closed on sensitive/generated files in an explicitly assembled release."""
import argparse
from pathlib import Path
import re
import sys

FORBIDDEN_PARTS = {'.venv', '.venv-asr', 'data', 'models', 'outputs', 'local-docs',
                   '.deploy', 'node_modules', '__pycache__', '.aws', '.ssh', 'secrets',
                   'subject-references', 'reference-stills', 'native-resources', 'effect-sounds'}
FORBIDDEN_SUFFIXES = {'.mp4', '.mov', '.mkv', '.wav', '.mp3', '.m4a', '.ttf', '.otf',
                      '.onnx', '.safetensors', '.npz', '.bin', '.sqlite', '.sqlite3', '.db',
                      '.png', '.jpg', '.jpeg', '.log', '.pem', '.key', '.zip'}
PATTERNS = [
    re.compile(r'sk-(?:proj-)?[A-Za-z0-9_-]{24,}'),
    re.compile(r'gh[pousr]_[A-Za-z0-9]{25,}'),
    re.compile(r'github_pat_[A-Za-z0-9_]{25,}'),
    re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
    re.compile(r'/Users/(?!…)[A-Za-z0-9][^\s/]+/'),
    re.compile(r'wxid_[a-z0-9]{8,}'),
    re.compile(r'data:image/[^;]+;base64,[A-Za-z0-9+/]{100}'),
]


def check(root):
    root = Path(root)
    problems = []
    for path in root.rglob('*'):
        rel = path.relative_to(root)
        if '.git' in rel.parts:
            continue
        if path.is_symlink():
            problems.append(str(rel) + ': 禁止发布文件链接')
            continue
        if not path.is_file():
            continue
        if any(x in FORBIDDEN_PARTS for x in rel.parts) or path.suffix.lower() in FORBIDDEN_SUFFIXES:
            problems.append(str(rel) + ': 私有/生成文件类型')
            continue
        if path.name.startswith('.env') and path.name != '.env.example':
            problems.append(str(rel) + ': 环境配置')
            continue
        if path.name in ('config.local.json', 'font-provenance.json', 'provenance.json', 'landmarks'):
            problems.append(str(rel) + ': 本机生成资源')
            continue
        try:
            text = path.read_text()
        except UnicodeError:
            problems.append(str(rel) + ': 非文本文件未列入公开清单')
            continue
        if any(pattern.search(text) for pattern in PATTERNS):
            problems.append(str(rel) + ': 检出凭据、个人路径或内嵌媒体特征')
    return problems


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    errors = check(args.root)
    for error in errors:
        print(error)
    print('公开文件检查通过' if not errors else '拒绝发布：请处理上述文件')
    sys.exit(bool(errors))
