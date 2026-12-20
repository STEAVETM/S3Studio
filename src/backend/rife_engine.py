"""Full-frame RGB interpolation. Only the render worker loads the local model."""
from collections import OrderedDict
import hashlib, os, sys
from pathlib import Path
from refine import np,cv2,ROOT

FOLDER=ROOT/'inference'
MODEL=FOLDER/'rife425.onnx'
DIGEST='e3eaff83fa3a7d6418d22e6612b930cd034e66d0648c4020fb56635ef191fb50'

class Interpolator:
    def __init__(self):
        try:
            with MODEL.open('rb') as f:
                if hashlib.file_digest(f,'sha256').hexdigest()!=DIGEST:raise ValueError('模型校验未通过')
            if str(FOLDER) not in sys.path:sys.path.insert(0,str(FOLDER))
            import onnxruntime as ort
        except Exception as exc:
            raise RuntimeError('无法载入 AI 补帧模型或运行库，请修复安装 · '+str(exc)) from exc
        self.ort=ort
        self.gpu='DmlExecutionProvider' in ort.get_available_providers()
        self.backend='RIFE 4.25 · DirectML' if self.gpu else 'RIFE 4.25 · CPU'
        self.runners=OrderedDict()

    def _session(self,w,h):
        ort=self.ort
        opts=ort.SessionOptions()
        opts.enable_mem_pattern=False
        opts.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
        opts.add_free_dimension_override_by_name('W',w)
        opts.add_free_dimension_override_by_name('H',h)
        opts.inter_op_num_threads=1
        opts.intra_op_num_threads=min(max((os.cpu_count() or 4)//2,1),6)
        opts.log_severity_level=3
        providers=['CPUExecutionProvider']
        if self.gpu:providers.insert(0,'DmlExecutionProvider')
        session=ort.InferenceSession(str(MODEL),sess_options=opts,providers=providers)
        if self.gpu and session.get_providers()[0]!='DmlExecutionProvider':
            self.gpu=False
            self.backend='RIFE 4.25 · CPU'
        xy=np.empty((1,h,w,2),np.float32)
        xy[0,:,:,0]=np.linspace(-1,1,w,dtype=np.float32)
        xy[0,:,:,1]=np.linspace(-1,1,h,dtype=np.float32)[:,None]
        inputs={'xy':xy,'step':np.array([2/(w-1),2/(h-1)],dtype=np.float32),
                'time':np.empty((1,1,h,w),np.float16),'pair':np.empty((2,3,h,w),np.float16)}
        return session,inputs

    def _infer(self,left,right,fraction):
        ih,iw=left.shape[:2]
        h,w=(ih+63)//64*64,(iw+63)//64*64
        key=(h,w)
        if key not in self.runners:
            if len(self.runners)>=2:self.runners.popitem(last=False)
            self.runners[key]=self._session(w,h)
        self.runners.move_to_end(key)
        session,inputs=self.runners[key]
        inputs['time'].fill(fraction)
        for k,x in enumerate((left,right)):
            if iw!=w or ih!=h:x=cv2.copyMakeBorder(x,0,h-ih,0,w-iw,cv2.BORDER_REPLICATE)
            np.multiply(x.transpose(2,0,1),1/255.,out=inputs['pair'][k],dtype=np.float32)
        result=session.run(None,inputs)[0][0,:,:ih,:iw]
        if not np.isfinite(result).all():raise ValueError('生成的帧包含异常像素')
        np.multiply(result,255,out=result)
        np.rint(result,out=result)
        np.clip(result,0,255,out=result)
        return np.ascontiguousarray(result.transpose(1,2,0),dtype=np.uint8)

    def middle(self,left,right,fraction=.5):
        if not 0 < fraction < 1:
            raise ValueError('补帧时刻必须位于两帧之间')
        if left.shape!=right.shape or left.ndim!=3 or left.shape[2]!=3 or left.dtype!=np.uint8 or right.dtype!=np.uint8:
            raise ValueError('补帧需要相同尺寸的 RGB 视频帧')
        h,w=left.shape[:2]
        scale=min(1.,1920/max(h,w),1080/min(h,w))
        if scale<1:
            size=(max(1,round(w*scale)),max(1,round(h*scale)))
            left,right=(cv2.resize(x,size,interpolation=cv2.INTER_AREA) for x in (left,right))
        try:mid=self._infer(left,right,fraction)
        except Exception as first:
            if not self.gpu:raise RuntimeError('RIFE 补帧失败 · '+str(first)) from first
            self.close()
            self.gpu=False
            self.backend='RIFE 4.25 · CPU (DirectML 不可用)'
            try:mid=self._infer(left,right,fraction)
            except Exception as exc:raise RuntimeError('AI 补帧失败 · '+str(exc)) from exc
        if scale<1:mid=cv2.resize(mid,(w,h),interpolation=cv2.INTER_CUBIC)
        return mid

    def close(self):
        self.runners.clear()
