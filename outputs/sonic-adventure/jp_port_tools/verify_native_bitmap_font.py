"""Compare original glyph pixels against independently decoded private font tables."""
import ctypes as C,hashlib,json,re,struct
from pathlib import Path
from verify_native_bitmap_upload import Bitmap
from verify_native_audio import bind

def verify_in_game(manifest,f,d,check):
    proof=manifest['bitmap_font_build'];tables={}
    for name,info in proof['font_inputs'].items():
        raw=Path(info['source']).read_bytes();check(hashlib.sha256(raw).hexdigest()==info['sha256'],'private font input hash '+name)
        values=[int(x,0) for x in re.findall(r'0x[0-9a-fA-F]+|[0-9]+',raw.decode())]
        tables[name]=values
    ascii_data=b''.join(struct.pack('<I',x) for x in tables['font_ascii.inc'])
    wide_data=b''.join(struct.pack('<I',x) for x in tables['font_wide.inc'])
    widths=tables['font_widths.inc']
    check(len(ascii_data)==96*72 and len(wide_data)==3423*72 and len(widths)==96,'private font table dimensions')
    draw=bind(f,'bitmap_print',None,C.c_void_p,C.c_char_p);clear=bind(f,'bitmap_clear',None,C.c_void_p)
    observed=[]
    def run(label,text,glyphs,cursor=(0,0),final=None):
        arena=(C.c_uint16*(64*64+32))();C.memset(arena,0xa5,C.sizeof(arena))
        bitmap=Bitmap();bitmap.width=bitmap.texture_width=64;bitmap.height=bitmap.texture_height=64
        bitmap.pixels=C.addressof(arena)+32;bitmap.ink=0xffff;bitmap.letter_spacing=2;bitmap.line_spacing=4
        bitmap.cursor_x=7;bitmap.cursor_y=9;clear(C.byref(bitmap))
        check(bitmap.cursor_x==0 and bitmap.cursor_y==0,'original bitmap clear resets cursor')
        bitmap.cursor_x,bitmap.cursor_y=cursor
        draw(C.byref(bitmap),text)
        expected=[0]*(64*64)
        for glyph,x,y in glyphs:
            for row in range(24):
                if not 0<=y+row<64:continue
                for col in range(24):
                    expected[(y+row)*64+x+col]=0xffff if glyph[row*3+col//8]&(1<<(col%8)) else 0
        actual=list(arena)[16:-16]
        check(actual==expected,'original glyph pixels match decoded font '+label)
        check(list(arena)[:16]==[0xa5a5]*16 and list(arena)[-16:]==[0xa5a5]*16,'glyph buffer guards intact '+label)
        if final is not None:check((bitmap.cursor_x,bitmap.cursor_y)==final,'original glyph cursor '+label)
        observed.append(dict(case=label,ink_pixels=sum(x!=0 for x in actual),pixel_sha256=hashlib.sha256(bytes(arena)[32:-32]).hexdigest()))
    for code in range(32,128):
        glyph=ascii_data[(code-32)*72:(code-31)*72]
        run('ascii_'+str(code),bytes([code]),[(glyph,0,0)],final=(widths[code-32]+3,0))
    for code,index in [(0x8140,0),(0x82a0,279),(0x889f,458)]:
        glyph=wide_data[index*72:(index+1)*72]
        run('sjis_'+hex(code),code.to_bytes(2,'big'),[(glyph,0,0)],final=(26,0))
    glyph=ascii_data[33*72:34*72];advance=widths[33]+3
    run('clip_top',b'A',[(glyph,0,-5)],cursor=(0,-5),final=(advance,-5))
    run('clip_bottom',b'A',[(glyph,0,55)],cursor=(0,55),final=(advance,55))
    run('wrap',b'A',[(glyph,0,28)],cursor=(63,0),final=(advance,28))
    run('newline',b'\nA',[(glyph,0,28)],final=(advance,28))
    x=(64-(widths[33]+1))//2
    run('center',b'\tA',[(glyph,x,0)],final=(x+advance,0))
    run('block',b'\aA\nA',[(glyph,x,0),(glyph,x,28)],final=(x+advance,28))
    (d/'bitmap_font.json').write_text(json.dumps(dict(cases=observed,ascii_characters=96,japanese_anchor_characters=3,guarded_pixel_buffers=True,texture_upload_verified=False,full_dialogue_playback=False),indent=2)+'\n')
