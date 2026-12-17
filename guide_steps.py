"""Page-specific teaching steps. Targets are live widgets, never screen coordinates."""

def converter_steps(page):
    return [
        (page.folder_button, '先选一批图片', '从文件夹导入 BMP 或 PNG。点击高亮按钮体验下一步，演示期间不会打开文件。'),
        (page.size_group, '设置目标尺寸', '填写宽度和高度，或采用原图尺寸。左上角保持不动，只在右侧和下方裁切或补边。'),
        (page.tabs.tabBar(), '核对输出边界', '切换原图与输出预览，检查裁切是否碰到产品。'),
        (page.copy_xml, '保留已有标注', '勾选后会同步处理 XML 和标注索引。先检查裁切范围，再决定是否允许触及标注。'),
        (page.start_button, '开始转换', '选好独立输出目录再转换。确认结果都是合格品后，可将成功转换的图片送到缺陷合成。'),
    ]


def defect_steps(page):
    picker = page.ng_mode_picker
    return [
        (page.add_ok_btn, '添加 OK 底图', '选择同款产品的合格图片，可以一次选多张。点击高亮按钮继续演示，不会打开文件。'),
        (page.add_ng_btn, '添加 NG 缺陷图', '导入带真实缺陷的图片。两组图片的颜色模式要一致，必要时可先转换。'),
        (picker.group.button(picker.findData('polygon')), '圈出缺陷轮廓', '在 NG 图上沿缺陷边缘逐点点击，右键或按 Enter 收尾。右键点击已有标注可以单独删除。'),
        (page.ng_roi_btn, '限定生成范围', '在当前 NG 图上框出同材质区域，可添加多个框。生成时会把范围映射到 OK 底图。'),
        (page.class_name, '填写缺陷类别', '这里的类别会写进标注。下方还可以调整缺陷大小、混合强度和羽化。'),
        (page.preview_btn, '先看一张效果', '生成预览后，切到「改动区域」核对变化的像素。点击「换一张」查看其他位置和角度。'),
        (page.export_options, '准备图片和标注', '设好数量、文件名后缀和输出位置。勾选 VT XML 后，每张合成图都有同名的多边形标注。'),
        (page.export_btn, '批量生成', '确认预览效果后再批量生成。每批都会使用独立目录，完成后可直接打开结果。'),
    ]


def script_steps(page):
    sol = page.variables
    return [
        (sol.open_button, '先打开一份 SOL', '读取流程和脚本变量时不会运行方案。点击高亮处继续演示，稍后再选自己的文件。'),
        (sol.selectors, '选中要改的脚本', '先选流程，再选脚本。脚本同名时看模块 ID。点「使用此模块变量」可以带入次品分类和独立信号。'),
        (page.ngtype_text, '确认输出位顺序', '用短横线分隔类型。例如「污点-接头」，第一位是污点，第二位是接头。0 表示异常，1 表示正常。'),
        (page.channels, '核对每一路 AI', '每行对应一个检测模块。核对下游判定和标签数组。「待关联」会在应用时接线，来源有歧义时请先核实。'),
        (page.aliases, '把标签归到产品类别', '例如把「胶滴」归入「污点」。两路 AI 对同一标签的定义不同时，分别指定来源。'),
        (page.signals, '补充独立信号', '将每个独立判定对应到一个类型。同一类型只要 AI 或独立信号任一路异常，该位就输出 0。'),
        (page.tabs.tabBar(), '把改动交给脚本助手', '在「脚本助手」中描述规则，或导入外部 Codex 生成的修改单。先检查代码差异和测试结果，再决定是否采用。'),
        (page.run_button, '先试一帧', '在上方填写各路判定和标签，编译并测试当前帧。检查下方的位串、名称和存图结果，不会运行现场流程。'),
        (page.stage_button, '切换流程前先暂存', '暂存后，流程和脚本下拉栏会标记当前模块。暂存只在本次运行保留，关软件前记得应用。'),
        (sol.write_button, '交给 VM 编译并另存', '核对新增变量和关联，再确认应用。原方案保留，成功后可在新副本上接着改下一段脚本。'),
    ]


