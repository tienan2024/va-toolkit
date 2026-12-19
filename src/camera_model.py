"""Physical calculation and typed, selector-aware camera plans; no SDK dependency."""
from dataclasses import dataclass,asdict,field,fields,replace
import hashlib
import json
import math
from resource_paths import RESOURCE_ROOT
import re
from camera_options import LENSES,model_preset,preferred_frame_selector

SCHEMA='vt-camera-config/2'
MAX_ENCODER_COUNT = 2_147_483_647
DEFAULT_ENCODER_INPUTS = (1000, 2)
LEGACY_LINE_PLANNING_FIELDS = frozenset({
    'encoder_travel_mm_per_rev', 'frequency_tolerance_percent',
    'frequency_strategy', 'height_rounding', 'cycle_idle_lines', 'cycle_travel_mm',
    'frame_height_mode', 'measured_product_rows', 'line_height_reference',
    'ppr', 'edge_factor', 'encoder_revs', 'rate_margin_percent',
    'line_y_source', 'calibration_length_mm', 'calibration_rows',
})


class CameraError(ValueError):pass


@dataclass
class CameraSettings:
    kind:str='line'
    camera_model_id:str=''
    optics_method:str='quick'
    principal_plane_offset_mm:float=0
    auto_frequency:bool=False
    encoder_counts_per_cycle: int = math.prod(DEFAULT_ENCODER_INPUTS)
    encoder_resolution: int = 0
    encoder_input_multiplier: int = 0
    encoder_travel_mm_per_rev:float=0
    frequency_tolerance_percent:float=1
    framing_source:str='legacy'
    horizontal_margin_percent:float=10
    vertical_margin_percent:float=-1
    frequency_strategy:str='pitch'
    height_rounding:int=100
    cycle_idle_lines:int=100
    cycle_travel_mm:float=0
    working_distance_mm:float=400
    sensor_width:int=4096
    sensor_height:int=2048
    precision_source:str='fov'
    optics_direction:str='wd_to_precision'
    focal_length_mm:float=0
    pixel_pitch_um:float=0
    fov_width_mm:float=400
    fov_height_mm:float=200
    x_mm_per_px:float=.1
    y_mm_per_px:float=.1
    line_y_source:str='precision'
    calibration_length_mm:float=300
    calibration_rows:int=3000
    target_width_mm:float=320
    target_length_mm:float=300
    image_horizontal_margin_mm:float=0
    image_vertical_margin_mm:float=0
    ppr:int=1000
    edge_factor:int=1
    encoder_revs:float=1
    pre_divider:int=1
    multiplier:int=3
    post_divider:int=1
    products_per_minute:float=800
    rate_margin_percent:float=12.5
    line_rate_override:float=0
    limit_line_rate:bool=False
    width_override:int=0
    height_override:int=0
    centered_x:bool=True
    offset_x:int=0
    offset_y:int=0
    require_square:bool=False
    square_tolerance_percent:float=2
    frame_selector:str='FrameBurstStart'
    frame_trigger_enabled:bool=True
    frame_line:str='Line3'
    frame_edge:str='RisingEdge'
    frame_delay_us:float=-1
    encoder_line:str='Line1'
    encoder_source_b:str='NA'
    encoder_output_mode:str='AnyDirection'
    encoder_counter_mode:str='IgnoreDirection'
    line_source:str='FrequencyConverter'
    line_edge:str='FallingEdge'
    converter_input_source:str='EncoderModuleOut'
    converter_alignment:str=''
    input_format:str='Differential'
    a_debounce_ns:int=300
    z_debounce_ns:int=1000
    output0_enabled:bool=True
    output0_line:str='Line0'
    output0_source:str='ExposureStartActive'
    output4_enabled:bool=False
    output4_line:str='Line4'
    output4_source:str='SoftTriggerActive'
    output_mode:str='Strobe'
    strobe_enable:bool=True
    strobe_duration_us:int=25000
    strobe_delay_us:int=-1
    strobe_pre_delay_us:int=-1
    line_inverters:dict[str,bool]=field(default_factory=dict)
    exposure_us:float=19
    gain:float=2.9079
    digital_shift:int=-1
    preamp_gain:str=''
    compression:str=''
    pixel_format:str='Mono8'
    reverse_x:bool=False
    black_level:float=-1
    device_name:str=''
    # Zero uses optical precision. A measured width uses original, unscaled image pixels.
    measured_product_width_px: float = 0
    # Former line-planning inputs are accepted when opening existing configs.
    frame_height_mode: str = 'product'
    measured_product_rows: int = 0
    line_height_reference: dict[str,int] = field(default_factory=dict)

    @property
    def effective_encoder_count(self):
        if self.encoder_resolution:
            return self.encoder_resolution * self.encoder_input_multiplier
        return self.encoder_counts_per_cycle

    def validate(self):
        for field in fields(self):
            value=getattr(self,field.name)
            if field.name == 'line_height_reference':
                if not isinstance(value, dict) or (value and (
                    set(value) != {'sensor_width', 'product_width', 'product_height', 'height'} or
                    any(type(item) is not int or not 1 <= item <= 2_147_483_647 for item in value.values())
                )):
                    raise CameraError('模板图高参考值无效。')
            elif field.name == 'line_inverters':
                if not isinstance(value,dict) or len(value)>128 or any(
                    not isinstance(line,str) or not re.fullmatch(r'Line[0-9]{1,3}',line) or type(inverted) is not bool
                    for line,inverted in value.items()
                ):
                    raise CameraError('线路反转设置必须以 Line 编号对应布尔值。')
            elif field.type is bool:
                if type(value) is not bool:raise CameraError(field.name+' 必须为布尔值。')
            elif field.type is int:
                if type(value) is not int or abs(value)>2_147_483_647:raise CameraError(field.name+' 必须为32位整数。')
            elif field.type is float:
                if type(value) not in (int,float) or not math.isfinite(value):raise CameraError(field.name+' 必须为有限数值。')
            elif not isinstance(value,str) or len(value)>128 or any(ord(c)<32 for c in value):raise CameraError(field.name+' 文字无效。')
        if self.kind not in ('line','area') or self.precision_source not in ('fov','precision','optics') or self.line_y_source not in ('precision','calibration','square','legacy'):raise CameraError('相机类型或精度来源无效。')
        for name in ('working_distance_mm','sensor_width','sensor_height','target_width_mm','target_length_mm',
                     'fov_width_mm','fov_height_mm','x_mm_per_px','y_mm_per_px','calibration_length_mm','calibration_rows','ppr','encoder_revs',
                     'pre_divider','multiplier','post_divider','products_per_minute','exposure_us',
                     'encoder_counts_per_cycle'):
            if getattr(self,name)<=0:raise CameraError(name+' 必须大于0。')
        if (self.encoder_resolution, self.encoder_input_multiplier) != (0, 0):
            if self.encoder_resolution < 1 or self.encoder_input_multiplier < 1:
                raise CameraError('编码器分辨率和输入倍率必须同时填写，且为正整数。')
            if self.effective_encoder_count > MAX_ENCODER_COUNT:
                raise CameraError(f'每周期有效脉冲超过 {MAX_ENCODER_COUNT}，请降低编码器分辨率或输入倍率。')
        if self.kind=='line' and self.line_source=='FrequencyConverter' and any(not 1<=getattr(self,k)<=5 for k in ('pre_divider','multiplier','post_divider')):
            raise CameraError('预分频、倍频、后分频必须分别在1～5以内。')
        if self.optics_direction not in ('wd_to_precision','precision_to_wd'):raise CameraError('工作距离与精度的计算方向无效。')
        if self.optics_method not in ('quick','thin_lens'):raise CameraError('光学计算模式无效。')
        if self.framing_source not in ('legacy','material','distance'):raise CameraError('视野计算方式无效。')
        margin_valid=(self.horizontal_margin_percent>=-100 if self.framing_source=='distance' else
                      self.horizontal_margin_percent>-100 if self.framing_source=='material' else 0<=self.horizontal_margin_percent<=1000)
        if not margin_valid:raise CameraError('横向余量无效。')
        if self.vertical_margin_percent!=-1 and not 0<=self.vertical_margin_percent<=1000:raise CameraError('纵向余量应在0～1000%，旧配置兼容值为-1。')
        if self.framing_source!='legacy' and (self.pixel_pitch_um<=0 or self.focal_length_mm<=0):raise CameraError('视野计算需要有效的像元尺寸和焦距。')
        inverse=self.framing_source=='material' or (self.framing_source=='legacy' and self.optics_direction=='precision_to_wd')
        optical_wd=self.x_mm_per_px*self.focal_length_mm/(self.pixel_pitch_um/1000) if self.pixel_pitch_um>0 and inverse else self.working_distance_mm
        if self.framing_source=='material':optical_wd=_material_pitch(self)*self.focal_length_mm/(self.pixel_pitch_um/1000)
        if self.optics_method=='thin_lens':
            optical_wd=optical_wd+self.focal_length_mm if inverse else optical_wd+self.principal_plane_offset_mm
            if (self.precision_source=='optics' or self.framing_source!='legacy') and inverse and optical_wd-self.principal_plane_offset_mm<=0:raise CameraError('反算工作距离必须大于0，请核对主平面偏移。')
        if (self.precision_source=='optics' or self.framing_source!='legacy') and (self.focal_length_mm<=0 or self.pixel_pitch_um<=0 or optical_wd<=self.focal_length_mm):
            raise CameraError('镜头估算需填写焦距、像元尺寸，且工作距离应大于焦距；实际精度请用实测视野校准。')
        if not 0<=self.rate_margin_percent<=100 or not 0<=self.square_tolerance_percent<=100:raise CameraError('余量/精度容差应在0～100%。')
        for name in ('width_override','height_override','offset_x','offset_y','a_debounce_ns','z_debounce_ns','strobe_duration_us','line_rate_override','gain','image_horizontal_margin_mm','image_vertical_margin_mm','focal_length_mm','pixel_pitch_um','measured_product_width_px'):
            if getattr(self,name)<0:raise CameraError(name+' 不能为负数。')
        if self.digital_shift < -1 or self.black_level < -1:raise CameraError('未设置增益/黑电平用-1，设置值不能为负。')
        if min(self.frame_delay_us,self.strobe_delay_us,self.strobe_pre_delay_us)<-1 or -1<self.frame_delay_us<0:
            raise CameraError('触发和频闪延时须为非负数，使用 -1 时保持现状。')
        if self.frame_selector not in ('FrameStart','FrameBurstStart') or self.frame_edge not in ('RisingEdge','FallingEdge') or self.line_edge not in ('RisingEdge','FallingEdge'):raise CameraError('触发选择器或边沿无效。')
        if self.converter_alignment not in ('','RisingEdge','FallingEdge'):raise CameraError('分频器信号对准沿无效。')
        if not self.encoder_output_mode or not self.encoder_counter_mode or not self.converter_input_source:raise CameraError('编码器模式及分频器输入源不能为空。')
        if self.encoder_source_b!='NA' and not re.fullmatch(r'Line\d{1,2}',self.encoder_source_b):raise CameraError('编码器B相须为有效Line或NA。')
        if not self.line_source or len(self.line_source)>128:raise CameraError('行触发源不能为空或过长。')
        roles = []
        if self.kind == 'line' or (self.frame_trigger_enabled and self.frame_line != 'Software'):
            roles.append((self.frame_line, '帧触发（采集触发）'))
        if self.kind == 'line':
            labels = ('编码器 A 相（采集触发）', '编码器 B 相（采集触发）') if uses_encoder(self) else ('行触发链输入（采集触发）',)
            roles.extend(zip(line_inputs(self), labels))
        if self.output0_enabled:
            roles.append((self.output0_line, '输出 1（数字 IO）'))
        if self.output4_enabled:
            roles.append((self.output4_line, '输出 2（数字 IO）'))
        assigned = {}
        for line, role in roles:
            if not re.fullmatch(r'Line\d{1,2}', line):
                raise CameraError(f'{role}需要有效的线路编号。')
            if line in assigned:
                raise CameraError(f'{line} 同时用于{assigned[line]}和{role}。')
            assigned[line] = role
        if self.device_name and (not self.device_name.isascii() or not all(32<=ord(c)<127 for c in self.device_name)):raise CameraError('DeviceUserID使用可打印ASCII名称，字节长度以设备读回为准。')
        return self


