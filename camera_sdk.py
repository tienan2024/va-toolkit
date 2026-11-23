"""Load the locally installed MVS Python SDK; no vendor code is redistributed."""
from contextlib import contextmanager
import ctypes
import importlib
import os
from pathlib import Path
import sys
import threading
from functools import wraps
from diagnostic_log import event

from camera_model import CameraError

_lock=threading.RLock()
_runtime_handles=[]


class NodeUnavailable(CameraError):
    def __init__(self,key,access):
        super().__init__('节点当前不可读或未实现：'+key);self.access=access


def trace_node(method):
    @wraps(method)
    def traced(self,key,*args):
        if not self.trace_enabled:
            return method(self,key,*args)
        context=dict(getattr(self,'_trace_selectors',{}))
        try:
            result=method(self,key,*args)
            if method.__name__=='read':
                if key.endswith('Selector'):
                    if not hasattr(self,'_trace_selectors'):self._trace_selectors={}
                    self._trace_selectors[key]=result['value']
                event('camera.sdk','read',device=self.device,key=key,selectors=context,capability=result)
            else:
                if key.endswith('Selector') and args:
                    if not hasattr(self,'_trace_selectors'):self._trace_selectors={}
                    self._trace_selectors[key]=args[-1]
                event('camera.sdk',method.__name__,device=self.device,key=key,selectors=context,args=args)
            return result
        except Exception as exc:
            event('camera.sdk',method.__name__+'_failed',device=self.device,key=key,selectors=context,args=args,error=str(exc))
            raise
    return traced


def discover_mvs(directory=None):
    candidates=[directory,os.environ.get('VT_MVS_DIR'),os.environ.get('MVCAM_COMMON_RUNENV'),
                'D:/MVS/MVS','D:/MVS','C:/Program Files (x86)/MVS','C:/Program Files/MVS']
    for candidate in candidates:
        if not candidate:continue
        root=Path(candidate)
        for path in (root,root/'Samples/Python/MvImport',root/'Development/Samples/Python/MvImport'):
            if (path/'MvCameraControl_class.py').is_file():return str(path.resolve())
    if directory:raise CameraError('未找到MVS Python封装，请选择完整MVS安装目录或MvImport目录。')
    return ''


def _check(code,action):
    if code:raise CameraError(action+' 失败，MVS错误码 0x'+format(code&0xffffffff,'08X'))


def _text(raw):
    data=bytes(raw).split(b'\0',1)[0]
    try:return data.decode('utf-8')
    except UnicodeError:return data.decode('gb18030',errors='replace')


def _load_runtime():
    if os.name!='nt' or _runtime_handles:return
    roots=[os.environ.get('VT_MVS_RUNTIME',''),
        str(Path(os.environ.get('CommonProgramFiles(x86)','C:/Program Files (x86)/Common Files'))/'MVS/Runtime/Win64_x64'),
        str(Path(os.environ.get('CommonProgramFiles','C:/Program Files/Common Files'))/'MVS/Runtime/Win64_x64')]
    for root in roots:
        if not root:continue
        path=Path(root);library=path if path.suffix.lower()=='.dll' else path/'MvCameraControl.dll'
        if not library.is_file():continue
        directory=str(library.parent.resolve())
        # PyInstaller sets a private DLL search directory. Load the installed SDK
        # by absolute path and make its dependencies visible only in this process.
        handle=os.add_dll_directory(directory) if hasattr(os,'add_dll_directory') else None
        previous=os.environ.get('PATH','');os.environ['PATH']=directory+os.pathsep+previous
        try:
            loaded=ctypes.WinDLL(str(library.resolve()),winmode=0x1100)
        except Exception:
            os.environ['PATH']=previous
            if handle:handle.close()
            raise
        _runtime_handles.extend([item for item in (handle,loaded) if item is not None]);return


@contextmanager
def runtime(directory=None):
    with _lock:
        path=discover_mvs(directory)
        if not path:raise CameraError('未安装可用的MVS Python SDK；计算与配置导出仍可使用。')
        if path not in sys.path:sys.path.insert(0,path)
        try:
            _load_runtime()
            sdk=importlib.import_module('MvCameraControl_class')
            params=importlib.import_module('CameraParams_header')
            if Path(sdk.__file__).resolve().parent!=Path(path).resolve():raise CameraError('当前进程已加载另一目录的MVS封装；切换版本后请重启工具箱。')
        except Exception as exc:
            root=exc
            while root.__cause__ or root.__context__:root=root.__cause__ or root.__context__
            raise CameraError('MVS运行时加载失败，请安装匹配的x64运行库：'+str(root)) from exc
        _check(sdk.MvCamera.MV_CC_Initialize(),'初始化MVS')
        try:yield sdk,params
        finally:sdk.MvCamera.MV_CC_Finalize()


