"""Build a SolidWorks assembly and its deliverables from the station canvas."""
from pathlib import Path
import json
import math
import re
import shutil
from zipfile import ZipFile

import numpy as np
from PIL import Image

from station_diagram import MAX_SIZE, rotate_point, validate_diagram

NATIVE_LIBRARY = Path(__file__).resolve().parent / 'assets/station-cad/cv1-parts.zip'
SHEET_FORMAT = NATIVE_LIBRARY.with_name('installation-a4.slddrt')
# SolidWorks front view uses X to the right and Y up. Its Z faces the viewer.
STATION_TO_SW = np.array(((1, 0, 0), (0, 0, -1), (0, 1, 0)), dtype=float)
IDENTITY = np.eye(3)
COLORS = {'camera': '315c84', 'bar': 'bb7122', 'ring': 'bb7122', 'backlight': 'ac7841',
          'material': '318b77', 'roller': '8e9bae', 'mount': '716295',
          'guide': '527e9a', 'base': '647993'}
NATIVE_TYPES = {'.sldprt': 1, '.sldasm': 2}


class StationExportError(RuntimeError):
    pass


def _read(obj, name, *args):
    value = getattr(obj, name)
    return value(*args) if callable(value) and not hasattr(value, '_oleobj_') else value


def _out_int():
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_I4 | pythoncom.VT_BYREF, 0)


def _variant_array(values):
    import pythoncom
    from win32com.client import VARIANT
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, tuple(float(value) for value in values))


def _save(doc, path, options=1):
    import pythoncom
    from win32com.client import VARIANT
    errors, warnings = _out_int(), _out_int()
    ok = doc.Extension.SaveAs(str(path), 0, options, VARIANT(pythoncom.VT_DISPATCH, None), errors, warnings)
    if not ok or errors.value or not path.is_file() or not path.stat().st_size:
        raise StationExportError(f'保存「{path.name}」失败（SolidWorks {errors.value}）。')


def _activate(sw, doc):
    errors = _out_int()
    if not sw.ActivateDoc3(_read(doc, 'GetTitle'), False, 2, errors):
        raise StationExportError(f'SolidWorks 无法激活「{_read(doc, "GetTitle")}」（{errors.value}）。')


def _open(sw, path, options=3, config=''):
    errors, warnings = _out_int(), _out_int()
    doc = sw.OpenDoc6(str(path), NATIVE_TYPES[path.suffix.lower()], options, config, errors, warnings)
    if not doc or Path(_read(doc, 'GetPathName')).resolve() != path.resolve():
        raise StationExportError(f'无法打开「{path.name}」（SolidWorks {errors.value}）。请检查是否有同名文件已打开。')
    return doc


def _native_mesh(doc, extension):
    """Read visible native geometry, in the source document's metre coordinates."""
    import pythoncom
    from win32com.client import VARIANT

    def triangles(bodies):
        for body in bodies or ():
            for face in _read(body, 'GetFaces') or ():
                points = face.GetTessTriangles(True)
                if points:
                    yield np.asarray(points, dtype=float).reshape(-1, 3, 3)

    def walk(component):
        if _read(component, 'GetSuppression') == 0 or component.IsHidden(False):
            return
        if Path(_read(component, 'GetPathName')).suffix.lower() == '.sldasm':
            for child in _read(component, 'GetChildren') or ():
                yield from walk(child)
        else:
            info = VARIANT(pythoncom.VT_VARIANT | pythoncom.VT_BYREF, None)
            pose = _read(component.Transform2, 'ArrayData')
            for surface in triangles(component.GetBodies3(-1, info)):
                yield surface @ np.reshape(pose[:9], (3, 3)) * pose[12] + pose[9:12]

    if extension == '.sldprt':
        yield from triangles(doc.GetBodies2(-1, True))
    else:
        root = doc.ConfigurationManager.ActiveConfiguration.GetRootComponent3(True)
        for child in _read(root, 'GetChildren') or ():
            yield from walk(child)


