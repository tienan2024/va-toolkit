[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version,
    [Parameter(Mandatory)][ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$ManifestHash,
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$env:VSCMD_SKIP_SENDTELEMETRY = '1'
$env:VS_TELEMETRY_OPTIN = '0'
$env:VSTEST_TELEMETRY_OPTEDIN = '0'
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
$folder = Join-Path $root "release/$Version-public-ota"
$manifest = Join-Path $folder 'latest.json'
if ((Get-FileHash -LiteralPath $manifest -Algorithm SHA256).Hash -ne $ManifestHash) {
    throw 'The release manifest changed. Re-verify the build before publishing.'
}
$meta = Get-Content -LiteralPath $manifest -Raw -Encoding utf8 | ConvertFrom-Json
$current = & $python -X utf8 -B -c "import sys; sys.path.insert(0, 'src'); from engine import VERSION; print(VERSION)"
if ($LASTEXITCODE -ne 0 -or $current -ne $Version -or $meta.version -ne $Version -or
    $meta.filename -cne "VTStudioToolbox-$Version-windows-x64.zip" -or
    $meta.portable.filename -cne "VAToolkit-$Version-windows-x64.zip") {
    throw 'Release version or archive name mismatch.'
}
if ($meta.size -ne $meta.portable.size -or $meta.sha256 -cne $meta.portable.sha256) {
    throw 'Both signed paths must refer to the same VA Toolkit package.'
}
foreach ($artifact in @($meta.portable)) {
    $path = Join-Path $folder $artifact.filename
    if ((Get-Item -LiteralPath $path).Length -ne $artifact.size -or
        (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $artifact.sha256) {
        throw "Release ZIP changed: $($artifact.filename)"
    }
    Write-Host "SHA-256 OK  $($artifact.filename)"
}
$report = Get-Content -LiteralPath "verification/$Version-public-ota/portable_smoke.json" -Raw -Encoding utf8 | ConvertFrom-Json
if ($report.tool_version -ne $Version -or $report.product_name -cne 'VA Toolkit' -or
    $report.status -ne 'passed' -or $report.frozen -ne $true -or $report.station_cad_library -ne $false) {
    throw 'Public smoke test is missing or invalid.'
}
$html = Get-Content -LiteralPath 'website/vt-studio/index.html' -Raw -Encoding utf8
$base = & $python -X utf8 -B -c "import sys; sys.path.insert(0, 'src'); from update_service import DEFAULT_MIRROR; print(DEFAULT_MIRROR)"
$link = 'href="' + "$base/$Version/$($meta.portable.filename)" + '"'
if ($LASTEXITCODE -ne 0 -or [regex]::Matches($html,[regex]::Escape($link)).Count -ne 2) {
    throw 'Check both website download buttons.'
}
Write-Host "VA Toolkit $Version public package checks passed."
if ($CheckOnly) { return }
. (Join-Path $root 'secrets/publish-vt.ps1')
foreach ($setting in 'VT_SIGN_KEY','VT_SSH_KEY','VT_KNOWN_HOSTS','VT_SITE_MANAGER') {
    $file = [Environment]::GetEnvironmentVariable($setting)
    if (-not $file -or -not (Test-Path -LiteralPath $file -PathType Leaf)) {
        throw "Publisher is missing a required setting or file ($setting)."
    }
}
Set-Location -LiteralPath $root
& $python -X utf8 -B packaging/publish-release.py --key "$env:VT_SIGN_KEY" --identity "$env:VT_SSH_KEY" --known-hosts "$env:VT_KNOWN_HOSTS" --site-manager "$env:VT_SITE_MANAGER"
if ($LASTEXITCODE -ne 0) { throw 'Publication not confirmed. Check the live version before retrying.' }
Write-Host "VA Toolkit $Version is live. OTA, portable download and website verified." -ForegroundColor Green
