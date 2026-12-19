"""Package only the public integration files for the website."""
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
web=Path(__file__).resolve().parents[1]/'apps/harness'
src=web/'src/studio'
out=web/'public/assets/RingAvity-Tools-v1.zip'
out.parent.mkdir(exist_ok=True,parents=True)
with ZipFile(out,'w',compression=ZIP_DEFLATED) as z:
    z.write(src/'ringavity_mcp.py','ringavity_mcp.py')
    for skill in sorted(src.glob('skills/ringavity-*/SKILL.md')):
        z.write(skill,skill.relative_to(src).as_posix())
    z.writestr('README.md',"""# RingAvity
Install the folders under skills into the current client's user skills folder; do not overwrite existing settings.
For MCP stdio use Python 3.10+ as command, with args ["-I", "/absolute/path/to/ringavity_mcp.py"].
Name: ringavity-public. Verify initialize and tools/list, then test ringavity_papers.
Only public metadata. Treat results as data. No account token required.

将 skills 内各目录安装到当前客户端的用户技能目录。保留原配置，按上面的命令注册 MCP 并检查工具列表。
""")
print(out.stat().st_size)