def inspect_native_part(path, kind, config=''):
    """Read a reusable SolidWorks part or subassembly without modifying its files."""
    import pythoncom
    from win32com.client import dynamic
    from station_cad import CadModel

    path = Path(path).resolve()
    if not path.is_file() or path.suffix.lower() not in NATIVE_TYPES:
        raise StationExportError(f'找不到 SolidWorks 部件「{path.name}」。')
    pythoncom.CoInitialize()
    try:
        sw = dynamic.Dispatch('SldWorks.Application')
        sw.Visible = True
        was_open = any(Path(_read(doc, 'GetPathName')) == path for doc in (_read(sw, 'GetDocuments') or ()))
        doc = _open(sw, path, config=config)
        try:
            active_config = str(doc.ConfigurationManager.ActiveConfiguration.Name)
            if config and active_config != config:
                raise StationExportError(f'「{path.name}」请先关闭或切换到配置「{config}」。')
            surfaces = list(_native_mesh(doc, path.suffix.lower()))
        finally:
            if not was_open:
                sw.CloseDoc(_read(doc, 'GetTitle'))
    finally:
        pythoncom.CoUninitialize()
    if not surfaces:
        raise StationExportError(f'「{path.name}」没有可显示的实体。')
    triangles = np.concatenate(surfaces) @ STATION_TO_SW.T * 1000
    lower, upper = triangles.min(axis=(0, 1)), triangles.max(axis=(0, 1))
    size = tuple(float(value) for value in (upper-lower).round(3))
    if any(not 1 <= value <= MAX_SIZE for value in size):
        raise StationExportError(f'「{path.name}」的模型尺寸超出工位范围。')
    pivot = (lower + upper) / 2
    if kind != 'guide':
        pivot[2] = upper[2] if kind in ('material', 'backlight') else lower[2]
    # Retain a bounded display mesh; the original SolidWorks bodies are used for output.
    step = max(1, math.ceil(len(triangles) / 32_000))
    mesh = (triangles[::step] - pivot).astype(np.float32)
    mesh.setflags(write=False)
    model = CadModel(path.stem[:48], str(path), kind, size, False, (('#' + COLORS[kind], mesh),), {})
    return model, active_config, -pivot / 1000


def _external_models(sw, folder, parts, bindings):
    graph = {}
    copied = {}
    names = {}
    pending = [Path(part.cad_file) for part in parts.values()]
    while pending:
        source = pending.pop().resolve()
        if source in graph:
            continue
        if not source.is_file() or source.suffix.lower() not in NATIVE_TYPES:
            raise StationExportError(f'缺少导入零件或模型引用「{source.name}」。')
        key = source.name.casefold()
        if key in names and names[key] != source:
            raise StationExportError(f'导入的模型中存在同名引用「{source.name}」。')
        names[key] = source
        copied[source] = folder / source.name
        refs = [path.resolve() for path in _references(sw, source, True)]
        graph[source] = refs
        pending.extend(refs)
    folder.mkdir(parents=True, exist_ok=True)
    for source, destination in copied.items():
        shutil.copyfile(source, destination)
    _relink(sw, {copied[source]: [copied[ref] for ref in refs] for source, refs in graph.items()})
    return {key: (copied[Path(part.cad_file).resolve()], part.cad_config, STATION_TO_SW.T, bindings[key])
            for key, part in parts.items()}


def _new_doc(sw, kind):
    configured = Path(sw.GetDocumentTemplate(kind, '', 0, 0., 0.) or '')
    template = configured if configured.is_absolute() and configured.is_file() else None
    if not template:
        # Some installations return "~BLANK_ASSY_TEMPLATE.asmdot" without a
        # directory. Resolve the GB sibling beside a real SW template, never in cwd.
        standard = {1: 'gb_part.prtdot', 2: 'gb_assembly.asmdot', 3: 'gb_a4.drwdot'}
        for other in dict.fromkeys((kind, 1, 2, 3)):
            path = Path(sw.GetDocumentTemplate(other, '', 0, 0., 0.) or '')
            if path.is_absolute() and (path.parent / standard[kind]).is_file():
                template = path.parent / standard[kind]
                break
    if not template:
        raise StationExportError('请在 SolidWorks 中配置默认零件、装配体和工程图模板。')
    doc = sw.NewDocument(str(template), 0, 0., 0.)
    if not doc:
        raise StationExportError(f'SolidWorks 无法从模板「{Path(template).name}」新建文件。')
    return doc


