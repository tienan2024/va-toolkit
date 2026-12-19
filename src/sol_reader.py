"""Bounded, read-only SOL metadata/port inspection; never loads a VM module."""
from pathlib import Path
import re
import struct
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
import zlib
from sol_ai import detect_routes


class SolError(ValueError):pass
class SolPasswordError(SolError):pass


def xml_root(data):
    declaration_check=data.replace(b'\0',b'').upper()
    if b'<!DOCTYPE' in declaration_check or b'<!ENTITY' in declaration_check:raise SolError('不支持带DTD或实体的SOL元数据。')
    try:return ET.fromstring(data)
    except ET.ParseError as exc:raise SolError('SOL元数据XML无效。') from exc


def frame_records(data):
    if len(data)<8:raise SolError('SOL模块数据帧不完整。')
    version,count=struct.unpack_from('>II',data)
    layouts={5:(256,'utf-16-le'),7:(512,'utf-8')}
    if version not in layouts:raise SolError('暂不支持此SOL模块帧版本：'+str(version))
    if count>10000:raise SolError('SOL模块数量超出读取限制。')
    width,encoding=layouts[version];offset=8;records={}
    for _ in range(count):
        if offset+width+4>len(data):raise SolError('SOL模块记录头被截断。')
        try:name=data[offset:offset+width].decode(encoding).split('\0',1)[0]
        except UnicodeError as exc:raise SolError('SOL模块记录名编码错误。') from exc
        size=struct.unpack_from('>I',data,offset+width)[0];start=offset+width+4;offset=start+size
        if offset>len(data) or not name or any(ord(c)<32 for c in name) or name in records:
            raise SolError('SOL模块记录边界或名称无效。')
        records[name]=data[start:offset]
    if offset!=len(data):raise SolError('SOL模块记录总长度不一致。')
    return version,records


def _ports(data):
    result={'inputs':[],'outputs':[]}
    # Parse XML only from the named DynamicIn/OutData field, not C# text.
    for field,category,key in ((b'DynamicInData','Input','inputs'),(b'DynamicOutData','Output','outputs')):
        positions=[m.start() for m in re.finditer(re.escape(field)+b'\0',data)]
        if len(positions)!=1:raise SolError('脚本动态端口字段缺失或重复：'+category)
        offset=positions[0]
        # VM 4.4 saves an untouched dynamic port list as a blank native field.
        if data[offset:offset+264]==field.ljust(264,b'\0'):
            continue
        section=data[offset+len(field):]
        start=section.find(b'<ParamRoot>');end=section.find(b'</ParamRoot>',start)
        if start<0 or end<0 or start>4096:raise SolError('脚本端口XML字段位置无效。')
        root=xml_root(section[start:end+len(b'</ParamRoot>')])
        nodes=root.findall('./Categorys/Category')
        if len(nodes)!=1:raise SolError('脚本端口分类缺失或重复：'+category)
        for cat in nodes:
            if cat.get('Name')!=category:raise SolError('脚本端口方向不一致。')
            for node in cat.findall('.//Filter'):
                name=node.get('Name','')
                # VM user ports have %name%; built-in timestamps remain excluded.
                if len(name)<3 or not name.startswith('%') or not name.endswith('%'):continue
                name=name[1:-1];kind=node.get('ValueType','')
                if not name or any(p['name']==name for p in result[key]):raise SolError('脚本变量名为空或重复。')
                result[key].append({'name':name,'type':kind,'note':'从SOL读取','array':node.get('IsArray','false').lower()=='true'})
    return result


