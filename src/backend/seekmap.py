"""A seekable, read-only MP4 view for completed OBS-style fMP4 files.

The browser normally probes each moof on every new decoder. Translate the small
run tables to one front-loaded sample index. A single virtual mdat wraps the
unmodified file, so a Range read stays a direct file read plus a constant offset.
Unrecognized layouts use normal file serving, never guessed timestamps.
"""
from collections import OrderedDict
from pathlib import Path
import struct, threading
from refine import np

LIMIT=24*1024**2
cache=OrderedDict()
gate=threading.Lock()
building=threading.Semaphore(1)
def u32(buf,offset=0):return struct.unpack_from('>I',buf,offset)[0]
def word(n):return struct.pack('>I',n)
def full(n):return struct.pack('>Q',n)
def box(name,body):return word(len(body)+8)+name+body
def expect(ok):
    if not ok:raise ValueError('unsupported fragmented layout')
def children(buf):
    i=0
    while i<len(buf):
        n=u32(buf,i)
        expect(8<=n<=len(buf)-i)
        yield buf[i+4:i+8],buf[i+8:i+n]
        i+=n
def one(buf,name):
    result=[data for tag,data in children(buf) if tag==name]
    expect(len(result)==1)
    return result[0]
def table(name,body,stride=8):
    return box(name,word(0)+word(len(body)//stride)+body)
def duration(data,offset,ticks):
    expect(data[0]==0 and len(data)>=offset+4)
    return data[:offset]+word(ticks)+data[offset+4:]

class Track:
    def __init__(self,data):
        self.data=data
        self.ident=u32(one(data,b'tkhd'),12)
        md=one(data,b'mdia')
        self.scale=u32(one(md,b'mdhd'),12)
        self.video=one(md,b'hdlr')[8:12]==b'vide'
        expect(self.scale and one(md,b'hdlr')[8:12] in (b'vide',b'soun'))
        stbl=one(one(md,b'minf'),b'stbl')
        self.desc=one(stbl,b'stsd')
        expect(u32(self.desc,4)==1 and u32(one(stbl,b'stsz'),8)==0)
        expect(self.desc[12:16] in (b'avc1',b'mp4a',b'hev1',b'hvc1'))
        self.sizes=bytearray();self.times=bytearray();self.sync=bytearray();self.cts=bytearray()
        self.chunks=bytearray();self.offsets=[]
        self.count=self.ticks=self.last=self.present_end=0
    def add(self,traf,moof,lo,hi):
        # Accept constant sample durations and an explicit first sample sync flag.
        # VFR, encrypted, discontinuous and multirun fragments take the original route.
        hdr=one(traf,b'tfhd')
        flags=u32(hdr)
        expect(flags in (0x39,0x20038))
        if flags==0x39:expect(int.from_bytes(hdr[8:16],'big')==moof)
        tick,size,default=struct.unpack('>III',hdr[-12:])
        dt=one(traf,b'tfdt')
        expect(int.from_bytes(dt[4:],'big')==self.ticks)
        run=one(traf,b'trun')
        flags,n,delta=struct.unpack_from('>III',run)
        expect(0<n<=100000 and tick>0 and self.count+n<=2200000)
        expect(flags in ((0xa05,0x205) if self.video else (0x201,0x1)))
        start=moof+delta
        length=16 if self.video else 12
        if self.video:
            expect(not (u32(run,12)&0x10000) and default&0x10000)
            self.sync+=word(self.count+1)
        if flags&0x200:
            stride=2 if flags&0x800 else 1
            expect(len(run)==length+n*4*stride)
            nums=np.frombuffer(run,dtype='>u4',offset=length).reshape(-1,stride)
            sizes=nums[:,0]
            expect(sizes.min()>0)
            self.sizes.extend(sizes.tobytes())
            total=int(sizes.sum())
            if stride==2:
                offsets=nums[:,1]
                # B-frames can put the last presentation later than the decode
                # duration. An edit ending at the nominal DTS discards that frame.
                ends=(np.arange(1,n+1,dtype=np.int64)*tick+offsets)
                self.present_end=max(self.present_end,self.ticks+int(ends.max()))
                starts=np.r_[0,np.flatnonzero(offsets[1:]!=offsets[:-1])+1]
                runs=np.empty((len(starts),2),dtype='>u4')
                runs[:,0]=np.diff(np.r_[starts,n]);runs[:,1]=offsets[starts]
                self.cts+=runs.tobytes()
            elif self.video:self.cts+=word(n)+word(0)
        else:
            expect(size>0 and len(run)==length)
            self.sizes+=word(size)*n;total=size*n
        expect(lo<=start and start+total<=hi)
        self.offsets.append(start)
        if self.last!=n:
            self.chunks+=word(len(self.offsets))+word(n)+word(1)
            self.last=n
        self.times+=word(n)+word(tick)
        self.count+=n;self.ticks+=n*tick
    def make(self,movie_scale,shift):
        expect(self.count>0)
        length=(self.ticks*movie_scale+self.scale-1)//self.scale
        def rewrite(key,body):
            if key==b'tkhd':return duration(body,20,length)
            if key==b'mdhd':return duration(body,16,self.ticks)
            if key==b'elst':
                expect(len(body)==20 and u32(body,4)==1 and u32(body,12)<self.scale)
                end=max(self.ticks,self.present_end-u32(body,12))
                return duration(body,8,(end*movie_scale+self.scale-1)//self.scale)
            if key in (b'mdia',b'minf',b'edts'):
                return b''.join(box(k,rewrite(k,v)) for k,v in children(body))
            if key==b'stbl':
                chunks=b''.join(full(i+shift) for i in self.offsets)
                return (box(b'stsd',self.desc)+table(b'stts',self.times)+
                        (table(b'ctts',self.cts)+table(b'stss',self.sync,4) if self.video else b'')+
                        table(b'stsc',self.chunks,12)+box(b'stsz',word(0)+word(0)+word(self.count)+self.sizes)+table(b'co64',chunks))
            return body
        return box(b'trak',b''.join(box(k,rewrite(k,v)) for k,v in children(self.data)))

def build(p,size):
    with p.open('rb') as f:
        def read(tag,cap):
            n,k=struct.unpack('>I4s',f.read(8))
            expect(k==tag and 8<=n<=cap)
            result=f.read(n-8)
            expect(len(result)==n-8)
            return result
        brand=box(b'ftyp',read(b'ftyp',4096))
        header=read(b'moov',1024*1024)
        one(header,b'mvex')
        movie=one(header,b'mvhd');scale=u32(movie,12)
        tracks=[Track(d) for k,d in children(header) if k==b'trak']
        lookup={t.ident:t for t in tracks}
        expect(scale and 1<=len(tracks)<=5 and len(lookup)==len(tracks) and sum(t.video for t in tracks)==1)
        metadata=0
        while f.tell()<size:
            pos=f.tell()
            k=f.read(8)[4:]
            if k==b'mfra':break
            f.seek(pos)
            frag=read(b'moof',1024*1024)
            metadata+=len(frag)
            expect(metadata<=LIMIT)
            end=f.tell()
            n,k=struct.unpack('>I4s',f.read(8))
            expect(k==b'mdat' and n>8 and end+n<=size)
            for kind,data in children(frag):
                if kind==b'mfhd':continue
                expect(kind==b'traf')
                track=lookup[u32(one(data,b'tfhd'),4)]
                track.add(data,pos,f.tell(),end+n)
            expect(sum(len(t.sizes)+len(t.cts) for t in tracks)<LIMIT)
            f.seek(end+n)
    ticks=max(round(t.ticks*scale/t.scale) for t in tracks)
    mvhd=box(b'mvhd',duration(movie,16,ticks))
    def prefix(delta):
        return brand+box(b'moov',mvhd+b''.join(t.make(scale,delta) for t in tracks))+word(1)+b'mdat'+full(16+size)
    shift=len(prefix(0))
    expect(shift<=LIMIT)
    return prefix(shift)

def header(p,stat):
    if p.suffix.lower() not in ('.mp4','.m4v','.mov'):return b''
    key=(str(p),stat.st_size,stat.st_mtime_ns)
    with gate:
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
    with building:
        with gate:
            if key in cache:return cache[key]
        try:data=build(p,stat.st_size)
        except (OSError,ValueError,KeyError,IndexError,struct.error,OverflowError):data=b''
        with gate:
            cache[key]=data
            while len(cache)>32 or sum(map(len,cache.values()))>LIMIT:cache.popitem(last=False)
        return data