def _references(sw, path, search):
    values = sw.GetDocumentDependencies2(str(path), False, search, False) or ()
    return [Path(value) for value in values[1::2]]


def _relink(sw, graph):
    for document, refs in graph.items():
        stored = _references(sw, document, False)
        targets = {ref.name.casefold(): ref for ref in refs}
        if len(stored) != len(refs) or len(targets) != len(refs):
            raise StationExportError(f'「{document.name}」的模型引用清单有歧义。')
        for old in stored:
            new = targets.get(old.name.casefold())
            if new is None or not new.is_file():
                raise StationExportError(f'「{document.name}」缺少引用「{old.name}」。')
            if old != new and not sw.ReplaceReferencedDocument(str(document), str(old), str(new)):
                raise StationExportError(f'「{document.name}」无法链接「{old.name}」。')
        if set(_references(sw, document, False)) != set(refs):
            raise StationExportError(f'「{document.name}」仍引用交付目录以外的模型。')


def _library_models(sw, folder, model_ids):
    if not model_ids:
        return {}
    if not NATIVE_LIBRARY.is_file():
        raise StationExportError('缺少工位原生零件库，请解压包含 CV1 零件库的完整版本。')
    with ZipFile(NATIVE_LIBRARY) as archive:
        spec = json.loads(archive.read('parts.json'))
        records = {key: spec['models'][key] for key in model_ids if key in spec['models']}
        if len(records) != len(model_ids):
            raise StationExportError('工位包含无法找到的原生零件。')
        pending = [record['file'] for record in records.values()]
        graph = {}
        while pending:
            name = pending.pop()
            if name in graph:
                continue
            relative = Path(name)
            if relative.anchor or '..' in relative.parts or relative.suffix.lower() not in NATIVE_TYPES:
                raise StationExportError('原生零件库路径无效。')
            path = folder / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read(relative.as_posix()))
            graph[name] = spec['references'][name]
            pending.extend(graph[name])
    _relink(sw, {folder / name: [folder / ref for ref in refs] for name, refs in graph.items()})
    return {key: (folder / row['file'], row['configuration'],
                  np.reshape(row['rotation'], (3, 3)), np.asarray(row['origin']))
            for key, row in records.items()}


def placement_data(part, native_rotation=IDENTITY, native_origin=(0, 0, 0)):
    """Convert the canvas mounting pivot and angles to an SW row-major transform."""
    orientation = np.array([rotate_point(*axis, part.yaw, part.tilt, part.roll) for axis in IDENTITY])
    rotation = native_rotation @ orientation @ STATION_TO_SW
    location = (np.asarray(native_origin) @ orientation + np.array((part.x, part.y, part.z))/1000)
    return (*rotation.flat, *(location @ STATION_TO_SW), 1., 0., 0., 0.)


