// The owner's sheet is a 1344 x 756 sprite, with a face-down tile after 中.
// Only the ink belongs on the existing porcelain. Draw the backing exactly
// once in the shared tile builder, including for the empty white dragon.
import {readFileSync} from "node:fs";

const centres=[115,238.75,362.5,486.25,610,733.75,857.5,981.25,1105,1228.75];
const rows=[
  [119.5,"1m 2m 3m 4m 5m 5mr 6m 7m 8m 9m"],
  [290,"1p 2p 3p 4p 5p 5pr 6p 7p 8p 9p"],
  [461.5,"1s 2s 3s 4s 5s 5sr 6s 7s 8s 9s"],
  [633,"E S W N P F C"]
];

export function paintedSet(){
  const sheet=readFileSync(new URL("../docs/porcelain-sheet.png",import.meta.url));
  if(sheet.readUInt32BE(0)!==0x89504e47 || sheet.readUInt32BE(16)!==1344 || sheet.readUInt32BE(20)!==756)
    throw Error("Unexpected porcelain sprite dimensions");
  const positions=new Map();
  for(const [y,codes] of rows)
    codes.split(" ").forEach((code,i)=>positions.set(code,[centres[i],y]));
  // Filter region is the print area inside the lip, not the full page.
  // Fade only the pale ivory in sRGB. Dark ink retains its RGB values.
  const filter=(id,alpha)=>`
 <filter id="${id}" filterUnits="userSpaceOnUse" x="-44" y="-58" width="88" height="116" color-interpolation-filters="sRGB">
  <feColorMatrix values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  ${alpha}"/>
 </filter>`;
  // The highlights on the three red fives are as bright as the paper.
  // Use their warmer red-to-blue contrast to retain the gold star centres.
  const defs=`
 <image id="sheet" width="1344" height="756" href="data:image/png;base64,${sheet.toString("base64")}"/>
 ${filter("print","-2.8 -6.3 -.9 0 9.08")}
 ${filter("glint","3.5 -2.5 -10.5 0 7.56")}`;
  function art(code){
    if(code==="P")return "";
    const [x,y]=positions.get(code);
    const id=code.endsWith("r")?"glint":"print";
    return `<g transform="translate(35 53.5) scale(.7)"><g filter="url(#${id})"><use href="#sheet" x="-${x}" y="-${y}"/></g></g>`;
  }
  return {defs,art};
}
