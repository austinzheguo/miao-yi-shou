// Vector engravings for the bamboo suit, drawn in a 70 × 100 tile.
// The centre joint is a solid band. Each side has a separate white groove.
function stems({at,white}) {
  const carved=(id,outline,groove)=>`
 <g id="${id}">
  <path d="${outline}"/>
  <path fill="${white}" d="${groove}"/>
  <path fill="${white}" transform="scale(1 -1)" d="${groove}"/>
 </g>`;
  const long=carved("bamboo",
    "M0 -17.2 C2.2 -17.2 7.1 -15.7 7.1 -14 Q7.1 -12.7 4.25 -10.95 L4.2 -3.63 Q7.18 -2.27 7.18 0 Q7.18 2.27 4.2 3.63 L4.25 10.95 Q7.1 12.7 7.1 14 C7.1 15.7 2.2 17.2 0 17.2 C-2.2 17.2 -7.1 15.7 -7.1 14 Q-7.1 12.7 -4.25 10.95 L-4.2 3.63 Q-7.18 2.27 -7.18 0 Q-7.18 -2.27 -4.2 -3.63 L-4.25 -10.95 Q-7.1 -12.7 -7.1 -14 C-7.1 -15.7 -2.2 -17.2 0 -17.2Z",
    "M-1.38 -.95 L-1.42 -11.55 Q-2.7 -14.75 0 -14.75 Q2.7 -14.75 1.42 -11.55 L1.38 -.95Z");
  // Short stalks have broader caps relative to their length. Shortening
  // a long stalk vertically would make the central band disappear at 30 px.
  const short=carved("bamboo-short",
    "M0 -10.95 C2 -10.95 5.92 -9.53 5.92 -8.12 Q5.92 -7.1 3.48 -5.93 V-3.05 Q5.78 -1.94 5.78 0 Q5.78 1.94 3.48 3.05 V5.93 Q5.92 7.1 5.92 8.12 C5.92 9.53 2 10.95 0 10.95 C-2 10.95 -5.92 9.53 -5.92 8.12 Q-5.92 7.1 -3.48 5.93 V3.05 Q-5.78 1.94 -5.78 0 Q-5.78 -1.94 -3.48 -3.05 V-5.93 Q-5.92 -7.1 -5.92 -8.12 C-5.92 -9.53 -2 -10.95 0 -10.95Z",
    "M-1.2 -.94 L-1.2 -6.1 Q-2.19 -9.03 0 -8.95 Q2.19 -9.03 1.2 -6.1 L1.2 -.94Z");
  const chevron=`
 <g id="bamboo-arch">
  <path d="M-16 6 L-12 2.1 L-10.76 3.65 L-14.5 7.6Z M16 6 L12 2.1 L10.76 3.65 L14.5 7.6Z"/>
  ${at("bamboo",-18.5)}${at("bamboo",18.5)}
  ${at("bamboo-short",-7.24,1.1,".755 .855","",45)}
  ${at("bamboo-short",7.24,1.1,".755 .855","",-45)}
 </g>`;
  return long+short+chevron;
}

export function bambooSet(palette) {
  const {at,dot,pine,vermilion,aka}=palette;
  const grid=(xs,ys)=>ys.flatMap(y=>xs.map(x=>[x,y]));
  const pair=[16.5,53.5],wide=[16.5,35,53.5],narrow=[17.7,35,52.3];
  const rows=[33.75,73.65];
  const marks=[
    [], grid([35],rows), [[35,rows[0]],...grid(pair,[rows[1]])],
    grid([19.9,50.1],rows), [...grid(pair,rows),[35,53.7]],
    grid(wide,rows), [[35,27.55],...grid(narrow,[53.7,79.85])],
    [], grid(narrow,[27.55,53.7,79.85])
  ];
  const reds=[[],[],[],[],[4],[],[0],[],[1,4,7]];
  function draw(j,red) {
    if(j===0)return at("peacock");
    if(j===7)return at("bamboo-arch",35,rows[0],1,pine)+at("bamboo-arch",35,rows[1],"1 -1",pine);
    return marks[j].map(([x,y],k)=>at(j>=6?"bamboo-short":"bamboo",x,y,1,
      red?aka:reds[j].includes(k)?vermilion:pine)).join("")+(red?dot(35,23.1,2.75,aka):"");
  }
  return {defs:stems(palette)+peacock(palette),draw};
}

