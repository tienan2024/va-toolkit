param([string]$Output)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
if (-not $Output) { $Output = Join-Path $project 'annotation_bridge/windows/AnnotationHost.exe' }
$source = Join-Path $project 'annotation_bridge/source'
$framework = Join-Path $env:SystemRoot 'Microsoft.NET/Framework64/v4.0.30319'
$compiler = Join-Path $framework 'csc.exe'
if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) {
    throw '无法找到 .NET Framework 4.x x64 编译器。'
}
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Output) | Out-Null
$sources = @('AnnotationHost.cs', 'CaptureDiagnostics.cs', 'CaptureServer.cs', 'ReceiverChecks.cs', 'ReceiverTransport.cs') |
    ForEach-Object { Join-Path $source $_ }
$references = @('/reference:System.Drawing.dll','/reference:System.Windows.Forms.dll','/reference:System.Web.Extensions.dll')
& $compiler /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 "/out:$Output" @references @sources
if ($LASTEXITCODE -ne 0) { throw '标注接收器编译失败。' }