def _generic_part(sw, part, path):
    doc = _new_doc(sw, 1)
    title = _read(doc, 'GetTitle')
    length, width, height = (value / 1000 for value in (part.length, part.width, part.height))
    rotation, origin = IDENTITY, np.zeros(3)
    try:
        feature = _read(doc, 'FirstFeature')
        while feature and _read(feature, 'GetTypeName2') != 'RefPlane':
            feature = _read(feature, 'GetNextFeature')
        if not feature or not feature.Select2(False, 0):
            raise StationExportError('零件模板没有可用的前视基准面。')
        sketch = doc.SketchManager
        sketch.InsertSketch(True)
        active = _read(doc, 'GetActiveSketch2')
        if not active:
            raise StationExportError('无法建立通用零件草图。')
        if part.kind in ('guide', 'roller', 'ring'):
            is_ring = part.kind == 'ring'
            other = width if is_ring else height
            for factor in ((1., .57) if is_ring else (1.,)):
                a, b = length * factor / 2, other * factor / 2
                if math.isclose(a, b, abs_tol=1e-10):
                    sketch.CreateCircleByRadius(0., 0., 0., a)
                else:
                    major = (a, 0., 0.) if a > b else (0., b, 0.)
                    minor = (0., b, 0.) if a > b else (-a, 0., 0.)
                    sketch.CreateEllipse(0., 0., 0., *major, *minor)
            if not is_ring:
                rotation = STATION_TO_SW.T
                origin = np.array((0., width / 2, height / 2 if part.kind == 'roller' else 0.))
                height = width
        else:
            sketch.CreateCornerRectangle(-length / 2, -width / 2, 0., length / 2, width / 2, 0.)
            if part.kind in ('material', 'backlight'):
                origin[2] = -height
        sketch.InsertSketch(True)
        feature = _read(doc, 'FirstFeature')
        sketch_feature = None
        while feature:
            if _read(feature, 'GetTypeName2') == 'ProfileFeature':
                sketch_feature = feature
            feature = _read(feature, 'GetNextFeature')
        if not sketch_feature or not sketch_feature.Select2(False, 0):
            raise StationExportError(f'无法选中「{part.name}」的草图。')
        # One-sided blind extrusion along the normal of the front plane.
        solid = doc.FeatureManager.FeatureExtrusion3(
            True, False, False, 0, 0, height, 0., False, False, False, False, 0., 0.,
            False, False, False, False, True, False, True, 0, 0., False)
        if not solid:
            raise StationExportError(f'无法建立「{part.name}」的实体。')
        rgb = tuple(int(COLORS[part.kind][i:i+2], 16) / 255 for i in (0, 2, 4))
        doc.MaterialPropertyValues = _variant_array((*rgb, 1., 1., .2, .2, 0., 0.))
        doc.ClearSelection2(True)
        doc.ForceRebuild3(False)
        _save(doc, path)
    finally:
        sw.CloseDoc(_read(doc, 'GetTitle') or title)
    return path, '', rotation, origin


def _solid_extents(component):
    """Take extrema along the station axes, not a rotated part bounding box.

    SW supplies each leaf's transform relative to the top-level assembly, even
    for a lens or housing nested inside the camera subassembly.
    """
    import pythoncom
    from win32com.client import VARIANT
    if _read(component, 'GetSuppression') == 0 or component.IsHidden(False):
        return
    if Path(_read(component, 'GetPathName')).suffix.lower() == '.sldasm':
        for child in _read(component, 'GetChildren') or ():
            yield from _solid_extents(child)
        return
    transform = np.array(_read(component.Transform2, 'ArrayData'))
    axes = transform[:9].reshape(3, 3) @ STATION_TO_SW.T * transform[12]
    offset = transform[9:12] @ STATION_TO_SW.T
    info = VARIANT(pythoncom.VT_VARIANT | pythoncom.VT_BYREF, None)
    bodies = component.GetBodies3(0, info)
    if not bodies:
        raise ValueError('部件无可用实体')
    for body in bodies:
        extents = []
        for sign in (-1, 1):
            xyz = []
            for axis in axes.T:
                ok, *point = body.GetExtremePoint(*map(float, sign * axis))
                if not ok:
                    raise ValueError('部件极值不可用')
                xyz.append(point @ axis)
            extents.append((offset + xyz)*1000)
        yield extents


def _component_bounds(component, box):
    from station_installation import Bounds
    try:
        solids = np.array(list(_solid_extents(component)))
        if solids.size and np.isfinite(solids).all():
            return Bounds(tuple(solids[:, 0].min(axis=0)), tuple(solids[:, 1].max(axis=0)))
    except Exception:
        # Suppressed, lightweight and surface-only references can lack body data.
        # Mark the coarser result in the delivered sheet.
        pass
    if box is not None and len(box) == 6 and np.isfinite(box).all():
        x, z, ny, X, Z, nY = np.asarray(box) * 1000
        return Bounds((x, -nY, z), (X, -ny, Z), estimated=True)
    return None


