"""Copy the inference runtime from verified Windows wheels into a private plugin folder."""
import hashlib, zipfile, sys
from pathlib import Path
root=Path(__file__).resolve().parents[2]
work=root/'work/v2021'
wheels=work/'onnx'
out=work/'inference'
def unpack(glob,digest,dest,select=None):
    wheel,=list(wheels.glob(glob))
    with wheel.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=digest:raise ValueError(wheel)
    with zipfile.ZipFile(wheel) as z:
        for m in z.infolist():
            n=m.filename
            if not m.is_dir() and (not select or select(n)):
                if '..' in Path(n).parts or Path(n).is_absolute():raise ValueError(n)
                z.extract(m,dest)
if __name__=='__main__':
    unpack('onnxruntime_directml-1.24.4-cp312-cp312-win_amd64.whl','f2ecb68b7b7b259d2ef3112ae760149f9b5a1e7c0fbb73d539da6250a648a614',out,
           lambda n:n.startswith('onnxruntime/capi/') or n.count('/')==1 and n.startswith('onnxruntime'))
    unpack('packaging-26.4-py3-none-any.whl','81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2',out)
    if '--compiler' in sys.argv:
        compilelib=work/'onnx-compiler'
        unpack('ml_dtypes-0.7.0-cp312-cp312-win_amd64.whl','0b1d09c91aaa6f38052521d5377cecb1523f50d4aee7783183a955a6544b8ad6',compilelib)
        unpack('protobuf-7.37.0-cp310-abi3-win_amd64.whl','ede61b5c93df06bbb412067ea5b07cd150e1eddafe368a4434186947a4ae4522',compilelib)
        unpack('onnx-1.23.2-cp312-abi3-win_amd64.whl','9b382ba898a7c142a0801d03cf04ecabced96c1543c7b643a86f0928143802de',compilelib)
