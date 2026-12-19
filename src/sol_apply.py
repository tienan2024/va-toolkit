"""Apply generated C# through the installed VM SDK; publish a verified new SOL."""
import csv
from contextlib import contextmanager
import hashlib
import io
import json
import os
import re
from pathlib import Path
from resource_paths import RESOURCE_ROOT
import shutil
import subprocess
import struct
import tempfile
import xml.etree.ElementTree as ET
import zipfile

from script_generator import validate_config,generate_sources,variable_rows,port_name,compiler_path,FIXED_INPUTS,ai_sources
from sol_reader import read_sol_parts,sol_metadata,frame_records,SolError
from sol_ai import proposed_bindings, relations


class SolApplyError(ValueError):pass


def sdk_apps(directory):
    path=Path(directory).expanduser().resolve()
    if (path/'Applications').is_dir():path=path/'Applications'
    required=('myLibs/VM.Core.dll','myLibs/Apps.Interface.dll','PublicFile/x64/VM.PlatformSDKCS.dll',
              'Module(sp)/x64/Logic/ShellModule/ShellModuleControl.dll','3rdLib/NPOI/ICSharpCode.SharpZipLib.dll')
    if not all((path/r).is_file() for r in required):raise SolApplyError('请选择完整 VisionMaster 安装目录或 Applications 文件夹（需要 x64 SDK）。')
    return path


def vm_preference_path():
    return Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'VTStudioToolbox'/'vm-install.json'


def remember_vm(directory):
    apps=sdk_apps(directory);path=vm_preference_path();path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile('w',encoding='utf-8',dir=path.parent,delete=False,suffix='.tmp') as f:
        temporary=Path(f.name);json.dump({'applications':str(apps)},f)
    try:os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


def discover_vm():
    candidates=[os.environ.get('VT_VM_APPLICATIONS','')]
    try:
        path=vm_preference_path()
        if path.stat().st_size<4096:candidates.append(json.loads(path.read_text(encoding='utf-8'))['applications'])
    except (OSError,ValueError,KeyError,TypeError):pass
    if os.name=='nt':
        import winreg
        for base in (r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,base) as key:
                    for index in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            with winreg.OpenKey(key,winreg.EnumKey(key,index)) as sub:
                                name=winreg.QueryValueEx(sub,'DisplayName')[0]
                                if 'VisionMaster' in name:candidates.append(winreg.QueryValueEx(sub,'InstallLocation')[0])
                        except OSError:pass
            except OSError:pass
    for candidate in candidates:
        if not candidate:continue
        try:return str(sdk_apps(candidate))
        except SolApplyError:pass
    # Bounded breadth-first search: cover C/D install roots without walking image datasets.
    roots=[Path(d)/p for d in ('C:/','D:/') for p in ('Program Files','Program Files (x86)','HIKROBOT','VM','VisionMaster')]
    roots.extend(Path(d) for d in ('C:/','D:/'))
    visited=set();queue=[(p,0) for p in roots];examined=0
    while queue and examined<3000:
        path,depth=queue.pop(0)
        if str(path).lower() in visited:continue
        visited.add(str(path).lower());examined+=1
        try:
            if path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction()):continue
            if path.name.lower()=='applications':
                try:return str(sdk_apps(path))
                except SolApplyError:continue
            if depth>=4:continue
            for child in sorted(path.iterdir(),key=lambda p:p.name.lower()):
                if child.is_dir() and child.name.lower() not in ('windows','users','programdata','$recycle.bin','system volume information','node_modules','.git'):
                    queue.append((child,depth+1))
        except OSError:continue
    return ''