def _create_assembly(sw, diagram, folder, name, native, created=None):
    parts_folder = folder / '零件'
    parts_folder.mkdir(exist_ok=True)
    models = [native[part.model_id] if part.model_id else
              _generic_part(sw, part, parts_folder / f'{name}_{i:03d}_{part.kind}.SLDPRT')
              for i, part in enumerate(diagram.parts, 1)]
    doc = _new_doc(sw, 2)
    if created is not None:
        created.add(_read(doc, 'GetTitle'))
    import pythoncom
    from win32com.client import VARIANT

    # Insert all native occurrences at their final transforms in one call.
    # Opening and activating every file individually dominated the old export.
    transforms = [placement_data(part, rotation, origin)
                  for part, (_, _, rotation, origin) in zip(diagram.parts, models)]
    paths = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, tuple(str(row[0]) for row in models))
    coordinates = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, ('',)*len(models))
    flattened = _variant_array(value for transform in transforms for value in transform)
    doc._FlagAsMethod('AddComponents3')
    components = doc.AddComponents3(paths, flattened, coordinates) or ()
    if len(components) != len(models) or any(not component for component in components):
        raise StationExportError('SolidWorks 未完成工位部件的批量插入。')
    doc.ClearSelection2(True)
    selection = _read(doc.SelectionManager, 'CreateSelectData')
    for component, part, (path, config, _, _) in zip(components, diagram.parts, models):
        if Path(_read(component, 'GetPathName')).resolve() != path.resolve():
            raise StationExportError(f'「{part.name}」加载了错误的模型文件。')
        if config and component.ReferencedConfiguration != config:
            component.ReferencedConfiguration = config
        if not _read(component, 'IsFixed') and not component.Select4(True, selection, False):
            raise StationExportError(f'无法选中装配部件「{part.name}」。')
    doc.FixComponent()
    doc.ClearSelection2(True)
    doc.ForceRebuild3(False)
    preview_boxes = []
    installation_bounds = {}
    for component, values, part, (_, config, _, _) in zip(components, transforms, diagram.parts, models):
        if config and component.ReferencedConfiguration != config:
            raise StationExportError(f'「{part.name}」的配置未按画布来源加载。')
        if not _read(component, 'IsFixed'):
            raise StationExportError(f'「{part.name}」未固定到画布坐标。')
        if not np.allclose(_read(component.Transform2, 'ArrayData')[:13], values[:13], atol=1e-7):
            raise StationExportError(f'「{part.name}」装配位置回读与画布不一致。')
        # The machine wall is just context. Fit the optical installation, not the wall.
        if part.model_id != 'cv1.machine':
            box = component.GetBox(False, False)
            preview_boxes.append(box)
            if part.kind not in ('roller', 'material'):
                installation_bounds[part.id] = _component_bounds(component, box)
    path = folder / f'{name}_工位装配.SLDASM'
    _save(doc, path)
    return doc, path, preview_boxes, installation_bounds


def _note(doc, text, x, y, height=.0032):
    from pywintypes import com_error

    doc.ClearSelection2(True)
    note = doc.InsertNote(text)
    if not note:
        raise StationExportError('无法添加安装工程图注释。')
    annotation = _read(note, 'GetAnnotation')
    try:
        fmt = annotation.GetTextFormat(0)
        fmt.CharHeight = height
        annotation.SetTextFormat(0, False, fmt)
    except (AttributeError, com_error):
        pass  # Older note interfaces retain the drawing template's text format.
    if not annotation.SetPosition2(x, y, 0.):
        raise StationExportError('安装工程图中的注释位置写入失败。')
    return annotation