// One bamboo. Design from the outside in so the silhouette still reads
// in the river. The barbs, eyes and flight feathers are independent paths.
function peacock({at,dot,ink,white,pine,vermilion}) {
  const number=n=>Number(n.toFixed(3));
  const point=(x,y)=>number(x)+" "+number(y);
  // One half of the stepped fan, measured from its central quill. The
  // shoulders spread farther than the central tuft. Reflect about x=35.
  const tips=[[0,14.7],[2.72,15.75],[5.64,14.6],[8.38,15.4],[11.28,16.6],
    [12.67,21.15],[16.54,21.45],[20.48,22.7],[22.8,25.86],[23.9,30.38],
    [24.54,34.32],[24.95,38.08],[25.2,41.65],[24.84,45.32],[24,47.84]];
  function quill(k) {
    const [dx,y]=tips[Math.abs(k)], x=35+Math.sign(k)*dx;
    const bx=35+(x-35)*.49, by=52+(y-52)*.49;
    const r=Math.hypot(x-bx,y-by), tx=(by-y)/r, ty=(x-bx)/r;
    const tip=(a,b)=>point(x+tx*a-ty*b,y+ty*a+tx*b);
    const base=(a,b)=>point(bx+tx*a-ty*b,by+ty*a+tx*b);
    const w=.72;
    return `<path d="M${base(-.83,0)} Q${tip(-w,6)} ${tip(-w,1.6)} Q${tip(-w,-.04)} ${tip(.13,0)} Q${tip(w,.28)} ${tip(w,2.2)} L${base(.83,0)}Z"/>`;
  }
  const train=Array.from({length:2*tips.length-1},(_,k)=>quill(k+1-tips.length)).join("");
  const eyes=[
    [30.35,29.95,.96],[39.65,29.95,.96],
    [23.95,36.95,1],[35,37.25,.98],[46.05,36.95,1],
    [21.65,44.65,.84],[30.6,44.86,.98],[39.4,44.86,.98],[48.35,44.65,.84],
    [26.94,51.82,.8],[35,52.56,.94],[43.06,51.82,.8]
  ];
  const fan=`
 <g id="eye-feather">
  <path fill="${white}" d="M0 -3.95 C2.32 -3.42 3.55 -1.81 3.55 .1 A3.55 3.43 0 1 1 -3.55 .1 C-3.55 -1.81 -2.32 -3.42 0 -3.95Z"/>
  ${dot(0,.18,1.96,ink)}${dot(-.47,-.28,.54,white)}
 </g>
 <g id="train" fill="${ink}">
  ${train}
  <path d="M17.06 41 C17.1 32 25.9 25 35 25 C44.1 25 52.9 32 52.94 41 Q52.93 54.42 35 59.12 Q17.07 54.42 17.06 41Z"/>
  ${eyes.map(([x,y,r])=>at("eye-feather",x,y,r,"",number((x-35)*2.15))).join("")}
 </g>`;
  const wings=`
 <g id="flight" fill="${pine}">
  <path d="M32 68 C22.8 61.1 9 65.5 7.65 81.2 Q19.6 77.4 33.8 79.5Z"/>
  <path fill="${white}" d="M10.54 78.26 Q10.89 76.86 11.68 75.86 L16.22 74.98 L15.53 77.12Z
   M12.43 74.32 Q13 73.28 13.99 72.29 L17.48 71.56 L16.79 73.51Z
   M15.46 70.77 Q17.65 68.53 21.73 67.35 L18.63 70.2Z
   M20.78 69.64 Q24.7 66.65 28.3 69.43 Q24.6 69.06 20.78 69.64Z
   M18.92 72.96 L19.94 71.03 Q24.41 70.35 28.32 71.1 L28.88 72.92 Q24.23 72.11 18.92 72.96Z
   M17.8 76.7 L18.43 74.55 Q23.85 73.65 28.84 74.69 L30.81 77.14 Q24.21 75.92 17.8 76.7Z"/>
 </g>`;
  return fan+wings+`
 <g id="peacock">
  ${at("train")}
  <g fill="${vermilion}">
   <path d="M30.2 78.3 Q32 78 31.6 83 L31.2 88.2 Q34.6 89 34.5 91.25 Q31.3 90 30.1 89.98 L25.25 93.05 Q23.7 93.63 24.33 92.29 L27.6 89.76 Q23.8 90.4 22.15 89 Q27.4 88.7 29.36 87.46Z"/>
   <path d="M38.7 78.5 Q40.3 77.8 40.8 80 L41.24 87.4 Q44.5 88.5 48.1 88.95 Q46.5 90.42 42.65 89.88 Q46.2 93 44.47 93.1 L40.5 90.09 Q37 92.6 35.85 92.2 Q35.7 91.48 39.46 88.08Z"/>
  </g>
  ${at("flight")}${at("flight",70,0,"-1 1")}
  <path fill="${pine}" d="M35 65 C42 61 51.2 49.5 59 51.8 Q51 53.75 42 63.1 Q54 54.4 60 57 Q50.6 58.3 43.2 64.6 Q54 59 58.5 61.72 Q50 62.1 41.4 67.5Z"/>
  <path fill="${vermilion}" d="M22.2 57.32 Q17 50.23 9.14 49.64 C11.41 52.93 15.42 51.91 22.2 57.32Z M18.56 59.02 Q14.03 53.6 8.95 54.26 Q9.83 56.58 18.56 59.02Z M19.11 63.3 Q14.84 59.67 9.86 59.73 Q11.53 62.12 19.11 63.3Z"/>
  <path fill="${pine}" stroke="${white}" stroke-width="1.12" stroke-linejoin="round"
    d="M19.9 60.68 Q23 55.68 27.56 56.13 C33.55 56.62 32.22 64.23 34 65.77 Q38.65 60.92 43.12 65.27 Q47.26 70.31 41.1 78.4 C37.85 82.4 27.41 82.15 24.94 77.37 Q22.77 74.2 25.2 67.21 Q27.92 59.27 19.9 60.68Z"/>
  <path fill="${white}" d="M22.24 59.63 Q28 55.06 29.32 60.31 Q30.26 62.74 29.13 68.63 Q27.43 76.13 33.24 79.57 Q24.46 78.03 27.43 68.87 Q31.03 58.41 22.24 59.63Z"/>
  <path fill="${ink}" d="M20.99 59.14 Q19.43 59.88 18.47 61.5 L22.1 60.3Z"/>
  ${dot(26.4,58.97,.96,ink)}${dot(26.1,58.73,.29,white)}
  <path fill="${white}" d="M30.95 65.77 Q33.6 71.16 37.62 66.33 Q41.38 64.27 42.09 68.78 C43 72.26 39.57 77.06 36.38 78.41 Q32.2 77.34 30.95 72.17 Q30.19 69.39 30.95 65.77Z"/>
  <path fill="none" stroke="${pine}" stroke-width="1.12" stroke-linecap="round" d="M31.9 69.48 Q33.14 72 35.13 70.4 Q37.54 71.87 40.15 67.86 M32.38 72.47 Q34.27 74.84 36.02 73.05 Q38.12 74.22 40.77 70.58 M34.46 75.58 Q37.23 77.24 39.05 74.57"/>
 </g>`;
}
