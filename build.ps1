param([string]$Python = "python", [string]$DistPath, [string]$WorkPath = "build", [string]$VerificationPath = "verification",
      [switch]$IncludeStationCad)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$vtVersion = & $Python -X utf8 -c "from engine import VERSION; print(VERSION)"
if ($LASTEXITCODE -ne 0 -or $vtVersion -notmatch '^\d+\.\d+\.\d+$') { throw "无法读取工具箱的正式版本号。" }
$vtDefaultRelease = -not $DistPath
if ($vtDefaultRelease) { $DistPath = Join-Path 'release' $vtVersion }
$vtDistFolder = if ([IO.Path]::IsPathRooted($DistPath)) { [IO.Path]::GetFullPath($DistPath) } else { [IO.Path]::GetFullPath((Join-Path $PSScriptRoot $DistPath)) }
$vtZipName = "VTStudioToolbox-$vtVersion-windows-x64.zip"
$vtZipPath = Join-Path $vtDistFolder $vtZipName
if ($vtDefaultRelease -and (Test-Path -LiteralPath $vtZipPath)) {
    throw "正式包 $vtZipName 已存在。发布新版请更新 engine.VERSION，试构建可指定 -DistPath。"
}
$vtPortableFolder = Join-Path $vtDistFolder 'VTStudioToolbox'
$vtCadSource = Join-Path $PSScriptRoot 'assets/station-cad/cv1.vtmodels.gz'
$vtCadParts = Join-Path $PSScriptRoot 'assets/station-cad/cv1-parts.zip'
$vtCadSheet = Join-Path $PSScriptRoot 'assets/station-cad/installation-a4.slddrt'
if ($IncludeStationCad -and ((-not (Test-Path -LiteralPath $vtCadSource -PathType Leaf)) -or
                             (-not (Test-Path -LiteralPath $vtCadParts -PathType Leaf)))) {
    throw "找不到本机 CV1 显示模型或 SolidWorks 零件库。"
}
& (Join-Path $PSScriptRoot 'packaging/build-annotation-host.ps1')
& $Python -X utf8 -m PyInstaller --noconfirm --clean --distpath $vtDistFolder --workpath $WorkPath (Join-Path $PSScriptRoot 'packaging/VTStudioToolbox.spec')
if ($LASTEXITCODE -ne 0) { throw "打包失败，请查看上面的错误信息。" }
# Qt 6.11 wheels ship newer VC runtimes than this machine's Python 3.10.
# Keep the portable executable's runtime consistent; do not modify Windows/System32.
$vtQtFolder = & $Python -X utf8 -c "import pathlib, PySide6; print(pathlib.Path(PySide6.__file__).parent)"
if ($LASTEXITCODE -ne 0) { throw "无法定位 Qt 运行库。" }
$vtRuntimeTarget = Join-Path $vtPortableFolder '_internal'
if ($IncludeStationCad) {
    $vtCadTarget = Join-Path $vtRuntimeTarget 'assets/station-cad'
    New-Item -ItemType Directory -Path $vtCadTarget -Force | Out-Null
    Copy-Item -LiteralPath @($vtCadSource, $vtCadParts) -Destination $vtCadTarget
    if (Test-Path -LiteralPath $vtCadSheet -PathType Leaf) { Copy-Item -LiteralPath $vtCadSheet -Destination $vtCadTarget }
}
foreach ($vtRuntimeName in @('vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll', 'msvcp140_codecvt_ids.dll')) {
    $vtRuntimeSource = Join-Path $vtQtFolder $vtRuntimeName
    if (Test-Path -LiteralPath $vtRuntimeSource) { Copy-Item -LiteralPath $vtRuntimeSource -Destination $vtRuntimeTarget -Force }
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README.md') -Destination (Join-Path $vtPortableFolder '使用说明.md')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README.md') -Destination (Join-Path $vtPortableFolder 'README.md') -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'docs') -Destination $vtPortableFolder -Recurse -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'examples') -Destination $vtPortableFolder -Recurse -Force
$vtLegacyDocFolder = Join-Path $vtPortableFolder 'legacy'
New-Item -ItemType Directory -Path $vtLegacyDocFolder -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'legacy/README.md') -Destination $vtLegacyDocFolder -Force
$vtVerificationFolder = if ([IO.Path]::IsPathRooted($VerificationPath)) { [IO.Path]::GetFullPath($VerificationPath) } else { [IO.Path]::GetFullPath((Join-Path $PSScriptRoot $VerificationPath)) }
New-Item -ItemType Directory -Path $vtVerificationFolder -Force | Out-Null
$vtReportPath = Join-Path $vtVerificationFolder 'portable_smoke.json'
'{"status":"pending"}' | Set-Content -LiteralPath $vtReportPath -Encoding UTF8
$vtPortableExe = Join-Path $vtPortableFolder 'VTStudioToolbox.exe'
$vtCheck = Start-Process -FilePath $vtPortableExe -ArgumentList @('--verify-package', ('"{0}"' -f $vtReportPath)) -WindowStyle Hidden -PassThru -Wait
$vtReport = Get-Content -LiteralPath $vtReportPath -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $vtReport.script_sol_main_workflow -or -not $vtReport.script_editable_ports -or -not $vtReport.script_variable_groups -or -not $vtReport.sol_readonly_ports) {
    throw "变量编辑、输入输出分组或 SOL 只读提取验证失败。"
}
if (-not $vtReport.startup_single_window -or -not $vtReport.annotation_bridge_receiver -or -not $vtReport.annotation_receiver_selftest -or -not $vtReport.annotation_calibration_capture -or -not $vtReport.sol_apply_adapter_available -or -not $vtReport.camera_page -or -not $vtReport.camera_calculation -or
    -not $vtReport.camera_area_plan -or -not $vtReport.camera_cs050_v5 -or -not $vtReport.camera_write_guard -or -not $vtReport.camera_simple_default -or -not $vtReport.camera_worksite_reference -or
    -not $vtReport.camera_optical_estimate -or
    -not $vtReport.camera_styled_controls -or -not $vtReport.shared_controls_four_pages -or -not $vtReport.number_fields_visible -or
    -not $vtReport.camera_independent_height -or -not $vtReport.camera_single_frame -or
    -not $vtReport.camera_mvs_tabs -or -not $vtReport.camera_inverse_optics -or -not $vtReport.camera_enum_language -or
    -not $vtReport.camera_aspect_height -or -not $vtReport.camera_auto_reciprocal -or
    -not $vtReport.camera_material_pixels -or -not $vtReport.camera_fixed_values -or
    -not $vtReport.camera_connection_layout -or -not $vtReport.camera_line_source -or
    -not $vtReport.camera_page_presets -or -not $vtReport.camera_editable_line_source -or
    -not $vtReport.camera_read_compare_write_workflow -or -not $vtReport.camera_auto_device_model -or -not $vtReport.camera_model_presets -or
    -not $vtReport.camera_io_preset_layout -or -not $vtReport.camera_mfa_import -or -not $vtReport.camera_save_delay -or
    -not $vtReport.global_diagnostics) { throw "SOL自动应用资源或相机页诊断失败。" }