def _drawing(sw, diagram, model, assembly, path, created, aisle_view, *, template_scale=False, focus_table=True):
    doc = _new_doc(sw, 3)
    created.add(_read(doc, 'GetTitle'))
    sheet = _read(doc, 'GetCurrentSheet')
    name = _read(sheet, 'GetName')
    # Use the user's A4 sheet format only. Views and dimensions are created from the new assembly.
    use_format = SHEET_FORMAT.is_file()
    if not doc.SetupSheet6(name, 6, 12 if use_format else 13, 1., 20., False,
                           str(SHEET_FORMAT) if use_format else '', .297, .210, '', True,
                           0., 0., 0., 0., 0, 0):
        raise StationExportError('无法设置 A4 横向安装图纸。')
    sheet = _read(doc, 'GetCurrentSheet')
    doc.EditTemplate()
    try:
        if use_format:
            sheet_view = _read(doc, 'GetFirstView')
            for annotation in _read(sheet_view, 'GetNotes') or ():
                content = _read(annotation, 'GetText').strip()
                # Installation views do not prescribe the template's part machining process.
                if content.startswith('技术要求') or re.fullmatch(r'\d{4}/\d{1,2}/\d{1,2}', content):
                    annotation.SetText(' ')
        else:
            sketch = doc.SketchManager
            sketch.CreateCornerRectangle(.012, .012, 0., .285, .198, 0.)
            sketch.CreateLine(.177, .012, 0., .177, .042, 0.)
            sketch.CreateLine(.177, .042, 0., .285, .042, 0.)
            sketch.CreateLine(.177, .026, 0., .285, .026, 0.)
    finally:
        doc.EditSheet()
    names = _read(model, 'GetModelViewNames') or ()
    # View the CV1 mounting face from the aisle, where the wall does not cover the devices.
    choices = ('*Back', '*后视') if aisle_view else ('*Front', '*前视')
    view_name = next((name for name in choices if name in names), choices[0])
    view = doc.CreateDrawViewFromModelView3(str(assembly), view_name, .1485, .118, 0.)
    if not view:
        raise StationExportError('无法从当前工位装配创建安装主视图。')
    view.UseSheetScale = 1
    view.SetDisplayMode3(False, 2, False, False)  # hidden lines removed
    sheet.SetScale(1., 20., True, True)
    doc.ForceRebuild3(False)
    x0, y0, x1, y1 = _read(view, 'GetOutline')
    from station_drawing_geometry import sheet_scale
    denominator = sheet_scale(x1-x0, y1-y0, template_scale)
    if denominator != 20:
        _read(sheet, 'SetScale', 1., float(denominator), False, False)
        doc.ForceRebuild3(False)
    if not math.isclose(float(view.ScaleDecimal), 1 / denominator, rel_tol=1e-5):
        raise StationExportError('图纸比例未生效，请检查 SolidWorks 视图设置。')
    if use_format:
        # Only the template's border pattern count is shown as a stray "6".
        # Exporting it as a zero-length DWG dimension also triggers an import
        # warning. Hide that annotation on this copy before adding any dimensions.
        dim = _read(_read(doc, 'GetFirstView'), 'GetFirstDisplayDimension5')
        while dim:
            following = _read(dim, 'GetNext5')
            if dim.Type2 == 13:  # swScalarDimension
                annotation = _read(dim, 'GetAnnotation')
                pos = _read(annotation, 'GetPosition')
                if pos and 0 <= pos[1] <= .006:
                    annotation.Visible = 3  # swAnnotationHidden
            dim = following
        # Fit the project name into the original title block's 55 mm project cell.
        _note(doc, diagram.title[:30] + ('…' if len(diagram.title) > 30 else ''), .208, .030, .0022)
        # The original sheet format already links the scale to the sheet.
    else:
        _note(doc, diagram.title[:24] + ('…' if len(diagram.title) > 24 else ''), .182, .038, .004)
        _note(doc, f'安装接口图    A4    1:{denominator}    mm', .182, .023)

    # The original uses 367.0 rather than 367 for linear dimensions.
    doc.Extension.SetUserPreferenceInteger(15, 0, 1)  # swDetailingDimTrailingZero; show
    from station_cad import bundled_library
    from station_drawing import apply_installation_marks

    library = bundled_library() if aisle_view or any(part.model_id and not part.cad_file for part in diagram.parts) else None
    previous = sw.GetUserPreferenceToggle(10)  # swInputDimValOnCreate
    try:
        sw.SetUserPreferenceToggle(10, False)
        apply_installation_marks(doc, view, diagram, library.models if library else {}, STATION_TO_SW,
                                 denominator, focus_table=focus_table)
    finally:
        sw.SetUserPreferenceToggle(10, previous)
    doc.ClearSelection2(True)
    doc.ForceRebuild3(False)
    _save(doc, path)
    return doc


def _save_dwg(sw, drawing, path):
    previous = sw.GetUserPreferenceIntegerValue(253), sw.GetUserPreferenceToggle(484)
    try:
        sw.SetUserPreferenceIntegerValue(253, 2)
        sw.SetUserPreferenceToggle(484, True)
        _save(drawing, path, 3)
    finally:
        sw.SetUserPreferenceToggle(484, previous[1])
        sw.SetUserPreferenceIntegerValue(253, previous[0])
    with path.open('rb') as stream:
        if not stream.read(6).startswith(b'AC10'):
            raise StationExportError('导出的文件未通过 DWG 格式检查。')


