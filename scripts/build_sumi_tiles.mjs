// Generate all 37 faces with "node scripts/build_sumi_tiles.mjs".
// All the artwork lives in 70 x 100 tile space. No fonts or requests at runtime.
import {writeFileSync} from "node:fs";
import {rankArt,honorArt,wanGlyph} from './sumi_lettering.mjs';
import {bambooSet} from './sumi_bamboo.mjs';
import {paintedSet} from './porcelain_paint.mjs';
const ink="#101016", vermilion="#911d20", aka="#dc241a", pine="#04542e", indigo="#0c1839";
const at=(id,x=0,y=0,s=1,c="",a=0)=>`<use href="#${id}" transform="translate(${x} ${y}) rotate(${a}) scale(${s})"${c?' fill="'+c+'"':""}/>`;
const dot=(x,y,r,c="")=>`<circle cx="${x}" cy="${y}" r="${r}"${c?' fill="'+c+'"':""}/>`;
const times=(n,f)=>Array.from({length:n},(_,k)=>f(k)).join("");
const white="#fffefb";
const base=`<svg xmlns="http://www.w3.org/2000/svg" width="280" height="400" viewBox="0 0 70 100" preserveAspectRatio="none">
<title>喵之一手 · 颜体多宝塔</title>
<defs>
 <linearGradient id="glaze" x2=".12" y2="1">
  <stop stop-color="#f4f5f7"/><stop offset=".42" stop-color="#fcfcfb"/><stop offset="1" stop-color="#f4f4f2"/>
 </linearGradient>
 <linearGradient id="rim" x2="0" y2="1">
  <stop stop-color="#9199a5"/><stop offset=".14" stop-color="#bec3c9"/><stop offset=".62" stop-color="#9da4af"/><stop offset="1" stop-color="#727982"/>
 </linearGradient>
 <g id="porcelain">
  <rect x=".35" y=".45" width="69.3" height="99.2" rx="9.1" fill="#0f1c38" stroke="#09152a" stroke-width=".7"/>
  <rect x=".45" y="4" width="69.1" height="95.7" rx="9.1" fill="url(#rim)"/>
  <rect x="1.45" y="8.1" width="67.1" height="90.1" rx="7.7" fill="url(#glaze)" stroke="#e0e2e5" stroke-width=".8"/>
  <path d="M2.3 20 Q1.9 9 10 9 H59 Q67.6 9 67.7 18" fill="none" stroke="white" stroke-width="1.1"/>
 </g>`;

const ornament=`
 <g id="roundel">
  ${dot(0,0,10)}${dot(0,0,8.15,white)}${dot(0,0,6.68)}
  <path id="lobe" fill="${white}" d="M-1.26 -2.78 Q-3.08 -5.57 0 -5.75 Q3.08 -5.57 1.26 -2.78 Q0 -3.15 -1.26 -2.78Z"/>
  ${times(5,k=>at("lobe",0,0,1,"",72*k))}
  ${dot(0,0,1.94,white)}
 </g>
 <g id="blossom">
  ${dot(0,0,16.25,indigo)}${dot(0,0,14.56,white)}${dot(0,0,13.12,indigo)}
  <g id="petal">
   <path fill="${white}" d="M-1.38 -3.9 C-7.4 -14.55 7.4 -14.55 1.38 -3.9 Q0 -4.5 -1.38 -3.9Z"/>
   <path fill="${indigo}" d="M0 -4.1 Q-1.65 -9 0 -9.65 Q1.65 -9 0 -4.1Z"/>
  </g>
  ${times(8,k=>at("petal",0,0,1,"",45*k))}
  ${dot(0,0,3.05,white)}${dot(0,0,1.43,indigo)}
 </g>
 <g id="chrysanthemum">
  ${dot(0,0,27.5,indigo)}${dot(0,0,25.95,white)}${dot(0,0,24.65,indigo)}
  <g id="blade">
   <path fill="${white}" d="M-.98 -14.6 C-6.68 -26.05 6.68 -26.05 .98 -14.6Z"/>
   <path fill="${indigo}" d="M0 -14.6 C-.36 -16 -1.1 -20.55 0 -21.72 C1.1 -20.55 .36 -16 0 -14.6Z"/>
  </g>
  ${times(18,k=>at("blade",0,0,1,"",k*20))}
  ${dot(0,0,13.95,white)}${dot(0,0,12.9,vermilion)}
  <path id="heart" fill="${white}" d="M-1.92 -3.53 C-5.55 -6.35 -5.1 -11.65 -.62 -11.66 L0 -10.9 L.62 -11.66 C5.1 -11.65 5.55 -6.35 1.92 -3.53 Q0 -4.6 -1.92 -3.53Z"/>
  ${times(5,k=>at("heart",0,0,1,"",k*72))}
  ${dot(0,0,3.33,white)}${dot(0,0,1.47,vermilion)}
 </g>`;