def _devices(sdk,p):
    # Official CameraParams.h: GigE=1, USB3=4, virtual GigE=16, virtual USB3=32.
    # GenTL frame-grabber transports have different structures and are not cast here.
    items=p.MV_CC_DEVICE_INFO_LIST();_check(sdk.MvCamera.MV_CC_EnumDevices(0x35,items),'枚举GigE/USB3及虚拟相机')
    result=[]
    if items.nDeviceNum>256:raise CameraError('设备枚举数量无效。')
    for i in range(items.nDeviceNum):
        if not items.pDeviceInfo[i]:raise CameraError('SDK返回了无效的设备指针。')
        info=p.MV_CC_DEVICE_INFO();ctypes.memmove(ctypes.byref(info),items.pDeviceInfo[i],ctypes.sizeof(info))
        transport={1:'GigE',4:'USB3',16:'VirtualGigE',32:'VirtualUSB3'}.get(info.nTLayerType)
        if transport is None:continue
        gige=info.nTLayerType in (1,16)
        data=info.SpecialInfo.stGigEInfo if gige else info.SpecialInfo.stUsb3VInfo
        serial=_text(data.chSerialNumber)
        if not serial:continue
        record={'uid':transport+':'+serial,'serial':serial,'transport':transport,'model':_text(data.chModelName),
                'name':_text(data.chUserDefinedName)}
        record['virtual']=info.nTLayerType in (16,32)
        if gige:record['ip']='.'.join(str((data.nCurrentIp>>shift)&255) for shift in (24,16,8,0))
        result.append((record,info))
    return result


def enumerate_cameras(directory=None):
    with runtime(directory) as (sdk,p):
        result={'sdk_version':hex(sdk.MvCamera.MV_CC_GetSDKVersion()),'devices':[d for d,info in _devices(sdk,p)]}
        event('camera.sdk','enumerated',**result);return result


