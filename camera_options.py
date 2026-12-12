"""Reference presets and display labels; SDK values are never translated."""
def model_identity(model):
    """Ignore display whitespace/case, never drop hardware version or suffixes."""
    return ' '.join(str(model or '').split()).casefold()


def model_preset(model):
    return next((p for p in PRESETS.values() if model_identity(p['model'])==model_identity(model)),None)


def preferred_frame_selector(model, kind):
    if kind=='line':
        return 'FrameBurstStart'
    return (model_preset(model) or {}).get('frame_selector','FrameStart')


CS050_FIELD_CAMERA={
    'kind':'area','sensor_width':2448,'sensor_height':2048,'pixel_pitch_um':3.45,
    'frame_inputs':('Line0','Line2'),'output_lines':('Line1','Line2'),
    'reference_fps':23.0,'reference_exposure_us':45,'frame_selector':'FrameBurstStart',
    'software_frame_trigger':True,'strobe_outputs':True,'field_reference':True,
}


PRESETS={
    'line2k':{'kind':'line','sensor_width':2048,'sensor_height':2,'pixel_pitch_um':7.0,'model':'MV-CL024-91GM','color':False,'id':9570},
    'line2k_color':{'kind':'line','sensor_width':2048,'sensor_height':3,'pixel_pitch_um':7.0,'model':'MV-CL024-91GC','color':True,'id':9576},
    'line4k':{'kind':'line','sensor_width':4096,'sensor_height':2,'pixel_pitch_um':7.0,'model':'MV-CL042-91GM','color':False,'id':7996},
    'line4k_color':{'kind':'line','sensor_width':4096,'sensor_height':2,'pixel_pitch_um':7.0,'model':'MV-CL042-91GC','color':True,'id':7997},
    'area5mp':{'kind':'area','sensor_width':2448,'sensor_height':2048,'pixel_pitch_um':3.45,'model':'MV-CS050-60GM V5','color':False,'id':12568,
              'frame_inputs':('Line0','Line2'),'output_lines':('Line1','Line2'),'reference_fps':24.4,'reference_exposure_us':45},
    'area5mp_color':{'kind':'area','sensor_width':2448,'sensor_height':2048,'pixel_pitch_um':3.45,'model':'MV-CS050-60GC V5','color':True,'id':12567,
                    'frame_inputs':('Line0','Line2'),'output_lines':('Line1','Line2'),'reference_fps':24.4,'reference_exposure_us':45},
    'area5mp_standard':{**CS050_FIELD_CAMERA,'model':'MV-CS050-60GM','color':False,'id':6571,'field_pixel_format':'Mono8',
                       'source':'https://www.hikrobotics.com/en/machinevision/productdetail/?id=6571'},
    'area5mp_standard_color':{**CS050_FIELD_CAMERA,'model':'MV-CS050-60GC','color':True,'id':6572,'field_pixel_format':'BayerGR8',
                             'source':'https://www.hikrobotics.com/en/machinevision/productdetail/?id=6572'},
}
for _p in PRESETS.values():
    _p['zh']=_p['model']+' · '+('彩色' if _p['color'] else '黑白')
    _p['en']=_p['model']+' · '+('Color' if _p['color'] else 'Mono')
    _p.setdefault('source','https://www.hikrobotics.com/cn/machinevision/productdetail/?id='+str(_p['id']))

# Fixed pairings are supplied by the operator; never infer them from model order.
LENSES={
    'MVL-AF2524M-M42':{'focal_length_mm':25.0,'image_circle_mm':29.0,'min_distance_mm':150,
        'source':'https://www.hikrobotics.com/cn2/source/vision/document/2023/9/5/MVL-AF2524M-M42_20230808.pdf'},
    'MVL-KF1228M-12MP':{'focal_length_mm':12.0,'image_circle_mm':17.6,'min_distance_mm':100,
        'source':'https://www.hikrobotics.com/en2/source/vision/document/2023/9/19/MVL-KF1228M-12MP_datasheet_20221024.pdf'},
    'MVL-HF0628M-6MPE':{'focal_length_mm':6.0,'image_circle_mm':9.0,'min_distance_mm':100,
        'source':'https://www.hikrobotics.com/en2/source/vision/document/2023/9/19/MVL-HF0628M-6MPE_datasheet_20221022.pdf'},
}
for _key,_p in PRESETS.items():
    _p['lens_model']='MVL-KF1228M-12MP' if _key.startswith('line2k') else ('MVL-AF2524M-M42' if _key.startswith('line4k') else 'MVL-HF0628M-6MPE')
    _p['focal_length_mm']=LENSES[_p['lens_model']]['focal_length_mm']