const bamboo=bambooSet({at,dot,ink,white,pine,vermilion,aka});
const paint=paintedSet();
const out=[base,ornament,bamboo.defs,wanGlyph,"</defs>"];
const painted=[base.replace("颜体多宝塔","白瓷彩绘"),paint.defs,"</defs>"];
function place(pai,col,row,art){
  const x=col*76, y=row*106;
  const open=`<view id="tile-${pai}" viewBox="${x} ${y} 70 100" preserveAspectRatio="none"/><g transform="translate(${x} ${y})">${at("porcelain")}`;
  out.push(open+art+"</g>");
  painted.push(open+paint.art(pai)+"</g>");
}
const grid=(xs,ys)=>ys.flatMap(y=>xs.map(x=>[x,y]));
// The diagonal and the square have the same pitch. The top of the block
// is offset so the two nearest blue and red discs also sit one pitch apart.
const pitch=19.55, dx=17, dy=Math.sqrt(pitch**2-dx**2);
const diagonalY=35.25, lastY=diagonalY+dy;
const blockY=lastY+Math.sqrt(pitch**2-(dx-pitch/2)**2);
const pair=[35-pitch/2,35+pitch/2];
const circles=[
 [[35,53.5]],grid([35],[35,72]),[[19.25,30],[35,53.5],[50.75,77]],
 grid([19.25,50.75],[30.25,76.75]),[...grid([19.25,50.75],[30.25,76.75]),[35,53.5]],
 // Six has a detached pair over a square. Seven repeats that square under a diagonal.
 grid(pair,[28,60,60+pitch]),
 [[35-dx,diagonalY-dy],[35,diagonalY],[35+dx,lastY],...grid(pair,[blockY,blockY+pitch])],
 grid(pair,[-1.5,-.5,.5,1.5].map(t=>54+t*19.12)),grid([35-pitch,35,35+pitch],[28.25,53.5,78.75])
];
const radii=[27.5,16.25,12.5,12.5,12.5,9.76,9.76,9.55,9.76];
const warmPips=[[],[],[1],[],[4],[2,3,4,5],[3,4,5,6],[],[3,4,5]];
for(let i=0;i<10;i++){
  const red=i===9,j=red?4:i;
  const code=s=>(j+1)+s+(red?"r":"");
  const color=(hot,k,c)=>red?aka:hot[j].includes(k)?vermilion:c;
  place(code("m"),i,0,rankArt(j,red?aka:ink,red?aka:vermilion)+(red?dot(10.5,20,2.65,aka):""));
  place(code("p"),i,1,circles[j].map(([x,y],k)=>j<2?at(j?"blossom":"chrysanthemum",x,y):
    at("roundel",x,y,radii[j]/10,color(warmPips,k,indigo))).join("")+
    (red?dot(13,53.5,2.8,aka):""));
  place(code("s"),i,2,bamboo.draw(j,red));
}
[..."ESWNPFC"].forEach((code,i)=>place(code,i,3,honorArt(code,code==="F"?pine:code==="C"?vermilion:ink)));
writeFileSync(new URL("../static/tiles/sumi.svg",import.meta.url),[...out,"</svg>",""].join("\n"));
writeFileSync(new URL("../static/tiles/painted-sumi.svg",import.meta.url),[...painted,"</svg>",""].join("\n"));
