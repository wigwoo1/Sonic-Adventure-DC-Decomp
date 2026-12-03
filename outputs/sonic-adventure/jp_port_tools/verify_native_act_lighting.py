"""Actual GD filesystem and private test-card paths through original act lighting."""
import ctypes as C,hashlib,json,struct
from pathlib import Path
from native_packet_test_support import bind
from verify_native_read_queue import Disc
from verify_native_easy_projection import Work
from verify_native_backup_image import Header
from verify_native_vmu_fs import Time
from verify_native_gdfs import Info as FSInfo
I,U,P,F,S=C.c_int32,C.c_uint32,C.c_void_p,C.c_float,C.c_size_t
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def verify_in_game(b,f,fs,d,track,check):
    root=Path(__file__).resolve().parents[3]
    source=(C.c_ubyte*0x1650).in_dll(f,'sources_file');palette=bind(f,'jp_model_probe_palettes',P)();control=(C.c_ubyte*264).in_dll(f,'_nj_light_control_')
    light=(C.c_ubyte*bind(f,'jp_test_camera_light_bytes',U)())();bind(f,'jp_test_camera_light_save',None,P)(light)
    card=(C.c_ubyte*16384)();card_data=bind(f,'jp_test_lighting_card_buffer',None,P,I);card_data(card,0)
    stage_owner=C.CDLL(b['game_sound_DLL'])
    fields={n:C.c_int16.in_dll(stage_owner,n) for n in ('stage_current','act_current','stage_previous','act_previous','stage_next','act_next')}
    check(all(C.addressof(fields[n])==C.addressof(C.c_int16.in_dll(f,n)) for n in ('stage_current','act_current')),'Frame forwards current stage/act to the actual shared stage owner')
    saved_fields={n:v.value for n,v in fields.items()};disabled=I.in_dll(f,'save_disabled');drive=I.in_dll(f,'save_drive');editor=I.in_dll(f,'light_editor_mode')
    saved=(bytes(source),C.string_at(palette,24576),bytes(control),disabled.value,drive.value,editor.value)
    shading=(C.c_ubyte*32)();bind(f,'draw_get_shading',None,P)(shading);easy=Work();bind(f,'jp_easy_light_snapshot',None,P)(C.byref(easy))
    matrix=(F*16)();bind(f,'njGetMatrix',None,P)(matrix)
    base=P.in_dll(f,'_nj_base_matrix_ptr_');top=P.in_dll(f,'_nj_current_matrix_ptr_');depth=I.in_dll(f,'_stack_size_');maximum=I.in_dll(f,'_max_stack_size_')
    stack=(base.value,top.value,depth.value,maximum.value,C.string_at(base.value,maximum.value*64))
    geterr=bind(fs,'gdFsGetGlobalErr',I);seterr=bind(fs,'gdFsSetGlobalErr',None,I);old_err=geterr()
    def fs_info():v=FSInfo();check(bind(fs,'jp_gdfs_snapshot',I,P)(C.byref(v))==0,'Observe actual owned GDFS');return v
    before_fs=fs_info();disk=Disc(track);files=disk.files();reads=[];cases=[]
    def file_data(name):
        fad,size,isdir=files[name];assert not isdir;return disk.sectors(fad,(size+2047)//2048)
    readers={'SL':bind(f,'light_read_disc_sources',I,C.c_uint16,I),'PL':bind(f,'light_read_disc_palettes',I,C.c_uint16,I)}
    def decode(name):return (int(name[3],36)+(26 if name[2]=='1' else 0),ord(name[4])-ord('0'))
    def standard(prefix,stage,act):return prefix+('_' if stage<36 else '1')+'0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'[stage if stage<36 else stage-26]+chr(ord('0')+act)+'B.BIN'
    def raw_destination(kind):return bytes(source) if kind=='SL' else C.string_at(palette,24576)
    def fill_destination(kind,value):C.memset(C.addressof(source) if kind=='SL' else palette,value,len(source) if kind=='SL' else 24576)
    def check_main():
        count=I.from_buffer(control,256).value;ptr=bind(f,'jp_test_act_light_main',P)()
        check(0<count<=32 and (P*32).from_buffer(control)[count-1]==ptr,'Actual original creator registers static main light with shared Ninja owner')
        main=(C.c_ubyte*352)();world=(F*3)();bind(f,'jp_test_camera_light_data',None,P,P)(main,world)
        settings=struct.unpack_from('<6f',bytes(source),0x5a8);r,g,blue,spec,diff,ambient=settings
        check(bytes(main)[300:312]==struct.pack('<3f',ambient,diff,spec) and bytes(main)[336:352]==struct.pack('<4f',0,r,g,blue),'Actual initialized light takes source strengths and colors with original zero alpha')
        check(editor.value==0,'Original act initialization closes light editor')
    def act(stage_value,act_value):
        fields['stage_current'].value=stage_value;fields['act_current'].value=act_value
        bind(f,'light_load_act',None)();check_main()
    try:
        # Actual complete source/palette file inventory, including native GCC's
        # larger palette/offset owner and the original one-sector rounding.
        for name in sorted(files):
            kind=name[:2]
            if kind not in readers or name[2:3] not in ('_','1') or not name.endswith('.BIN') or files[name][2]:continue
            expected=file_data(name);stage_value,act_value=decode(name);capacity=len(source) if kind=='SL' else 24576
            check(len(expected)<=capacity,'Retail sector-rounded lighting file fits actual shared owner '+name)
            fill_destination(kind,0x5a)
            result=readers[kind](stage_value,act_value) if name.endswith('B.BIN') else bind(f,'light_read_disc',I,C.c_char_p,P)(name.encode(),C.addressof(source) if kind=='SL' else palette)
            check(result==1,'Original reader opens actual native GDFS file '+name)
            check(raw_destination(kind)==expected+b'\x5a'*(capacity-len(expected)),'Complete original file, sector padding and untouched owner tail '+name)
            reads.append(dict(name=name,stage=stage_value,act=act_value,reader='stage_act' if name.endswith('B.BIN') else 'generic',sector_bytes=len(expected),sha256=hashlib.sha256(expected).hexdigest()))
        check(len(reads)==158,'All 76 source and 82 palette files in supplied JP image read through actual GDFS')
        for kind in readers:
            act_value=next(v for v in range(1,10) if standard(kind,1,v) not in files);expected=file_data(standard(kind,1,0));fill_destination(kind,0x37)
            check(readers[kind](1,act_value)==1 and raw_destination(kind)==expected+b'\x37'*(len(raw_destination(kind))-len(expected)),'Original missing-act reader falls back to act zero '+kind)
        missing=next(s for s in range(64) if all(standard(k,s,0) not in files and standard(k,s,9) not in files for k in readers))
        disabled.value=1;act(missing,9)
        check(bytes(source)[0x5a0:0x5c0]==struct.pack('<ii6I',0,0,0x3f800000,0x3f800000,0x3f800000,0x3f4ccccc,0x3f800000,0x3e800000),'Missing source files retain exact original act-light defaults')
        check(C.string_at(palette,0x3000)==struct.pack('<II',0xffffffff,0xff000000)*(0x3000//8),'Missing palette files keep all six default palettes')
        cases.append('missing disc files/defaults')
        act(1,0);sl=file_data('SL_10B.BIN');pl=file_data('PL_10B.BIN')
        check(bytes(source)[:len(sl)]==sl and C.string_at(palette,len(pl))==pl,'Actual original act initialization reads supplied beach sources/palettes through GDFS')
        cases.append('disc lighting')
        # Main verifier creates this fresh blank test VMU. Formatting/saving
        # here cannot modify user media or retail inputs.
        media=d/'vmu/VMU_A1.VMU';check(media.is_file() and media.read_bytes()==bytes(131072),'Card-lighting test owns newly created blank private VMU')
        drive.value=0;date=Time(2026,12,3,12,0,0,4);volume=C.create_string_buffer(b'LIGHTING_TEST',32)
        def wait():
            for _ in range(10000):
                if bind(f,'buStat',I,I)(0)!=-1:return bind(f,'buGetLastError',I,I)(0)
            raise AssertionError('actual VMU command did not complete')
        check(bind(f,'buFormatDisk',I,I,P,I,P,U)(0,volume,4,C.byref(date),0)==0 and wait()==0,'Actual SDK formats fresh private VMU')
        check(bind(f,'buRemount',I,I)(0)==0 and wait()==0,'Actual SDK remounts formatted private VMU')
        codec_path=root/'work/sonic-adventure/jp-native-backup-image-v2/build_verification.json';cb=json.loads(codec_path.read_bytes());check(sha(cb['DLL'])==cb['DLL_sha256'],'Qualified original backup codec bytes preserved')
        codec=C.CDLL(cb['DLL']);image_build=bind(codec,'jp_backup_image_build',I,P,S,P);save=bind(f,'buSaveFile',I,I,C.c_char_p,P,U,P,U)
        card_sources=bytearray(0x600);struct.pack_into('<ii6f',card_sources,0x5a0,0x2400,0x800,.2,.4,.6,.3,.8,.15)
        card_palettes=bytes((i*17+3)&255 for i in range(0x3000))
        for name,payload in ((b'SONICADV_S08',bytes(card_sources)),(b'SONICADV_P08',card_palettes)):
            data=C.create_string_buffer(payload,len(payload));icons=C.create_string_buffer(512);icon_palette=C.create_string_buffer(32);header=Header()
            header.vms_comment=b'Lighting test';header.btr_comment=b'Private native-port fixture';header.game_name[:]=b'SONICADV_JP\0\0\0\0\0';header.icon_num=1;header.icon_speed=1
            header.icon_data=C.addressof(icons);header.icon_palette=C.addressof(icon_palette);header.save_data=C.addressof(data);header.save_size=len(payload)
            blocks=(640+len(payload)+511)//512;image=C.create_string_buffer(blocks*512)
            check(image_build(image,len(image),C.byref(header))==blocks and save(0,name,image,blocks,C.byref(date),0x80000000)==0 and wait()==0,'Original backup envelope and real filesystem save '+name.decode())
        disabled.value=0;sentinel=(C.c_ubyte*16384).from_buffer_copy(b'\x6d'*16384);card_data(sentinel,1)
        old_source=bytes(source);old_palette=C.string_at(palette,24576);act(1,0)
        check(bytes(source)==bytes(card_sources)+old_source[0x600:],'Original card source copy uses actual shared file owner and preserves tail')
        expected=card_palettes[:18*512-640]+b'\x6d'*(0x3000-(18*512-640))
        check(C.string_at(palette,24576)==expected+old_palette[0x3000:],'Original 18-block card palette read preserves documented stale tail in real shared card buffer')
        cases.append('real VMU sources/palettes and original partial palette behavior')
        before_source=bytes(source);before_palette=C.string_at(palette,24576)
        check(bind(f,'jp_light_read_card_sources',I,I,I)(1,9)==-1 and bind(f,'jp_light_read_card_palettes',I,I,I)(1,9)==-1,'Original malformed card fallback name is preserved and reports missing file')
        check(bytes(source)==before_source and C.string_at(palette,24576)==before_palette,'Missing card readers preserve destination owners')
        cases.append('missing card names')
        after=fs_info();check(after.live_handles==before_fs.live_handles and after.pending==before_fs.pending,'All actual lighting disc handles/requests retire while borrowed filesystem remains initialized')
    finally:
        disk.f.close();bind(f,'jp_test_camera_light_restore',None,P)(light);C.memmove(palette,saved[1],24576);C.memmove(control,saved[2],264);card_data(card,1)
        disabled.value,drive.value,editor.value=saved[3:]
        for n,v in saved_fields.items():fields[n].value=v
        C.memmove(stack[0],stack[4],len(stack[4]));base.value,top.value,depth.value,maximum.value=stack[:4];bind(f,'njSetMatrix',None,P,P)(None,matrix)
        bind(f,'draw_put_shading',None,P)(shading);bind(f,'jp_easy_light_restore',None,P)(C.byref(easy));seterr(old_err)
    check(bytes(source)==saved[0] and C.string_at(palette,24576)==saved[1] and bytes(control)==saved[2] and all(v.value==saved_fields[n] for n,v in fields.items()),'Act fixture restores shared sources/palettes/control and all stage fields')
    (d/'act_lighting.json').write_text(json.dumps(dict(status='original_act_disc_and_card_lighting_with_real_creation_verified',disc_files=reads,cases=cases,
        real_native_GDFS=True,real_private_VMU_card=True,actual_main_light_created=True,original_palette_partial_card_read_preserved=True,
        full_stage_or_point_light_rendering_verified=False,shared_state_restored=True,codec_build_sha256=sha(codec_path),verifier_sha256=sha(__file__),playable=False,overall_completion_percent=10),indent=2)+'\n')
