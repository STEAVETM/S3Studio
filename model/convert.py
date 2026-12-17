"""Build RIFE 4.25 midpoint inference in ONNX from trusted weights. Build dependency only."""
import sys, hashlib
from pathlib import Path
import numpy as np
import torch
import onnx
from onnx import helper as h, numpy_helper, TensorProto as T

def export(src,dest):
    if hashlib.sha256(src.read_bytes()).hexdigest()!='6615790efd627772917205db291f51cd392528a157ecbb2ecaeec3bff8eb6de2':
        raise ValueError('unexpected RIFE 4.25 model')
    state=torch.load(src,weights_only=True,map_location='cpu')
    nodes=[]
    initial=[]
    numeric={}
    def const(value,kind=np.float16):
        tensor=np.asarray(value,kind)
        key=(tensor.shape,tensor.dtype,tensor.tobytes())
        if key in numeric:return numeric[key]
        name='c'+str(len(numeric))
        numeric[key]=name
        initial.append(numpy_helper.from_array(tensor,name))
        return name
    def op(typ,*inputs,n=1,**attributes):
        names=['o%d_%d'%(len(nodes),i) for i in range(n)]
        nodes.append(h.make_node(typ,list(inputs),names,name=typ+str(len(nodes)),**attributes))
        return names if n>1 else names[0]
    def split(x,sizes,axis=1):
        return op('Split',x,const(sizes,np.int64),axis=axis,n=len(sizes))
    def f(x):return op('Cast',x,to=T.FLOAT)
    def half(x):return op('Cast',x,to=T.FLOAT16)
    def up(x,s):
        if s==1:return x
        return op('Resize',x,'',const([1,1,s,s],np.float32),mode='linear',coordinate_transformation_mode='half_pixel')
    def conv(x,key,stride=1,transpose=False):
        parameters=[]
        for suffix in ['weight','bias']:
            name='module.'+key+'.'+suffix
            param=state[name].float()
            if '.conv.' in name:
                scale=state[name.split('.conv.')[0]+'.beta'].float().reshape(-1)
                param=param*scale.view((len(scale),)+(1,)*(param.ndim-1))
            initial.append(numpy_helper.from_array(param.half().numpy(),name))
            parameters.append(name)
        return op('ConvTranspose' if transpose else 'Conv',x,*parameters,strides=[stride]*2,pads=[1]*4)
    def act(x):return op('LeakyRelu',x,alpha=.2)
    def block(x,i):
        prefix='block%d.'%i
        for j in range(2):x=act(conv(x,prefix+'conv0.%d.0'%j,2))
        for j in range(8):
            x=act(op('Add',x,conv(x,prefix+'convblock.%d.conv'%j)))
        x=conv(x,prefix+'lastconv.0',2,True)
        return op('DepthToSpace',x,blocksize=2,mode='CRD')
    base='pair'
    encoded=base
    for i in range(3):
        encoded=act(conv(encoded,'encode.cnn%d'%i,2 if i==0 else 1))
    encoded=conv(encoded,'encode.cnn3',2,True)
    src=op('Concat',base,encoded,axis=1)
    full=f(src)
    flow=None
    warped=src
    for i,s in enumerate((16,8,4,2,1)):
        rgb,features=split(warped,[3,4])
        # Resize before concatenation to avoid a full-frame feature stack in early blocks.
        img0,img1=split(up(rgb,1/s),[1,1],0)
        enc0,enc1=split(up(features,1/s),[1,1],0)
        parts=[img0,img1,enc0,enc1,up('time',1/s)]
        if flow:
            parts.extend([up(side,1/s),up(op('Mul',flow,const(1/s)),1/s)])
        estimate=up(block(op('Concat',*parts,axis=1),i),s)
        delta,side=split(estimate,[4,9])
        delta=op('Mul',delta,const(s))
        flow=op('Add',flow,delta) if flow else delta
        uv=op('Concat',*split(flow,[2,2]),axis=0)
        grid=op('Add','xy',op('Mul',op('Transpose',f(uv),perm=[0,2,3,1]),'step'))
        warped=op('GridSample',full if i<4 else f(base),grid,mode='bilinear',padding_mode='border',align_corners=1)
        if i<4:warped=half(warped)
    a,b=split(warped,[1,1],0)
    w=op('Sigmoid',f(split(side,[1,8])[0]))
    out=op('Add',b,op('Mul',w,op('Sub',a,b)))
    shape=[2,3,'H','W']
    inputs=[h.make_tensor_value_info('pair',T.FLOAT16,shape),h.make_tensor_value_info('time',T.FLOAT16,[1,1,'H','W']),
            h.make_tensor_value_info('xy',T.FLOAT,[1,'H','W',2]),h.make_tensor_value_info('step',T.FLOAT,[2])]
    outputs=[h.make_tensor_value_info(out,T.FLOAT,[1,3,'H','W'])]
    model=h.make_model(h.make_graph(nodes,'RIFE-4.25-midpoint',inputs,outputs,initializer=initial),
                       opset_imports=[h.make_opsetid('',17)],producer_name='S3 Studio 2',ir_version=9)
    onnx.checker.check_model(model)
    dest.parent.mkdir(exist_ok=True,parents=True)
    onnx.save(model,str(dest))
    print('graph',dest.stat().st_size,hashlib.sha256(dest.read_bytes()).hexdigest())

if __name__=='__main__':export(Path(sys.argv[1]),Path(sys.argv[2]))