def config_dict(settings):
    unused = LEGACY_LINE_PLANNING_FIELDS
    if settings.kind == 'line':
        unused |= {'height_override', 'vertical_margin_percent', 'image_vertical_margin_mm'}
    data = {key: value for key, value in asdict(settings).items() if key not in unused}
    width = settings.measured_product_width_px
    if isinstance(width, float) and width.is_integer():
        data['measured_product_width_px'] = int(width)
    if settings.encoder_resolution or settings.encoder_input_multiplier:
        data['encoder_counts_per_cycle'] = settings.effective_encoder_count
    else:
        data.pop('encoder_resolution')
        data.pop('encoder_input_multiplier')
    return {'schema': SCHEMA, **data}


def uses_encoder(settings):
    return settings.line_source=='EncoderModuleOut' or (settings.line_source=='FrequencyConverter' and settings.converter_input_source=='EncoderModuleOut')


def line_inputs(settings):
    if uses_encoder(settings):return [settings.encoder_line]+([] if settings.encoder_source_b=='NA' else [settings.encoder_source_b])
    source=settings.converter_input_source if settings.line_source=='FrequencyConverter' else settings.line_source
    return [source] if re.fullmatch(r'Line\d+',source) else []


def workflow_settings():
    """Offline line-scan example with automatic device factor selection."""
    return CameraSettings(camera_model_id='MV-CL024-91GC',sensor_width=2048,sensor_height=3,
        focal_length_mm=12,pixel_pitch_um=7,precision_source='optics',
        framing_source='material',horizontal_margin_percent=10,vertical_margin_percent=2,target_width_mm=200,target_length_mm=400,
        pixel_format='',gain=0,products_per_minute=300,auto_frequency=True)


