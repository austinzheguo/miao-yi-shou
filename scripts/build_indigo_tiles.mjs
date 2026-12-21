// Build the self-contained 70 x 100 indigo tile sprite. Run with Node, no packages required.
// Reuse this project's brush lettering, with a new porcelain body, pips, bamboo and bird.
import {readFileSync,writeFileSync} from "node:fs";
const tiles=new URL("../static/tiles/",import.meta.url);
const ink=readFileSync(new URL("riichi.svg",tiles),"utf8").replaceAll("\r\n","\n");
const start=ink.indexOf('    <g id="man"'), end=ink.indexOf('    <g id="south"');
const dragons=ink.slice(ink.indexOf('    <g id="red-dragon"'),ink.indexOf('    <!-- Peacock')).trimEnd();
if(start<0||end<start)throw new Error("Cannot find the original brush outlines");
const lettering=ink.slice(start,end).trimEnd().replace('id="man" fill="url(#cinnabar)"','id="man"');
const black="#09090b",red="#911b1d",green="#00522c",blue="#112044",aka="#de1916";
const use=(id,x,y,scale=1,color="")=>`<use href="#${id}" transform="translate(${x} ${y}) scale(${scale})"${color?` fill="${color}"`:""}/>`;
const spin=(id,n)=>Array.from({length:n},(_,i)=>`<use href="#${id}" transform="rotate(${i*360/n})"/>`).join("");
const defs=`<svg xmlns="http://www.w3.org/2000/svg" width="210" height="300" viewBox="0 0 70 100" preserveAspectRatio="none">
  <title>喵之一手 · 靛蓝白瓷</title>
  <defs>
    <linearGradient id="enamel" x2="0" y2="1">
      <stop stop-color="#fff"/><stop offset=".46" stop-color="#fdfdfe"/><stop offset="1" stop-color="#f7f8f9"/>
    </linearGradient>
    <linearGradient id="edge" x2="0" y2="1">
      <stop stop-color="#abb0b6"/><stop offset=".64" stop-color="#999fa5"/><stop offset="1" stop-color="#777d83"/>
    </linearGradient>
    <g id="shell">
      <rect x=".25" y=".4" width="69.5" height="99.4" rx="9.7" fill="#132043"/>
      <rect x=".35" y="4.3" width="69.3" height="95.4" rx="9.65" fill="url(#edge)"/>
      <rect x="1.35" y="9" width="67.3" height="89.1" rx="8.2" fill="url(#enamel)" stroke="#d1d5d9" stroke-width=".9"/>
    </g>
${lettering}
${dragons}
    <!-- Open counters make the three compact winds legible in a river. -->
    <g id="wind-s">
      <path d="M32 18 Q37 17 40 24 L36 39 Q42 34 46 36 Q51 38 47 40 L35 44 L31 54 L26 56 L29 45 Q22 50 17 45 L29 39 Q34 24 32 18"/>
      <path d="M7 60 Q13 58 17 65 L23 78 Q24 86 19 83 L13 73 Z M14 59 Q30 54 46 47 Q53 43 59 56 Q56 72 46 86 Q43 91 38 86 L31 80 L41 82 Q50 70 51 51 L23 61 Q18 63 14 59"/>
      <path d="M23 57 Q29 56 32 62 L28 64Z M40 52 L46 55 L37 61 L34 61Z M24 65 L40 59 Q49 61 41 64 L35 65 L35 68 L42 67 L43 70 L35 72 Q34 81 32 80 L30 73 Q25 76 23 73 L30 70 L30 67 L26 68 Z"/>
    </g>
    <g id="wind-w">
      <path d="M8 36 Q29 32 47 28 Q54 25 60 31 Q62 35 55 34 Q43 32 14 38 Q9 39 8 36 M22 38 Q30 37 30 44 Q28 65 21 68 Q26 52 22 38 M35 36 Q42 34 43 40 Q37 61 49 55 Q56 59 49 61 Q30 69 35 36"/>
      <path fill-rule="evenodd" d="M9 52 Q14 51 17 54 L50 45 Q57 44 61 52 L51 77 Q49 82 46 77 Q38 75 22 80 Q19 84 17 77 Q14 61 9 52 M18 58 L22 74 L46 70 L52 49Z"/>
    </g>
    <g id="wind-n">
      <path d="M20 31 Q25 30 29 37 L28 76 Q27 87 24 84 L21 72 L12 81 Q7 83 6 74 L22 65 V53 Q12 59 10 51 L22 48 Q23 39 20 31 M35 24 Q41 20 46 28 L42 54 Q52 47 54 41 Q61 42 61 48 L42 59 Q40 72 43 75 Q48 78 56 74 L60 61 Q60 71 64 76 Q65 84 46 82 Q33 82 35 68 Q40 31 35 24"/>
    </g>
    <g id="pip">
      <circle r="10.5"/>
      <circle r="8.45" fill="none" stroke="white" stroke-width="1"/>
      <circle r="2.4" fill="white"/><circle r="1.25"/>
      <ellipse id="seed" cy="-5.18" rx="1.43" ry="1.75" fill="#fff"/>
      ${spin("seed",6)}
    </g>
    <g id="flower">
      <circle r="16.4"/><circle r="13.8" stroke="white" stroke-width="1.35" fill="none"/>
      <path id="petal" d="M0 -4 C-2 -6 -5 -10 0 -11.6 C5 -10 2 -6 0 -4" fill="white"/>
      ${spin("petal",8)}
      <circle r="2.85" fill="#fff"/><circle r="1.2"/>
    </g>
    <g id="sun">
      <circle r="27.5" fill="${blue}"/>
      <circle r="25.25" stroke="#fff" stroke-width="1.35" fill="none"/>
      <path id="ray" fill="white" d="M0 -14 Q-4.7 -24 0 -23.7 Q4.7 -24 0 -14"/>
      ${spin("ray",20)}
      <circle r="12.7" fill="${red}" stroke="white" stroke-width="1.5"/>
      <path id="lotus" d="M0 -2.8 Q-5.8 -10 0 -11.3 Q5.8 -10 0 -2.8" fill="#fff"/>
      ${spin("lotus",8)}
      <circle r="1.55" fill="white"/>
    </g>
    <g id="joint">
      <path d="M-4 -14 Q-7 -16 -4.6 -17.9 Q0 -20.8 4.6 -17.9 Q7 -16 4 -14 L3.6 -3 Q8 -.4 3.6 2.7 L4 14 Q7.3 16.8 4 18.3 Q0 20.8 -4 18.3 Q-7.3 16.8 -4 14 L-3.6 2.7 Q-8 -.4 -3.6 -3Z"/>
      <path d="M0 -15.7V-4.4 M0 4.2V15.7" stroke="#fff" stroke-linecap="round" stroke-width="2.25"/>
      <path d="M-2 -15.2 Q0 -17 2 -15.2 M-2 15.2 Q0 17 2 15.2" stroke="white" stroke-width="1.05" fill="none"/>
    </g>
    <g id="knot">
      ${use("joint",-22.5,0,".93 .93")}${use("joint",22.5,0,".93 .93")}
      <g transform="translate(-9 2) rotate(44)">${use("joint",0,0,".87 .62")}</g>
      <g transform="translate(9 2) rotate(-44)">${use("joint",0,0,".87 .62")}</g>
      <circle cy="-7" r="4.8"/>
    </g>
    <g id="eye">
      <ellipse cy="-37" rx="4.4" ry="8.7" fill="#10151b"/>
      <path d="M-4 -40 L0 -50 L4 -40" fill="#10151b"/>
      <ellipse cy="-38" rx="3" ry="4.15" fill="#fff"/>
      <ellipse cy="-38" rx="1.55" ry="2.2" fill="${blue}"/>
    </g>
    <g id="fan">
      <path d="M0 0 L-32 -21 Q-21 -49 0 -42 Q22 -48 32 -21Z" fill="#10151b"/>
      ${[-48,-36,-24,-12,0,12,24,36,48].map(a=>`<use href="#eye" transform="rotate(${a})"/>`).join("")}
      ${[-48,-32,-16,0,16,32,48].map(a=>`<use href="#eye" transform="rotate(${a}) scale(.88 .75)"/>`).join("")}
      ${[-44,-22,0,22,44].map(a=>`<use href="#eye" transform="rotate(${a}) scale(.79 .54)"/>`).join("")}
    </g>
    <g id="bird">
      ${use("fan",35,62,".84 .98")}
      <path d="M33 77 L31 88 L25 92 M31 88 L35 91 M39 77 L42 89 L38 92 M42 89 L48 91" fill="none" stroke="${red}" stroke-linecap="round" stroke-width="1.9"/>
      <path d="M30 58 L17 48 M30 60 L14 54 M29 62 L13 59" fill="none" stroke="${red}" stroke-width="1.25"/>
      <path d="M27 56 L31 51 L29 48 L33 50 L36 47 L36 51 Q42 52 39 60 Q37 64 44 76 L39 82 L30 81 L25 74 Q37 65 34 58Z" stroke="${green}" fill="#fdfdfd" stroke-width="1.65" stroke-linejoin="round"/>
      <circle cx="34" cy="54" r="1.5" fill="${blue}"/>
      <path id="wing" d="M33 63 C24 62 11 68 7 81 Q19 79 34 76Z" fill="${green}"/>
      <use href="#wing" transform="translate(70 0) scale(-1 1)"/>
      <g fill="none" stroke="white" stroke-width="1.25">
        <path id="wing-lines" d="M13 77 Q22 67 31 65 M18 77 Q23 71 31 68 M24 76 Q26 73 31 71"/>
        <use href="#wing-lines" transform="translate(70 0) scale(-1 1)"/>
      </g>
    </g>
  </defs>`;
