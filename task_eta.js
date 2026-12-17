/* Server rates use a monotonic clock. Format calendar times locally, including midnight. */
function taskEta(eta,compact=false){
 const seconds=eta?.remainingSeconds
 if(!(seconds>0&&eta.finishAt>0))return eta?.stage==='封装与检查'?'正在收尾…':eta?.progress>=1?'正在收尾…':'正在估算…'
 const now=new Date(),end=new Date(eta.finishAt*1000)
 const pad=n=>String(n).padStart(2,'0')
 const day=d=>Date.UTC(d.getFullYear(),d.getMonth(),d.getDate())
 const offset=(day(end)-day(now))/86400000
 const date=offset===0?'':offset===1?'明天 ':end.getMonth()+1+'月'+end.getDate()+'日 '
 const clock=date+pad(end.getHours())+':'+pad(end.getMinutes())+(seconds<60?':'+pad(end.getSeconds()):'')
 const mins=Math.round(seconds/60),hours=Math.floor(mins/60)
 const span=seconds<60?seconds+' 秒':seconds<600?Math.floor(seconds/60)+' 分'+(seconds%60?' '+seconds%60+' 秒':'钟'):
  (hours?hours+' 小时':'')+(mins%60?(hours?' ':'')+mins%60+' 分钟':'')
 return (compact?'':'还需约 '+span+' · ')+'预计 '+clock+' 完成'
}