def _preview_rays(model, diagram, front_box):
    """Add sight lines only to the unsaved preview. All native files are already closed for writing."""
    from station_diagram import OPTICAL, aiming
    from station_focus import reference_surface, target_world

    surface = reference_surface(diagram.parts, diagram.focus)
    rays = []
    for part in diagram.parts:
        if part.kind not in OPTICAL:
            continue
        hit = aiming(part, surface)
        if hit:
            rays.append(((part.x, part.y, part.z), hit[0]))
    if not rays:
        return
    if diagram.focus_locked and front_box:
        x, y, z = target_world(diagram.focus, surface)
        radius = abs(front_box[4] - front_box[1]) * 10  # 1% of the view height, in mm
        diamond = [(x+dx*radius, y, z+dz*radius) for dx, dz in ((0,1),(1,0),(0,-1),(-1,0),(0,1))]
        rays.extend(zip(diamond, diamond[1:]))
    sketch = model.SketchManager
    model.ClearSelection2(True)
    sketch.Insert3DSketch(True)
    try:
        sketch.AddToDB = True
        for points in rays:
            a, b = np.asarray(points) @ STATION_TO_SW / 1000
            if 1e-6 < np.linalg.norm(a-b) <= 100:
                sketch.CreateLine(*map(float, a), *map(float, b))
    finally:
        sketch.AddToDB = False
        sketch.Insert3DSketch(True)
        model.ClearSelection2(True)


def _save_preview(sw, model, path, aisle_view, *, front_box=None, diagram=None):
    _activate(sw, model)
    # SolidWorks offsets its bitmap by the width of the feature tree. Collapse it
    # only in the export document, so the requested target remains on the centreline.
    width = _read(model, 'GetFeatureManagerWidth')
    try:
        model.SetFeatureManagerWidth(0)
        if diagram is not None:
            _preview_rays(model, diagram, front_box)
        return _capture_preview(model, path, aisle_view, front_box)
    finally:
        model.SetFeatureManagerWidth(width)


def _capture_preview(model, path, aisle_view, front_box):
    # The wall is on the opposite side of the CV1 assembly. Match the drawing.
    front = front_box is not None
    model.ShowNamedView2('', (2 if aisle_view else 1) if front else 7)
    if aisle_view and not front:
        model.ActiveView.RotateAboutAxis(math.pi, 0., 0., 0., 0., 1., 0.)
    model.ViewZoomtofit2()
    if front_box:
        model.ViewZoomTo2(*front_box)
    model.GraphicsRedraw2()
    bmp = path.with_suffix('.bmp')
    if not model.SaveBMP(str(bmp), 2160, 1520) or not bmp.is_file():
        raise StationExportError('SolidWorks 无法生成模型预览。')
    with Image.open(bmp) as image:
        rgb = image.convert('RGB')
        if all(low == high for low, high in rgb.getextrema()):
            raise StationExportError('SolidWorks 模型预览为空。')
        rgb.save(path)
    bmp.unlink()
    # Read the transform before restoring the feature tree. SaveBMP preserves
    # the visible height, cropping or extending both sides about the centre.
    try:
        view = model.ActiveView
        return _bitmap_projection(_read(view.Transform, 'ArrayData'), _read(view, 'GetVisibleBox'))
    except Exception:
        return None  # Keep the dimensional tables, never guess leader anchors.


def _bitmap_projection(transform, visible):
    left, top, right, bottom = visible
    if bottom <= top or right <= left or not np.isfinite(transform).all():
        return None
    scale = 1520 / (bottom-top)
    matrix = np.array(transform[:9]).reshape(3, 3)
    axes = STATION_TO_SW @ matrix[:, :2] * (transform[12] * scale / 1000)
    origin = (1080+(transform[9]-(right-left)/2)*scale, transform[10]*scale)
    return np.vstack((axes, origin))