def read_sol_parts(path,password=None):
    path=Path(path)
    if path.stat().st_size>2_000_000_000:raise SolError('SOL文件超过2GB读取限制。')
    secret=password.encode('utf-8') if password is not None else None
    try:
        with zipfile.ZipFile(path) as archive:
            if len(archive.infolist())>30000:raise SolError('SOL条目数量超出读取限制。')
            entries={}
            for entry in archive.infolist():
                name=entry.filename.replace('\\','/')
                if name in entries:raise SolError('SOL包含重复文件条目。')
                entries[name]=entry
            def read(name,limit):
                if name not in entries:raise SolError('SOL缺少'+name)
                info=entries[name]
                if info.file_size>limit:raise SolError('SOL元数据超过读取限制。')
                try:
                    with archive.open(info,pwd=secret) as stream:data=stream.read(limit+1)
                except NotImplementedError as exc:
                    raise SolError('SOL ZIP 条目的压缩或加密格式不受支持。') from exc
                except (RuntimeError, zipfile.BadZipFile, zlib.error, EOFError) as exc:
                    if info.flag_bits&1:raise SolPasswordError('SOL密码缺失或不正确。') from None
                    raise SolError('SOL数据校验失败。') from exc
                if len(data)>limit:raise SolError('SOL元数据超过读取限制。')
                return data
            server=xml_root(read('SolutionFile/VmServer.xml',16*1024*1024))
            version,records=frame_records(read('SolutionFile/MoudleFrame',128*1024*1024))
    except zipfile.BadZipFile as exc:raise SolError('不是可读取的SOL容器。') from exc
    finally:secret=None
    return server,version,records


def _classification_variables(records, modules):
    for ident, module in modules.items():
        if module.get('Name') != 'GlobalVariableModule':
            continue
        record = records.get(f'{ident}-GlobalVariableModule.mdata', b'')
        start = re.search(rb'<Root(?:\s|>)', record[:4096])
        end = record.find(b'</Root>', start.start(), 4 * 1024 * 1024) if start else -1
        if end < 0:
            continue
        try:
            xml = record[start.start():end + len(b'</Root>')]
            # VM 4.4 separates display groups with vertical tabs, invalid in XML 1.0.
            xml = re.sub(rb'<GroupInfo>[^<]*</GroupInfo>', b'', xml)
            root = xml_root(xml)
        except SolError:
            continue
        for item in root.findall('VarItem'):
            name = item.get('Name', '').strip('%').strip()
            if item.get('Type') == 'string' and '次品分类' in name:
                yield {'name': name, 'value': (item.findtext('Value') or '').strip()}


def classification_groups(variables, flow):
    def normalized(name):
        return ''.join(c for c in unicodedata.normalize('NFKC', name).casefold() if c.isalnum())

    key = '次品分类'
    flow_key = normalized(flow)
    scoped = [item for item in variables
              if flow_key and normalized(item['name']) in (flow_key + key, key + flow_key)]
    common = [item for item in variables if item['name'] == key]
    return scoped, common


def sol_metadata(path,server,version,records):
    path=Path(path)
    modules={n.get('Index'):dict(n.attrib) for n in server.findall('.//ModuleBase/Module')}
    procedures={p.get('Index'):p.get('DisplayName','流程'+p.get('Index','')) for p in server.findall('./ProceduresInfo/ProcedureBase/Procedure')}
    owners={}
    for p in server.findall('./ProceduresInfo/ProcedureInsideModules/Procedure'):
        for child in p.findall('Inside'):owners[child.get('Index')]=p.get('Index')
    scripts=[]
    for ident,meta in modules.items():
        if meta.get('Name')!='ShellModule':continue
        name=ident+'-ShellModule.mdata'
        if name not in records:raise SolError('脚本模块数据缺失：'+ident)
        ports=_ports(records[name]);pid=owners.get(ident)
        # A fresh script can materialize VM's unused in0/out0 placeholders
        # on first save. Never hide them if another module uses them.
        if {'outResult_index','NG_name','NG_imgName','NG_saveImg'} <= {p['name'] for p in ports['outputs']}:
            links=[re.split(r'\s+\.\s+',n.get('Relation','').strip()) for n in server.findall('.//Subscribe')]
            for side,key,index in [('inputs','in0',0),('outputs','out0',2)]:
                if not any(len(r)>=4 and r[index:index+2]==(ident,'%'+key+'%') for r in links):
                    for row in ports[side]:
                        if row['name']==key and row['type']=='int':row['placeholder']=True
        scripts.append({'id':ident,'name':meta.get('DisplayName','脚本'+ident),
                        'flow_id':pid or '', 'flow':procedures.get(pid,'未归属流程'),**ports})
        scripts[-1]['ai_routes']=detect_routes(server,modules,owners,scripts[-1])
    return {'path':str(path.resolve()),'frame_version':version,'scripts':scripts,'read_only':True,
            'classification_variables':list(_classification_variables(records,modules))}


def read_sol(path,password=None):
    return sol_metadata(path,*read_sol_parts(path,password))