LABELS={
    'line':('线扫','Line scan'),'area':('面阵','Area scan'),
    'FrequencyConverter':('频率转换器输出','Frequency converter output'),
    'EncoderModuleOut':('编码器模块输出','Encoder module output'),
    'Software':('软触发','Software trigger'),
    'NA':('未连接','Not connected'),
    'AnyDirection':('任意方向','Any direction'),'ForwardOnly':('仅正方向','Forward only'),
    'BackwardOnly':('仅反方向','Backward only'),'IgnoreDirection':('忽略方向','Ignore direction'),
    'FollowDirection':('遵循方向','Follow direction'),'BackwardDirection':('反方向','Reverse direction'),
    'material':('材料宽度 → 工作距离','Material → distance'),
    'distance':('工作距离 → 视野','Distance → FOV'),
    'cycle':('按实测周期走料匹配Y','Measured cycle travel'),
    'full_cycle':('整周期（前沿到前沿）','Full cycle (edge to edge)'),
    'product':('产品及前后留白','Product and margins'),
    'pitch':('按实测走料匹配Y精度','Measured sampling pitch'),
    'quick':('快速估算','Quick estimate'),'thin_lens':('专业计算','Professional'),
    'custom':('自定义 / 已连接设备','Custom / connected device'),
    'wd_to_precision':('工作距离 → 精度','Distance → precision'),
    'precision_to_wd':('精度 → 工作距离','Precision → distance'),
    'fov':('沿用实测视野','Measured field of view'),
    'precision':('已知精度','Known precision'),
    'optics':('镜头估算','Lens estimate'),
    'calibration':('产品实测标定','Product calibration'),
    'square':('方形像素规划','Square-pixel planning'),
    'legacy':('旧配置换算 · 待确认','Legacy value · confirm'),
    'RisingEdge':('上升沿','Rising edge'),'FallingEdge':('下降沿','Falling edge'),
    'Differential':('差分','Differential'),'Strobe':('频闪','Strobe'),'Output':('输出','Output'),
    'Off':('关闭','Off'),'On':('开启','On'),'':('保持设备当前值','Keep current'),
    'AcquisitionStartActive':('采集开始有效','AcquisitionStartActive'),
    'AcquisitionStopActive':('采集停止有效','AcquisitionStopActive'),
    'CounterActive':('计数器有效','CounterActive'),'ExposureActive':('曝光有效','ExposureActive'),
    'ExposureEndActive':('曝光结束有效','ExposureEndActive'),
    'ExposureStartActive':('曝光开始有效','ExposureStartActive'),
    'FrameBurstEndActive':('帧突发结束有效','FrameBurstEndActive'),
    'FrameBurstStartActive':('帧突发开始有效','FrameBurstStartActive'),
    'HardTriggerActive':('硬触发有效','HardTriggerActive'),
    'SoftTriggerActive':('软触发有效','SoftTriggerActive'),'TimerActive':('计时器有效','TimerActive'),
}

FIELD_LABELS={
    'line_inverters':'Line inversion',
    'encoder_resolution':'Encoder resolution','encoder_input_multiplier':'Input multiplier',
    'framing_source':'Framing','horizontal_margin_percent':'Horizontal margin','vertical_margin_percent':'Vertical margin',
    'cycle_idle_lines':'Min. cycle idle','height_rounding':'Height rounding',
    'cycle_travel_mm':'Measured Z-cycle travel','frequency_strategy':'Frequency strategy',
    'frame_height_mode':'Line scan coverage','measured_product_width_px':'Product width in original',
    'measured_product_rows':'Product height in original',
    'target_width_mm':'Product width','target_length_mm':'Product length',
    'working_distance_mm':'Working distance','focal_length_mm':'Focal length',
    'pixel_pitch_um':'Pixel pitch','x_mm_per_px':'Pixel precision',
    'image_horizontal_margin_mm':'Horizontal margin','image_vertical_margin_mm':'Vertical background',
    'frame_line':'Frame trigger','frame_trigger_enabled':'Enable frame trigger','frame_delay_us':'Frame trigger delay','encoder_line':'Encoder A input','frame_selector':'Trigger selector',
    'frame_edge':'Frame trigger edge','line_edge':'Line trigger edge','input_format':'Input format',
    'encoder_source_b':'Encoder B input','encoder_output_mode':'Encoder output direction',
    'encoder_counter_mode':'Encoder count direction','converter_input_source':'Converter input source',
    'converter_alignment':'Converter signal alignment',
    'a_debounce_ns':'A debouncer','z_debounce_ns':'Frame debouncer','output0_enabled':'Enable output 1',
    'output4_enabled':'Enable output 2','output0_line':'Output 1 line','output4_line':'Output 2 line',
    'output0_source':'Output 1 source','output4_source':'Output 2 source','output_mode':'Output mode',
    'strobe_delay_us':'Strobe delay','strobe_pre_delay_us':'Strobe pre-delay',
    'strobe_enable':'Strobe enable','strobe_duration_us':'Output 2 duration','exposure_us':'Exposure',
    'gain':'Gain','pixel_format':'Pixel format','compression':'HB compression','line_y_source':'Line Y source',
    'y_mm_per_px':'Y precision','sensor_width':'Sensor width','sensor_height':'Sensor height',
    'fov_width_mm':'Full X field of view','fov_height_mm':'Full Y field of view',
    'calibration_length_mm':'Calibration length','calibration_rows':'Product rows in image',
    'precision_source':'Precision source','optics_direction':'Calculation direction',
}


def option_label(value,language='zh'):
    if value in PRESETS:return PRESETS[value]['en' if language=='en' else 'zh']
    pair=LABELS.get(value)
    return pair[1 if language=='en' else 0] if pair else str(value)