def camera_steps(page):
    fields = page.controls
    line = fields['kind'].currentData() == 'line'
    steps = [
        (page.camera_type, '选对机型和镜头', '离线选型时先选相机。连接设备后，核对自动匹配的型号、黑白或彩色版本以及镜头焦距。'),
        (fields['target_width_mm'], '输入产品尺寸', '填写产品宽度和长度，单位是毫米。宽度沿画面横向，长度沿走料方向。'),
    ]
    if not fields['working_distance_mm'].isHidden():
        steps.append((fields['working_distance_mm'], '确定工作距离',
                      '输入已有安装距离，或按产品宽度和横向余量反推距离。点锁可以固定已确定的数值。' if line else
                      '面阵相机的镜头和工作距离确定后，全幅视野宽高随之确定。检查产品四边是否都留有空间。'))
    if line:
        steps.append((fields['measured_product_width_px'], '核对产品所占像素',
                      '有实拍图时填产品横向占用的像素数，填 0 则自动估算。下方会按产品长宽比计算取图高度。'))
        if page.form_tabs.isTabVisible(1):
            steps.append((fields['encoder_resolution'], '核对编码器脉冲',
                          '按编码器规格填每转脉冲数，再核对输入倍率。用每周期有效脉冲计算预分频、倍频和后分频。'))
    steps.append((page.frame_trigger_group, '核对帧触发',
                  '按现场接线选择帧触发来源和边沿。每个产品到达时，由帧信号启动一次取图。' if line else
                  '面阵只需要帧触发。按现场情况启用触发，核对来源和边沿。关闭帧触发时连续采集。'))
    if line:
        steps.append((page.line_trigger_source, '检查每一行的信号来源',
                      '使用倍分频时，行触发源选「频率转换器输出」。再核对编码器 A 相输入、转换器输入源和触发边沿。'))
    steps.append((page.metrics, '检查计算结果',
                  '核对取图高度、倍分频和周期行数。实拍时检查产品比例、边缘是否完整，以及帧率是否跟上产速。' if line else
                  '核对视野、像素精度和取图尺寸。若产品超出画面，先调整工作距离，再检查结果。'))
    if page.devices_bar.isHidden():
        steps.append((page.connection_button, '展开设备栏', '枚举相机，按序列号选中目标设备，再点「读取并对比」查看设备值和预设的差异。'))
    else:
        steps.append((page.inspect_button, '先读回，再对比', '枚举相机并核对序列号。读取设备参数，与当前机型预设对比。载入预设只改变工具箱里的设置。'))
    return steps + [
        (page.compare_button, '生成写入计划', '检查哪些设备参数将改变，留意只读、超范围和触发占用提示。修改参数后重新生成计划。'),
        (page.write_button, '最后确认目标相机', '正式写入前确认序列号和用户集，完成后核对读回结果。此处点击高亮只结束引导，不会写入相机。'),
    ]


def shipping_steps(page):
    steps = [
        (page.project_name, '从一套设备开始', '填写项目名称，客户可以选填。画布上每个框对应一部分设备，连线表示它们的配套关系。'),
        (page.cabinet_type, '确定机柜规格', '选柜体名称，有型号就填在旁边。机柜公用的电器板、空调等放在「机柜公用配件」里。'),
        (page.cabinet_tabs.tabBar(), '一台电脑配一台显示器', '在「工控机与显示器」里逐套配置，核对数据线。电源线只需登记额外的延长线。'),
        (page.add_station_button, '给每个检测位置建工位', '按实际数量添加工位。拖动卡片标题可调整位置，点「自动布局」可重新排布整套设备。'),
    ]
    if page.stations:
        station = page.stations[0]
        steps.extend([
            (station.host_choice, '这台相机接到哪里？', '选择对应工控机，连线会跟着改变。同一台电脑带多个工位时，记得在机柜里配采集卡。'),
            (station.table, '核对工位物料', '逐项选相机、镜头、支架、光源和线缆。双击可编辑，已有物料可标为无需发货。'),
        ])
    return steps + [
        (page.plc_cores, '确认 PLC 通讯线', '填写线缆芯数、现场所需芯数和长度。现场自备时勾选自备，本单不再发这根线。'),
        (page.check_button, '先查漏项', '从校验列表定位缺件、规格或数量问题。还没配完时，可在顶部「草稿」中保存进度。'),
        (page.export_button, '导出发货单', '核对旁边的输出目录，再导出 Excel。打开文件即可查看发货明细与物料汇总。'),
    ]


