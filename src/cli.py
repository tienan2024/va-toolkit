"""AI-friendly, headless command API. stdout is one JSON result; stderr is optional progress."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import math
from pathlib import Path
import signal
import sys
import threading

# Windows embedded Python may omit the script directory from sys.path.
if __name__ == '__main__' and not getattr(sys, 'frozen', False):
    source_dir = str(Path(__file__).resolve().parent)
    if source_dir not in sys.path:
        sys.path.insert(0, source_dir)

from engine import (VERSION, PRODUCT_NAME, Settings, SynthesisError, extract_asset, asset_dict,
    asset_from_dict, load_image, load_recipe, generate_batch, open_image_header, MAX_RECIPE_BYTES, MAX_TOTAL_SAMPLES)
from legacy_bridge import ConversionSettings, convert_batch, engine_path, ENGINE_SHA256
from pool import (PoolEntry, POOL_SCHEMA, MATCH_POLICY, load_pool_recipe, generate_pool_batch)

CLI_SCHEMA = 'vt-toolbox-cli/1'
ASSET_SCHEMA = 'vt-defect-asset/1'


class CLIUsageError(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise CLIUsageError(message)


def parser():
    p = Parser(prog='VAToolkitCLI',description=f'{PRODUCT_NAME} 视觉与自动化工具箱：无界面批处理，默认输出 UTF-8 JSON。')
    p.add_argument('--version',action='version',version=VERSION)
    p.add_argument('--json-out',help='额外保存最终 JSON；文件必须不存在。全局参数放在子命令前。')
    p.add_argument('--progress',action='store_true',help='将 JSON 行进度写入 stderr；stdout 仍只有最终结果。')
    sub = p.add_subparsers(dest='command',required=True,parser_class=Parser)
    sub.add_parser('info',help='工具能力与版本')
    sub.add_parser('schema',help='机器可读的命令契约、参数单位和退出码')
    sub.add_parser('install-skill',help='为当前用户安装或更新 va-toolkit 技能')
    assistant=sub.add_parser('script-assist',help='预览规则修改并离线编译验证，不写 SOL')
    assistant.add_argument('--config',required=True,help='当前产品配置 JSON')
    source=assistant.add_mutually_exclusive_group(required=True)
    source.add_argument('--plan',help='结构化规则操作 JSON，无需连接模型')
    source.add_argument('--prompt-stdin',action='store_true',help='显式调用本机 Codex，需求从 UTF-8 stdin 读取')
    output=assistant.add_mutually_exclusive_group()
    output.add_argument('--output',help='另存新的产品规则 JSON')
    output.add_argument('--review',help='生成可由工具箱助手导入的修改单')
    template=sub.add_parser('script-template',help='返回默认产品脚本配置JSON')
    template.add_argument('--output',help='另存可直接用于--config的产品JSON；文件必须不存在')
    script_gen=sub.add_parser('script-code',help='生成可复制的VM脚本或保存单个.cs文件')
    script_gen.add_argument('--config',help='产品JSON；缺省使用示例配置')
    script_gen.add_argument('--output',help='单个.cs文件路径，文件必须不存在')
    script_gen.add_argument('--preserve-from',help='保留此UserScript.cs中的两个USER CODE区')
    script_test=sub.add_parser('script-test',help='编译并执行生成的C#源码离线测试')
    script_test.add_argument('--config',help='产品JSON；缺省使用示例配置')
    mode=script_test.add_mutually_exclusive_group(required=True)
    mode.add_argument('--cases',help='JSON测试输入对象数组')
    mode.add_argument('--regression',action='store_true',help='运行产品预设回归')
    script_test.add_argument('--preserve-from',help='使用已有脚本的两个USER CODE区')
    script_apply=sub.add_parser('script-apply',help='用本机VM SDK编译脚本并另存已校验的SOL副本')
    script_apply.add_argument('--config',help='产品JSON；缺省使用示例配置')
    script_apply.add_argument('--preserve-from',help='保留已有脚本的两个USER CODE区')
    script_apply.add_argument('--sol',required=True,help='输入方案路径，原文件保持只读')
    script_apply.add_argument('--module-id',required=True,help='目标脚本模块ID，不能用名称猜测')
    script_apply.add_argument('--output',required=True,help='新的SOL路径，不能覆盖')
    script_apply.add_argument('--vm-apps',help='VisionMaster安装目录或Applications路径')
    script_apply.add_argument('--password-stdin',action='store_true',help='从stdin单行读取方案密码；不提供密码命令行参数')
    camera_template=sub.add_parser('camera-template',help='返回示例相机配置；使用现场数据替换示例值')
    camera_template.add_argument('--output',help='另存新的相机配置JSON')
    camera_plan=sub.add_parser('camera-plan',help='离线计算工位/编码器并生成节点计划')
    camera_plan.add_argument('--config',help='vt-camera-config/2 JSON（兼容导入/1）；缺省为示例')
    camera_plan.add_argument('--output',help='另存新的节点计划JSON')
    camera_info=sub.add_parser('camera-info',help='通过本机MVS枚举GigE/USB3及对应虚拟相机')
    camera_info.add_argument('--sdk-dir',help='MVS安装目录或MvImport目录')
    camera_inspect=sub.add_parser('camera-inspect',help='读回指定相机的尺寸、步长与像素格式')
    camera_inspect.add_argument('--device',required=True,help='camera-info返回的uid，按传输类型和序列号定位')
    camera_inspect.add_argument('--sdk-dir')
    camera_compare=sub.add_parser('camera-compare',help='按选择器上下文读取相机并比较计划')
    camera_compare.add_argument('--device',required=True);camera_compare.add_argument('--sdk-dir')
    camera_compare.add_argument('--config',required=True);camera_compare.add_argument('--output',help='另存可供camera-write使用的新对比JSON')
    camera_write=sub.add_parser('camera-write',help='复核对比后写入相机，保存/重载UserSet1并设为默认')
    camera_write.add_argument('--comparison',required=True,help='camera-compare保存的原始对比JSON')
    camera_write.add_argument('--sdk-dir')
    camera_write.add_argument('--no-user-set-backup',action='store_true',
                              help='不先备份UserSet1；默认先备份，备份失败时不写入')
    inspect = sub.add_parser('inspect',help='查看图像格式、尺寸与灰度/RGB兼容性')
    inspect.add_argument('image')
    conv = sub.add_parser('convert',help='复用 VT Studio 5.0 原核心，裁切/补边，保持左上角原点')
    conv.add_argument('--input',required=True,help='输入 BMP/PNG 文件夹')
    conv.add_argument('--output',required=True,help='独立输出根目录')
    conv.add_argument('--width',type=int,required=True)
    conv.add_argument('--height',type=int,required=True)
    conv.add_argument('--fill',choices=['black','white'],default='black')
    conv.add_argument('--recursive',action=argparse.BooleanOptionalAction,default=True)
    conv.add_argument('--copy-xml',action=argparse.BooleanOptionalAction,default=True)
    conv.add_argument('--allow-annotation-clip',action='store_true')
    asset = sub.add_parser('extract-asset',help='通过明确给定的矩形/多边形，从 NG 图提取素材')
    asset.add_argument('--ng',required=True)
    shape = asset.add_mutually_exclusive_group(required=True)
    shape.add_argument('--rect',help='原图像素 left,top,right,bottom，右下边界不包含')
    shape.add_argument('--polygon',help='原图像素 x,y;x,y;x,y;... 至少3个顶点')
    asset.add_argument('--output',required=True,help='新素材 JSON 文件（含无损素材和掩膜）')
    asset_roi=asset.add_mutually_exclusive_group()
    asset_roi.add_argument('--roi-normalized',help='此NG的生成范围 left,top,right,bottom，0～1；不改变素材选区')
    asset_roi.add_argument('--roi-regions',help='多个允许框，按分号分隔各组left,top,right,bottom；均为0～1比例')
    syn = sub.add_parser('synthesize',help='按素材或 GUI 保存的配方，批量生成缺陷 BMP')
    kind = syn.add_mutually_exclusive_group(required=True)
    kind.add_argument('--recipe',help='GUI/批次保存的 recipe.json')
    kind.add_argument('--asset',help='extract-asset 生成的素材 JSON')
    kind.add_argument('--assets',nargs='+',help='多份素材JSON，按颜色/范围/尺寸随机匹配；各自可携带生成范围')
    source = syn.add_mutually_exclusive_group()
    source.add_argument('--ok',nargs='+',help='明确作为 OK 底图的文件列表')
    source.add_argument('--input-folder',help='OK 底图文件夹，仅当前层，不递归')
    syn.add_argument('--output',required=True)
    quantity=syn.add_mutually_exclusive_group()
    quantity.add_argument('--count',type=int,help='每张 OK 生成数量，1～1000；覆盖配方总数模式')
    quantity.add_argument('--total',type=int,help='本批精确总数，1～100000；按OK顺序均匀分配')
    syn.add_argument('--seed',type=int)
    syn.add_argument('--mode',choices=['darken','texture','transmission','glue_lora'])
    syn.add_argument('--class-name')
    syn.add_argument('--output-suffix', help='图片与标注共用的文件名后缀，默认 _制作缺陷')
    syn_roi=syn.add_mutually_exclusive_group()
    syn_roi.add_argument('--roi-normalized',help='允许区域 left,top,right,bottom；范围 0～1')
    syn_roi.add_argument('--roi-regions',help='多个允许框，分号分隔；替换各素材原有范围')
    syn.add_argument('--xml',choices=['vt-flaw','none'],help='VT原生缺陷多边形XML或关闭；默认沿用配方/开启')
    for name in ['scale-min','scale-max','strength-min','strength-max','rotation','feather','reference-gray']:
        syn.add_argument('--'+name,type=float)
    validate = sub.add_parser('validate-recipe',help='检查配方，返回参数、素材信息与底图路径状态')
    validate.add_argument('recipe')
    return p


def numbers(text, count=None):
    try:
        values = tuple(float(x.strip()) for x in text.split(','))
    except ValueError as exc:
        raise SynthesisError('坐标须为逗号分隔的数值。') from exc
    if count is not None and len(values) != count:
        raise SynthesisError(f'需要 {count} 个坐标数值。')
    if not all(math.isfinite(x) for x in values):
        raise SynthesisError('坐标必须为有限数值。')
    return values


def save_new_json(path, data):
    path = Path(path).expanduser().resolve()
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8') as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
    return str(path)


def roi_regions(text):
    regions=tuple(numbers(part,4) for part in text.split(';'))
    Settings(rois=regions).validate()
    return regions


def read_asset_document(path):
    p = Path(path)
    if p.stat().st_size > MAX_RECIPE_BYTES:
        raise SynthesisError('素材文件过大。')
    value = json.loads(p.read_text(encoding='utf-8-sig'))
    if value.get('schema') != ASSET_SCHEMA:
        raise SynthesisError('不支持的素材文件版本。')
    return value


def read_asset(path):
    return asset_from_dict(read_asset_document(path)['asset'])


def read_asset_entry(path, entry_id):
    data=read_asset_document(path)
    asset=asset_from_dict(data['asset'])
    roi=tuple(data.get('roi_normalized',(0.,0.,1.,1.)))
    regions=tuple(tuple(r) for r in data.get('roi_regions_normalized',()))
    Settings(roi=roi,rois=regions).validate()
    name=Path(asset.provenance.get('source_ng','')).name or Path(path).name
    return PoolEntry(entry_id,name,asset,roi,regions)


def command_schema():
    return {
        'schema': CLI_SCHEMA, 'tool_version': VERSION, 'input_encoding': 'UTF-8',
        'result': 'one JSON object on stdout; no interactive prompts',
        'global_options': {'--json-out':'new file, before subcommand; refuses overwrite',
                           '--progress':'JSONL stderr only, before subcommand'},
        'exit_codes': {'0':'success','1':'validation or processing error','2':'argument error',
                       '3':'partial conversion (skipped/failed files)','130':'cancelled'},
        'commands': {
            'info': {}, 'schema': {}, 'inspect': {'image':'path'},
            'install-skill': {'scope':'current user, va-toolkit only'},
            'script-assist': {'--config':'required product JSON','--plan':'offline steps JSON, exclusive with --prompt-stdin',
                              '--prompt-stdin':'explicit local Codex call, UTF-8 input',
                              '--review':'new va-script-review/1 file, exclusive with --output',
                              '--output':'new product JSON after compiled tests'},
            'script-template': {'--output':'optional new raw product JSON file, usable with --config'},
            'script-code': {'--config':'vt-script-product/1 or /2 JSON (optional)','--output':'optional new .cs file','--preserve-from':'existing UserScript.cs regions (optional)'},
            'script-apply': {'--sol':'source SOL','--module-id':'explicit script ID','--output':'new SOL path; no overwrite',
                             '--vm-apps':'installed VM Applications (optional)','--password-stdin':'read credential from stdin; never argv'},
            'camera-template':{'--output':'optional new raw vt-camera-config/2 JSON'},
            'camera-plan':{'--config':'optional camera config; default sample','--output':'optional new plan JSON'},
            'camera-info':{'--sdk-dir':'optional installed MVS path'},
            'camera-inspect':{'--device':'transport:serial UID','--sdk-dir':'optional MVS path'},
            'camera-compare':{'--device':'UID','--config':'camera config','--output':'new comparison JSON','--sdk-dir':'optional MVS path'},
            'camera-write':{'--comparison':'raw vt-camera-comparison/1 JSON; rechecked before writing','--sdk-dir':'optional MVS path',
                            '--no-user-set-backup':'skip the default UserSet1 backup (made before writing; a failed backup writes nothing)'},
            'script-test': {'--config':'vt-script-product/1 or /2 JSON (optional)','--cases':'JSON input array, exclusive with --regression','--regression':'built-in product regression','--preserve-from':'existing UserScript.cs regions (optional)','runtime':'Windows .NET Framework C# compiler; executes actual C# with offline API double'},
            'convert': {'--input':'BMP/PNG folder','--output':'independent output root',
                        '--width':'integer 1..200000 px','--height':'integer 1..200000 px',
                        '--fill':['black','white'],'--recursive':'default true; --no-recursive disables',
                        '--copy-xml':'default true; keep XML and sync the VisionTrain index when applicable; --no-copy-xml disables',
                        '--allow-annotation-clip':'default false; original core annotation policy'},
            'extract-asset': {'--ng':'8-bit grayscale L or 8-bit/channel RGB path','--output':'new JSON file',
                              '--rect':'left,top,right,bottom pixels; half-open',
                              '--polygon':'x,y;x,y;...; mutually exclusive with rect',
                              '--roi-normalized':'optional per-NG generation bounds 0..1; default full image'},
            'synthesize': {'--recipe':'GUI single/pool recipe OR --asset OR --assets',
                           '--output-suffix':'shared suffix for generated images and annotations',
                           '--assets':'one or more asset JSONs; seeded same-product pool matching',
                           '--ok':'one or more explicitly OK files; overrides recipe paths',
                           '--input-folder':'top-level OK images; mutually exclusive with --ok',
                           '--output':'output root; creates unique batch',
                           '--count':'per OK image 1..1000', '--mode':['darken','texture','transmission','glue_lora'],
                           '--total':'exact batch total 1..100000; mutually exclusive with --count; balanced in OK input order',
                           '--class-name':'1..80 characters', '--seed':'0..2147483647',
                           '--scale-min':'0.02..5', '--scale-max':'0.02..5; >= minimum',
                           '--strength-min':'>0..1', '--strength-max':'>0..1; >= minimum',
                           '--rotation':'0..180 degrees; sampled +/-', '--feather':'0..100 output pixels',
                           '--reference-gray':'0 automatic (RGB per channel) or 1..255 shared by all channels',
                           '--roi-normalized':'left,top,right,bottom 0..1; default full image'},
            'validate-recipe': {'recipe':'path'},
        },
        'coordinate_convention':'zero-based, top-left origin, x right/y down, right/bottom excluded',
        'multi_region_options':{'--roi-regions':'up to64 boxes l,t,r,b;l,t,r,b in0..1; exclusive with --roi-normalized',
                                'placement':'whole transformed patch must fit one box; never use the union bounding box'},
        'xml_option':{'--xml':['vt-flaw','none'],'default':'enabled unless recipe disables',
                      'profile':'VisionTrain 2.2.x FlawTrainData polygon; XML contours follow final PNG mask, preserving islands and holes'},
        'default_synthesis_settings': asdict(Settings()),
        'compatibility':'vt-defect-lab/1 single recipes; vt-defect-pool/1 pool recipes; vt-defect-asset/1 assets',
        'pool_policy': {'matching':MATCH_POLICY,'per_ng_roi':True,'max_entries':200,
                        'no_match':'fail before creating a batch if any OK has no usable donor',
                        'product_material_identity':'operator supplies same-product pool; no semantic material recognition'},
        'color_policy': {'input_modes':['L','RGB'], 'indexed_images':'expand to L or RGB; transparency rejected',
                         'output':'BMP preserving base mode: L 8-bit or RGB 24-bit',
                         'matching':'OK images and NG asset must have the same mode',
                         'mask':'L, 255 if any output channel changed; otherwise 0',
                         'rgb_recipe_min_tool_version':'6.1.0'},
        'side_effects':'image/SOL operations create local files; camera-write configures the selected camera and UserSet1; no cloud/training',
    }


def execute(args, cancel):
    def progress(event):
        if args.progress and sys.stderr is not None:
            print(json.dumps(event,ensure_ascii=False),file=sys.stderr,flush=True)
    if args.command.startswith('camera-'):
        from camera_model import CameraSettings,config_dict,settings_from_dict,calculate,workflow_settings
        def read_camera_json(path):
            p=Path(path)
            if p.stat().st_size>1_000_000:raise SynthesisError('相机配置/对比文件超过1MB。')
            return json.loads(p.read_text(encoding='utf-8-sig'))
        if args.command=='camera-template':
            data=config_dict(workflow_settings())
            if args.output:save_new_json(args.output,data)
            return data,0
        if args.command=='camera-plan':
            data=calculate(settings_from_dict(read_camera_json(args.config)) if args.config else workflow_settings())
            if args.output:save_new_json(args.output,data)
            return data,0 if not data['blocking'] else 1
        from camera_sdk import enumerate_cameras
        from camera_transaction import inspect_camera,preview_camera,write_camera
        if args.command=='camera-info':return enumerate_cameras(args.sdk_dir),0
        if args.command=='camera-inspect':return inspect_camera(args.device,args.sdk_dir),0
        if args.command=='camera-compare':
            data=preview_camera(args.device,settings_from_dict(read_camera_json(args.config)),args.sdk_dir)
            if args.output:save_new_json(args.output,data)
            return data,0 if data['ready'] else 1
        data=read_camera_json(args.comparison)
        if not isinstance(data,dict) or data.get('schema')!='vt-camera-comparison/1':raise SynthesisError('需要camera-compare生成的原始对比文件。')
        return write_camera(data,args.sdk_dir,lambda text:progress({'type':'progress','message':text}),
                            backup=not args.no_user_set_backup),0
    if args.command=='install-skill':
        from assistant_skill import install_skill
        return {'path':str(install_skill())},0
    if args.command.startswith('script-'):
        from script_generator import default_config,save_script,generate_sources,variable_rows,run_cases,run_regression
        def read_small(path):
            p=Path(path)
            if p.stat().st_size>1_000_000:raise SynthesisError('脚本配置或用例文件超过1MB。')
            return p.read_text(encoding='utf-8-sig')
        if args.command=='script-template':
            config=default_config()
            if args.output:save_new_json(args.output,config)
            return config,0
        config=json.loads(read_small(args.config)) if args.config else default_config()
        if args.command=='script-assist':
            from script_assistant import prepare
            def report(phase,message):
                progress({'type':'script-assist','phase':phase,'message':message})
            request=None
            if args.prompt_stdin:
                if sys.stdin is None:
                    raise SynthesisError('请从标准输入提供修改要求。')
                if hasattr(sys.stdin,'reconfigure'):
                    sys.stdin.reconfigure(encoding='utf-8-sig')
                request=sys.stdin.read(2003)
                if len(request)>2002:
                    raise SynthesisError('请用不超过 2000 字说明希望修改的规则。')
                request=request.rstrip('\r\n')
            steps=json.loads(read_small(args.plan)) if args.plan else None
            try:
                result=prepare(config,request=request,plan=steps,cancel=cancel,progress=report)
            except ValueError:
                if cancel.is_set():
                    return {'cancelled':True},130
                raise
            if cancel.is_set():
                return {'cancelled':True},130
            if args.output or args.review:
                result['path']=save_new_json(args.output or args.review,result['config' if args.output else 'review'])
            return result,0
        previous=read_small(args.preserve_from) if args.preserve_from else None
        if args.command=='script-code':
            result={'filename':'UserScript.cs','code':generate_sources(config,previous)['UserScript.cs'],'variables':variable_rows(config)}
            if args.output:result.update(save_script(config,args.output,previous))
            return result,0
        if args.command=='script-apply':
            from sol_apply import apply_script
            password=sys.stdin.readline().rstrip('\r\n') if args.password_stdin else None
            try:return apply_script(args.sol,args.module_id,config,args.output,password,args.vm_apps,previous,
                lambda text:progress({'type':'progress','message':text})),0
            finally:password=None
        if args.regression:
            result=run_regression(config,previous)
            return result,0 if result['passed']==result['total'] else 1
        return run_cases(config,json.loads(read_small(args.cases)),previous),0
    if args.command == 'schema':
        return command_schema(),0
    if args.command == 'info':
        path = engine_path()
        return {'tool':PRODUCT_NAME,'version':VERSION,'cli_schema':CLI_SCHEMA,
                'headless':True,'gpu_required':False,'network_required':False,
                'cloud_service_required':False,'camera_local_network_required_for_gige':True,
                'defect_input_modes':['L','RGB'],
                'multi_ng_pool':True,'matching_policy':MATCH_POLICY,
                'script_generator':True,'script_test_runtime':'compiled C# offline double',
                'script_assistant':{'review_schema':'va-script-review/1','offline_plan':True,
                                    'natural_language':'optional local Codex, model service required'},
                'camera_parameters':True,'camera_device_transports':['GigE','USB3'],'camera_sdk':'installed MVS; no vendor DLL redistribution',
                'legacy_engine_sha256':ENGINE_SHA256,'legacy_engine':str(path),
                'commands':list(command_schema()['commands'])},0
    if args.command == 'inspect':
        path = Path(args.image).expanduser().resolve()
        data = {'path': str(path)}
        try:
            with open_image_header(path) as im:
                data.update(width=im.width, height=im.height, mode=im.mode, format=im.format)
        except SynthesisError as exc:
            return {**data, 'defect_input_compatible': False, 'reason': str(exc)}, 0
        try:
            effective = load_image(path)
            data['defect_input_compatible'] = True
            data['effective_mode'] = effective.mode
        except Exception as exc:
            data.update(defect_input_compatible=False,reason=str(exc))
        return data,0
    if args.command == 'convert':
        settings = ConversionSettings(args.input,args.output,args.width,args.height,
            args.fill=='white',args.recursive,args.copy_xml,args.allow_annotation_clip)
        result = convert_batch(settings,progress,cancel.is_set)
        code = 130 if result['status']=='cancelled' else 3 if result['status']=='partial' else 0
        return result,code
    if args.command == 'extract-asset':
        image = load_image(args.ng)
        if args.rect:
            l,t,r,b = numbers(args.rect,4)
            if not l<r or not t<b:
                raise SynthesisError('矩形需要 left < right 且 top < bottom。')
            points = [(l,t),(r,t),(r,b),(l,b)]
        else:
            points = [numbers(part,2) for part in args.polygon.split(';') if part.strip()]
        if not all(0<=x<=image.width and 0<=y<=image.height for x,y in points):
            raise SynthesisError('圈选坐标超出 NG 图像范围。')
        asset = extract_asset(image,points,str(Path(args.ng).resolve()))
        roi=numbers(args.roi_normalized,4) if args.roi_normalized else (0.,0.,1.,1.)
        regions=roi_regions(args.roi_regions) if args.roi_regions else ()
        if regions:
            roi=regions[0]
        Settings(roi=roi,rois=regions).validate()
        saved = save_new_json(args.output,{'schema':ASSET_SCHEMA,'asset':asset_dict(asset),'roi_normalized':list(roi),
                                          'roi_regions_normalized':[list(r) for r in regions]})
        return {'asset_file':saved,'size':list(asset.pixels.size),'image_mode':asset.pixels.mode,
                'reference_gray':asset.reference_gray,'reference_rgb':asset.reference_rgb,
                'provenance':asset.provenance,'roi_normalized':list(roi),'roi_regions_normalized':[list(r) for r in regions]},0
    if args.command == 'validate-recipe':
        entries,settings,paths,pending = load_pool_recipe(args.recipe)
        asset=entries[0].asset
        return {'valid':True,'settings':asdict(settings),'asset_size':list(asset.pixels.size),
                'asset_mode':asset.pixels.mode,'reference_rgb':asset.reference_rgb,
                'source_ng':asset.provenance.get('source_ng'),
                'pool_entries':len(entries),'matching_policy':MATCH_POLICY,'pending_ng_paths':[p['path'] for p in pending],
                'entries':[{'id':e.entry_id,'name':e.name,'mode':e.asset.pixels.mode,'roi_normalized':list(e.roi),'roi_regions_normalized':[list(r) for r in e.rois],
                            'source_ng':e.asset.provenance.get('source_ng')} for e in entries],
                'ok_paths':[{'path':p,'exists':Path(p).is_file()} for p in paths]},0
    if args.command == 'synthesize':
        entries=None
        if args.recipe:
            entries,settings,paths,_ = load_pool_recipe(args.recipe)
        elif args.assets:
            entries=[read_asset_entry(p,f'asset-{i:03d}') for i,p in enumerate(args.assets,1)]
            settings,paths=Settings(),[]
        else:
            entry=read_asset_entry(args.asset,'single-asset')
            asset,settings,paths = entry.asset,Settings(roi=entry.roi,rois=entry.rois),[]
        if args.ok:
            paths = args.ok
        elif args.input_folder:
            folder = Path(args.input_folder).resolve()
            if not folder.is_dir():
                raise SynthesisError('OK 图片文件夹不存在。')
            paths = [str(p) for p in sorted(folder.iterdir()) if p.is_file() and p.suffix.lower() in ('.bmp','.png','.tif','.tiff')]
        if not paths:
            raise SynthesisError('请提供 --ok、--input-folder，或在配方中保存有效底图路径。')
        for field in ['mode','class_name','output_suffix','seed','scale_min','scale_max','strength_min','strength_max',
                      'rotation','feather','reference_gray']:
            value = getattr(args,field)
            if value is not None:
                setattr(settings,field,value)
        if args.count is not None:
            settings.samples_per_ok = args.count
            settings.total_samples = 0
        if args.total is not None:
            if not 1<=args.total<=MAX_TOTAL_SAMPLES:
                raise SynthesisError('本批生成总数须为1～100000的整数。')
            settings.total_samples=args.total
        if args.roi_normalized:
            settings.roi = numbers(args.roi_normalized,4)
            settings.rois=()
            if entries is not None:
                for entry in entries:
                    entry.roi=tuple(settings.roi)
                    entry.rois=()
        if args.roi_regions:
            settings.rois=roi_regions(args.roi_regions)
            settings.roi=settings.rois[0]
            if entries is not None:
                for entry in entries:
                    entry.roi=settings.roi;entry.rois=settings.rois
        if args.xml is not None:
            settings.export_vt_xml=args.xml=='vt-flaw'
        settings.validate()
        generator=generate_pool_batch if entries is not None else generate_batch
        result = generator(paths,entries if entries is not None else asset,settings,args.output,
            lambda done,total,name:progress({'type':'progress','completed':done,'total':total,'sample':name}),
            cancel.is_set)
        return result,130 if result['status']=='cancelled' else 0
    raise CLIUsageError('Unsupported command')


def main(argv=None):
    from diagnostic_log import setup_logging,event
    setup_logging(source='cli')
    for stream in (sys.stdout,sys.stderr):
        if stream is not None and hasattr(stream,'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    args,code,envelope = None,0,None
    cancelled = threading.Event()
    old_handler = signal.getsignal(signal.SIGINT)
    try:
        args = parser().parse_args(argv)
        event('cli','command_started',command=args.command)
        if sys.stdout is None and not args.json_out:
            return 2  # GUI entry requires --json-out; use VAToolkitCLI.exe for stdout.
        if args.json_out and Path(args.json_out).exists():
            raise SynthesisError('JSON 报告文件已存在，请指定新文件名。')
        signal.signal(signal.SIGINT,lambda *_:cancelled.set())
        data,code = execute(args,cancelled)
        envelope = {'schema':CLI_SCHEMA,'ok':code==0,'command':args.command,'exit_code':code,'data':data}
    except SystemExit as exc:
        return int(exc.code or 0)
    except Exception as exc:
        # A rejected proposal can include user labels or an echoed request.
        diagnostic = type(exc).__name__ if getattr(args,'command',None)=='script-assist' else str(exc)
        event('cli','command_failed',command=getattr(args,'command',None),error=diagnostic,
              error_event=True,capture=bool(getattr(exc,'report',None)))
        code = 2 if isinstance(exc,CLIUsageError) else 1
        envelope = {'schema':CLI_SCHEMA,'ok':False,'command':getattr(args,'command',None),
                    'exit_code':code,'error':str(exc),'error_type':type(exc).__name__}
        if getattr(exc,'run_dir',None):
            envelope['run_dir'] = exc.run_dir
        for field in ('completed', 'total'):
            if hasattr(exc, field):
                envelope[field] = getattr(exc, field)
        if getattr(exc,'report',None):envelope['data']=exc.report
    finally:
        signal.signal(signal.SIGINT,old_handler)
    if args and args.json_out:
        try:
            save_new_json(args.json_out,envelope)
        except Exception as exc:
            if code==0:
                code=1
                envelope={'schema':CLI_SCHEMA,'ok':False,'command':args.command,'exit_code':code,
                          'error':f'结果已处理，但 JSON 报告保存失败：{exc}','data':envelope.get('data')}
    if sys.stdout is not None:
        print(json.dumps(envelope,ensure_ascii=False),flush=True)
    event('cli','command_finished',command=getattr(args,'command',None),exit_code=code)
    return code


if __name__=='__main__':
    sys.exit(main())