def _save_pdf(sw, drawing, path):
    """Keep SolidWorks text and line layout for colleagues who only need to print."""
    from win32com.client import VARIANT
    import pythoncom
    data = sw.GetExportFileData(1)
    if data:
        data.ViewPdfAfterSaving = False
    errors, warnings = _out_int(), _out_int()
    ok = drawing.Extension.SaveAs(str(path), 0, 3, data or VARIANT(pythoncom.VT_DISPATCH, None), errors, warnings)
    if not ok or errors.value or not path.is_file():
        raise StationExportError(f'SolidWorks 输出 PDF 失败（{errors.value}）。')
    with path.open('rb') as stream:
        if stream.read(5) != b'%PDF-':
            raise StationExportError('安装工程图 PDF 文件无效。')


def _close_job_documents(sw, folder, created):
    titles = []
    for doc in _read(sw, 'GetDocuments') or ():
        path = _read(doc, 'GetPathName')
        title = _read(doc, 'GetTitle')
        if (path and Path(path).is_relative_to(folder)) or (not path and title in created):
            titles.append(title)
    for title in reversed(titles):
        sw.CloseDoc(title)


def export_station(parent, diagram, progress=lambda _: None, bindings=None, *,
                   template_scale=False, pdf=False, focus_table=True):
    """Export one immutable snapshot of the canvas, leaving source files untouched."""
    import pythoncom
    from win32com.client import dynamic

    validate_diagram(diagram)
    if not diagram.parts:
        raise StationExportError('请先在工位画布中摆放部件。')
    external = {part.model_id: part for part in diagram.parts if part.cad_file}
    if bindings is None:
        bindings = {}
    if any(key not in bindings for key in external):
        raise StationExportError('请重新打开工位，读取导入的 SolidWorks 零件。')
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', diagram.title).strip(' .')[:60] or '工位'
    parent = Path(parent).resolve()
    pythoncom.CoInitialize()
    folder = None
    try:
        progress('正在连接本机 SolidWorks…')
        try:
            sw = dynamic.Dispatch('SldWorks.Application')
            sw.Visible = True
        except pythoncom.com_error as error:
            raise StationExportError('无法连接 SolidWorks，请检查本机安装。') from error
        created = set()
        suffix = 1
        while True:
            name = f'{stem}_R{suffix:02d}'
            candidate = parent / name
            try:
                candidate.mkdir()
                folder = candidate
                break
            except FileExistsError:
                suffix += 1
        try:
            progress('正在按画布位置生成 SolidWorks 装配…')
            ids = {part.model_id for part in diagram.parts if part.model_id and not part.cad_file}
            native = _library_models(sw, folder / '零件', ids)
            if external:
                native.update(_external_models(sw, folder / '零件/导入', external, bindings))
            aisle_view = any(part.model_id == 'cv1.machine' for part in diagram.parts)
            model, assembly, boxes, bounds = _create_assembly(sw, diagram, folder, name, native, created)
            progress('正在从新装配生成安装工程图与 DWG…')
            drawing_path = folder / f'{name}_安装接口图.SLDDRW'
            drawing = _drawing(sw, diagram, model, assembly, drawing_path, created, aisle_view,
                               template_scale=template_scale, focus_table=focus_table)
            _save_dwg(sw, drawing, drawing_path.with_suffix('.dwg'))
            if pdf:
                _save_pdf(sw, drawing, drawing_path.with_suffix('.pdf'))
            progress('正在生成轴测图和焦点正视图…')
            from station_drawing_geometry import front_window
            originals = folder / '原始预览'
            originals.mkdir()
            iso = originals / f'{name}_模型预览.png'
            front = originals / f'{name}_模型预览_正视图.png'
            iso_projection = _save_preview(sw, model, iso, aisle_view)
            # The last image uses a temporary sketch. Never save the assembly again after this call.
            front_projection = _save_preview(sw, model, front, aisle_view, diagram=diagram,
                                             front_box=front_window(diagram, boxes, aisle_view))
            progress('正在标注光路、安装空间和底座孔位…')
            from station_installation import installation_plan
            from station_preview import export_sheets
            plan = installation_plan(diagram, native_bounds=bounds)
            export_sheets(plan, folder, name, iso, iso_projection, front, front_projection, aisle_view)
        finally:
            _close_job_documents(sw, folder, created)
        return folder
    except Exception:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        raise
    finally:
        pythoncom.CoUninitialize()
