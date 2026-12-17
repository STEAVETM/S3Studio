"""Offline pack integrity, alpha isolation and project-owned duplicates."""
from pathlib import Path
import sys, tempfile, json, hashlib, time, os, shutil
from collections import Counter
stage=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(stage))
import app,sequence,stock_media,captions,environment
from refine import np,cv2
def decode(raw):
    return cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_UNCHANGED)
def test():
    with tempfile.TemporaryDirectory() as folder:
        home=Path(folder)
        os.environ['S3STUDIO2_HOME']=folder
        table=stock_media._catalog(sequence.STOCK)
        assert len(table)==2264
        sample=next(rel for rel in table if rel.endswith('/Wst_Roller_Normal_00.png'))
        dup=home/'Stock'/sample
        dup.parent.mkdir(parents=True)
        shutil.copy2(sequence.STOCK/sample,dup)
        start=time.perf_counter()
        listed=stock_media.listing()
        print('stock read (ms)',round((time.perf_counter()-start)*1000),len(listed))
        assert len(listed)==2268
        assert len({i['unit'] for i in listed if 'unit' in i})==220
        assert Counter(i['stars'] for i in listed if 'stars' in i)=={j:174 for j in range(4,11)}
        assert not any('Shakespiral' in i['id'] and 'Normal' not in i['id'] for i in listed)
        assert len([i for i in listed if 'Shakespiral' in i['id']])==4
        dup.write_bytes(b'personal test')
        assert len(stock_media.listing())==2269
        tinted=0
        for rel,info in table.items():
            path=stock_media.resolve('app/'+rel)
            original=path.read_bytes()
            assert hashlib.sha256(original).hexdigest()==info['sha']
            frame=decode(original)
            assert frame is not None and frame.size
            if info.get('ink'):
                tinted+=1
                assert info['category']=='武器图标'
                assert stock_media.colored(path,'#000000')==original
                colored=decode(stock_media.colored(path,'#07aaee'))
                mask=(frame[:,:,3]>0)&np.all(frame[:,:,:3]==0,axis=2)
                assert int(mask.sum())==info['ink']
                assert np.all(colored[mask,:3]==[238,170,7])
                assert np.array_equal(colored[:,:,3],frame[:,:,3]) and np.array_equal(frame[~mask],colored[~mask])
            else:
                try:stock_media.colored(path,'#07aaee')
                except ValueError:pass
                else:raise AssertionError(rel)
        print('verified pngs',len(table),'ink',tinted)
        app.db=app.Library(home/'Library',offline=True,session={'agents':False})
        try:
            src=next(i['id'] for i in listed if i.get('unit')=='Bomb_Curling' and i.get('ink'))
            for tint in ('#07AAEE','#07aaee',None,'#000000','#ff00ff'):
                result=app.dispatch(dict(op='fine',action='import',stock=src,ink=tint))
                target=sequence.asset_path(app.db,result['stockAsset'])
                assert target.parent==app.db.home/'内置素材'
                assert target.read_bytes()==stock_media.colored(stock_media.resolve(src),tint or '#000000')
            assert len(result['assets'])==3
        finally:app.db.db.close()
        for f in captions.FONTS:
            cap=captions.definition('击倒了 · 魷魚 㐀䶿鿿\nSplatoon 3',dict(font=f))
            assert captions.raster(cap)[:,:,3].max()>0
        for name in ('DFPZongYiW7-GB','DFPZongYiW9-GB','DFPHuaZongW5-B5','DFPZongYiW9-B5'):
            for cp in (*range(0x3400,0x4DC0),*range(0x4E00,0xA000)):
                assert captions._face_for(name,chr(cp)) in captions.FONTS
        print('PASS: pack, per-pixel masks, imports, fonts and fallback')
if __name__=='__main__':test()