def reference_settings():
    path = RESOURCE_ROOT / 'assets' / 'camera-reference-cl024-91gm.json'
    return settings_from_dict(json.loads(path.read_text(encoding='utf-8-sig')))


def legacy_encoder_count(values):
    """Convert the old three-field encoder input when it represents whole pulses."""
    fields = ('ppr', 'edge_factor', 'encoder_revs')
    counts = [values.get(key) for key in fields]
    limit = MAX_ENCODER_COUNT
    if not all(type(count) in (int, float) and 0 < count <= limit for count in counts):
        return None
    total = math.prod(counts)
    return int(total) if 1 <= total <= limit and total == int(total) else None


def migrated_encoder_fields(values):
    """Keep the old pulse total and restore the two inputs when possible."""
    if {'encoder_counts_per_cycle', 'encoder_resolution', 'encoder_input_multiplier'} & values.keys():
        return {}
    count = legacy_encoder_count(values)
    if count is None:
        return {}
    result = {'encoder_counts_per_cycle': count}
    resolution = values['ppr']
    multiplier = values['edge_factor'] * values['encoder_revs']
    if resolution == int(resolution) and multiplier == int(multiplier):
        result.update(encoder_resolution=int(resolution), encoder_input_multiplier=int(multiplier))
    return result


def encoder_inputs_from_count(count):
    return DEFAULT_ENCODER_INPUTS if count == math.prod(DEFAULT_ENCODER_INPUTS) else (count, 1)


