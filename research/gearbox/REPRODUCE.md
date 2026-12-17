# 从研究分支复核齿轮箱实验

本分支以 ManySelves 主线 b97aecd6 为基底。实验时运行的是 [7c9430ad](https://github.com/csxq0605/manyselves/commit/7c9430adb9a18072b64197904c679ed0d37abad1) 的 DurablePack。该接口不在本分支的主线源码中。下列三种操作分别需要不同的环境。

## 只核对记录

在 research/gearbox 下用 Python 3.11 或 3.12 运行，不需要模型、密钥或 CAD 环境。

~~~powershell
python -B summarize.py
python -B verify.py
~~~

第一条从源文件、仿真记录和用量汇总重建三张 CSV。第二条检查链接、提交版本、试验数、评分和转速一致性。检查只覆盖已有记录，不能代替重新建模和仿真。

## 复测已提交的模型

基准仓库固定在 [CAD-bench f1084c3](https://github.com/CAD-bench/cad-bench/tree/f1084c3d345f859ba48a4bd9d5c95bccca7dcb46)。本目录的 instruction.md 来自该版本，授权见 [CAD-bench-LICENSE](CAD-bench-LICENSE)。Windows 环境使用 Python 3.11、[Blender 4.3.2](https://download.blender.org/release/Blender4.3/) 和 uv。以下命令在空的临时目录中安装 CAD 依赖。请把 Blender 路径替换为本机包含 blender.exe 的目录。

~~~powershell
$bench = Join-Path $env:TEMP ("gearbox-" + [guid]::NewGuid())
New-Item -ItemType Directory $bench
$env:CAD_BENCH_ROOT = Join-Path $bench 'cad-bench'
git clone https://github.com/CAD-bench/cad-bench.git $env:CAD_BENCH_ROOT
git -C $env:CAD_BENCH_ROOT checkout f1084c3d345f859ba48a4bd9d5c95bccca7dcb46
$env:BLENDER_DIR = 'C:\Tools\blender-4.3.2-windows-x64'
uv venv --python 3.11 "$bench/cad"
$env:CAD_PYTHON = Join-Path $bench 'cad/Scripts/python.exe'
uv pip install --python $env:CAD_PYTHON -r requirements.txt
$rig = (Resolve-Path rig.py).Path
$test = New-Item -ItemType Directory "$bench/check"
Copy-Item fixture_merge/files/final.py $test
Push-Location $test
try {
    & $env:CAD_PYTHON -B $rig --grade
    Get-Content score.json
    & $env:CAD_PYTHON -B $rig
} finally { Pop-Location }
~~~

该例的原样验收会遇到 reversed 不可用，第二个命令在普通 Python 中检查装配并测量运动。另建测试目录并使用 fixture_merge/portable/final.py 可复算兼容性分数。工具会执行输入程序，仅在隔离环境中运行已审查代码。

## 重新启动编程助手

需要已登录的 Codex CLI、可用的模型账户和上面的 CAD 环境，运行会消耗模型额度。原实验使用 npm 安装的 Codex CLI 0.177.3，模型配置见 launch.py。先复制工具脚本与题面到独立空目录，避免读到已归档的 done.json。不要提交新产生的会话记录。

~~~powershell
$env:MANYSELVES_RUNTIME = Join-Path $bench 'runtime'
git clone https://github.com/csxq0605/manyselves.git $env:MANYSELVES_RUNTIME
git -C $env:MANYSELVES_RUNTIME checkout 7c9430adb9a18072b64197904c679ed0d37abad1
uv sync --project $env:MANYSELVES_RUNTIME --python 3.12 --frozen
$hostPython = Join-Path $env:MANYSELVES_RUNTIME '.venv/Scripts/python.exe'
$run = New-Item -ItemType Directory "$bench/authors"
Copy-Item *.py,instruction.md $run
Push-Location $run
try {
    & $hostPython -B launch.py
    & $hostPython -B -c "from launch import worker; worker('structured','structured')"
    & $hostPython -B team.py vertical
    & $hostPython -B team.py horizontal
    & $hostPython -B raw.py
    & $hostPython -B grade.py solo structured merge assemble raw
    & $hostPython -B summarize.py
} finally { Pop-Location }
~~~

补充组使用 worker('fixture_solo','solo')、team.py vertical fixture、team.py horizontal fixture 和 raw.py fixture_。在新目录内按对应名称执行 grade.py，再用 portable.py 复核特定兼容性问题。新运行的采样结果可能不同。verify.py 中的计数和模型数量只适用于本次完整存档。