def check_vm_closed():
    if os.name!='nt':raise SolApplyError('自动应用需要 Windows 和本机 VisionMaster x64 SDK。')
    result=subprocess.run(['tasklist','/FO','CSV','/NH'],capture_output=True,timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:raise SolApplyError('无法确认VisionMaster进程状态，未启动SDK应用。')
    names={row[0].lower() for row in csv.reader(io.StringIO(result.stdout.decode('mbcs',errors='replace'))) if row}
    if names & {'visionmaster.exe','visionmasterui.exe','vmmaster.exe'}:
        raise SolApplyError('请先保存并关闭 VisionMaster，再自动应用；SDK需要独占脚本编译环境。')


def config_for_module(config,module,*,auto_link=False):
    c=validate_config(config)
    names={r['name'] for r in module['inputs']}
    if auto_link and c['use_ai']:
        names.update(link['port'] for link in proposed_bindings(module,ai_sources(c)))
    if 'ai_sources' in c:
        # New VM ports have no upstream binding. Disable only incomplete pairs.
        for source in c['ai_sources']:
            if not {source['result'],source['labels']} <= names:
                source['enabled']=False
    elif not {port_name(c,'aiResult'),port_name(c,'Label_name')} <= names:
        c['use_ai']=False
    return c


def plan_application(config,module,*,auto_link=False):
    if not module or not str(module.get('id','')).isdigit():raise SolApplyError('请先选择 SOL 中的脚本模块。')
    c=config_for_module(config,module,auto_link=auto_link);rows=variable_rows(c)
    additions=[];preserved=[]
    fixed_inputs={port_name(c,n) for n,_ in FIXED_INPUTS}
    sources=ai_sources(c)
    label_ports={s['labels'] for s in sources}
    fixed_inputs.update(label_ports | {s['result'] for s in sources})
    for row in module['inputs']:
        if re.fullmatch(r'(?:aiResult|Label_name)_?\d*',row['name'],re.I) and row['name'] not in fixed_inputs:
            if not any(signal['name']==row['name'] for signal in c['signals']):
                raise SolApplyError('发现未配置的 AI 输入 '+row['name']+'，请先使用此模块变量并核对各路。')
    for key,direction in (('inputs','输入'),('outputs','输出')):
        existing={r['name']:r for r in module[key] if not r.get('placeholder')};expected={r['name']:r for r in rows if r['direction']==direction}
        if key=='outputs' and set(existing)-set(expected):
            raise SolApplyError('输出名称与目标模块不一致，会影响下游绑定。请按 SOL 原输出名修改变量清单后再应用。')
        for name,row in expected.items():
            if name in existing:
                if row['type']!=existing[name]['type'] or (existing[name].get('array') and name not in label_ports):
                    raise SolApplyError('目标变量类型不一致：'+name)
                preserved.append({'direction':direction,'name':name,'type':row['type']})
            else:
                if key=='inputs' and name not in fixed_inputs:
                    raise SolApplyError('缺少必需输入 '+name+'，无法猜测其上游绑定。请先使用此模块变量或在VM建立正确绑定。')
                additions.append({'direction':direction,'name':name,'type':row['type']})
    return {'module_id':module['id'],'flow':module['flow'],'module':module['name'],
            'bindings':proposed_bindings(module,sources) if auto_link and c['use_ai'] else [],
            'preserved':preserved,'added':additions,'inputs':[r for r in rows if r['direction']=='输入'],
            'outputs':[r for r in rows if r['direction']=='输出'],
            'ai_sources':sources,'ai_enabled':c['use_ai'] and any(s['enabled'] for s in sources)}


def _hash(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()


def _tree(node):
    return (node.tag,tuple(sorted(node.attrib.items())),(node.text or '').strip(),tuple(_tree(c) for c in node))


def _subscription(ident,link):
    relation=f"{ident} . %{link['port']}% . {link['src']} . {link['output']} . 0 . 0 . All . 1"
    return ET.Element('Subscribe',Relation=relation)


def _with_bindings(server,ident,bindings):
    """Copy original metadata, adding only reviewed module input subscriptions."""
    from copy import deepcopy
    expected=deepcopy(server)
    section=expected.find('./ModulesInfo/ModuleSubscribe')
    if section is None:raise SolApplyError('没有可验证的模块订阅表。')
    for link in bindings:
        section.append(_subscription(ident,link))
    return expected


def _check_links(server,ident,bindings):
    for link in bindings:
        actual=[r[2:] for r in relations(server) if r[:2]==(str(ident),'%'+link['port']+'%')]
        if actual!=[(link['src'],link['output'],'0','0','All','1')]:
            raise SolApplyError('VM 未保留预期的 AI 订阅：'+link['port'])


def _server_bytes(path,password,ident,bindings):
    # Preserve VM's original XML header, layout data, comments and encoding.
    # This is only called after the SDK confirmed the exact new relations.
    with zipfile.ZipFile(path) as archive:
        info=next(item for item in archive.infolist()
                  if item.filename.replace('\\','/')=='SolutionFile/VmServer.xml')
        data=archive.read(info,pwd=password.encode('utf8') if password else None)
    items=[]
    for link in bindings:
        items.append(ET.tostring(_subscription(ident,link),encoding='utf-8'))
    block=b'\n            '.join(items)+b'\n        </ModuleSubscribe>'
    if data.count(b'</ModuleSubscribe>')==1:
        return data.replace(b'</ModuleSubscribe>',block)
    if len(re.findall(rb'<ModuleSubscribe\s*/>',data))==1:
        return re.sub(rb'<ModuleSubscribe\s*/>',lambda _: b'<ModuleSubscribe>'+block,data)
    raise SolApplyError('SOL 订阅表格式不支持，未修改原方案。')


def verify_saved(original,saved,ident,source,bindings=()):
    before_server,_,before_records=original;server,_,records=saved
    target=str(ident)+'-ShellModule.mdata'
    if bindings:before_server=_with_bindings(before_server,ident,bindings)
    if _tree(before_server)!=_tree(server):raise SolApplyError('保存后方案拓扑或绑定元数据发生变化，未交付该副本。')
    if set(before_records)!=set(records):raise SolApplyError('保存后模块记录数量发生变化。')
    changed=[name for name in records if name!=target and before_records[name]!=records[name]]
    if changed:raise SolApplyError('非目标模块数据发生变化，未交付该副本：'+', '.join(changed[:8]))
    normalized=records[target].replace(b'\r\n',b'\n')
    if source.replace('\r\n','\n').encode('utf-8') not in normalized:raise SolApplyError('保存后的目标模块没有完整生成代码。')
    return {'source_verified':True,'other_records_unchanged':True,'bindings_unchanged':not bindings}


def replace_native_record(original,native,ident):
    """Outer framing only: the selected parameter record is wholly SDK-produced."""
    _,version,records=original;target=str(ident)+'-ShellModule.mdata'
    if version!=7:raise SolApplyError('自动应用暂支持已实测的模块帧版本7；其他版本仍可读取变量。')
    if target not in records or target not in native[2]:raise SolApplyError('目标模块序列化记录缺失。')
    updated=dict(records);updated[target]=native[2][target]
    chunks=[struct.pack('>II',version,len(updated))]
    for name,data in updated.items():
        encoded=name.encode('utf-8')
        if len(encoded)>=512:raise SolApplyError('模块记录名称过长。')
        chunks.extend((encoded.ljust(512,b'\0'),struct.pack('>I',len(data)),data))
    frame=b''.join(chunks)
    if frame_records(frame)!=(version,updated):raise SolApplyError('模块记录边界校验失败。')
    return frame


def _zip_container(path):
    """Single-volume ZIP directory and opaque local records; never decrypt data."""
    if Path(path).stat().st_size>2_000_000_000:raise SolApplyError('SOL文件超过2GB更新限制。')
    with zipfile.ZipFile(path) as archive,Path(path).open('rb') as stream:
        infos=archive.infolist()
        if not infos or len(infos)>30000:raise SolApplyError('方案ZIP条目数量无效。')
        offsets=sorted(e.header_offset for e in infos)+[archive.start_dir]
        if (offsets[0]!=0 or len(set(offsets))!=len(offsets) or
                any(not 0<=e.header_offset<archive.start_dir for e in infos)):
            raise SolApplyError('不支持此方案ZIP头边界。')
        stream.seek(archive.start_dir);records={};central_size=0
        for entry in infos:
            header=stream.read(46)
            if len(header)!=46 or header[:4]!=b'PK\x01\x02':raise SolApplyError('方案ZIP目录结构无效。')
            name_len,extra_len,comment_len=struct.unpack_from('<HHH',header,28)
            if struct.unpack_from('<H',header,34)[0] or struct.unpack_from('<I',header,42)[0]==0xffffffff:
                raise SolApplyError('暂不支持分卷或ZIP64目录的方案更新。')
            tail=stream.read(name_len+extra_len+comment_len)
            if len(tail)!=name_len+extra_len+comment_len:raise SolApplyError('方案ZIP目录被截断。')
            encoding='utf-8' if entry.flag_bits&0x800 else 'cp437'
            if tail[:name_len]!=entry.orig_filename.encode(encoding):raise SolApplyError('方案ZIP条目名不一致。')
            name=entry.filename.replace('\\','/')
            if name in records:raise SolApplyError('封装方案包含重复条目。')
            records[name]={'info':entry,'central':header+tail,'start':entry.header_offset,
                           'length':next(n for n in offsets if n>entry.header_offset)-entry.header_offset}
            central_size+=len(header)+len(tail)
        end=stream.read(22)
        if len(end)!=22 or end[:4]!=b'PK\x05\x06':raise SolApplyError('暂不支持ZIP64或扩展目录的方案更新。')
        disk,directory_disk,disk_count,total_count,size,offset,comment_len=struct.unpack_from('<4H2IH',end,4)
        if (disk or directory_disk or disk_count!=len(infos) or total_count!=len(infos) or
                size!=central_size or offset!=archive.start_dir or stream.read(comment_len)!=archive.comment or stream.read(1)):
            raise SolApplyError('方案ZIP结束记录不一致。')
        for record in records.values():
            stream.seek(record['start']);header=stream.read(30)
            if len(header)!=30 or header[:4]!=b'PK\x03\x04':raise SolApplyError('方案ZIP局部头无效。')
            name_len,extra_len=struct.unpack_from('<HH',header,26)
            central=record['central'];central_name_len=struct.unpack_from('<H',central,28)[0]
            if stream.read(name_len)!=central[46:46+central_name_len]:raise SolApplyError('方案ZIP局部条目名与目录不一致。')
            if 30+name_len+extra_len+record['info'].compress_size>record['length']:
                raise SolApplyError('方案ZIP压缩块越界。')
        return records,archive.comment


def preserve_archive_container(source,updated,output,update_server=False):
    """Use the SDK-updated frame, but copy every other ZIP record byte-for-byte.

    SharpZipLib updates retain compressed data but normalize DOS dates and ZIP
    headers. VM source files can use non-calendar DOS dates. Keep those opaque
    headers as well; only central-directory local offsets need relocation.
    """
    before,comment=_zip_container(source);after,_=_zip_container(updated)
    target='SolutionFile/MoudleFrame'
    changed={target}
    if update_server:changed.add('SolutionFile/VmServer.xml')
    if set(before)!=set(after) or target not in before:raise SolApplyError('原生封装后的方案条目不完整。')
    output=Path(output);created=False
    try:
        with Path(source).open('rb') as original,Path(updated).open('rb') as native,output.open('xb') as stream:
            created=True;directory=[]
            for name,old in before.items():
                record=after[name] if name in changed else old;incoming=native if name in changed else original
                offset=stream.tell()
                if offset>=0xffffffff:raise SolApplyError('方案ZIP位置超出安全更新范围。')
                incoming.seek(record['start']);remaining=record['length']
                while remaining:
                    block=incoming.read(min(remaining,1024*1024))
                    if not block:raise SolApplyError('方案ZIP条目被截断。')
                    stream.write(block);remaining-=len(block)
                header=record['central'];directory.append(header[:42]+struct.pack('<I',offset)+header[46:])
            start=stream.tell()
            for header in directory:stream.write(header)
            size=stream.tell()-start
            if max(start,size)>=0xffffffff:raise SolApplyError('方案ZIP目录超出安全更新范围。')
            stream.write(struct.pack('<4s4H2IH',b'PK\x05\x06',0,0,len(directory),len(directory),size,start,len(comment)))
            stream.write(comment)
    except Exception:
        if created:output.unlink(missing_ok=True)
        raise


def verify_archive_payloads(source,output,update_server=False):
    def entries(path):
        records,comment=_zip_container(path)
        with zipfile.ZipFile(path) as archive:
            infos=archive.infolist()
            result={};metadata={}
            with Path(path).open('rb') as stream:
                for entry in infos:
                    name=entry.filename.replace('\\','/')
                    if name in result:raise SolApplyError('封装方案包含重复条目。')
                    record=records[name]
                    stream.seek(entry.header_offset);remaining=record['length'];digest=hashlib.sha256()
                    while remaining:
                        block=stream.read(min(remaining,1024*1024))
                        if not block:raise SolApplyError('方案ZIP条目被截断。')
                        digest.update(block);remaining-=len(block)
                    result[name]=(entry.CRC,entry.file_size,bool(entry.flag_bits&1))
                    metadata[name]=(entry.filename,entry.compress_type,entry.flag_bits,entry.date_time,entry.extra,entry.comment,
                                    entry.create_system,entry.create_version,entry.extract_version,entry.reserved,
                                    entry.internal_attr,entry.external_attr,entry.compress_size,digest.hexdigest(),
                                    record['central'][:42]+record['central'][46:])
            return result,metadata,comment,[e.filename for e in infos]
    before,before_meta,before_comment,before_order=entries(source)
    after,after_meta,after_comment,after_order=entries(output)
    if set(before)!=set(after):raise SolApplyError('封装后的方案条目不完整。')
    if before_comment!=after_comment or before_order!=after_order:raise SolApplyError('封装后的ZIP注释或条目顺序发生变化。')
    changed={'SolutionFile/MoudleFrame'}
    if update_server:changed.add('SolutionFile/VmServer.xml')
    if any(before[n]!=after[n] for n in before if n not in changed):
        raise SolApplyError('封装后的非模块文件或密码保护状态发生变化。')
    if any(before_meta[n]!=after_meta[n] for n in before if n not in changed):
        raise SolApplyError('封装后的非目标ZIP头、压缩块或容器格式发生变化，未交付该副本。')
    if any(before[n][2]!=after[n][2] for n in changed):raise SolApplyError('方案密码保护状态发生变化。')
    # This entry changes by design, but a ZIP2.0 source must not be silently
    # promoted to ZIP64. Native and GUI readers need not share a ZIP decoder.
    if any(before_meta[n][8]<45 and after_meta[n][8]>=45 for n in changed):
        raise SolApplyError('封装将原ZIP2.0模块帧升级为ZIP64，未交付该副本。')
    return {'non_target_archive_raw_preserved':True,'preserved_zip_entries':len(before)-len(changed)}


def compile_host(apps,work):
    executable=Path(work)/'SolScriptHost.exe';source=RESOURCE_ROOT / 'vm_bridge/SolScriptHost.cs'
    command=[str(compiler_path()),'/nologo','/platform:x64','/r:System.Core.dll','/r:System.Web.Extensions.dll',
             '/r:'+str(apps/'myLibs/Apps.Interface.dll'),'/out:'+str(executable),str(source)]
    compiled=subprocess.run(command,capture_output=True,encoding='utf-8',errors='replace',timeout=30,creationflags=subprocess.CREATE_NO_WINDOW)
    if compiled.returncode:raise SolApplyError('VM适配器编译失败：'+compiled.stdout+compiled.stderr)
    return executable


def _host(executable,request):
    # The JSON request, including credentials, is never written to a file/argv.
    try:
        result=subprocess.run([str(executable)],input=json.dumps(request,ensure_ascii=False)+'\n',capture_output=True,
            encoding='utf-8',errors='replace',timeout=120,creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:raise SolApplyError('VM加载、编译或保存超过120秒，未交付方案。') from None
    marker=next((line[len('VT_RESULT:'):] for line in reversed(result.stdout.splitlines()) if line.startswith('VT_RESULT:')),None)
    if marker is None:raise SolApplyError('VM适配器未正常返回（退出码 '+str(result.returncode)+'）。')
    data=json.loads(marker)
    if result.returncode or not data.get('ok'):raise SolApplyError('VM应用失败：'+data.get('error','未知错误'))
    return data


@contextmanager
def vm_session_lock():
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateMutexW.argtypes=[ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR];kernel.CreateMutexW.restype=wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];kernel.WaitForSingleObject.restype=wintypes.DWORD
    kernel.ReleaseMutex.argtypes=[wintypes.HANDLE];kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.CreateMutexW(None,False,'Local\\VTStudioApplyWorkflow')
    if not handle:raise SolApplyError('无法建立VM应用任务锁。')
    acquired=kernel.WaitForSingleObject(handle,0) in (0,0x80)
    try:
        if not acquired:raise SolApplyError('另一个工具箱正在应用脚本，请等待其完成。')
        yield
    finally:
        if acquired:kernel.ReleaseMutex(handle)
        kernel.CloseHandle(handle)


def apply_script(path,module_id,config,output,password=None,applications=None,previous=None,progress=None,expected_bindings=None):
    check_vm_closed()
    with vm_session_lock():
        return _apply_script(path,module_id,config,output,password,applications,previous,progress,expected_bindings)


def _apply_script(path,module_id,config,output,password=None,applications=None,previous=None,progress=None,expected_bindings=None):
    check_vm_closed();apps=sdk_apps(applications or discover_vm());c=validate_config(config)
    path=Path(path).resolve();output=Path(output).resolve()
    if path==output or output.exists():raise SolApplyError('请使用新的 SOL 文件名，不能覆盖原方案或已有文件。')
    if output.suffix.lower()!='.sol' or not output.parent.is_dir():raise SolApplyError('输出必须是已有文件夹内的新 .sol 文件。')
    before_hash=_hash(path);original=read_sol_parts(path,password);metadata=sol_metadata(path,*original)
    module=next((m for m in metadata['scripts'] if m['id']==str(module_id)),None)
    if module is None:raise SolApplyError('目标脚本模块不存在。')
    auto_link=expected_bindings is not None
    c=config_for_module(c,module,auto_link=auto_link)
    plan=plan_application(c,module,auto_link=auto_link)
    bindings=plan['bindings']
    if auto_link and bindings!=expected_bindings:
        raise SolApplyError('AI 关联已变化，请重新打开 SOL 核对。')
    source=generate_sources(c,previous)['UserScript.cs']
    notify=progress or (lambda message:None)
    required_space=max(256*1024*1024,path.stat().st_size*5+128*1024*1024)
    temp_base=os.environ.get('VT_TOOLBOX_TEMP')
    if not temp_base and shutil.disk_usage(tempfile.gettempdir()).free<required_space:
        temp_base=str(Path(apps.anchor)/'VTStudioToolboxTemp')
    if temp_base:
        Path(temp_base).mkdir(parents=True,exist_ok=True)
        if shutil.disk_usage(temp_base).free<required_space:raise SolApplyError('方案临时目录空间不足，请调整VT_TOOLBOX_TEMP或释放磁盘空间。')
    with tempfile.TemporaryDirectory(prefix='vt_sol_apply_',dir=temp_base) as folder:
        work=Path(folder);staging=work/'input.sol';shutil.copy2(path,staging)
        if _hash(staging)!=before_hash:raise SolApplyError('读取期间原方案发生变化，请重新打开。')
        executable=compile_host(apps,work)
        request={'apps':str(apps),'input':str(staging),'output':str(work/'applied.sol'),'work':str(work),
                 'password':password or '','module_id':module_id,'source':source,'action':'apply',
                 'inputs':plan['inputs'],'outputs':plan['outputs'],'bindings':bindings}
        try:
            notify('正在由 VM 导入并编译脚本…');native=_host(executable,request)
            saved=read_sol_parts(work/'applied.sol',password)
            if bindings:
                _check_links(saved[0],module_id,bindings)
                (work/'server.xml').write_bytes(_server_bytes(staging,password,module_id,bindings))
                request['server']=str(work/'server.xml')
            # VM full-save normalizes unrelated resource paths/UI caches. Keep only its
            # complete native target record and retain every other original payload.
            (work/'frame.bin').write_bytes(replace_native_record(original,saved,module_id))
            notify('正在保留原方案其他模块并封装副本…')
            request.update(input=str(staging),output=str(work/'native-package.sol'),frame=str(work/'frame.bin'),action='package')
            _host(executable,request)
            preserve_archive_container(staging,work/'native-package.sol',work/'packaged.sol',bool(bindings))
            packaged=read_sol_parts(work/'packaged.sol',password)
            verification=verify_saved(original,packaged,module_id,source,bindings)
            verification.update(verify_archive_payloads(staging,work/'packaged.sol',bool(bindings)))
            notify('正在独立重载并核对保存结果…')
            request.update(input=str(work/'packaged.sol'),output=str(work/'reloaded.sol'),action='verify')
            _host(executable,request)
            reloaded=read_sol_parts(work/'reloaded.sol',password)
            _check_links(reloaded[0],module_id,bindings)
            target=str(module_id)+'-ShellModule.mdata'
            if source.replace('\r\n','\n').encode('utf-8') not in reloaded[2][target].replace(b'\r\n',b'\n'):
                raise SolApplyError('VM独立重载后源码发生变化。')
            final=next(m for m in sol_metadata(output,*reloaded)['scripts'] if m['id']==str(module_id))
            final_meta=sol_metadata(output,*packaged)
            if plan_application(c,final)['added']:
                raise SolApplyError('独立重载后未找到全部预期端口，已中止输出。')
            if _hash(path)!=before_hash:raise SolApplyError('执行期间原方案已改变，未交付副本。')
            # Exclusive creation also protects a file created while the SDK was busy.
            created=False
            try:
                with output.open('xb') as stream:
                    created=True
                    with (work/'packaged.sol').open('rb') as src:shutil.copyfileobj(src,stream)
            except FileExistsError:raise SolApplyError('输出文件已存在，请选择新文件名。') from None
            except Exception:
                if created:output.unlink(missing_ok=True)
                raise
        finally:request['password']=None;password=None
    return {'output':str(output),'module_id':str(module_id),'flow':module['flow'],'module':module['name'],
            'compile':native['compile'],'reloaded':True,'source_unchanged':True,'flows_run':False,
            'added_ports':plan['added'],'added_bindings':bindings,'metadata':final_meta,**verification}
