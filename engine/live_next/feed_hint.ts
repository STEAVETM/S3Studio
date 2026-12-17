// Added by S3 Studio for the s3si.ts adapter on 2026-12-16 (GPLv3), notice added 2026-12-17.
// Candidate only. Counted events require a full, moving, native-PTS icon in refine.py.
// Coordinates relative to the engine's 686,790 feed crop. The right half of
// the icon is team ink and intentionally absent from the luminance sample.
export function hasBacking(data: Uint8Array, w: number, h: number): boolean {
  if (w < 510 || h < 260) return false;
  const y = (x: number, row: number) => {
    const k = 3 * (row * w + x);
    return (data[k] + 2 * data[k+1] + data[k+2]) / 4;
  };
  let dark=0;
  for(let x=126;x<502;x+=12){
    if(y(x,203)<112) dark++;
    if(y(x,244)<112) dark++;
  }
  if(dark<32) return false;
  let bright=0, shadow=0;
  for(let r=206;r<244;r+=3) for(let x=38;x<74;x+=3){
    const v=y(x,r);
    if(v>140) bright++;
    if(v<98) shadow++;
  }
  return bright>=17 && shadow>=12;
}
