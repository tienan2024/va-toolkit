"""Entry point with a packaged-app diagnostic that survives native import errors."""
from pathlib import Path
from resource_paths import RESOURCE_ROOT
import sys


def verify_package(report_path):
    import ctypes
    import json
    import os
    import tempfile
    import time
    import traceback
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    report = {'status': 'running', 'frozen': bool(getattr(sys, 'frozen', False))}
    path = Path(report_path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import numpy as np
        from PIL import Image
        from PySide6 import QtCore,QtGui
        from PySide6.QtWidgets import QApplication,QWidget
        from toolbox import ToolboxWindow
        from engine import load_gray, load_image, VERSION
        report['qt_version'] = QtCore.qVersion()
        report['tool_version'] = VERSION
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        # Check the verifier in the packaged executable with RFC 8032 test vector 1.
        public_key = bytes.fromhex('d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a')
        signature = bytes.fromhex(
            'e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155'
            '5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b')
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, b'')
        report['ota_signature_runtime'] = True
        # Check that the frozen public client includes the encrypted model reader.
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        cipher, nonce = AESGCM(AESGCM.generate_key(bit_length=128)), os.urandom(12)
        if cipher.decrypt(nonce, cipher.encrypt(nonce, b'model', None), None) != b'model':
            raise RuntimeError('Model library decryption unavailable')
        report['model_library_runtime'] = True
        if sys.platform == 'win32':
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
            kernel.GetModuleHandleW.restype = ctypes.c_void_p
            kernel.GetModuleFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint]
            kernel.GetModuleFileNameW.restype = ctypes.c_uint
            modules = {}
            for name in ['Qt6Core.dll', 'icuuc.dll', 'VCRUNTIME140.dll']:
                handle = kernel.GetModuleHandleW(name)
                buffer = ctypes.create_unicode_buffer(32768)
                if handle:
                    kernel.GetModuleFileNameW(handle, buffer, len(buffer))
                modules[name] = buffer.value
            report['loaded_modules'] = modules
        app = QApplication.instance() or QApplication([])
        app.setStyle('Fusion')
        startup_shows=[]
        class StartupProbe(QtCore.QObject):
            def eventFilter(self,obj,event):
                if (event.type() == QtCore.QEvent.Type.Show and isinstance(obj, QWidget)
                    and obj.isWindow() and obj.graphicsProxyWidget() is None):
                    startup_shows.append(obj.metaObject().className())
                return False
        startup_probe=StartupProbe();app.installEventFilter(startup_probe)
        # Smoke tests must reflect only the package, even on a workstation with downloaded models.
        import station_cad
        from model_library import BUNDLED, Source
        station_cad.use_source(Source(BUNDLED))
        toolbox = ToolboxWindow()
        from PySide6.QtWidgets import QLabel
        if (toolbox.windowTitle() != 'VA Toolkit · 视觉与自动化工具箱'
                or toolbox.findChild(QLabel, 'Brand').text() != 'VA Toolkit'
                or toolbox.findChild(QLabel, 'BrandMark').text() != 'VA'
                or toolbox.windowIcon().isNull()):
            raise RuntimeError('Unexpected product name or missing app icon')
        report['product_name'] = 'VA Toolkit'
        if startup_shows:raise RuntimeError('Unexpected top-level windows during construction: '+str(startup_shows))
        toolbox.show()
        toolbox.select_page(1)
        app.processEvents();app.removeEventFilter(startup_probe)
        if startup_shows!=['ToolboxWindow']:raise RuntimeError('Unexpected windows during startup: '+str(startup_shows))
        report['startup_single_window']=True
        window = toolbox.defect

        def wait_worker(target):
            deadline = time.monotonic() + 30
            while target.is_busy() and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            app.processEvents()
            if target.is_busy():
                raise RuntimeError('Diagnostic worker timeout')

        with tempfile.TemporaryDirectory(prefix='vt_package_test_') as folder:
            root = Path(folder)
            import hashlib
            import socket
            import re
            import subprocess
            from annotation_adb import verified_adb
            from annotation_ui import BRIDGE, RECEIVER
            for line in (BRIDGE / 'SHA256SUMS.txt').read_text(encoding='utf-8-sig').splitlines():
                if line.strip():
                    expected, name = line.split()
                    if hashlib.sha256((BRIDGE / name).read_bytes()).hexdigest() != expected:
                        raise RuntimeError('Annotation asset digest differs: '+name)
            annotation = toolbox.annotation
            # The package check must not start an adb server on the build machine.
            annotation.auto_usb = False
            annotation.receiver.package_probe = True
            receiver_exe = BRIDGE / RECEIVER
            check = subprocess.run([str(receiver_exe), '--selftest'], capture_output=True, timeout=60,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
            if check.returncode != 0 or b'PASS: loopback canvas protocol' not in check.stdout:
                raise RuntimeError('Packaged annotation receiver self-test failed: '+check.stdout.decode('utf-8','replace')[-800:])
            report['annotation_receiver_selftest']=True
            toolbox.select_page(5)
            if (not toolbox.annotation_nav.isChecked() or annotation.missing(RECEIVER, 'README.md')
                    or (BRIDGE / 'windows/PenReceiver.exe').exists()):
                raise RuntimeError('Annotation page or resources missing')
            previous_cwd = Path.cwd()

            def wait_for(condition, seconds=4):
                deadline=time.monotonic()+seconds
                while not condition() and time.monotonic()<deadline:
                    app.processEvents()
                    time.sleep(.01)
                return condition()
            try:
                os.chdir(root)
                adb=verified_adb(BRIDGE/'platform-tools')
                if adb is None or subprocess.run([str(adb),'version'], capture_output=True,
                        timeout=10, creationflags=subprocess.CREATE_NO_WINDOW).returncode != 0:
                    raise RuntimeError('Bundled Android Debug Bridge is missing or unusable')
                # Opening the page starts the receiver by itself.
                wait_for(lambda: annotation.receiver.ready, 8)
                wait_worker(annotation)
                if not annotation.receiver.ready or not re.fullmatch(r'\d{8}', annotation.pairing_code):
                    raise RuntimeError('Packaged annotation receiver failed to start: '+annotation.status.text())
                if annotation.code.text()==annotation.pairing_code:
                    raise RuntimeError('Annotation pairing code must start hidden')
                if not wait_for(lambda: annotation.state.get('mode') in ('auto','observe')):
                    raise RuntimeError('Packaged annotation state did not arrive')
                if annotation.state.get('control'):
                    raise RuntimeError('Annotation receiver must not control input before a tablet session')
                if not wait_for(lambda: bool(annotation.screen_options), 3):
                    raise RuntimeError('Packaged annotation screen enumeration failed')
                annotation.screen_picker.setCurrentIndex(1)
                selected, width, height = annotation.screen_options[0][:3]
                if not wait_for(lambda: annotation.selected_screen_ack==selected, 3):
                    raise RuntimeError('Packaged screen choice did not reach the receiver')
                # Observe only: the package check never executes input. Sent directly so the
                # user's saved control preference stays unchanged.
                annotation.receiver.send('observe')
                if not wait_for(lambda: annotation.state.get('mode')=='observe', 3):
                    raise RuntimeError('Packaged input-control command did not reach the receiver')
                points=[]
                annotation.receiver.calibration.connect(points.append)
                bridge_port, capture_port = annotation.receiver.probe_ports
                with (socket.create_connection(('127.0.0.1', bridge_port), timeout=3),
                      socket.create_connection(('127.0.0.1', capture_port), timeout=3) as client, client.makefile('rwb') as stream):
                    def request(data):
                        stream.write((json.dumps(data)+'\n').encode())
                        stream.flush()
                        return json.loads(stream.readline())
                    # Old stored dimensions must not override the screen actually chosen for this session.
                    reply=request({'token':annotation.pairing_code,'v':2,'autoDisplay':True,'raw':True,
                                   'screenWidth':width,'screenHeight':height,'width':123,'height':123})
                    if (reply.get('status'),reply.get('displayWidth'),reply.get('displayHeight'),reply.get('raw'))!=('ready',width,height,True):
                        raise RuntimeError('Packaged annotation handshake failed: '+json.dumps(reply,ensure_ascii=False))
                    if request({'phase':'tap','button':'left','x':.5,'y':.5}).get('status')!='observed':
                        raise RuntimeError('Packaged annotation observe path failed')
                    if not wait_for(lambda: bool(annotation.state.get('session'))):
                        raise RuntimeError('Packaged annotation session state missing')
                    annotation.receiver.send('calibrate begin')
                    if not wait_for(lambda: annotation.state.get('calibrating') is True, 3):
                        raise RuntimeError('Packaged calibration mode did not start')
                    if request({'phase':'tap','button':'left','x':.25,'y':.75}).get('status')!='calibration':
                        raise RuntimeError('Packaged calibration tap was not captured')
                    if not wait_for(lambda: bool(points), 3) or abs(points[0]['u']-.25)>1e-6:
                        raise RuntimeError('Packaged calibration point did not reach the toolbox')
                    annotation.receiver.send('calibrate end')
                report['annotation_calibration_capture']=True
            finally:
                os.chdir(previous_cwd)
                annotation.receiver.stop()
            if annotation.receiver.ready or annotation.code.text()!='—':
                raise RuntimeError('Packaged annotation receiver did not shut down')
            toolbox.select_page(1)
            report['annotation_bridge_receiver']=True
            from openpyxl import load_workbook
            from shipping_ui import INCLUDED
            shipping = toolbox.shipping
            if 'MV-CL024-91GM' not in shipping.catalog.get('相机', {}):
                raise RuntimeError('Frozen packing list model catalog missing')
            shipping.project_name.setText('TEST_ONLY_packing')
            shipping.cabinet_model.setEditText('TEST-CAB')
            pair = shipping.pairs[0]
            pair.data.setEditText(INCLUDED)
            pair.use_extension.setChecked(True)
            pair.display_extension.setEditText('TEST-EXTENSION')
            shipping.add_pair()
            second_pair = shipping.pairs[1]
            second_pair.pc.setEditText('TEST-IPC-2')
            second_pair.display.setEditText('22寸显示器')
            second_pair.data.setEditText(INCLUDED)
            second_station = shipping.stations[1]
            second_station.host_choice.setCurrentIndex(second_station.host_choice.findData(second_pair.number))
            shipping.auto_layout()
            if shipping.pair_layout.getItemPosition(shipping.pair_layout.indexOf(second_pair))[:2] != (0, 1):
                raise RuntimeError('Frozen packing list lost the side-by-side IPC layout')
            station_presets = [key for key in shipping.templates if key.startswith('工位')]
            for station, preset in zip(shipping.stations, station_presets):
                shipping.apply_preset(station, preset)
            shipping.plc_length.setText('20')
            shipping.plc_needed.setValue(8)
            shipping.destination = root/'shipping-output'
            station = shipping.stations[0]
            cable_row = next(row for row, values in station.table.values() if values[0] == '光源延长线')
            station.table.item(cable_row, 2).setText('0')
            shipping.export_button.click()
            if shipping.last_export is not None or not any('缺少光源线' in wire.toolTip() for wire in shipping.wires):
                raise RuntimeError('Frozen packing list omitted the missing light cable check')
            station.table.item(cable_row, 2).setText('1')
            shipping.export_button.click()
            shipment = load_workbook(shipping.last_export,read_only=True,data_only=True)
            try:
                if shipment.sheetnames != ['发货明细', '备料汇总']:
                    raise RuntimeError('Frozen packing list sheets missing')
                details = list(shipment.active.iter_rows(min_row=6, values_only=True))
                totals = {row[2]: row[4] for row in shipment['备料汇总'].iter_rows(min_row=6, values_only=True)}
                camera_stations = [row[1] for row in details if row[2] == '相机']
                camera_hosts = [row[7] for row in details if row[2] == '相机']
                plc_lines = [(row[3], row[5]) for row in details if row[2] == 'PLC 通讯线']
                pair_names = {row[2] for row in details if row[1] == '机柜 / 配套 1'}
                if (camera_stations != ['工位 1', '工位 2'] or plc_lines != [('8 芯 × 20 m', 1)] or
                    camera_hosts != [pair.pc_caption(), second_pair.pc_caption()] or
                    pair_names != {'工控机','显示器','高清线','显示器电源延长线'} or
                    ('机柜','单屏机柜','TEST-CAB') not in {row[1:4] for row in details} or
                    not any(row[2] == '高清线' and row[5] == 0 and row[6] == INCLUDED for row in details) or
                    totals.get('TEST-EXTENSION') != 1 or
                    totals.get('MV-CL024-91GM') != 2 or totals.get('红外光源延长线30M') != 2 or
                    shipment.active['B2'].value != 'TEST_ONLY_packing'):
                    raise RuntimeError('Frozen packing list creation or export failed')
            finally:
                shipment.close()
            report['shipping_excel_export'] = True
            from station_cad import check_models
            from station_diagram import aiming, load_diagram, optical_angle
            from station_mates import check_mates
            from station_export import export_station
            import pythoncom
            from win32com.client import dynamic
            toolbox.select_page(6)
            station = toolbox.station
            app.processEvents()
            if not toolbox.station_nav.isChecked() or (station.model_library and not station.active_item()):
                raise RuntimeError('Station diagram workspace is unavailable')
            if not hasattr(station, 'engineering_action') or not dynamic.Dispatch or not pythoncom.CoInitialize:
                raise RuntimeError('SolidWorks export entry or Windows COM runtime is unavailable')
            if station.palette_modes.findData('station') != 0 or station.palette_modes.findData('models') != 1:
                raise RuntimeError('Station part library sections are unavailable')
            report['station_cad_library'] = False
            report['station_stock_count'] = (sum(bool(m.category) for _, m in station.model_library.palette_models())
                                             if station.model_library else 0)
            if (BUNDLED / 'cv1.vtmodels.gz').is_file():
                if not (BUNDLED / 'cv1-parts.zip').is_file():
                    raise RuntimeError('CV1 native parts are missing')
                if os.environ.get('VT_VERIFY_SOLIDWORKS_EXPORT') == '1':
                    exported = export_station(root, station.diagram())
                    if not all(any(exported.glob(pattern)) for pattern in ('*.SLDASM', '*.SLDDRW', '*.dwg', '*.png')):
                        raise RuntimeError('SolidWorks installation export is incomplete')
                    report['station_solidworks_export'] = True
                camera_item = station.active_item()
                if (not camera_item.model or camera_item.raster.image.isNull() or station.fields['length'].isEnabled()
                        or len(station.scene.parts) != 14 or len(station.scene.mates) != 13):
                    raise RuntimeError('CV1 CAD assembly or dimensions were not loaded')
                station.optics_fields['degrees'].setValue(75)
                station.optics_fields['distance'].setValue(225)
                surface = station.scene.datum()
                if (abs(90-optical_angle(camera_item.part, surface)-75) > .02 or
                        abs(aiming(camera_item.part, surface)[1]-225) > .05):
                    raise RuntimeError('CV1 optical parameter fields did not update the installed camera')
                check_mates(station.diagram(), station.models)
                report['station_optical_controls'] = True
                station._set_diagram(station.reference_diagram())
                camera_item = station.active_item()
                station.track_fields['travel'].setValue(340)
                station.track_fields['twist'].setValue(15)
                if abs(camera_item.part.y-95) > .01 or abs(camera_item.part.tilt-15) > .01:
                    raise RuntimeError('CV1 camera did not slide and rotate around its rod')
                light = station.add_part('cv1.light', (45, 35))
                if light.model_id != 'cv1.light' or not station.active_item().model:
                    raise RuntimeError('CV1 CAD palette could not create an instance')
                station.remove_part()
                camera_item.setSelected(True)
                station.release_mate()
                station.align_part()
                if camera_item.part.id not in station.scene.mates:
                    raise RuntimeError('CV1 camera did not mate to a compatible guide')
                station.release_mate()
                report['station_cad_library'] = True
            if not station.model_library:
                from station_diagram import Diagram, make_part
                if station.scene.parts or station.stock_category.count() or not station.sample_button.isHidden():
                    raise RuntimeError('Unexpected station placeholders without a CAD library')
                station._set_diagram(Diagram('TEST_ONLY_station', (make_part('camera'),)))
            from station_cad import ORIGINAL_LIGHTS
            if all(key in station.models for key in ORIGINAL_LIGHTS):
                if (station.stock_groups.get('特殊光源装配') != list(ORIGINAL_LIGHTS)
                        or station.stock_groups.get('线光', [])[:2] != list(ORIGINAL_LIGHTS)):
                    raise RuntimeError('Original light assembly cards unavailable')
                report['station_original_lights'] = [station.models[key].label for key in ORIGINAL_LIGHTS]
            selected_id = station.active_item().part.id
            station.fields['z'].setValue(315)
            station.views.setCurrentIndex(station.views.findData('axon'))
            data_path, png_path = root/'TEST_ONLY_station.json',root/'TEST_ONLY_station.png'
            station.save_to(data_path)
            diagram = load_diagram(data_path)
            check_models(diagram, station.models)
            check_mates(diagram, station.models)
            station.export_png(png_path)
            with Image.open(png_path) as rendered:
                if (next(part.z for part in diagram.parts if part.id == selected_id)!=315 or
                        rendered.size != (1660, 1050 + 32 * len(diagram.parts))):
                    raise RuntimeError('Station coordinates or PNG export did not round-trip')
            report['station_diagram_export'] = True
            yy, xx = np.indices((320, 400))
            image = Image.fromarray((180 + xx%11 + yy%7).astype(np.uint8))
            ok = root/'TEST_ONLY_ok.bmp'
            image.save(ok)
            donor = np.full((100,100), 185, dtype=np.uint8)
            donor[28:72,30:70] = 45
            ng = root/'TEST_ONLY_ng.bmp'
            Image.fromarray(donor).save(ng)
            window.add_ok([str(ok)])
            window.load_ng(str(ng))
            window.set_asset([(25,25),(75,25),(75,75),(25,75)])
            window.samples.setValue(2)
            window.output_path.setText(str(root/'out'))
            window.preview()
            wait_worker(window)
            if window.preview_result is None:
                raise RuntimeError(window.message.text())
            report['preview_size'] = list(window.preview_result[0].size)
            window.export()
            wait_worker(window)
            if not window.last_run:
                raise RuntimeError(window.message.text())
            run = Path(window.last_run)
            summary = json.loads((run/'summary.json').read_text(encoding='utf-8'))
            if summary['status'] != 'complete' or summary['completed'] != 2:
                raise RuntimeError(f'Export incomplete: {summary}')
            report['export_count'] = summary['completed']
            for item in (run/'images').glob('*.bmp'):
                output = load_gray(item)
                if output.size != (400,320) or output.mode != 'L':
                    raise RuntimeError('Wrong output format')
                mask = Image.open(run/'masks'/f'{item.stem}.png')
                np.testing.assert_array_equal(np.asarray(mask)>0, np.asarray(output)!=np.asarray(image))
            report['mask_matches_changed_pixels'] = True
            inputs = root/'converter_input'
            inputs.mkdir()
            image.save(inputs/'TEST_ONLY_original_name.bmp')
            xml = b'<points test="unchanged"/>'
            (inputs/'TEST_ONLY_original_name.xml').write_bytes(xml)
            converter = toolbox.converter
            toolbox.select_page(0)
            converter.set_input(str(inputs))
            wait_worker(converter)
            converter.width.setValue(420)
            converter.height.setValue(340)
            converter.output_root.setText(str(root/'converter_output'))
            converter.start()
            wait_worker(converter)
            if not converter.results:
                raise RuntimeError(converter.message.text())
            converted = load_gray(converter.results[0])
            if converted.size != (420,340):
                raise RuntimeError('Wrong legacy conversion dimensions')
            np.testing.assert_array_equal(np.asarray(converted)[:320,:400],np.asarray(image))
            if not np.all(np.asarray(converted)[320:,:]==0):
                raise RuntimeError('Legacy origin/fill differs')
            converted_xml = Path(converter.results[0]).with_suffix('.xml')
            if converted_xml.read_bytes() != xml:
                raise RuntimeError('XML was altered')
            converter.send()
            if str(Path(converter.results[0]).resolve()) not in window.ok_paths or toolbox.pages.currentIndex()!=1:
                raise RuntimeError('Module handoff failed')
            report.update(legacy_conversion_size=list(converted.size), legacy_xml_unchanged=True,
                          legacy_origin='top_left', module_handoff=True)
            # Exercise color in the actual frozen GUI process as well as source tests.
            rgb_base = Image.new('RGB', (400,320), (180,150,115))
            rgb_ok, rgb_ng = root/'TEST_ONLY_rgb_ok.bmp', root/'TEST_ONLY_rgb_ng.bmp'
            rgb_base.save(rgb_ok)
            rgb_donor = np.full((100,100,3), (220,190,160), dtype=np.uint8)
            rgb_donor[28:72,30:70] = (45,65,100)
            Image.fromarray(rgb_donor).save(rgb_ng)
            window.ok_paths.clear()
            window.ok_list.clear()
            window.ng_list.selectAll()
            window.remove_ng()
            window.add_ok([str(rgb_ok)])
            window.load_ng(str(rgb_ng))
            window.set_asset([(25,25),(75,25),(75,75),(25,75)])
            window.output_path.setText(str(root/'rgb_out'))
            original_asset = window.asset
            window.begin_ng_roi()
            window.ng_canvas.selection_changed.emit([(10,10),(90,10),(90,90),(10,90)])
            if window.asset is not original_asset or tuple(window.roi) != (.1,.1,.9,.9):
                raise RuntimeError('NG ROI overwrote donor or failed to normalize')
            if tuple(window.ok_canvas.points[0]) != (40.,32.):
                raise RuntimeError('NG ROI failed to map to OK')
            window.preview()
            wait_worker(window)
            if window.preview_result is None or window.preview_result[0].mode != 'RGB':
                raise RuntimeError('RGB preview failed: '+window.message.text())
            window.export()
            wait_worker(window)
            if not window.last_run:
                raise RuntimeError('RGB export failed: '+window.message.text())
            rgb_run = Path(window.last_run)
            rgb_summary = json.loads((rgb_run/'summary.json').read_text(encoding='utf-8'))
            if rgb_summary['status'] != 'complete' or rgb_summary['completed'] != 2:
                raise RuntimeError('RGB export incomplete')
            for item in (rgb_run/'images').glob('*.bmp'):
                output = load_image(item)
                if output.mode != 'RGB' or output.size != rgb_base.size or int.from_bytes(item.read_bytes()[28:30], 'little') != 24:
                    raise RuntimeError('Wrong RGB output format')
                with Image.open(rgb_run/'masks'/f'{item.stem}.png') as mask:
                    np.testing.assert_array_equal(np.asarray(mask)>0,
                        np.any(np.asarray(output)!=np.asarray(rgb_base),axis=2))
                    ys,xs = np.nonzero(np.asarray(mask))
                    if not np.all((xs>=40)&(xs<360)&(ys>=32)&(ys<288)):
                        raise RuntimeError('Output escaped NG material ROI')
            window.apply_recipe(str(rgb_run/'recipe.json'))
            if window.asset.pixels.mode != 'RGB' or window.asset.reference_rgb is None:
                raise RuntimeError('RGB recipe restore failed')
            if tuple(window.roi) != (.1,.1,.9,.9):
                raise RuntimeError('NG ROI recipe restore failed')
            report.update(rgb_preview_mode='RGB', rgb_export_count=2, rgb_bmp_bits=24,
                          rgb_mask_matches_changed_pixels=True, rgb_recipe_restored=True,
                          ng_roi_mapped=True, ng_roi_pixels=[40,32,360,288], ng_roi_recipe_restored=True)
            # Real frozen multi-NG workflow: two color donors + one grayscale donor.
            rgb_ng_second=root/'TEST_ONLY_rgb_ng_second.bmp'
            second_donor=rgb_donor.copy()
            second_donor[28:72,30:70]=(70,45,85)
            Image.fromarray(second_donor).save(rgb_ng_second)
            window.load_ng(str(rgb_ng_second))
            window.set_asset([(25,25),(75,25),(75,75),(25,75)])
            window.begin_ng_roi()
            window.ng_canvas.selection_changed.emit([(20,20),(80,20),(80,80),(20,80)])
            window.load_ng(str(ng))
            window.set_asset([(25,25),(75,25),(75,75),(25,75)])
            window.begin_ng_roi()
            window.ng_canvas.selection_changed.emit([(20,20),(80,20),(80,80),(20,80)])
            window.add_ok([str(ok)])
            window.output_path.setText(str(root/'pool_out'))
            window.export()
            wait_worker(window)
            pool_run=Path(window.last_run)
            pool_summary=json.loads((pool_run/'summary.json').read_text(encoding='utf-8'))
            if pool_summary['status']!='complete' or pool_summary['completed']!=4 or pool_summary['pool_entries']!=3:
                raise RuntimeError('Multi-NG export failed: '+window.message.text())
            entries={entry.entry_id:entry for entry in window.ready_entries()}
            for line in (pool_run/'manifest.jsonl').read_text(encoding='utf-8').splitlines():
                record=json.loads(line)
                chosen=entries[record['pool_entry_id']]
                if record['image_mode']!=chosen.asset.pixels.mode or record['source_roi_normalized']!=list(chosen.roi):
                    raise RuntimeError('Pool color or per-NG ROI mismatch')
                l,t,r,b=record['placement_xyxy'];rl,rt,rr,rb=record['allowed_roi_xyxy']
                if not (rl<=l<r<=rr and rt<=t<b<=rb):
                    raise RuntimeError('Pool placement escaped selected NG region')
            window.apply_recipe(str(pool_run/'recipe.json'))
            if len(window.ready_entries())!=3 or len(window.ng_documents)!=3:
                raise RuntimeError('Multi-NG recipe restore failed')
            report.update(multi_ng_entries=3,multi_ng_generated=4,multi_ng_color_roi_matched=True,multi_ng_recipe_restored=True)
            window.quantity_mode.setCurrentIndex(window.quantity_mode.findData('total'))
            window.batch_total.setValue(5)
            window.output_path.setText(str(root/'exact_total_out'))
            window.export();wait_worker(window)
            total_run=Path(window.last_run)
            total_summary=json.loads((total_run/'summary.json').read_text(encoding='utf-8'))
            if total_summary['status']!='complete' or total_summary['total']!=5 or total_summary['completed']!=5:
                raise RuntimeError('Frozen exact total failed: '+window.message.text())
            if [p['count'] for p in total_summary['planned_ok_counts']]!=[3,2] or len(list((total_run/'images').glob('*.bmp')))!=5:
                raise RuntimeError('Frozen total allocation or file count differs')
            window.apply_recipe(str(total_run/'recipe.json'))
            if window.quantity_mode.currentData()!='total' or window.batch_total.value()!=5:
                raise RuntimeError('Frozen total quantity recipe restore failed')
            report.update(exact_total_export=5,exact_total_allocation=[3,2],exact_total_recipe_restored=True)
            # New UI contracts and native VT XML are checked in the frozen process.
            window.auto_reference.setChecked(False);window.reference.setValue(173)
            if not window.reference.isEnabled() or window.settings().reference_gray!=173:
                raise RuntimeError('Manual background reference failed')
            window.auto_reference.setChecked(True)
            if window.reference.isEnabled() or window.settings().reference_gray!=0:
                raise RuntimeError('Auto background reference must disable manual input')
            window.ng_list.clearSelection()
            window.ng_list.item(1).setSelected(True);window.ng_list.item(2).setSelected(True)
            window.remove_ng()
            window.ok_list.clearSelection()
            window.ok_list.item(1).setSelected(True);window.remove_ok()
            window.reset_roi();window.begin_ng_roi()
            window.ng_canvas.selection_changed.emit([(5,5),(35,5),(35,35),(5,35)])
            window.ng_canvas.selection_changed.emit([(65,65),(95,65),(95,95),(65,95)])
            if len(window.rois)!=2:
                raise RuntimeError('Multiple allowed regions were not retained')
            window.vt_xml_check.setChecked(True)
            window.output_path.setText(str(root/'refined_out'))
            window.export();wait_worker(window)
            refined_run=Path(window.last_run)
            import xml.etree.ElementTree as ET
            from vt_xml import ROOT_TYPE,POLYGON_TYPE,POINT_TYPE,PROFILE
            refined_records=[json.loads(s) for s in (refined_run/'manifest.jsonl').read_text(encoding='utf-8').splitlines()]
            if len(refined_records)!=5:
                raise RuntimeError('Refined batch incomplete: '+window.message.text())
            for record in refined_records:
                if len(record.get('allowed_rois_xyxy',[]))!=2:
                    raise RuntimeError('Multiple region metadata missing')
                l,t,r,b=record['placement_xyxy'];rl,rt,rr,rb=record['allowed_roi_xyxy']
                if not (rl<=l<r<=rr and rt<=t<b<=rb):
                    raise RuntimeError('Patch crossed permitted region boundary')
                doc=ET.parse(refined_run/record['vt_xml']).getroot()
                nodes=doc.find('_ItemsData').findall(POLYGON_TYPE)
                if doc.tag!=ROOT_TYPE or not nodes or record.get('vt_xml_profile')!=PROFILE:
                    raise RuntimeError('VT polygon XML missing')
                points=[(float(p.findtext('x')),float(p.findtext('y'))) for node in nodes for p in node.find('_PolygonPoints').findall(POINT_TYPE)]
                x0,y0,x1,y1=record['bbox_xyxy']
                if [min(x for x,y in points)+1,min(y for x,y in points)+1,max(x for x,y in points)+1,max(y for x,y in points)+1]!=[x0,y0,x1,y1]:
                    raise RuntimeError('VT polygon extent differs from changed-pixel bbox')
            window.apply_recipe(str(refined_run/'recipe.json'))
            if len(window.rois)!=2 or not window.auto_reference.isChecked():
                raise RuntimeError('Refined recipe restore failed')
            from app import AdaptiveImageList
            adaptive=AdaptiveImageList();adaptive.update_height()
            if adaptive.height()!=80:raise RuntimeError('Empty list height differs')
            adaptive.addItems([str(i) for i in range(20)]);adaptive.update_height()
            if adaptive.height()!=180:raise RuntimeError('Long list height differs')
            adaptive.deleteLater()
            from ui_controls import ModeStrip
            if not isinstance(window.ng_mode_picker,ModeStrip):
                raise RuntimeError('Canvas modes are not flat tool buttons')
            report.update(auto_reference_disabled=True,adaptive_list_bounds=[80,180],flat_canvas_tools=True,
                          multi_roi_regions=2,vt_xml_export_count=5,vt_xml_polygon_export=True,multi_roi_recipe_restored=True)
            # The frozen GUI compiles the generated source and executes real C#.
            toolbox.select_page(2);script_page=toolbox.script
            # Exercise DPAPI from the packaged executable, in an isolated workspace.
            from work_session import Workspace
            working = Workspace(root / 'test-drafts')
            before_draft = script_page.form_state()
            working.save(toolbox, [2])
            script_page.product.setText('TEST_ONLY_changed')
            Workspace(working.root).restore(toolbox)
            if script_page.form_state() != before_draft:
                raise RuntimeError('Packaged script draft could not be restored')
            report['script_draft_restored'] = True
            from code_preview import CSharpPreview
            preview=script_page.code_views[0];preview.highlighter.rehighlight()
            if not isinstance(preview,CSharpPreview) or not preview.document().firstBlock().layout().formats():
                raise RuntimeError('Frozen C# syntax highlighting missing')
            script_page.ngtype_text.setText(' 污点 - 接头 - 内装折角 - 导流层缺失 - 导流层折角 ')
            script_page.refresh()
            if script_page.config['types']!=['污点','接头','内装折角','导流层缺失','导流层折角']:
                raise RuntimeError('NGtype automatic parsing failed')
            script_page.tabs.setCurrentIndex(1);script_page.ai_result.setCurrentIndex(1)
            script_page.labels.setPlainText('污点，胶滴，接头')
            script_page.start_test('frame');wait_worker(script_page)
            if script_page.output_values.item(0,2).text()!='0|0|1|1|1' or script_page.output_values.item(1,2).text()!='污点':
                raise RuntimeError('Frozen script generation or compiled C# result differs: '+script_page.message.text())
            script_page.start_test('regression');wait_worker(script_page)
            if '18 / 18' not in script_page.test_status.text():raise RuntimeError('Frozen script regression failed')
            from script_generator import default_config
            no_ai=default_config();no_ai['use_ai']=False;script_page.load_config(no_ai)
            script_page.ai_result.setCurrentIndex(1);script_page.array_state.setCurrentIndex(2)
            script_page.start_test('frame');wait_worker(script_page)
            if '0 次' not in script_page.test_status.text() or script_page.output_values.item(0,2).text()!='1|1|1|1|1':
                raise RuntimeError('Frozen no-AI compatibility failed')
            report.update(script_gui_compiled=True,script_regression_passed=18,script_no_ai_compatible=True,script_ngtype_auto_parse=True,script_csharp_highlight=True)
            # Exercise two VM label arrays with identical text and different meanings.
            multi=default_config()
            multi['ai_sources']=[dict(name='结构',result='aiResult',labels='Label_name'),
                                 dict(name='内装',result='aiResult2',labels='Label_name2')]
            multi['aliases']=[dict(source='结构',match='exact',value='折角',type='导流层折角'),
                              dict(source='内装',match='exact',value='折角',type='内装折角')]
            script_page.load_config(multi)
            for _,flag,state,labels in script_page.test_channels.values():
                flag.setCurrentIndex(1)
                state.setCurrentIndex(0)
                labels.setPlainText('折角')
            script_page.start_test('frame')
            wait_worker(script_page)
            if script_page.output_values.item(0,2).text()!='1|1|0|1|0':
                raise RuntimeError('Multi-AI script failed: '+script_page.message.text())
            report['script_multi_ai']=True
            # New port editor must affect the compiled source, including array API keys.
            script_page.load_config(default_config());panel=script_page.variables
            panel.tables['输入'].item(2,1).setText('检测标签')
            panel.tables['输出'].item(0,1).setText('检测位串')
            script_page.ai_result.setCurrentIndex(1);script_page.labels.setPlainText('污点，接头')
            script_page.array_state.setCurrentIndex(0);script_page.start_test('frame');wait_worker(script_page)
            if script_page.output_values.item(0,0).text()!='检测位串' or script_page.output_values.item(0,2).text()!='0|0|1|1|1':
                raise RuntimeError('Frozen editable port C# execution failed')
            if panel.tables['输入'].rowCount()!=8 or panel.tables['输出'].rowCount()!=4:
                raise RuntimeError('Frozen input/output groups differ')
            import zipfile,struct
            server=b'<Root><ModuleBase><Module Index="9" Name="ShellModule" DisplayName="Script"/><Module Index="13000" Name="GlobalVariableModule"/></ModuleBase><ProceduresInfo><ProcedureBase><Procedure Index="10001" DisplayName="Inspection"/></ProcedureBase><ProcedureInsideModules><Procedure Index="10001"><Inside Index="9"/></Procedure></ProcedureInsideModules></ProceduresInfo></Root>'
            payload=b''
            for field,direction,name,kind in ((b'DynamicInData','Input','aiResult','int'),(b'DynamicOutData','Output','NG_name','string')):
                payload+=field+b'\0'*12+('<ParamRoot><Categorys><Category Name="'+direction+'"><Items><Filter Name="%'+name+'%" ValueType="'+kind+'"/></Items></Category></Categorys></ParamRoot>').encode()
            categories=('<Root><VarItem Name="%Inspection_次品分类%" Type="string"><Value>接头-污点</Value>'
                        '</VarItem><GroupInfo>分组0\v检测精度</GroupInfo></Root>').encode()
            frame=struct.pack('>II',7,2)
            for name,record in ((b'9-ShellModule.mdata',payload),(b'13000-GlobalVariableModule.mdata',categories)):
                frame+=name.ljust(512,b'\0')+struct.pack('>I',len(record))+record
            sol_path=root/'TEST_ONLY.sol'
            with zipfile.ZipFile(sol_path,'w') as archive:
                archive.writestr('SolutionFile/VmServer.xml',server);archive.writestr('SolutionFile/MoudleFrame',frame)
            before=sol_path.read_bytes();panel.start_read(str(sol_path));wait_worker(script_page)
            if panel.flow.currentText()!='Inspection' or panel.tables['输入'].rowCount()!=1 or panel.tables['输出'].rowCount()!=1 or before!=sol_path.read_bytes():
                raise RuntimeError('Frozen SOL metadata extraction failed: '+panel.status.text())
            report.update(script_editable_ports=True,script_variable_groups=True,sol_readonly_ports=True)
            script_page.tabs.setCurrentIndex(0);panel.source.setCurrentIndex(0);app.processEvents()
            if (not panel.open_button.isVisible() or not panel.write_button.isVisible() or not panel.write_button.isEnabled()
                    or panel.isAncestorOf(panel.open_button) or not panel.selectors.isVisible()):
                raise RuntimeError('SOL open/target/apply must stay in the main script workspace')
            report['script_sol_main_workflow']=True
            script_page.apply_sol_module(panel.selected_module(),{})
            script_page.stage_button.click()
            if (script_page.ngtype_text.text()!='接头-污点' or not panel.flow.property('vtStaged')
                    or not panel.module.property('vtStaged') or before!=sol_path.read_bytes()):
                raise RuntimeError('Frozen SOL classification import or staging failed')
            report['script_sol_stage']=True
            bridge=RESOURCE_ROOT / 'vm_bridge/SolScriptHost.cs'
            if not bridge.is_file() or not hasattr(panel,'write_button'):raise RuntimeError('SOL SDK adapter or apply control missing')
            report['sol_apply_adapter_available']=True
            toolbox.select_page(3);camera_page=toolbox.camera
            from camera_model import CameraSettings, calculate, workflow_settings
            initial = camera_page.settings()
            template = camera_page.plan
            template_nodes = {node['key']: node['value'] for node in template['nodes'] if not node['selectors']}
            if (initial.camera_model_id != 'MV-CL024-91GM' or initial.line_inverters != {'Line0':True,'Line4':True}
                    or tuple(template_nodes[key] for key in ('PreDivider','Multiplier','PostDivider','Height')) != (2,3,1,3000)
                    or template['metrics']['height_reserve_lines'] != 0
                    or template['metrics']['product_image_width_px'] != 2000
                    or template['metrics']['line_triggers_per_cycle'] != 3000
                    or camera_page.encoder_count_result.text() != '2000'
                    or camera_page.controls['encoder_resolution'].value() != 1000
                    or camera_page.controls['encoder_input_multiplier'].currentData() != 2
                    or camera_page.line_results['height'][1].text() != '3000'
                    or (initial.a_debounce_ns, initial.z_debounce_ns) != (200,400)):
                raise RuntimeError('The bundled CL024 template did not produce the expected capture plan')
            report['camera_worksite_reference'] = True

            camera_page.controls['target_width_mm'].setValue(180)
            camera_page.controls['target_length_mm'].setValue(210)
            plan = camera_page.recalculate()
            if (plan['blocking'] or plan['metrics']['height'] != 2333
                    or plan['metrics']['theoretical_image_height'] != 2333
                    or 'cycle_travel_mm' in camera_page.controls or camera_page.write_button.isEnabled()):
                raise RuntimeError('Product-ratio Height or camera write guard failed')
            report['camera_aspect_height'] = True
            camera_page.controls['measured_product_width_px'].setValue(1800.9)
            camera_page.controls['encoder_input_multiplier'].setCurrentIndex(
                camera_page.controls['encoder_input_multiplier'].findData(1))
            plan = camera_page.recalculate()
            if (plan['metrics']['height'] != 2101 or plan['metrics']['line_triggers_per_cycle'] != 2500
                    or plan['metrics']['product_image_width_source'] != 'measured'
                    or camera_page.encoder_count_result.text() != '1000'):
                raise RuntimeError('Measured product width or effective pulse calculation failed')
            camera_page.load_settings(workflow_settings())
            metrics = camera_page.plan['metrics']
            camera_page.connection_button.setChecked(True)
            for _ in range(8):app.processEvents()
            if camera_page.optics_summary.y()<=camera_page.metrics.geometry().bottom():
                raise RuntimeError('Camera connection view overlaps summary and result table')
            if len({c.size().toTuple() for c in (camera_page.language_box,camera_page.connection_button,camera_page.files_button)})!=1:
                raise RuntimeError('Camera toolbar control sizes differ')
            if camera_page.line_trigger_source.currentData()!='FrequencyConverter':
                raise RuntimeError('Line trigger UI must show frequency converter output')
            camera_page.connection_button.setChecked(False)
            report.update(camera_connection_layout=True,camera_line_source=True)
            from camera_presets import CameraPresetStore
            original_store=camera_page.preset_store;camera_page.preset_store=CameraPresetStore(root/'TEST_ONLY_presets.json')
            if len(camera_page.page_preset_controls)!=6 or any(choice.count()!=2 for choice,_,_ in camera_page.page_preset_controls.values()):
                raise RuntimeError('Camera pages must have two explicit presets each')
            camera_page.line_trigger_source.setCurrentIndex(camera_page.line_trigger_source.findData('Software'));camera_page.recalculate()
            if not camera_page.line_trigger_source.isEnabled() or camera_page.plan['metrics']['line_triggers_per_cycle'] is not None:
                raise RuntimeError('Editable line source must not reuse converter timing')
            camera_page.apply_page_preset('trigger');camera_page.preset_store=original_store
            if camera_page.settings().line_source!='FrequencyConverter':raise RuntimeError('Camera page preset did not restore reference trigger source')
            report.update(camera_page_presets=True,camera_editable_line_source=True)
            if camera_page.device_actions.isHidden() or camera_page.result_tabs.count()!=4 or camera_page.inspect_button.text()!='读取并对比':
                raise RuntimeError('Frozen camera read/compare/write actions are not directly accessible')
            from camera_snapshot import compare_presets
            raw_rows=compare_presets(None,{'trigger':{'slot':0,'values':{'frame_selector':'FrameBurstStart','frame_line':'Line3'}}})
            if next(r for r in raw_rows if r['field']=='frame_line')['status']!='未读取':
                raise RuntimeError('Preset comparison must remain independent of calculation')
            report['camera_read_compare_write_workflow']=True
            original_camera_settings=camera_page.settings(validate=False)
            original_model_store=camera_page.preset_store;camera_page.preset_store=CameraPresetStore(root/'TEST_ONLY_model_presets.json')
            camera_page.finished_result('scan',{'sdk_version':'package-check','devices':[
                {'uid':'package-check:mono','model':'MV-CL024-91GM','serial':'TEST','transport':'GigE'}]})
            if camera_page.camera_type.currentData()!='line2k' or camera_page.camera_type.isEnabled():
                raise RuntimeError('Frozen camera model did not follow the selected device')
            model=camera_page.preset_model();image_preset=camera_page.preset_store.values('imaging',0,model)
            if model not in camera_page.page_preset_controls['imaging'][0].currentText() or image_preset.get('gain')!=0 or image_preset.get('width_override')!=0:
                raise RuntimeError('CL024 presets must be named and isolated from CL042 MFS values')
            report['camera_model_presets']=True
            camera_page.fit_metrics();cell=camera_page.io_table.cellWidget(0,0)
            if camera_page.io_table.rowHeight(0)<cell.minimumSizeHint().height()+2:
                raise RuntimeError('Digital IO preset controls are clipped by the property row')
            report['camera_io_preset_layout']=True
            camera_page.finished_result('scan',{'sdk_version':'package-check','devices':[]})
            camera_page.preset_store=original_model_store
            camera_page.load_settings(original_camera_settings)
            report['camera_auto_device_model']=True
            from camera_mfa import read_mfa
            if ('MFA' not in camera_page.mfa_button.text() or
                    any('MFA' in action.text() for action in camera_page.files_button.menu().actions())):
                raise RuntimeError('MFA import must be on the device bar')
            report['camera_mfa_import']=True
            from camera_transaction import USER_SET_SAVE_DELAY_S
            if USER_SET_SAVE_DELAY_S!=3.0:raise RuntimeError('Production UserSet Save delay missing')
            report['camera_save_delay']=True
            from diagnostic_log import setup_logging,snapshot
            debug_store=setup_logging();debug_path=snapshot('package-check',{'test_only':True})
            if not debug_store or not debug_path.is_file() or 'camera' not in toolbox.diagnostic_state():
                raise RuntimeError('Frozen global logs or state snapshots unavailable')
            from diagnostic_ui import DiagnosticDialog
            debug_dialog=DiagnosticDialog(toolbox);debug_dialog.refresh();debug_dialog.close()
            report['global_diagnostics']=True
            if camera_page.controls['working_distance_mm'].isHidden() or not camera_page.controls['working_distance_mm'].isEnabled() or not camera_page.controls['framing_source'].isHidden():
                raise RuntimeError('Frozen automatic camera input layout failed')
            if (metrics['material_width_px'],metrics['material_height_px'])!=(1862,3724):
                raise RuntimeError('Frozen material pixel calculation failed')
            camera_page.controls['working_distance_mm'].setValue(200);camera_page.recalculate()
            if camera_page.settings().framing_source!='distance' or abs(camera_page.controls['horizontal_margin_percent'].value()-19.47)>.001:
                raise RuntimeError('Frozen distance edit did not calculate FOV and margin')
            camera_page.controls['horizontal_margin_percent'].setValue(10);camera_page.recalculate()
            if camera_page.settings().framing_source!='material' or abs(camera_page.controls['working_distance_mm'].value()-184.152)>.001:
                raise RuntimeError('Frozen margin edit did not calculate distance')
            report.update(camera_auto_reciprocal=True,camera_material_pixels=True)
            wd=camera_page.controls['working_distance_mm'];fixed_distance=wd.value()
            camera_page.lock_buttons['working_distance_mm'].click()
            camera_page.controls['target_width_mm'].setValue(210);camera_page.recalculate()
            if (not wd.isReadOnly() or wd.value()!=fixed_distance or wd.buttonSymbols().name!='NoButtons' or
                    abs(camera_page.controls['horizontal_margin_percent'].value()-4.76)>.001 or
                    camera_page.controls['multiplier'].buttonSymbols().name=='NoButtons'):
                raise RuntimeError('Frozen fixed value or scoped lock control failed')
            camera_page.controls['target_width_mm'].setValue(200);camera_page.recalculate()
            camera_page.lock_buttons['working_distance_mm'].click()
            report['camera_fixed_values']=True
            from camera_model import CameraSettings
            camera_page.load_settings(CameraSettings(kind='area',target_length_mm=120,frame_selector='FrameStart'))
            if any(n['key']=='PreDivider' for n in camera_page.plan['nodes']) or camera_page.controls['multiplier'].isEnabled():
                raise RuntimeError('Frozen area camera plan included line-scan encoder controls')
            camera_page.load_settings(workflow_settings())
            for key in ('area5mp','area5mp_color','area5mp_standard','area5mp_standard_color'):
                camera_page.camera_type.setCurrentIndex(camera_page.camera_type.findData(key))
                camera_page.controls['working_distance_mm'].setValue(200)
                camera_page.controls['target_length_mm'].setValue(400)
                camera_page.recalculate()
                if not camera_page.plan['blocking']:
                    raise RuntimeError('Oversize CS050 material must exceed fixed-distance field of view: '+key)
                camera_page.controls['target_length_mm'].setValue(160)
                camera_page.controls['target_width_mm'].setValue(200)
                camera_page.recalculate()
                area=camera_page.plan
                if area['blocking'] or (area['metrics']['width'],area['metrics']['height'])!=(2448,2048):
                    raise RuntimeError('Frozen CS050 full-frame plan failed: '+key)
                selector='FrameBurstStart' if key.startswith('area5mp_standard') else 'FrameStart'
                if (area['settings']['frame_selector'],area['settings']['frame_line'],area['settings']['exposure_us'])!=(selector,'Line0',45):
                    raise RuntimeError('Frozen CS050 frame trigger or exposure did not initialize')
                if any(n['key'] in ('LineDebouncerTimeNs','PreDivider','EncoderSourceA') for n in area['nodes']):
                    raise RuntimeError('Frozen CS050 write plan included line-scan fields')
            report['camera_cs050_v5']=True
            for key,pixel_format in (('area5mp_standard_color','BayerGR8'),('area5mp_standard','Mono8')):
                camera_page.camera_type.setCurrentIndex(camera_page.camera_type.findData(key))
                camera_page.load_cs050_field_reference()
                field_plan={(entry['selectors'].get('LineSelector'),entry['key']):entry['value']
                            for entry in camera_page.plan['nodes']}
                if (field_plan.get((None,'TriggerSource'))!='Software' or field_plan.get((None,'PixelFormat'))!=pixel_format
                        or any(field_plan.get((line,'LineMode'))!='Strobe' or field_plan.get((line,'StrobeLineDuration'))!=20000
                               for line in ('Line1','Line2'))):
                    raise RuntimeError('Frozen CS050 field reference plan did not reproduce '+key)
            report.update(camera_page=True,camera_calculation=True,camera_area_plan=True,camera_write_guard=True)
            if camera_page.form_tabs.isTabVisible(camera_page.basic_tab_count) or not camera_page.tabs.isHidden() or not camera_page.devices_bar.isHidden():
                raise RuntimeError('Frozen camera default view did not hide advanced details')
            camera_page.load_settings(CameraSettings(target_length_mm=280,image_vertical_margin_mm=12))
            metrics=camera_page.plan['metrics']
            if metrics['height'] != 2867 or metrics['height_reserve_lines'] != 0:
                raise RuntimeError('Frozen camera capture height calculation failed')
            camera_page.load_settings(CameraSettings(precision_source='optics',focal_length_mm=25,pixel_pitch_um=7))
            if abs(camera_page.plan['metrics']['x_mm_per_px']-.112)>1e-9:
                raise RuntimeError('Frozen camera optical estimate failed')
            report.update(camera_simple_default=True,camera_optical_estimate=True)
            for asset in ('chevron-down.svg','plus.svg','minus.svg'):
                if QtGui.QIcon(str(RESOURCE_ROOT / 'assets'/asset)).pixmap(16,16).isNull():
                    raise RuntimeError('Frozen camera control icon missing: '+asset)
            combo=camera_page.camera_type;combo.showPopup();app.processEvents()
            if not combo.view().isVisible():raise RuntimeError('Frozen styled camera dropdown did not open')
            combo.hidePopup();report['camera_styled_controls']=True
            camera_page.camera_type.setCurrentIndex(camera_page.camera_type.findData('area5mp'));camera_page.recalculate()
            if not camera_page.line_trigger_group.isHidden() or 'horizontal_margin_percent' not in camera_page.controls:
                raise RuntimeError('MVS camera tabs or area trigger visibility failed')
            camera_page.optical_mode.setCurrentIndex(camera_page.optical_mode.findData('precision_to_wd'))
            camera_page.controls['x_mm_per_px'].setValue(.15);camera_page.recalculate()
            if abs(camera_page.plan['metrics']['working_distance_mm']-.15*6/.00345)>.001:
                raise RuntimeError('Inverse optical calculation failed')
            camera_page.camera_type.setCurrentIndex(camera_page.camera_type.findData('line4k'));camera_page.recalculate()
            source=camera_page.controls['output0_source'];raw=source.currentData()
            if source.isEditable():raise RuntimeError('Output source must use device enum selection')
            camera_page.language_box.setCurrentIndex(camera_page.language_box.findData('en'))
            if source.currentData()!=raw or source.currentText()!=raw:raise RuntimeError('Translated options changed SDK values')
            report.update(camera_mvs_tabs=True,camera_inverse_optics=True,camera_enum_language=True)
            from PySide6.QtWidgets import QComboBox,QAbstractSpinBox
            number_fields=0
            for page_index in range(4):
                toolbox.select_page(page_index);app.processEvents()
                if page_index == 1:
                    # The defect number fields live on the synthesis settings tab.
                    window.controls.setCurrentIndex(2)
                    app.processEvents()
                choices=toolbox.pages.widget(page_index).findChildren(QComboBox)
                choice=next(c for c in choices if c.isVisible() and c.isEnabled())
                choice.showPopup();app.processEvents()
                if not choice.view().isVisible() or not choice.property('vtSharedReady'):
                    raise RuntimeError('Shared controls missing on page '+str(page_index))
                choice.hidePopup()
                # Qt 6.11.3 and 6.12.0 shrink this text area to 1 px under a style sheet, which leaves the values blank.
                for spin in toolbox.pages.widget(page_index).findChildren(QAbstractSpinBox):
                    if not spin.isVisible() or spin.buttonSymbols()!=QAbstractSpinBox.ButtonSymbols.NoButtons:continue
                    number_fields+=1
                    if spin.lineEdit().width()*2<=spin.width():
                        raise RuntimeError(f'Number box text area collapsed on page {page_index} under Qt {QtCore.qVersion()}')
            if number_fields<10:raise RuntimeError(f'Only {number_fields} number boxes were checked')
            window.controls.setCurrentIndex(0)
            report['number_fields_visible']=True
            camera_page.load_settings(CameraSettings(height_override=3200,ppr=2000,products_per_minute=400))
            keys={n['key']:n['value'] for n in camera_page.plan['nodes']}
            if camera_page.plan['blocking'] or keys.get('AcquisitionBurstFrameCount')!=1 or keys.get('AcquisitionMode')!='Continuous':
                raise RuntimeError('Single-product trigger configuration invalid')
            if 'product_pitch_mm' in camera_page.controls or 'AcquisitionLineRate' in keys:
                raise RuntimeError('Obsolete pitch input or inactive frequency write retained')
            report.update(shared_controls_four_pages=True,camera_independent_height=True,camera_single_frame=True)
            from app import Canvas
            from PySide6.QtGui import QMouseEvent
            pan_canvas=Canvas('TEST_ONLY right-button pan')
            pan_canvas.resize(450,300)
            pan_canvas.set_image(Image.new('L',(1200,1000),180))
            pan_canvas.show();app.processEvents()
            pan_canvas.auto_fit=False
            pan_canvas.resetTransform();pan_canvas.scale(1.5,1.5);pan_canvas.centerOn(600,500)
            before=(pan_canvas.horizontalScrollBar().value(),pan_canvas.verticalScrollBar().value())
            for kind,xy,button,buttons in (
                (QtCore.QEvent.Type.MouseButtonPress,(160,120),QtCore.Qt.MouseButton.RightButton,QtCore.Qt.MouseButton.RightButton),
                (QtCore.QEvent.Type.MouseMove,(210,150),QtCore.Qt.MouseButton.NoButton,QtCore.Qt.MouseButton.RightButton),
                (QtCore.QEvent.Type.MouseButtonRelease,(210,150),QtCore.Qt.MouseButton.RightButton,QtCore.Qt.MouseButton.NoButton)):
                pos=QtCore.QPointF(*xy)
                glob=QtCore.QPointF(pan_canvas.viewport().mapToGlobal(pos.toPoint()))
                event=QMouseEvent(kind,pos,glob,button,buttons,QtCore.Qt.KeyboardModifier.NoModifier)
                app.sendEvent(pan_canvas.viewport(),event)
            after=(pan_canvas.horizontalScrollBar().value(),pan_canvas.verticalScrollBar().value())
            pan_canvas.close()
            if after!=(before[0]-50,before[1]-30):
                raise RuntimeError('Frozen right-button canvas pan failed')
            report['right_button_pan']=True
        if getattr(sys, 'frozen', False):
            if (RESOURCE_ROOT/'training').exists() or (RESOURCE_ROOT/'assets/glue.safetensors').exists():
                raise RuntimeError('GPU module must be distributed separately')
            report['ai_module_separate'] = True
        if '--verify-glue' in sys.argv:
            from glue_ai import DEFAULT_PYTHON,WEIGHTS,GlueJob
            from engine import Settings
            from glue_ui import Training
            toolbox.select_page(1)
            toolbox.defect.source_mode.setCurrentIndex(1)
            dialog=Training(toolbox.defect.ai)
            report['glue_history']=len(dialog.samples)
            dialog.close()
            with GlueJob(DEFAULT_PYTHON,WEIGHTS,96,1.) as generator:
                _,_,rec=generator.make(Image.new('L',(128,128),190),Settings(class_name='胶滴'),1234)
                report['glue_gpu']=rec['device']
                report['glue_pixels']=rec['changed_pixel_count']
        toolbox.close()
        report['status'] = 'passed'
    except Exception:
        report['status'] = 'failed'
        report['traceback'] = traceback.format_exc()
    finally:
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    if '--verify-package' in sys.argv:
        index = sys.argv.index('--verify-package')
        if index+1 >= len(sys.argv):
            sys.exit(2)
        sys.exit(verify_package(sys.argv[index+1]))
    cli_args = sys.argv[1:]
    is_cli = Path(sys.executable).stem.casefold() in ('vatoolkitcli', 'vtstudiocli')
    if '--cli' in cli_args:
        cli_args.remove('--cli')
        is_cli = True
    if is_cli:
        from cli import main as cli_main
        sys.exit(cli_main(cli_args))
    if getattr(sys, 'frozen', False):
        from engine import VERSION
        from update_service import preferred_executable, start_executable
        if '--no-update-redirect' in sys.argv:
            sys.argv.remove('--no-update-redirect')
        else:
            try:
                newer = preferred_executable(VERSION, current_path=sys.executable)
                if newer:
                    start_executable(newer, sys.argv[1:])
                    sys.exit(0)
            except OSError:
                pass  # A moved or inaccessible update must not prevent launching the current copy.
    from app import main
    sys.exit(main())