const cells=[];
function add(pai,x,y,art){
  const X=x*76,Y=y*106;
  cells.push(`  <view id="tile-${pai}" viewBox="${X} ${Y} 70 100" preserveAspectRatio="none"/>
  <g transform="translate(${X} ${Y})"><use href="#shell"/>${art}</g>`);
}
for(let n=1;n<=10;n++){
  const r=n===10;
  add(r?"5mr":n+"m",n-1,0,use("m"+(r?5:n),1,6,".68 .665",r?aka:black)+
    use("man",0,6,".70 .66",r?aka:red)+(r?`<circle cx="9" cy="22" r="3" fill="${aka}"/>`:""));
}
for(const [i,id] of ["east","south","west","north","","green-dragon","red-dragon"].entries()){
  const art=i===0?use(id,3,10,".64 .62",black):i<=3?use("wind-"+"eswn"[i],0,0,1,black):
    id?use(id,3,10,".64 .62",i===5?green:red):"";
  add("ESWNPFC"[i],i,3,art);
}
const pins=[
 [[35,54]],[[35,34],[35,74]],[[19,31],[35,54],[51,77]],
 [[19,31],[51,31],[19,77],[51,77]],[[19,30],[51,30],[35,54],[19,78],[51,78]],
 [[23,29],[47,29],[23,56],[47,56],[23,79],[47,79]],
 [[16,25],[35,35],[54,45],[24,63],[46,63],[24,84],[46,84]],
 [[24,23],[46,23],[24,44],[46,44],[24,65],[46,65],[24,86],[46,86]],
 [31,54,77].flatMap(y=>[14,35,56].map(x=>[x,y]))
];
const warm=[[],[],[1],[],[2],[2,3,4,5],[3,4,5,6],[],[3,4,5]];
const stems=[
 [],[[35,34],[35,75]],[[35,34],[21,75],[49,75]],
 [[21,34],[49,34],[21,75],[49,75]],[[15,34],[55,34],[35,54],[15,75],[55,75]],
 [34,75].flatMap(y=>[16,35,54].map(x=>[x,y])),
 [[35,27],...[54,81].flatMap(y=>[16,35,54].map(x=>[x,y]))],
 [],[27,54,81].flatMap(y=>[16,35,54].map(x=>[x,y]))
];
for(let n=1;n<=10;n++){
  const r=n===10,j=(r?5:n)-1;
  add(r?"5pr":n+"p",n-1,1,pins[j].map(([x,y],k)=>use(j===0?"sun":j===1?"flower":"pip",x,y,
    [1,1,1.17,1.16,1.16,1.085,.935,.965,.95][j],r?aka:warm[j].includes(k)?red:blue)).join(""));
  add(r?"5sr":n+"s",n-1,2,n===1?use("bird",0,0):n===8?use("knot",35,34,1,green)+use("knot",35,75,"1 -1",green):
    stems[j].map(([x,y],k)=>use("joint",x,y,n===7||n===9?"1.04 .655":n===2?"1.23 1":"1.06 .99",
      r?aka:(n===5&&k===2||n===7&&k===0||n===9&&k%3===1)?red:green)).join(""));
}
writeFileSync(new URL("indigo.svg",tiles),[defs,...cells,"</svg>",""].join("\n"));
