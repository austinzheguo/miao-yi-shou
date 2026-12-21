// Run with Node and ffmpeg (librsvg). Package the same unmodified artwork
// for the web app, Windows Shell and the offline userscript.
import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
const path=name=>fileURLToPath(new URL("../"+name,import.meta.url));
mkdirSync(path("static/brand"),{recursive:true});
const sizes=[16,20,24,32,40,48,64,80,96,128,180,192,256];
const source=readFileSync(path("docs/miao-master.png"));
if(source.readUInt32BE(16)!==1024 || source.readUInt32BE(20)!==1024)
  throw Error("The paw artwork requires its original 1024x1024 canvas");
// The clipboard export has a white page around a rounded, 825px icon.
// This viewport follows its edge just inside the antialiased paper border.
// Keep all whites inside the cat, stick and tile completely opaque.
const svg=`<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"
 width="822" height="822" viewBox="101 101 822 822">
 <defs><clipPath id="icon"><rect x="101" y="101" width="822" height="822" rx="176"/></clipPath></defs>
 <image width="1024" height="1024" clip-path="url(#icon)" xlink:href="data:image/png;base64,${source.toString("base64")}"/>
</svg>`;
writeFileSync(path("docs/logo.svg"),svg+"\n");
const artwork=execFileSync("ffmpeg",["-v","error","-i",path("docs/logo.svg"),
  "-frames:v","1","-pix_fmt","rgba","-f","image2pipe","-c:v","png","pipe:1"],
  {maxBuffer:8*1024*1024,windowsHide:true});
function png(n){
  return execFileSync("ffmpeg",["-v","error","-i","pipe:0","-frames:v","1",
    "-vf","format=rgba,premultiply=inplace=1,scale="+n+":"+n+":flags=lanczos,unpremultiply=inplace=1,format=rgba",
    "-f","image2pipe","-c:v","png","-compression_level","9","pipe:1"],
    {input:artwork,windowsHide:true});
}
const directory=Buffer.alloc(6+sizes.length*16);
directory.writeUInt16LE(1,2);
directory.writeUInt16LE(sizes.length,4);
let offset=directory.length;
const layers=sizes.map((n,i)=>{
  const raw=png(n);
  if(raw.readUInt32BE(16)!==n || raw.readUInt32BE(20)!==n || raw[25]!==6)
    throw Error("Expected square RGBA PNG at "+n);
  const entry=6+i*16;
  directory[entry]=directory[entry+1]=n%256;
  directory.writeUInt16LE(1,entry+4);
  directory.writeUInt16LE(32,entry+6);
  directory.writeUInt32LE(raw.length,entry+8);
  directory.writeUInt32LE(offset,entry+12);
  offset+=raw.length;
  if([16,32,64,180].includes(n))writeFileSync(path("static/brand/miao-"+n+".png"),raw);
  return raw;
});
const ico=Buffer.concat([directory,...layers]);
// Existing shortcut installations may still point to the previous filename.
for(const name of ["static/icon.ico","static/brand/miao-paw-five.ico","static/brand/miao-red-dragon.ico"])writeFileSync(path(name),ico);
const large=png(512);
writeFileSync(path("static/brand/miao.png"),large);
const small=layers[sizes.indexOf(64)].toString("base64");
writeFileSync(path("docs/logo-small.svg"),
  `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 64 64" width="64" height="64"><title>喵之一手</title><image width="64" height="64" xlink:href="data:image/png;base64,${small}"/></svg>\n`);
const file=path("scripts/konten-dojo.user.js");
const script=readFileSync(file,"utf8");
const data="data:image/png;base64,"+layers[sizes.indexOf(48)].toString("base64");
if(!script.match(/^\/\/ @icon\s+data:image\//m))throw Error("Missing script metadata");
const output=script.replace(/^(\/\/ @icon[ \t]+).*$/m,(_,p)=>p+data)
  .replace(/(<img class="brand-emblem"[^>]*src=")data:image\/png;base64,[^"]+"/,(_,p)=>p+data+'"');
if(output.split(data).length!==3)throw Error("Expected one metadata icon and one panel icon");
writeFileSync(file,output);
console.log("Built "+sizes.length+" Windows sizes, web icons and userscript artwork.");