if ($vtCheck.ExitCode -ne 0 -or $vtReport.status -ne 'passed' -or -not $vtReport.frozen -or -not $vtReport.shipping_excel_export -or -not $vtReport.station_diagram_export -or
    ([bool]$vtReport.station_cad_library -ne [bool]$IncludeStationCad) -or
    $vtReport.rgb_preview_mode -ne 'RGB' -or $vtReport.rgb_bmp_bits -ne 24 -or
    -not $vtReport.rgb_mask_matches_changed_pixels -or -not $vtReport.rgb_recipe_restored -or
    -not $vtReport.ng_roi_mapped -or -not $vtReport.ng_roi_recipe_restored -or
    $vtReport.multi_ng_entries -ne 3 -or -not $vtReport.multi_ng_color_roi_matched -or
    -not $vtReport.multi_ng_recipe_restored -or -not $vtReport.right_button_pan -or
    $vtReport.exact_total_export -ne 5 -or -not $vtReport.exact_total_recipe_restored -or
    $vtReport.multi_roi_regions -ne 2 -or $vtReport.vt_xml_export_count -ne 5 -or -not $vtReport.vt_xml_polygon_export -or
    -not $vtReport.auto_reference_disabled -or -not $vtReport.flat_canvas_tools -or
    -not $vtReport.script_gui_compiled -or $vtReport.script_regression_passed -ne 18 -or
    -not $vtReport.script_no_ai_compatible -or -not $vtReport.script_sol_stage -or -not $vtReport.script_ngtype_auto_parse -or
    -not $vtReport.script_csharp_highlight) {
    throw "便携版启动/预览/导出验证失败，详情：$vtReportPath"
}
$vtCliExe = Join-Path $vtPortableFolder 'VTStudioCLI.exe'
$vtCliInfoText = & $vtCliExe info
if ($LASTEXITCODE -ne 0) { throw "CLI 启动失败。" }
$vtCliInfo = $vtCliInfoText | ConvertFrom-Json
if (-not $vtCliInfo.ok -or -not $vtCliInfo.data.headless -or 'RGB' -notin $vtCliInfo.data.defect_input_modes -or -not $vtCliInfo.data.multi_ng_pool) { throw "CLI 返回格式不符合契约。" }
$vtCliInfoText | Set-Content -LiteralPath (Join-Path $vtVerificationFolder 'portable_cli_info.json') -Encoding UTF8
$vtTempZip = Join-Path $vtDistFolder (".$vtZipName." + [guid]::NewGuid().ToString('N') + '.tmp')
try {
    & $Python -X utf8 -m zipfile -c $vtTempZip $vtPortableFolder
    if ($LASTEXITCODE -ne 0) { throw "便携版 ZIP 打包失败。" }
    $vtHash = (Get-FileHash -LiteralPath $vtTempZip -Algorithm SHA256).Hash.ToLowerInvariant()
    Move-Item -LiteralPath $vtTempZip -Destination $vtZipPath -Force
    "$vtHash  $vtZipName" | Set-Content -LiteralPath (Join-Path $vtDistFolder 'SHA256SUMS.txt') -Encoding ASCII
    $vtManifest = [ordered]@{
        schema = 'vt-studio-update/1'
        version = $vtVersion
        filename = $vtZipName
        size = (Get-Item -LiteralPath $vtZipPath).Length
        sha256 = $vtHash
    }
    $vtManifest | ConvertTo-Json -Compress | Set-Content -LiteralPath (Join-Path $vtDistFolder 'latest.json') -Encoding ASCII
} finally {
    if (Test-Path -LiteralPath $vtTempZip) { Remove-Item -LiteralPath $vtTempZip }
}
Write-Output "版本压缩包：$vtZipPath"
Write-Output "工具箱实际运行验证通过：Qt 导入、灰度/RGB 合成与掩膜、24 位 BMP、RGB 配方、VT Studio 原核心转换、模块间底图传递。"
Write-Output "AI 命令行入口实际运行验证通过：VTStudioCLI.exe info。"
Write-Output "便携程序：$vtPortableExe"