def settings_from_dict(value):
    if not isinstance(value,dict) or value.get('schema') not in (SCHEMA,'vt-camera-config/1'):raise CameraError('相机配置格式应为'+SCHEMA)
    allowed={f.name for f in fields(CameraSettings)}
    if value['schema']=='vt-camera-config/1':
        legacy={'product_pitch_mm','image_top_margin_mm','image_bottom_margin_mm','allow_overheight'}
        added={'line_source','line_y_source','calibration_length_mm','calibration_rows','image_horizontal_margin_mm','image_vertical_margin_mm','optics_direction','camera_model_id','optics_method','principal_plane_offset_mm','auto_frequency','encoder_travel_mm_per_rev','frequency_tolerance_percent','framing_source','horizontal_margin_percent','vertical_margin_percent','frequency_strategy','height_rounding','cycle_idle_lines','cycle_travel_mm'}
        added.update(('frame_height_mode','measured_product_width_px','measured_product_rows','line_height_reference',
                      'encoder_counts_per_cycle','encoder_resolution','encoder_input_multiplier'))
        if set(value)-(allowed-added)-legacy-{'schema'}:raise CameraError('旧相机配置含未知字段。')
        def old_number(key,default,positive=False):
            number=value.get(key,default)
            if type(number) not in (int,float) or not math.isfinite(number) or (number<=0 if positive else number<0):raise CameraError('旧相机配置的'+key+'数值无效。')
            return number
        migrated={k:v for k,v in value.items() if k in allowed}
        migrated['image_vertical_margin_mm']=old_number('image_top_margin_mm',0)+old_number('image_bottom_margin_mm',0)
        settings=CameraSettings(**migrated).validate()
        if settings.kind=='line':
            settings = replace(settings, **migrated_encoder_fields(migrated))
            cycle=settings.ppr*settings.edge_factor*settings.encoder_revs*settings.multiplier/(settings.pre_divider*settings.post_divider)
            settings.y_mm_per_px=old_number('product_pitch_mm',300,True)/cycle
            settings.line_y_source='legacy'
        return settings.validate()
    if set(value)-allowed-{'schema'}:raise CameraError('相机配置含未知字段。')
    active = {k:v for k,v in value.items() if k in allowed and k not in LEGACY_LINE_PLANNING_FIELDS}
    active.update(migrated_encoder_fields(value))
    return CameraSettings(**active).validate()


def node(key,kind,value,selectors=None):
    return {'key':key,'kind':kind,'value':value,'selectors':selectors or {}}


def node_id(entry):return json.dumps([entry.get('selectors',{}),entry['key']],sort_keys=True,ensure_ascii=False)