class Camera:
    def __init__(self,handle,sdk,params,device,trace=True):
        self.handle=handle;self.sdk=sdk;self.p=params;self.device=device;self.trace_enabled=trace

    @trace_node
    def read(self,key,kind):
        access=ctypes.c_int();_check(self.handle.MV_XML_GetNodeAccessMode(key,access),'读取'+key+'访问权限')
        if access.value not in (self.p.AM_RO,self.p.AM_RW):raise NodeUnavailable(key,access.value)
        interface=ctypes.c_int();_check(self.handle.MV_XML_GetNodeInterfaceType(key,interface),'读取'+key+'类型')
        types={self.p.IFT_IInteger:'int',self.p.IFT_IFloat:'float',self.p.IFT_IBoolean:'bool',
               self.p.IFT_IString:'string',self.p.IFT_IEnumeration:'enum'}
        actual=types.get(interface.value)
        if actual is None:raise CameraError('不支持的节点类型：'+key)
        if actual!=kind and {actual,kind}!={'int','float'}:raise CameraError('节点类型与计划不同：'+key+' ('+actual+')')
        kind=actual;result={'kind':kind,'writable':access.value==self.p.AM_RW}
        if kind=='int':
            value=self.p.MVCC_INTVALUE_EX();_check(self.handle.MV_CC_GetIntValueEx(key,value),'读取'+key)
            result.update(value=int(value.nCurValue),min=int(value.nMin),max=int(value.nMax),inc=max(1,int(value.nInc)))
        elif kind=='float':
            value=self.p.MVCC_FLOATVALUE();_check(self.handle.MV_CC_GetFloatValue(key,value),'读取'+key)
            result.update(value=float(value.fCurValue),min=float(value.fMin),max=float(value.fMax))
        elif kind=='bool':
            value=ctypes.c_bool();_check(self.handle.MV_CC_GetBoolValue(key,value),'读取'+key);result['value']=value.value
        elif kind=='string':
            value=self.p.MVCC_STRINGVALUE();_check(self.handle.MV_CC_GetStringValue(key,value),'读取'+key)
            result.update(value=_text(value.chCurValue),max_length=int(value.nMaxLength))
        else:
            value=self.p.MVCC_ENUMVALUE();_check(self.handle.MV_CC_GetEnumValue(key,value),'读取'+key)
            if value.nSupportedNum>len(value.nSupportValue):raise CameraError('枚举值数量无效：'+key)
            def symbol(number):
                entry=self.p.MVCC_ENUMENTRY();entry.nValue=number
                _check(self.handle.MV_CC_GetEnumEntrySymbolic(key,entry),'读取'+key+'枚举符号')
                return _text(entry.chSymbolic)
            result.update(value=symbol(value.nCurValue),choices=[symbol(n) for n in value.nSupportValue[:value.nSupportedNum]])
        return result

    @trace_node
    def write(self,key,kind,value):
        if kind=='int':code=self.handle.MV_CC_SetIntValueEx(key,int(value))
        elif kind=='float':code=self.handle.MV_CC_SetFloatValue(key,float(value))
        elif kind=='bool':code=self.handle.MV_CC_SetBoolValue(key,bool(value))
        elif kind=='enum':code=self.handle.MV_CC_SetEnumValueByString(key,str(value))
        elif kind=='string':code=self.handle.MV_CC_SetStringValue(key,str(value))
        else:raise CameraError('不能写入的节点类型：'+kind)
        _check(code,'设置'+key)

    @trace_node
    def command(self,key):_check(self.handle.MV_CC_SetCommandValue(key),'执行'+key)

    def invalidate_nodes(self):
        """Read hardware after a bulk parameter reload, rather than trusting node cache."""
        method=getattr(self.handle,'MV_CC_InvalidateNodes',None)
        if not callable(method):
            event('camera.sdk','node_cache_refresh_unavailable',device=self.device);return False
        _check(method(),'刷新GenICam节点缓存');self._trace_selectors={}
        event('camera.sdk','node_cache_invalidated',device=self.device);return True

    def device_file(self,name,data=None):
        """Vendor FileAccess buffer API; never reinterpret the device file bytes."""
        limit=16*1024*1024;writing=data is not None
        method=getattr(self.handle,'MV_CC_FileAccessWriteEx' if writing else 'MV_CC_FileAccessReadEx',None)
        structure=getattr(self.p,'MV_CC_FILE_ACCESS_EX',None)
        if not callable(method) or structure is None:raise CameraError('当前MVS封装缺少FileAccessEx，请升级SDK或使用MVS文件存取导入。')
        if writing and not 0<len(data)<=limit:raise CameraError('设备文件大小无效。')
        buffer=ctypes.create_string_buffer(data,len(data)) if writing else ctypes.create_string_buffer(limit)
        request=structure();request.pUserFileBuf=ctypes.cast(buffer,ctypes.POINTER(ctypes.c_char))
        request.pFileBufSize=len(buffer);request.pFileBufLen=len(data) if writing else 0;request.pDevFileName=name.encode('ascii')
        _check(method(request),'写入设备文件' if writing else '读取设备文件')
        if not writing and not 0<request.pFileBufLen<=len(buffer):raise CameraError('SDK返回的设备文件长度无效。')
        event('camera.sdk','device_file_written' if writing else 'device_file_read',device=self.device,device_file=name,bytes=len(data) if writing else request.pFileBufLen)
        return None if writing else buffer.raw[:request.pFileBufLen]

    def command_ready(self,key):
        access=ctypes.c_int();_check(self.handle.MV_XML_GetNodeAccessMode(key,access),'读取'+key+'访问权限')
        if access.value not in (self.p.AM_WO,self.p.AM_RW):raise CameraError('命令不可执行：'+key)

    def geometry(self):
        limits={key:self.read(key,'int') for key in ('Width','Height','OffsetX')}
        try:limits['OffsetY']=self.read('OffsetY','int')
        except CameraError:pass
        for key in ('PreDivider','Multiplier','PostDivider'):
            try:limits[key]=self.read(key,'int')
            except CameraError:pass
        def dimension(keys,fallback):
            for key in keys:
                try:return self.read(key,'int')['value']
                except CameraError:pass
            return fallback
        width=dimension(('SensorWidth','WidthMax'),limits['Width']['max'])
        height=dimension(('SensorHeight','HeightMax'),limits['Height']['max'])
        try:scan=self.read('DeviceScanType','enum')['value']
        except CameraError:scan=''
        try:pixel=self.read('PixelFormat','enum')
        except CameraError:pixel={}
        return {'sensor_width':width,'sensor_height':height,'limits':limits,'scan_type':scan,'pixel_format':pixel}


@contextmanager
def open_camera(uid,directory=None,write=False,*,trace=True):
    if trace:event('camera.sdk','open_requested',uid=uid,write=write,directory=directory)
    with runtime(directory) as (sdk,p):
        matches=[(d,info) for d,info in _devices(sdk,p) if d['uid']==uid]
        if len(matches)!=1:raise CameraError('目标相机不在当前设备列表或序列号不唯一，请重新枚举。')
        device,info=matches[0];handle=sdk.MvCamera();_check(handle.MV_CC_CreateHandle(info),'创建相机句柄')
        opened=False
        try:
            # Never use access modes that steal another application's control.
            _check(handle.MV_CC_OpenDevice(1 if write else 3,0),'打开相机（请确认未被其他软件占用）');opened=True
            if trace:event('camera.sdk','opened',device=device,write=write)
            yield Camera(handle,sdk,p,device,trace=trace)
        finally:
            if opened:handle.MV_CC_CloseDevice()
            handle.MV_CC_DestroyHandle()
            if trace:event('camera.sdk','closed',uid=uid)