def station_steps(page):
    steps = [
        (page.palette_modes, '从零件库搭一个工位', '「当前工位」可复用已有部件，也能读取 SolidWorks 零件。「通用零件库」可添加产品、相机、支架和光源。'),
        (page.views, '换个方向看安装空间', '用轴测图检查装配，用正视 X/Z 检查光路和高度，再从俯视 X/Y 看沿杆位置。'),
        (page.auto_mate, '让支架和底座配合', '打开自动配合，将支架拖到兼容安装面、轴孔或光杆附近再松手。已配合的部件可以沿杆移动或转动。'),
        (page.parts, '在光轴旁改数字', '打开标注并选中相机或光源。点击交点旁的角度或光轴旁的距离，输入数值并回车即可锁定共同焦点。按 Esc 取消。'),
    ]
    if page.optics_panel.isVisible():
        steps.append((page.optics_panel, '输入角度和距离', '垂直料面时角度为 90°。距离从镜头或发光面中心沿光轴量到料面。'))
    if page.focus_bar.isVisible():
        steps.append((page.target_button, '让光轴指向同一个点', '选择产品中心，或在料面上指定目标。点「全部对准」后再调角度和距离，检查光轴落点。'))
    else:
        steps.append((page.show_guides, '检查共同焦点', '添加相机或光源后，打开光轴显示。用「共同焦点」指定料面目标，再对准所选部件或全部对准。'))
    return steps + [
        (page.measure_button, '复核底座与出线空间', '依次选两个安装点核对间距。检查底座 M10 孔位，并在相机罩壳上方为出线至少留出 50 mm。'),
        (page.export_button, '核对孔位和安装空间', 'CV1 底座可先单独导出孔位图，查看槽孔位置和旋转时可能的干涉。「按当前工位出图」用 SolidWorks 生成装配、工程图、DWG 和带光路标注的双视图。'),
    ]


def annotation_steps(page):
    return [
        (page.screen_picker, '先让平板显示电脑画面', '先用 spacedesk 投屏。这里会自动识别目标屏幕，多屏时请确认选中了平板显示的那一块。'),
        (page.receiver_button, '检查电脑接收服务', '接收服务通常会自动启动。若按钮显示「停止接收」，说明服务已启动，无需再点。'),
        (page.steps[1], '用数据线连接平板', '连接 USB，开启平板的 USB 调试并在平板上允许这台电脑。上方各项会显示连接到哪一步。'),
        (page.install_button, '安装或更新标注助手', '按按钮提示操作。安装后在平板上打开助手，按提示授予悬浮窗权限，让画布覆盖投屏画面。'),
        (page.repair_button, '确认 USB 配对', '工具箱会自动下发配对码。连接状态一直停在配对时，确认设备后再点「重新配对」。'),
        (page.control_mode, '让平板接管输入', '选择自动控制，在平板上开始接管。「仅观察」可检查信号，但不会移动电脑鼠标。'),
        (page.surface, '在测试区试一下笔', '结束引导后，先在这里试点按和拖动。若位置有偏差，先核对目标屏幕，再使用「校准画面」。'),
        (page.report, '有问题时看连接诊断', '对照连接状态和输入统计，确认电脑有没有收到平板操作。下方日志可查看 USB 和配对详情。'),
    ]


# Keep the QStackedWidget page order. The user can reorder the toolbar independently.
# Each entry holds a tool key, an existing or new per-user preference, and its builder.
TOURS = (
    ('resize', 'tourConverter', converter_steps),
    ('defect', 'tourDefect', defect_steps),
    ('script', 'tourScript', script_steps),
    ('camera', 'tourCamera', camera_steps),
    ('shipping', 'tourShipping', shipping_steps),
    ('pen', 'tourAnnotation', annotation_steps),
    ('station', 'tourStation', station_steps),
)