def fingerprint(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def _target_fov(s):
    if s.kind == 'line':
        width = (s.target_width_mm + s.image_horizontal_margin_mm if s.framing_source == 'legacy'
                 else s.target_width_mm * (1 + s.horizontal_margin_percent / 100))
        return width, s.target_length_mm
    if s.framing_source!='legacy':
        return (s.target_width_mm*(1+s.horizontal_margin_percent/100),
                s.target_length_mm*(1+s.vertical_margin_percent/100) if s.vertical_margin_percent>=0
                else s.target_length_mm+s.image_vertical_margin_mm)
    return s.target_width_mm+s.image_horizontal_margin_mm,s.target_length_mm+s.image_vertical_margin_mm


def _material_pitch(s):
    width,height=_target_fov(s)
    acquisition_width = s.width_override if s.kind == 'line' and s.width_override else s.sensor_width
    pitch=width/acquisition_width
    if s.kind=='area':
        pitch=max(pitch,height/s.sensor_height)
    return pitch


def _line_frame_height(target_height, capability):
    """Use the target height, rounded down only when required by the camera."""
    minimum = max(1, int(capability.get('min', 1)))
    # If a node starts at zero, the step still aligns to zero. A Height of zero remains invalid.
    step_origin = int(capability.get('min', 0))
    increment = max(1, int(capability.get('inc', 1)))
    maximum_height = min(target_height, capability.get('max', target_height))
    height = step_origin + (maximum_height - step_origin) // increment * increment
    return int(height) if height >= minimum else None


def calculate(settings, limits=None):
    """Convert workstation measurements into a camera plan without touching the device."""
    s = settings.validate()
    limits = limits or {}
    warnings = []
    blocking = []
    area = s.kind == 'area'
    area_by_distance=area and s.framing_source=='distance'
    frame_enabled=not area or s.frame_trigger_enabled
    software_frame=area and s.frame_line=='Software'
    model=model_preset(s.camera_model_id) or {}
    cs050=area and model.get('reference_fps') is not None
    horizontal_pitch=s.fov_width_mm/s.sensor_width if s.precision_source=='fov' else s.x_mm_per_px
    if s.precision_source=='optics':
        horizontal_pitch=s.x_mm_per_px if s.optics_direction=='precision_to_wd' else s.pixel_pitch_um/1000*s.working_distance_mm/s.focal_length_mm
        if s.optics_method=='thin_lens':
            if s.optics_direction=='wd_to_precision':horizontal_pitch=s.pixel_pitch_um/1000*(s.working_distance_mm+s.principal_plane_offset_mm-s.focal_length_mm)/s.focal_length_mm
            warnings.append('薄透镜近轴模型，物距从前主平面计；主平面未知、畸变及对焦变化须用实测视野校准，不是测量精度保证。')
        else:warnings.append('镜头参数为远距近似估算，请用实测视野校准；线扫Y精度仍由编码器决定。' if s.kind=='line' else '镜头参数按方形像元作远距近似估算，请用实测视野校准。')
    target_width_mm,target_length_mm=_target_fov(s)
    if s.framing_source=='material':horizontal_pitch=_material_pitch(s)
    elif s.framing_source=='distance':
        object_distance=s.working_distance_mm+(s.principal_plane_offset_mm-s.focal_length_mm if s.optics_method=='thin_lens' else 0)
        if object_distance<=0:raise CameraError('工作距离及主平面偏移不能形成有效视野。')
        horizontal_pitch=s.pixel_pitch_um/1000*object_distance/s.focal_length_mm
    frame_width = s.width_override if not area and s.width_override else s.sensor_width
    optical_fov_width = horizontal_pitch * frame_width
    if s.framing_source == 'distance':
        target_width_mm = optical_fov_width

    if area:
        line_pitch = (s.fov_height_mm / s.sensor_height
                      if s.precision_source == 'fov' else s.y_mm_per_px)
        if s.precision_source == 'optics' or s.framing_source != 'legacy':
            line_pitch = horizontal_pitch
        if area_by_distance:
            target_length_mm = line_pitch * s.sensor_height
    else:
        # 相机实拍的纵向精度由行触发决定。此值仅用于方形像素覆盖示意。
        line_pitch = horizontal_pitch

    converter = not area and s.line_source == 'FrequencyConverter'
    if converter and s.converter_input_source == 'NA':
        blocking.append('分频器输入源为NA，不能生成有效行触发。')
    rate = int(s.line_rate_override)
    if not area and s.limit_line_rate:
        if rate < 1:
            blocking.append('启用手动行频时请填写行频上限。')
        elif s.exposure_us >= 1_000_000 / rate:
            blocking.append('曝光时间必须小于手动行频对应的行周期。')

    product_rows = math.ceil(s.target_length_mm / line_pitch - 1e-10)
    product_columns = math.ceil(s.target_width_mm / horizontal_pitch - 1e-10)
    physical_width = s.target_width_mm if area_by_distance else target_width_mm
    if not area and s.framing_source != 'legacy':
        minimum_width = product_columns
    else:
        minimum_width = math.ceil(physical_width / horizontal_pitch - 1e-10)

    full_area = area and s.framing_source != 'legacy'
    default_width = s.sensor_width if s.framing_source != 'legacy' else minimum_width

    def align(value, key, up=True):
        capability = limits.get(key, {})
        minimum = capability.get('min', 0)
        step = max(1, capability.get('inc', 1))
        round_steps = math.ceil if up else math.floor
        return int(minimum + round_steps((value - minimum) / step) * step)

    width = s.width_override or align(default_width, 'Width', not full_area)
    product_aspect_ratio = s.target_length_mm / s.target_width_mm
    theoretical_height = None
    product_width_px = None
    frequency_solution = None
    input_count = None
    cycle_output = None
    planned_factors = (s.pre_divider, s.multiplier, s.post_divider)
    if area:
        background_rows = math.ceil((target_length_mm - s.target_length_mm) / line_pitch - 1e-10)
        if area_by_distance:
            minimum_height = product_rows
        elif s.framing_source != 'legacy' and s.vertical_margin_percent >= 0:
            minimum_height = math.ceil(target_length_mm / line_pitch - 1e-10)
        else:
            minimum_height = product_rows + background_rows
        default_height = s.sensor_height if full_area else minimum_height
        height = s.height_override or align(default_height, 'Height', not full_area)
    else:
        # Use the product's columns, excluding the surrounding field of view.
        product_width_px = s.measured_product_width_px or s.target_width_mm / horizontal_pitch
        unrounded_height = product_width_px * product_aspect_ratio
        theoretical_height = math.floor(unrounded_height)
        height = _line_frame_height(theoretical_height, limits.get('Height', {}))
        product_columns = math.ceil(product_width_px - 1e-10)
        product_rows = math.ceil(unrounded_height - 1e-9)
        minimum_width = max(minimum_width, product_columns)
        minimum_height = height
        background_rows = max(0, height - product_rows) if height is not None else None
        if height is None:
            blocking.append(f'目标图高 {theoretical_height} 行没有可用的取图高度，请核对材料尺寸、像素宽度和相机范围。')
        if converter:
            from camera_frequency import cycle_output_count, solve_cycle_output
            input_count = s.effective_encoder_count
            if s.auto_frequency and theoretical_height > 0:
                try:
                    frequency_solution = solve_cycle_output(input_count, theoretical_height, limits)
                except CameraError as exc:
                    blocking.append(str(exc))
                else:
                    planned_factors = tuple(frequency_solution[key] for key in ('pre_divider', 'multiplier', 'post_divider'))
            pre, mul, post = planned_factors
            cycle_output = cycle_output_count(input_count, post, pre, mul)
            if height is not None and cycle_output < height:
                blocking.append(f'每周期预计输出 {cycle_output} 个行触发，低于取图高度 {height} 行。')
            elif cycle_output < theoretical_height:
                warnings.append(f'每周期预计输出 {cycle_output} 个行触发，低于理论图高 {theoretical_height} 行。')
            elif 10 * cycle_output > 11 * theoretical_height and theoretical_height > 0:
                warnings.append(f'每周期预计输出 {cycle_output} 个行触发，超理论图高 10%，请核对实拍比例。')
    if s.framing_source!='legacy' and optical_fov_width<s.target_width_mm-1e-8:blocking.append('当前工作距离对应视野小于材料宽度。')
    offset_x=(s.sensor_width-width)//2 if s.centered_x else s.offset_x
    if s.centered_x:offset_x=align(offset_x,'OffsetX',False)
    if area and (minimum_width>s.sensor_width or minimum_height>s.sensor_height):
        blocking.append(f'当前全幅视野 {optical_fov_width:.1f} × {line_pitch*s.sensor_height:.1f} mm 不足以覆盖检测范围。')
    elif width < minimum_width or (area and height < minimum_height):
        blocking.append('当前取图 ROI 不足以覆盖所需检测范围。')
    if width>s.sensor_width or offset_x<0 or offset_x+width>s.sensor_width:blocking.append('X方向视野或ROI不足，需调整镜头/实测精度/检测宽度。')
    if area and (height+s.offset_y>s.sensor_height):blocking.append('面阵Y方向视野不足或ROI越界。')
    aspect = 100 * (line_pitch / horizontal_pitch - 1)
    if abs(aspect) > s.square_tolerance_percent:
        text = 'X/Y精度差异 ' + format(aspect, '.2f') + '%，请核对实际成像。'
        (blocking if s.require_square else warnings).append(text)

    if area:
        if s.exposure_us>60_000_000/s.products_per_minute:blocking.append('曝光时间超过产品帧周期。')
        if cs050:
            selector=preferred_frame_selector(s.camera_model_id,'area')
            allowed_sources=(*model['frame_inputs'],'Software') if model.get('software_frame_trigger') else model['frame_inputs']
            if model.get('field_reference') and not model['color'] and s.pixel_format and not s.pixel_format.startswith('Mono'):
                blocking.append(f"{model['model']} 使用黑白像素格式，请选择 Mono8 等 Mono 格式。")
            if s.frame_selector!=selector or (frame_enabled and s.frame_line not in allowed_sources):
                blocking.append(f"CS050 帧触发请选择 {selector}，支持的信号源为 {' / '.join(allowed_sources)}。")
            if any(enabled and line not in model['output_lines'] for enabled,line in
                   ((s.output0_enabled,s.output0_line),(s.output4_enabled,s.output4_line))):
                blocking.append('CS050 输出线路请选择 Line1 或 Line2。')
            if any(line not in (*model['frame_inputs'],*model['output_lines']) for line in s.line_inverters):
                blocking.append('CS050 线路反转请选择 Line0、Line1 或 Line2。')
            if s.products_per_minute/60>model['reference_fps']:
                warnings.append(f"所需帧率超过 {model['model']} 的全幅 8 位参考值 {model['reference_fps']:.1f} fps，请按实际 ROI、像素格式和带宽核对。")
    entries=[node('OffsetX','int',offset_x),node('Width','int',width)]
    if height is not None:entries.append(node('Height','int',height))
    entries.extend([node('AcquisitionMode','enum','Continuous'),node('ExposureMode','enum','Timed',{'TriggerSelector':'LineStart'} if s.kind=='line' else {})])
    if frame_enabled and s.frame_selector=='FrameBurstStart':entries.append(node('AcquisitionBurstFrameCount','int',1,{'TriggerSelector':s.frame_selector}))
    if s.kind=='area':entries.append(node('OffsetY','int',s.offset_y))
    if s.pixel_format:entries.append(node('PixelFormat','enum',s.pixel_format))
    for key in ('ExposureAuto','GainAuto'):
        entry=node(key,'enum','Off');entry['optional']=True;entries.append(entry)
    entries.extend([node('ReverseX','bool',s.reverse_x),node('ExposureTime','float',s.exposure_us),node('Gain','float',s.gain)])
    if s.digital_shift>=0:entries.extend([node('DigitalShiftEnable','bool',True),node('DigitalShift','int',s.digital_shift)])
    if s.preamp_gain:entries.append(node('PreampGain','enum',s.preamp_gain))
    if s.compression:entries.append(node('ImageCompressionMode','enum',s.compression))
    if s.black_level>=0:entries.extend([node('BlackLevelEnable','bool',True),node('BlackLevel','float',s.black_level)])
    if s.device_name:entries.append(node('DeviceUserID','string',s.device_name))
    frame={'TriggerSelector':s.frame_selector}
    if frame_enabled:
        entries.append(node('TriggerSource','enum',s.frame_line,frame))
        if not software_frame:entries.append(node('TriggerActivation','enum',s.frame_edge,frame))
        if area and s.frame_delay_us>=0:entries.append(node('TriggerDelay','float',s.frame_delay_us,frame))
    entries.append(node('TriggerMode','enum','On' if frame_enabled else 'Off',frame))
    input_lines=[(s.frame_line,s.z_debounce_ns)] if frame_enabled and not software_frame else []
    if not area:input_lines.extend((line,s.a_debounce_ns) for line in line_inputs(s))
    for line,debounce in input_lines:
        context={'LineSelector':line};entry=node('LineMode','enum','Input',context)
        if cs050 and line=='Line0':
            entry['optional']=True
        entries.append(entry)
        if not cs050:
            if s.input_format:entries.append(node('LineFormat','enum',s.input_format,context))
            entries.append(node('LineDebouncerTimeNs','int',debounce,context))
    if s.kind=='line':
        tdi=node('TDIMode','enum','Line_1');tdi['optional']=True;entries.append(tdi)
        if uses_encoder(s):entries.extend([node('EncoderSourceA','enum',s.encoder_line),node('EncoderSourceB','enum',s.encoder_source_b),
            node('EncoderOutputMode','enum',s.encoder_output_mode),node('EncoderCounterMode','enum',s.encoder_counter_mode),
            ])
        entries.append(node('AcquisitionLineRateEnable','bool',s.limit_line_rate))
        if converter:entries.extend([node('InputSource','enum',s.converter_input_source),node('SignalAlignment','enum',s.converter_alignment or s.line_edge)])
        if converter:
            entries.extend(node(key, 'int', value) for key, value in zip(
                ('PreDivider', 'Multiplier', 'PostDivider'), planned_factors))
        if s.limit_line_rate and rate > 0:entries.append(node('AcquisitionLineRate','int',int(rate)))
        context={'TriggerSelector':'LineStart'}
        entries.extend([node('TriggerSource','enum',s.line_source,context),node('TriggerActivation','enum',s.line_edge,context),node('TriggerMode','enum','On',context)])
    for enabled,line,source in ((s.output0_enabled,s.output0_line,s.output0_source),(s.output4_enabled,s.output4_line,s.output4_source)):
        if enabled:
            context={'LineSelector':line}
            area_strobe=model.get('strobe_outputs') and area
            mode=node('LineMode','enum','Output' if cs050 and not area_strobe else s.output_mode,context)
            if cs050 and line=='Line1':
                mode['optional']=True
            entries.extend([mode,node('LineSource','enum',source,context)])
            if area_strobe and s.output_mode=='Strobe':
                entries.append(node('StrobeEnable','bool',s.strobe_enable,context))
                if s.strobe_enable:
                    entries.append(node('StrobeLineDuration','int',s.strobe_duration_us,context))
                    for key,value in (('StrobeLineDelay',s.strobe_delay_us),('StrobeLinePreDelay',s.strobe_pre_delay_us)):
                        if value>=0:entries.append(node(key,'int',value,context))
            elif not cs050:
                # In Strobe mode the checkbox is written both ways; unchecking used to leave the camera's strobe on.
                # Output mode keeps its earlier rule (write only when checked) until a device shows otherwise.
                if s.output_mode=='Strobe' or s.strobe_enable:entries.append(node('StrobeEnable','bool',s.strobe_enable,context))
                if line==s.output4_line and s.output4_enabled:entries.append(node('StrobeLineDuration','int',s.strobe_duration_us,context))
    for line,inverted in sorted(s.line_inverters.items()):
        entries.append(node('LineInverter','bool',inverted,{'LineSelector':line}))
    if len({node_id(n) for n in entries})!=len(entries):raise CameraError('配置产生了重复或冲突节点。')
    working_distance = s.working_distance_mm
    if s.precision_source == 'optics' or s.framing_source != 'legacy':
        working_distance = horizontal_pitch * s.focal_length_mm / (s.pixel_pitch_um / 1000)
        if s.optics_method == 'thin_lens':
            working_distance += s.focal_length_mm - s.principal_plane_offset_mm
    lens = LENSES.get(model.get('lens_model'))
    if lens and s.pixel_pitch_um > 0 and s.focal_length_mm == lens['focal_length_mm']:
        # Check the farthest ROI corner relative to the sensor center, including off-center crops.
        x = max(abs(offset_x - s.sensor_width / 2), abs(offset_x + width - s.sensor_width / 2))
        y = max(abs(s.offset_y - s.sensor_height / 2),
                abs(s.offset_y + height - s.sensor_height / 2)) if area else 0
        image_circle = 2 * math.hypot(x, y) * s.pixel_pitch_um / 1000
        if image_circle > lens['image_circle_mm']:
            warnings.append(f"镜头像圈 {lens['image_circle_mm']:g} mm 小于当前 ROI 所需的 {image_circle:.2f} mm，请检查边缘照度。")
        if (s.precision_source == 'optics' or s.framing_source != 'legacy') and working_distance < lens['min_distance_mm']:
            warnings.append(f"工作距离低于镜头标称最近摄距 {lens['min_distance_mm']} mm，请检查现场对焦。")
    plan_settings = replace(s, pre_divider=planned_factors[0], multiplier=planned_factors[1], post_divider=planned_factors[2])
    return {'schema':'vt-camera-plan/1','settings':config_dict(plan_settings),'metrics':{
        'x_mm_per_px':horizontal_pitch,'y_mm_per_px':line_pitch,'fov_width_mm':optical_fov_width,'xy_difference_percent':aspect,
        'target_fov_width_mm':target_width_mm,'target_fov_height_mm':target_length_mm,
        'sensor_fov_height_mm':s.sensor_height*line_pitch if area else None,
        'coverage_width_mm':width*horizontal_pitch,'coverage_height_mm':height*line_pitch if height is not None else None,
        'product_aspect_ratio': product_aspect_ratio,
        'theoretical_image_height': theoretical_height,
        'height_reserve_lines': theoretical_height - height if theoretical_height is not None and height is not None else None,
        'reference_image_height': None,
        'product_image_width_px': product_width_px,
        'product_image_width_source': ('measured' if s.measured_product_width_px else 'optics') if not area else None,
        'target_product_rows': s.target_length_mm / horizontal_pitch,
        'working_distance_mm':working_distance,
        'sensor_active_width_mm':s.sensor_width*s.pixel_pitch_um/1000,
        'optical_magnification':s.pixel_pitch_um/1000/horizontal_pitch if s.pixel_pitch_um>0 else None,
        'optics_method':s.optics_method if s.precision_source=='optics' else s.precision_source,
        # Preserve the report keys used by older callers, without implying a predicted trigger rate.
        'frequency_solution': frequency_solution, 'frequency_pending': False, 'cycle_calibrated': False,
        'target_y_mm_per_px': line_pitch, 'y_sampling_error_percent': None,
        'input_counts_per_cycle': input_count, 'encoder_counts_per_mm': None, 'material_cycle_fraction': None,
        'material_encoder_counts': None, 'target_cycle_line_count': theoretical_height if converter else None,
        'cycle_idle_available': cycle_output - height if cycle_output is not None and height is not None else None,
        'cycle_travel_for_square_mm': None, 'actual_y_mm_per_px': None, 'actual_product_height_lines': None,
        'horizontal_margin_percent_actual':100*(optical_fov_width/s.target_width_mm-1),
        'vertical_margin_percent_actual':100*(s.sensor_height*line_pitch/s.target_length_mm-1) if area else None,
        'effective_counts_per_product': input_count, 'line_triggers_per_cycle': cycle_output, 'lines_per_product': cycle_output,
        'required_line_rate_hz': None, 'recommended_line_rate_hz': None,
        'product_height_lines':product_rows,'vertical_margin_lines':background_rows,'background_height_lines':max(0,height-product_rows) if height is not None else None,
        'material_width_px':product_columns,'material_height_px':product_rows,'material_pixel_count':product_columns*product_rows,
        'average_image_line_rate_hz': s.products_per_minute / 60 * height if area else None,
        'line_y_source': 'optical' if area else 'square',
        'square_pixel_product_lines':math.ceil(s.target_length_mm/horizontal_pitch-1e-10),'required_image_height':minimum_height,
        'width':width,'height':height,'offset_x':offset_x,'offset_y':s.offset_y if s.kind=='area' else 0,
        'motion_during_exposure_mm': None, 'frame_rate_hz': s.products_per_minute / 60 if area else None},
        'nodes':entries,'warnings':warnings,'blocking':blocking}


def _import_area_strobe(settings,line_nodes,outputs):
    active=[]
    for prefix,line in zip(('output0','output4'),outputs):
        values=line_nodes.get(line,{})
        if 'LineMode' not in values:continue
        enabled=values['LineMode'] in ('Strobe','Output')
        setattr(settings,prefix+'_line',line)
        setattr(settings,prefix+'_enabled',enabled)
        if enabled:
            if 'LineSource' in values:setattr(settings,prefix+'_source',values['LineSource'])
            active.append(values)
    for key,field,convert in (
        ('LineMode','output_mode',str),('StrobeEnable','strobe_enable',lambda value:bool(int(value))),
        ('StrobeLineDuration','strobe_duration_us',int),('StrobeLineDelay','strobe_delay_us',int),
        ('StrobeLinePreDelay','strobe_pre_delay_us',int),
    ):
        recorded={convert(values[key]) for values in active if key in values}
        if len(recorded)>1:raise CameraError(f'MFS 两路输出的 {key} 不同，当前面阵表单使用共同设置。')
        if recorded:setattr(settings,field,recorded.pop())


def import_mfs_text(text,current=None):
    """Read ordered GenApi persistence rows, never execute or load them into a camera."""
    if len(text)>1_000_000:raise CameraError('MFS文件超过1MB。')
    settings=CameraSettings(**asdict(current or CameraSettings()));selectors={};values={};line_nodes={}
    profile=model_preset(settings.camera_model_id) or {}
    for raw in text.splitlines():
        line=raw.strip()
        if not line or line.startswith('#'):continue
        parts=line.split(None,1)
        if len(parts)!=2:raise CameraError('不是支持的GenApi文本MFS格式。')
        key,value=parts
        if key in ('TriggerSelector','LineSelector'):selectors[key]=value;continue
        values[(tuple(sorted(selectors.items())) if key.startswith(('Trigger','Line','Strobe')) else (),key)]=value
    if not values:raise CameraError('MFS没有可读取的参数。')
    plain={key:value for (context,key),value in values.items() if not context}
    mapping={'Width':('width_override',int),'Height':('height_override',int),'OffsetX':('offset_x',int),
        'OffsetY':('offset_y',int),'ExposureTime':('exposure_us',float),'Gain':('gain',float),
        'PreDivider':('pre_divider',int),'Multiplier':('multiplier',int),'PostDivider':('post_divider',int),
        'PixelFormat':('pixel_format',str),'ImageCompressionMode':('compression',str),'DeviceUserID':('device_name',str),
        'AcquisitionLineRate':('line_rate_override',float),'PreampGain':('preamp_gain',str),
        'EncoderSourceB':('encoder_source_b',str),'EncoderOutputMode':('encoder_output_mode',str),
        'EncoderCounterMode':('encoder_counter_mode',str),'InputSource':('converter_input_source',str),'SignalAlignment':('converter_alignment',str)}
    try:
        for key,(field,convert) in mapping.items():
            if key in plain:setattr(settings,field,convert(plain[key]))
        if settings.kind == 'line' and all(key in plain for key in ('PreDivider', 'Multiplier', 'PostDivider')):
            settings.auto_frequency = False
        if 'OffsetX' in plain:settings.centered_x=False
        if 'AcquisitionLineRateEnable' in plain:settings.limit_line_rate=plain['AcquisitionLineRateEnable'].lower() in ('1','true')
        if 'ReverseX' in plain:settings.reverse_x=plain['ReverseX'].lower() in ('1','true')
        for (context,key),value in values.items():
            context=dict(context);trigger=context.get('TriggerSelector')
            if key=='LineInverter' and 'LineSelector' in context:
                token=value.lower()
                if token not in ('0','1','false','true'):raise ValueError('Invalid LineInverter')
                settings.line_inverters[context['LineSelector']]=token in ('1','true')
            if profile.get('strobe_outputs') and 'LineSelector' in context and key.startswith(('Line','Strobe')):
                line_nodes.setdefault(context['LineSelector'],{})[key]=value
            if key in ('TriggerSource','TriggerActivation','TriggerMode','TriggerDelay') and trigger in ('FrameStart','FrameBurstStart'):
                settings.frame_selector=trigger
                if key=='TriggerSource':settings.frame_line=value
                elif key=='TriggerActivation':settings.frame_edge=value
                elif key=='TriggerMode' and settings.kind=='area' and value in ('On','Off'):
                    settings.frame_trigger_enabled=value=='On'
                elif key=='TriggerDelay' and profile.get('software_frame_trigger'):settings.frame_delay_us=float(value)
            elif trigger=='LineStart':
                if key=='TriggerActivation':settings.line_edge=value
                elif key=='TriggerSource':settings.line_source=value
        if 'EncoderSourceA' in plain:settings.encoder_line=plain['EncoderSourceA']
        if profile.get('strobe_outputs'):
            _import_area_strobe(settings,line_nodes,profile['output_lines'])
            if plain.get('BlackLevelEnable')=='1' and 'BlackLevel' in plain:settings.black_level=float(plain['BlackLevel'])
    except ValueError as exc:raise CameraError('MFS中的数值格式无效。') from exc
    return settings.validate(),len(values)
