import {parse, type Site} from './Portable3D'

export type TraceFrame=number[][]
const maxFrames=2000
const maxPoints=1200000

export function collectModels(blocks:string[]):TraceFrame[]{
 if(blocks.length<2||blocks.length>maxFrames)throw Error('frames')
 let reference=''
 return blocks.map((block,i)=>{
   const sites:Site[]=[]
   const points=parse(block,sites)
   if(points.length<2||points.length!==sites.length||points.length*blocks.length>maxPoints)throw Error('size')
   const key=JSON.stringify(sites)
   if(i===0)reference=key
   if(reference!==key)throw Error('order')
   return points
 })
}

export async function binaryFrames(top:File,trajectory:File):Promise<TraceFrame[]>{
 if(top.size>32*1024**2||trajectory.size>96*1024**2)throw Error('size')
 const atoms=(await top.text()).split(/^ENDMDL/m,1)[0].split(/\r?\n/).filter(l=>/^(ATOM  |HETATM)/.test(l))
 const indices=atoms.flatMap((a,i)=>a.startsWith('ATOM ')&&a.slice(12,16).trim()==='CA'?[i]:[])
 if(indices.length<2||indices.length>12000)throw Error('topology')
 const bytes=new Uint8Array(await trajectory.arrayBuffer())
 const view=new DataView(bytes.buffer)
 function checkSize(n:number){
   if(n<1||n>maxFrames||n*atoms.length>10000000||n*indices.length>maxPoints)throw Error('size')
 }
 if(/\.xtc$/i.test(trajectory.name)){
   // Bound the decoder's allocations using each frame header, including its padded payload.
   let pos=0,frames=0
   while(pos<bytes.length){
     checkSize(++frames)
     if(view.getInt32(pos)!==1995||view.getInt32(pos+4)!==atoms.length||view.getInt32(pos+52)!==atoms.length)throw Error('topology')
     if(atoms.length<=9){pos+=56+atoms.length*12;continue}
     const n=view.getInt32(pos+88)
     if(n<=0||n>bytes.length)throw Error('size')
     pos+=92+4*Math.ceil(n/4)
   }
   if(pos!==bytes.length)throw Error('size')
 }else{
   const little=view.getInt32(0,true)===84
   checkSize(view.getInt32(8,little))
   const title=view.getInt32(92,little)
   if(title<4||view.getInt32(104+title,little)!==atoms.length)throw Error('topology')
 }
 const result=/\.xtc$/i.test(trajectory.name)?
   await (await import('molstar/lib/mol-io/reader/xtc/parser')).parseXtc(bytes).run():
   await (await import('molstar/lib/mol-io/reader/dcd/parser')).parseDcd(bytes).run()
 if(result.isError||result.result.frames.length<2)throw Error('frames')
 return result.result.frames.map(f=>{
   if(f.x.length!==atoms.length)throw Error('topology')
   return indices.map(i=>{
     const p=[f.x[i],f.y[i],f.z[i]]
     if(!p.every(Number.isFinite))throw Error('coordinates')
     return p
   })
 })
}
